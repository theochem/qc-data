"""Test listing and fetching datasets through BaseProvider."""

import re
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock, call

import pooch
import pytest

from qc_data.providers.base import BaseProvider
from qc_data.providers.kernels import FileDownloadInfo
from qc_data.providers.manifest import (
    MANIFEST_PATH,
    dataset_identity,
    read_manifest,
    write_manifest,
)
from qc_data.registry import DatasetRegistry


class StaticProvider(BaseProvider):
    """Serve fixed paths from the registry. Each file contains its own path."""

    provider = "static"
    required_settings = ("paths",)
    setting_types = {"paths": list}

    def _get_download_links(self, dataset):
        # read paths from the registry and return them as FileDownloadInfo objects
        return {
            path: FileDownloadInfo(
                url=f"https://mock_data.com/{path}",
                checksum=f"sha256:{sha256(path.encode()).hexdigest()}",
            )
            for path in dataset["paths"]
        }


def test_init_expands_home_in_cache_root():
    """Test that __init__ expands a  leading ~ in the cache root to user's home directory."""
    provider = StaticProvider(DatasetRegistry(), "~/cache")
    assert provider.cache_root == Path.home() / "cache"


def test_relative_cache_root_stays_fixed_after_chdir(tmp_path, monkeypatch):
    """Test that __init__ resolves relative cache root to the working directory at initialization."""
    monkeypatch.chdir(tmp_path)
    provider = StaticProvider(DatasetRegistry(), Path("cache"))

    monkeypatch.chdir(tmp_path.parent)
    assert provider.cache_root == tmp_path / "cache"


def test_get_dataset_info_returns(tmp_path, monkeypatch):
    """Test that _get_dataset_info returns the dataset settings, cache directory, and identity."""
    second_settings = {"provider": "static", "paths": ["b.dat"]}
    registry = DatasetRegistry(
        {"first": {"provider": "static", "paths": ["a.dat"]}, "second": second_settings}
    )
    provider = StaticProvider(registry, tmp_path)

    second_identity = "2" * 64
    get_identity = Mock(return_value=second_identity)
    monkeypatch.setattr(provider, "_dataset_identity", get_identity)
    assert provider._get_dataset_info("second") == (
        second_settings,
        tmp_path / "second",
        second_identity,
    )
    get_identity.assert_called_once_with("second", second_settings)


@pytest.mark.parametrize(
    ("dataset_name", "error", "message"),
    [
        ("missing_dataset", KeyError, "missing_dataset"),
        ("..", ValueError, "Invalid dataset name '..'"),
        ("wrong_provider", ValueError, "needs provider 'NoStaticProvider'"),
    ],
)
def test_get_dataset_info_raises(tmp_path, dataset_name, error, message):
    """Test that _get_dataset_info raises for a missing dataset, invalid name, or wrong provider."""
    registry = DatasetRegistry(
        {
            "..": {"provider": "static", "paths": ["a.dat"]},
            "wrong_provider": {"provider": "NoStaticProvider", "paths": []},
        }
    )
    provider = StaticProvider(registry, tmp_path)

    with pytest.raises(error, match=re.escape(message)):
        provider._get_dataset_info(dataset_name)


def test_get_dataset_info_rejects_symlinked_cache_metadata(tmp_path):
    """Test that _get_dataset_info rejects symlinked cache metadata"""
    registry = DatasetRegistry({"sample": {"provider": "static", "paths": ["a.dat"]}})
    provider = StaticProvider(registry, tmp_path)

    # symlinks to the manifest and its parent folder are rejected
    for metadata_path, is_directory in [(MANIFEST_PATH.parent, True), (MANIFEST_PATH, False)]:
        link = tmp_path / "sample" / metadata_path
        link.parent.mkdir(parents=True)
        link.symlink_to("unused", target_is_directory=is_directory)

        with pytest.raises(OSError, match=re.escape(f"Cache metadata path is a symlink: {link}")):
            provider._get_dataset_info("sample")
        assert link.is_symlink()
        link.unlink()


def test_subclass_requires_get_download_links(tmp_path):
    """Test that a subclass of BaseProvider must implement _get_download_links"""

    class IncompleteProvider(BaseProvider):
        provider = "incomplete"

    with pytest.raises(TypeError, match="_get_download_links"):
        IncompleteProvider(DatasetRegistry(), tmp_path)


def test_sync_checks_paths_before_cache_write(tmp_path):
    """Test that an invalid path anywhere in the remote listing prevents the first cache write."""
    # "bad/" names a folder, not a file, and is rejected even when only "data/a.dat" is requested
    registry = DatasetRegistry({"sample": {"provider": "static", "paths": ["data/a.dat", "bad/"]}})
    provider = StaticProvider(registry, tmp_path)
    with pytest.raises(ValueError, match="bad/"):
        provider._sync_cache_and_list_paths("sample", path="data/a.dat", recursive=False)
    # no cache directory is created when the request fails
    assert not (tmp_path / "sample").exists()


def test_sync_does_not_create_cache_on_missing_path(tmp_path):
    """Test that the first request for a missing path leaves the cache directory uncreated."""
    registry = DatasetRegistry({"sample": {"provider": "static", "paths": ["data/a.dat"]}})
    provider = StaticProvider(registry, tmp_path)
    with pytest.raises(FileNotFoundError, match="missing_path"):
        provider._sync_cache_and_list_paths("sample", path="missing_path", recursive=False)
    assert not (tmp_path / "sample").exists()


def test_list_forwards_listing_options_and_returns_paths(tmp_path, monkeypatch):
    """Test that list passes the requested path and recursion flag and returns the listing."""
    provider = StaticProvider(DatasetRegistry(), tmp_path)
    cache_dir = tmp_path / "sample"
    # mock _sync_cache_and_list_paths to return a cache directory and a listing of files
    sync = Mock(side_effect=[(cache_dir, {}, ["data"]), (cache_dir, {}, ["data/sub/a.dat"])])
    monkeypatch.setattr(provider, "_sync_cache_and_list_paths", sync)

    assert provider.list("sample") == ["data"]
    assert provider.list("sample", path="data", recursive=True) == ["data/sub/a.dat"]
    # check that the sync method was called with the expected arguments on each listing
    assert sync.call_args_list == [call("sample", "", False), call("sample", "data", True)]


def test_fetch_directory_recursion(tmp_path, monkeypatch):
    """Test fetching direct or nested files from the requested directory."""
    paths = ["other/c.dat", "data/sub/b.dat", "data/a.dat"]
    registry = DatasetRegistry({"sample": {"provider": "static", "paths": paths}})
    provider = StaticProvider(registry, tmp_path)

    def download(downloader, url, output_file, pooch):
        """Mock download function that writes the file's path, so it matches expected checksum."""
        path = url.removeprefix("https://mock_data.com/")
        Path(output_file).write_bytes(path.encode())

    # Set up the mock downloader
    monkeypatch.setattr(pooch.HTTPDownloader, "__call__", download)

    cache_dir = tmp_path / "sample"
    direct_file = cache_dir / "data/a.dat"
    nested_file = cache_dir / "data/sub/b.dat"
    unrelated_file = cache_dir / "other/c.dat"

    assert provider.fetch("sample", path="data", recursive=False) == [direct_file]
    assert direct_file.read_bytes() == b"data/a.dat"
    assert not nested_file.exists()

    assert provider.fetch("sample", path="data") == [direct_file, nested_file]
    assert nested_file.read_bytes() == b"data/sub/b.dat"
    # ensure that unrelated files are not fetched even with recursive=True
    assert not unrelated_file.exists()


def test_fetch_preserves_downloader_key_error(tmp_path, monkeypatch):
    """Test that a KeyError from the downloader is preserved and wrapped in a ValueError."""
    provider = StaticProvider(DatasetRegistry(), tmp_path)
    files = provider._get_download_links({"paths": ["data/a.dat"]})
    sync = Mock(return_value=(tmp_path / "sample", files, ["data/a.dat"]))
    monkeypatch.setattr(provider, "_sync_cache_and_list_paths", sync)
    # patch pooch.Pooch.fetch to raise a KeyError, simulating a repository reply missing a field
    cause = KeyError("patched KeyError for testing")
    monkeypatch.setattr(pooch.Pooch, "fetch", Mock(side_effect=cause))

    with pytest.raises(ValueError) as error:
        provider.fetch("sample", path="data/a.dat")

    # check error message contains dataset name and file path, and its cause is the KeyError
    assert "'data/a.dat'" in str(error.value)
    assert "'sample'" in str(error.value)
    assert error.value.__cause__ is cause


def test_list_fetch_rejects_dataset_name_with_slash(tmp_path, monkeypatch):
    """Test that a provider rejects a dataset name that is an alias of an already cached dataset."""
    settings = {"provider": "static", "paths": ["a.dat"]}
    registry = DatasetRegistry({"sample": settings})
    provider = StaticProvider(registry, tmp_path)
    provider.list("sample")
    manifest = tmp_path / "sample" / MANIFEST_PATH
    original_manifest_bytes = manifest.read_bytes()

    registry.datasets["./sample"] = settings
    get_links = Mock(side_effect=AssertionError("Unexpected metadata lookup"))
    monkeypatch.setattr(provider, "_get_download_links", get_links)
    for method in (provider.list, provider.fetch):
        with pytest.raises(ValueError, match=re.escape("Invalid dataset name './sample'")):
            method("./sample")
    assert manifest.read_bytes() == original_manifest_bytes


def test_cached_dataset_requires_new_setting(tmp_path, monkeypatch):
    """List and fetch validate settings before reading cached or remote metadata."""
    registry = DatasetRegistry({"sample": {"provider": "static", "paths": ["a.dat"]}})
    provider = StaticProvider(registry, tmp_path)
    # list should succeed with valid settingsand create the cache directory and manifest
    provider.list("sample")

    # add required setting "ref" to the provider not present in the registry
    provider.required_settings = ("paths", "ref")
    provider.setting_types = {"paths": list, "ref": str}
    # patch read_manifest and _get_download_links to raise an error if either is called
    unexpected_lookup = Mock(side_effect=AssertionError("Unexpected metadata lookup"))
    monkeypatch.setattr("qc_data.providers.base.read_manifest", unexpected_lookup)
    monkeypatch.setattr(provider, "_get_download_links", unexpected_lookup)

    # list and fetch must reject the missing required setting before either metadata lookup.
    for method in (provider.list, provider.fetch):
        with pytest.raises(ValueError, match="requires 'ref' for provider 'static'"):
            method("sample")


def test_dataset_identity_matches_for_equivalent_converted_settings(tmp_path):
    """Test dataset identities match when specified type conversion of registry values are equal."""
    provider = StaticProvider(DatasetRegistry(), tmp_path)
    provider.required_settings = ("record_id",)
    provider.setting_types = {"record_id": str}

    integer_id = provider._dataset_identity("sample", {"record_id": 1})
    string_id = provider._dataset_identity("sample", {"record_id": "1"})

    assert integer_id == string_id


def test_dataset_identity_reports_setting_conversion_error(tmp_path):
    """Test that dataset identity reports setting conversion error"""
    settings = {"provider": "static", "revision": [], "paths": ["a.dat"]}
    provider = StaticProvider(DatasetRegistry(), tmp_path)
    provider.required_settings = ("revision", "paths")
    provider.setting_types = {"revision": int, "paths": list}

    message = "Could not convert setting 'revision' to int for dataset 'sample'"
    with pytest.raises(ValueError, match=message) as error:
        provider._dataset_identity("sample", settings)
    assert isinstance(error.value.__cause__, TypeError)


def test_dataset_identity_uses_register_settings_order_for_alternatives(tmp_path):
    """Test that dataset identity uses the order of alternative settings in the registry to select the first present setting."""
    settings = {"provider": "static", "paths": ["a.dat"]}
    provider = StaticProvider(DatasetRegistry({"sample": settings}), tmp_path)
    # alternative settings will use first present in the order of required_settings
    provider.required_settings = ("paths", ("tag", "branch"))
    provider.setting_types = {"paths": list, "tag": str, "branch": str}

    tag_first = {**settings, "tag": "v1", "branch": "main"}
    branch_first = {**settings, "branch": "main", "tag": "v1"}

    expected = dataset_identity(f"{__name__}.StaticProvider", {"paths": ["a.dat"], "tag": "v1"})

    assert provider._dataset_identity("sample", tag_first) == expected
    assert provider._dataset_identity("sample", branch_first) == expected


def test_init_cache_root_with_symlink_and_parent(tmp_path, monkeypatch):
    """Test that __init__ makes the cache root absolute while keeping the symlink name."""
    target = tmp_path / "archive" / "v1"
    target.mkdir(parents=True)
    alias = tmp_path / "active"
    alias.symlink_to(target, target_is_directory=True)
    # change cwd to tmp_path so that the relative cache root is resolved to tmp_path
    monkeypatch.chdir(tmp_path)

    registry = DatasetRegistry()
    # check that the cache root is resolved to the symlink path, not its target
    assert StaticProvider(registry, "active").cache_root == alias
    assert StaticProvider(registry, "active/../root").cache_root == tmp_path / "root"


def test_fetch_downloads_only_requested_and_missing_files(tmp_path, monkeypatch):
    """Test that fetch skips downloads for files in cache"""
    settings = {"provider": "static", "paths": ["a.dat", "b.dat"]}
    provider = StaticProvider(DatasetRegistry({"sample": settings}), tmp_path)
    downloaded = []

    # patch pooch.HTTPDownloader to write file and record filename to downloaded list
    def download(downloader, url, output_file, pooch):
        filename = url.removeprefix("https://mock_data.com/")
        downloaded.append(filename)
        Path(output_file).write_bytes(filename.encode())

    monkeypatch.setattr(pooch.HTTPDownloader, "__call__", download)
    cache_dir = tmp_path / "sample"
    assert provider.fetch("sample", "a.dat") == [cache_dir / "a.dat"]
    assert downloaded == ["a.dat"]

    assert provider.fetch("sample") == [cache_dir / "a.dat", cache_dir / "b.dat"]
    # downloaded just added "b.dat" because "a.dat" was already in cache
    assert downloaded == ["a.dat", "b.dat"]


def test_fetch_rejects_bad_checksum_and_allows_retry(tmp_path, monkeypatch):
    """Test that failed checksum leaves the path available for a retry with the correct bytes."""
    settings = {"provider": "static", "paths": ["a.dat"]}
    provider = StaticProvider(DatasetRegistry({"sample": settings}), tmp_path)
    cached_file = tmp_path / "sample" / "a.dat"
    content = b"corrupt"

    # Return corrupt bytes on the first fetch and valid bytes on the retry.
    def download(downloader, url, output_file, pooch):
        Path(output_file).write_bytes(content)

    # patch pooch.HTTPDownloader to write the file's contents to output_file
    monkeypatch.setattr(pooch.HTTPDownloader, "__call__", download)

    # fetch should fail with a checksum mismatch and remove the cached file
    with pytest.raises(ValueError, match="does not match"):
        provider.fetch("sample", "a.dat")
    assert not cached_file.exists()
    # retry with the correct bytes and checksum should succeed
    content = b"a.dat"
    assert provider.fetch("sample", "a.dat") == [cached_file]
    assert cached_file.read_bytes() == content


def test_sync_reuses_matching_manifest_without_remote_lookup(tmp_path, monkeypatch):
    """Test that a matching identity manifest is reused without a remote metadata lookup."""
    settings = {"provider": "static", "paths": ["a.dat"]}
    provider = StaticProvider(DatasetRegistry({"sample": settings}), tmp_path)
    cache_dir = tmp_path / "sample"
    identity = provider._dataset_identity("sample", settings)
    cached_files = {
        "a.dat": FileDownloadInfo(url="https://example.invalid/a.dat", checksum="md5:" + "a" * 32)
    }
    write_manifest(cache_dir / MANIFEST_PATH, identity, cached_files)

    # patch _get_download_links to raise an error if called
    get_links = Mock(side_effect=AssertionError("Unexpected remote metadata lookup"))
    monkeypatch.setattr(provider, "_get_download_links", get_links)
    result = provider._sync_cache_and_list_paths("sample", path="", recursive=False)

    assert result == (cache_dir, cached_files, ["a.dat"])


def test_sync_updates_identity_without_cleaning_identical_files(tmp_path, monkeypatch):
    """Test that changing only the dataset identity updates the manifest and skips cache cleanup."""
    settings = {"provider": "static", "paths": ["a.dat"]}
    provider = StaticProvider(DatasetRegistry({"sample": settings}), tmp_path)
    manifest = tmp_path / "sample" / MANIFEST_PATH
    files = provider._get_download_links(settings)
    # write manifest with different identity and same download info
    write_manifest(manifest, "0" * 64, files)
    clean_cache = Mock()
    monkeypatch.setattr(provider, "_clean_cache", clean_cache)

    provider._sync_cache_and_list_paths("sample", path="", recursive=False)

    # download info is unchanged so _clean_cache should not be called
    clean_cache.assert_not_called()
    # the manifest should be updated to the new identity
    assert read_manifest(manifest) == (provider._dataset_identity("sample", settings), files)


def test_sync_detects_changed_checksum_outside_requested_path(tmp_path, monkeypatch):
    """A partial lookup sends the full file maps to cleanup and saves the new manifest."""
    settings = {"provider": "static", "paths": ["a.dat", "b.dat"]}
    provider = StaticProvider(DatasetRegistry({"sample": settings}), tmp_path)
    cache_dir = tmp_path / "sample"
    manifest = cache_dir / MANIFEST_PATH
    new_files = provider._get_download_links(settings)
    old_files = new_files.copy()
    old_files["b.dat"] = FileDownloadInfo(url=new_files["b.dat"].url, checksum="sha256:" + "0" * 64)
    write_manifest(manifest, "0" * 64, old_files)
    clean_cache = Mock()
    monkeypatch.setattr(provider, "_clean_cache", clean_cache)

    _, _, listed_paths = provider._sync_cache_and_list_paths("sample", "a.dat", recursive=False)

    assert listed_paths == ["a.dat"]
    clean_cache.assert_called_once_with(cache_dir, old_files, new_files)
    assert read_manifest(manifest) == (provider._dataset_identity("sample", settings), new_files)


def test_sync_preserves_cache_on_missing_path(tmp_path):
    """Test that the cache is preserved when requested file is missing from the remote listing."""
    settings = {"provider": "static", "paths": ["new.dat"]}
    provider = StaticProvider(DatasetRegistry({"sample": settings}), tmp_path)
    cache_dir = tmp_path / "sample"
    manifest_file_path = cache_dir / MANIFEST_PATH
    # write manifest corresponding to dataset with file "old.dat"
    register_files = provider._get_download_links({"paths": ["old.dat"]})
    write_manifest(manifest_file_path, "0" * 64, register_files)
    old_file_manifest = manifest_file_path.read_bytes()
    cached_file = cache_dir / "old.dat"
    cached_file.write_bytes(b"old.dat")

    # static provider search in paths given in settings, so "old.dat" is not found
    with pytest.raises(FileNotFoundError, match=re.escape("old.dat")):
        provider._sync_cache_and_list_paths("sample", path="old.dat", recursive=False)

    # the manifest and cached file should be preserved after the failed request
    assert manifest_file_path.read_bytes() == old_file_manifest
    assert cached_file.read_bytes() == b"old.dat"


def test_clean_cache_removes_obsolete_files_and_empty_folders(tmp_path):
    """Test that _clean_cache removes files not in the new listing and empty folders."""
    old_register = FileDownloadInfo(
        url="https://example.invalid/v1", checksum=f"sha256:{sha256(b'v1').hexdigest()}"
    )
    new_register = FileDownloadInfo(
        url="https://example.invalid/v2", checksum=f"sha256:{sha256(b'v2').hexdigest()}"
    )
    # dicts with files to remove, update, and leave unchanged, including a nested file to remove
    old_files = {
        "nested/removed": old_register,
        "stale": old_register,
        "updated": old_register,
        "unchanged": old_register,
    }
    new_files = {"stale": new_register, "updated": new_register, "unchanged": old_register}

    # write the old files to the cache
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested/removed").write_bytes(b"v1")
    (tmp_path / "stale").write_bytes(b"v1")
    (tmp_path / "updated").write_bytes(b"v2")
    (tmp_path / "unchanged").write_bytes(b"local edits")
    (tmp_path / "untracked").write_bytes(b"local file")

    BaseProvider._clean_cache(tmp_path, old_files, new_files)

    # the removed files and their empty parent folder should be gone
    assert not (tmp_path / "nested").exists()
    assert not (tmp_path / "stale").exists()
    assert (tmp_path / "updated").read_bytes() == b"v2"
    # the unchanged file should remain because is in new_files
    assert (tmp_path / "unchanged").read_bytes() == b"local edits"
    # untracked files not in old_files or new_files should remain untouched
    assert (tmp_path / "untracked").read_bytes() == b"local file"


def test_clean_cache_skips_symlinks_and_metadata(tmp_path):
    """Test that _clean_cache preserves symlinks and skips the cache metadata directory."""
    cache_dir = tmp_path / "sample"
    outside = tmp_path / "outside"
    (outside / "empty").mkdir(parents=True)
    (outside / "data").write_bytes(b"old")

    # an empty folder inside .qc-data would be removed if cleanup entered it
    metadata_folder = cache_dir / MANIFEST_PATH.parent / "empty"
    metadata_folder.mkdir(parents=True)

    # link to both a file and a directory outside the cache
    (cache_dir / "linked-file").symlink_to(outside / "data")
    (cache_dir / "linked-folder").symlink_to(outside, target_is_directory=True)

    # there are no new files, so all old files should be removed (except symlinks and metadata)
    info = FileDownloadInfo(url="https://example.invalid/data", checksum="sha256:" + "0" * 64)
    old_files = {"linked-file": info, "linked-folder/data": info}
    BaseProvider._clean_cache(cache_dir, old_files, new_files={})

    # the links should survive, along with the file and empty folder outside the cache
    assert (cache_dir / "linked-file").is_symlink()
    assert (cache_dir / "linked-folder").is_symlink()
    assert (outside / "data").read_bytes() == b"old"
    assert (outside / "empty").is_dir()
    assert metadata_folder.is_dir()
