"""Tests for provider kernel functions"""

import re

import pytest

from qc_data.providers.kernels import (
    FileDownloadInfo,
    is_valid_path_component,
    list_paths,
    validate_paths,
)


def test_list_paths_expected_returns():
    """Test that list_paths returns expected target paths from collection of file paths"""
    file_paths = ["data/sub/b.csv", "data/a.csv", "README"]

    assert list_paths(file_paths) == ["README", "data"]
    assert list_paths(file_paths, recursive=True) == ["README", "data/a.csv", "data/sub/b.csv"]
    assert list_paths(file_paths, "data") == ["data/a.csv", "data/sub"]
    assert list_paths(file_paths, "data", recursive=True) == ["data/a.csv", "data/sub/b.csv"]
    assert list_paths(file_paths, "data/a.csv") == ["data/a.csv"]


def test_list_paths_rejects_partial_directory_name():
    """Test that list_paths raises FileNotFoundError when a partial directory name is provided."""
    with pytest.raises(FileNotFoundError, match="'data/sub'"):
        list_paths(["data/subdir/a.dat"], "data/sub")


def test_list_paths_raises_on_string():
    """Reject a passed string instead of a collection of file paths."""
    with pytest.raises(TypeError, match="collection of file paths"):
        list_paths("data/a.csv", "ata")


@pytest.mark.parametrize(
    "file_paths",
    [
        pytest.param(["Data/a.csv", "Data/sub/b.csv", "Data/.qc-data/info"], id="shared-folder"),
        pytest.param(["train/Data/a.csv", "test/data/a.csv"], id="shared-name-different-trees"),
        pytest.param(["data", "dataset/a.csv"], id="shared-partial-name"),
        pytest.param([".qc-data-backup/info"], id="shared-partial-name-with-reserved"),
        pytest.param(["my file.dat", ".hidden", "data/.QC-DATA"], id="unusual-valid-names"),
        pytest.param([], id="empty-collection"),
    ],
)
def test_validate_paths_on_valid_input(file_paths):
    """Test that validate_paths runs without error on valid input."""
    assert validate_paths(file_paths) is None


@pytest.mark.parametrize(
    "file_paths, expected_error, message",
    [
        pytest.param("README", TypeError, "collection of file paths", id="single-string"),
        pytest.param(["H.dat", 7], ValueError, "Invalid dataset path 7", id="mixed-path-types"),
        pytest.param([".QC-Data/manifest.json"], ValueError, "reserved", id="reserved-top-dir"),
        pytest.param(
            ["README", "README/./notes.txt"],
            ValueError,
            "Invalid dataset path 'README/./notes.txt'",
            id="invalid-path-component",
        ),
        pytest.param(
            ["H.dat", "h.dat"], ValueError, "collide case-insensitively", id="file-case-clash"
        ),
        pytest.param(
            ["x/D/a", "x/d/b"], ValueError, "collide case-insensitively", id="nested-case-clash"
        ),
        pytest.param(["Data", "data/sub/a"], ValueError, "parent folder", id="file-as-ancestor"),
    ],
)
def test_validate_paths_raises(file_paths, expected_error, message):
    with pytest.raises(expected_error, match=re.escape(message)):
        validate_paths(file_paths)


@pytest.mark.parametrize(
    "name, expected",
    [
        pytest.param("a.csv", True, id="filename"),
        pytest.param(".hidden", True, id="hidden-file"),
        pytest.param("a..b", True, id="filename-with-double-dots"),
        pytest.param("", False, id="empty-string"),
        pytest.param(".", False, id="current-directory"),
        pytest.param("..", False, id="parent-directory"),
        pytest.param("a/b", False, id="forward-slash"),
        pytest.param(r"a\b", False, id="backslash"),
        pytest.param("a:b", False, id="colon in name"),
        pytest.param("a\0b", False, id="nul character"),
        pytest.param("a.dat.", False, id="trailing-dot"),
        pytest.param("a.dat ", False, id="trailing-space"),
    ],
)
def test_is_valid_path_component(name, expected):
    assert is_valid_path_component(name) is expected


@pytest.mark.parametrize(
    "url, checksum, message",
    [
        pytest.param("", "sha256:" + "0" * 64, "Invalid URL", id="empty-url"),
        pytest.param(None, "sha256:" + "0" * 64, "Invalid URL", id="none-url"),
        pytest.param("https://x/a", "sha-256:" + "0" * 64, "Invalid checksum", id="sha256-hyphen"),
        pytest.param("https://x/a", "sha256:" + "0" * 63, "Invalid checksum", id="short-sha256"),
        pytest.param("https://x/a", "sha256:" + "g" * 64, "Invalid checksum", id="non-hex-sha256"),
        pytest.param("https://x/a", "0" * 64, "Invalid checksum", id="missing-algorithm"),
        pytest.param("https://x/a", "md5:" + "0" * 64, "Invalid checksum", id="long-md5"),
        pytest.param("https://x/a", "sha512:" + "0" * 128, "Invalid checksum", id="no-sha512"),
        pytest.param("https://x/a", 5, "Invalid checksum", id="integer-checksum"),
    ],
)
def test_file_download_info_raises(url, checksum, message):
    """Reject an empty URL or a malformed checksum before it can be cached."""
    with pytest.raises(ValueError, match=message):
        FileDownloadInfo(url=url, checksum=checksum)


@pytest.mark.parametrize(
    "checksum",
    [
        pytest.param("md5:" + "f" * 32, id="md5"),
        pytest.param("sha256:" + "aAbBcCdDeEfF0123" * 4, id="sha256-mixed-case-hex"),
    ],
)
def test_file_download_info_accepts_valid_checksums(checksum):
    """Test that FileDownloadInfo accepts valid checksums and preserves them."""
    info = FileDownloadInfo(url="https://x/a", checksum=checksum)
    assert info.checksum == checksum


@pytest.mark.parametrize(
    "url",
    ["http://localhost:8000/a", "ftp://x/file", "sftp://x/file", "doi:10.5281/zenodo.1/a b.txt"],
)
def test_file_download_info_accepts_different_url_protocols(url):
    assert FileDownloadInfo(url, "SHA256:" + "0" * 64).url == url
