"""Test listing and fetching datasets through BaseProvider."""

from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pooch
import pytest

from qc_data.providers.base import BaseProvider
from qc_data.providers.kernels import FileDownloadInfo
from qc_data.registry import DatasetRegistry


class StaticProvider(BaseProvider):
    """Serve fixed paths from the registry. Each file contains its own path."""

    provider = "static"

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


def test_get_dataset_info_returns(tmp_path):
    """Test that _get_dataset_info returns the dataset settings and cache directory path."""
    second_settings = {"provider": "static", "paths": ["b.dat"]}
    registry = DatasetRegistry(
        {"first": {"provider": "static", "paths": ["a.dat"]}, "second": second_settings}
    )
    provider = StaticProvider(registry, tmp_path)

    assert provider._get_dataset_info("second") == (second_settings, tmp_path / "second")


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
        provider.list("missing_dataset")
    with pytest.raises(KeyError, match="missing_dataset"):
        provider.fetch("missing_dataset")


def test_rejects_provider_mismatch(tmp_path):
    """Test that the provider raises a ValueError when the dataset names a different provider."""
    registry = DatasetRegistry({"sample": {"provider": "NoStaticProvider", "paths": []}})
    provider = StaticProvider(registry, tmp_path)
    with pytest.raises(ValueError, match="needs provider 'NoStaticProvider'"):
        provider.list("sample")
    with pytest.raises(ValueError, match="needs provider 'NoStaticProvider'"):
        provider.fetch("sample")


def test_rejects_invalid_dataset_name(tmp_path):
    """Test that the provider raises a ValueError when the requested dataset name is invalid."""
    registry = DatasetRegistry({"..": {"provider": "static", "paths": ["a.dat"]}})
    provider = StaticProvider(registry, tmp_path)
    with pytest.raises(ValueError, match="Invalid dataset name"):
        provider.list("..")
    with pytest.raises(ValueError, match="Invalid dataset name"):
        provider.fetch("..")


def test_rejects_invalid_file_path(tmp_path):
    """Test that the provider raises a ValueError when a dataset file path is invalid."""
    # "bad/" names a folder, not a file, and is rejected even when only "data/a.dat" is requested
    registry = DatasetRegistry({"sample": {"provider": "static", "paths": ["data/a.dat", "bad/"]}})
    provider = StaticProvider(registry, tmp_path)
    with pytest.raises(ValueError, match="bad/"):
        provider.list("sample", path="data/a.dat")
    with pytest.raises(ValueError, match="bad/"):
        provider.fetch("sample", path="data/a.dat")


def test_raises_on_missing_path(tmp_path):
    """Test that the provider raises a FileNotFoundError when the requested path is missing."""
    registry = DatasetRegistry({"sample": {"provider": "static", "paths": ["data/a.dat"]}})
    provider = StaticProvider(registry, tmp_path)
    with pytest.raises(FileNotFoundError, match="missing_path"):
        provider.list("sample", path="missing_path")
    with pytest.raises(FileNotFoundError, match="missing_path"):
        provider.fetch("sample", path="missing_path")


def test_list_directory_recursion(tmp_path):
    """Test listing with recursion enabled and disabled."""
    paths = ["other/c.dat", "data/sub/b.dat", "data/a.dat"]
    registry = DatasetRegistry({"sample": {"provider": "static", "paths": paths}})
    provider = StaticProvider(registry, tmp_path)
    # list() returns only immediate files and folders when recursive=False
    assert provider.list("sample", path="data") == ["data/a.dat", "data/sub"]
    # list() returns all files when recursive=True
    assert provider.list("sample", path="data", recursive=True) == ["data/a.dat", "data/sub/b.dat"]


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
    registry = DatasetRegistry({"sample": {"provider": "static", "paths": ["data/a.dat"]}})
    provider = StaticProvider(registry, tmp_path)
    # patch pooch.Pooch.fetch to raise a KeyError, simulating a repository reply missing a field
    cause = KeyError("patched KeyError for testing")
    monkeypatch.setattr(pooch.Pooch, "fetch", Mock(side_effect=cause))

    with pytest.raises(ValueError) as error:
        provider.fetch("sample", path="data/a.dat")

    # check error message contains dataset name and file path, and its cause is the KeyError
    assert "'data/a.dat'" in str(error.value)
    assert "'sample'" in str(error.value)
    assert error.value.__cause__ is cause
