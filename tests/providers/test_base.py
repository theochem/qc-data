"""Test listing and fetching datasets through BaseProvider."""

import re
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock, call

import pooch
import pytest

from qc_data.providers.base import BaseProvider
from qc_data.providers.kernels import FileDownloadInfo
from qc_data.providers.manifest import MANIFEST_PATH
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


def test_subclass_requires_get_download_links(tmp_path):
    """Test that a subclass of BaseProvider must implement _get_download_links"""

    class IncompleteProvider(BaseProvider):
        provider = "incomplete"

    with pytest.raises(TypeError, match="_get_download_links"):
        IncompleteProvider(DatasetRegistry(), tmp_path)


def test_raises_on_unknown_dataset_name(tmp_path):
    """Test that the provider raises a KeyError when an unknown dataset name is requested."""
    registry = DatasetRegistry({"sample": {"provider": "static", "paths": ["data/a.dat"]}})
    provider = StaticProvider(registry, tmp_path)
    with pytest.raises(KeyError, match="missing_dataset"):
        provider._get_dataset_info("missing_dataset")


def test_get_dataset_info_rejects_provider_mismatch(tmp_path):
    """Test that looking up a dataset registered for a different provider raises ValueError."""
    registry = DatasetRegistry({"sample": {"provider": "NoStaticProvider", "paths": []}})
    provider = StaticProvider(registry, tmp_path)
    with pytest.raises(ValueError, match="needs provider 'NoStaticProvider'"):
        provider._get_dataset_info("sample")


@pytest.mark.parametrize(
    "name",
    [pytest.param("..", id="parent-directory"), pytest.param("./sample", id="relative-alias")],
)
def test_get_dataset_info_rejects_invalid_dataset_name(tmp_path, name):
    """Test that _get_dataset_info rejects an invalid name even when it is registered."""
    registry = DatasetRegistry({name: {"provider": "static", "paths": ["a.dat"]}})
    provider = StaticProvider(registry, tmp_path)
    with pytest.raises(ValueError, match=re.escape(f"Invalid dataset name {name!r}")):
        provider._get_dataset_info(name)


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
    """Test that list and fetch reject a cached dataset missing a required setting."""
    registry = DatasetRegistry({"sample": {"provider": "static", "paths": ["a.dat"]}})
    provider = StaticProvider(registry, tmp_path)
    provider.list("sample")

    # patch the provider to require a new setting that is not present in the registry
    monkeypatch.setattr(provider, "required_settings", ("paths", "ref"))
    monkeypatch.setitem(provider.setting_types, "ref", str)
    # patch _get_download_links to raise an error used as marker if it is called
    get_links = Mock(side_effect=AssertionError("Unexpected metadata lookup"))
    monkeypatch.setattr(provider, "_get_download_links", get_links)
    # list and fetch must reject the missing required setting before calling _get_download_links.
    for method in (provider.list, provider.fetch):
        with pytest.raises(ValueError, match="requires 'ref' for provider 'static'"):
            method("sample")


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
