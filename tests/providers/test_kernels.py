"""Tests for provider kernel functions"""

import re

import pytest

from qc_data.providers.kernels import (
    is_valid_path_component,
    list_paths,
    validate_paths,
)


def test_list_paths_expected_returns():
    """Test that list_paths returns expected target paths from collection of file paths"""
    file_paths = ["data/sub/b.csv", "data/a.csv", "README"]

    assert list_paths(file_paths) == ["README", "data"]
    assert list_paths(file_paths, "data") == ["data/a.csv", "data/sub"]
    assert list_paths(file_paths, "data", recursive=True) == ["data/a.csv", "data/sub/b.csv"]
    assert list_paths(file_paths, "data/a.csv") == ["data/a.csv"]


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
        pytest.param([], id="empty-collection"),
    ],
)
def test_validate_paths_on_valid_input(file_paths):
    """Test that validate_paths runs without error on valid input."""
    assert validate_paths(file_paths) is None


@pytest.mark.parametrize(
    "file_paths, expected_error, message",
    [
        pytest.param(["Data/a", "data/b"], ValueError, "case-insensitively", id="root-case-clash"),
        pytest.param(["x/D/a", "x/d/b"], ValueError, "case-insensitively", id="nested-case-clash"),
        pytest.param(["Data", "data/sub/a"], ValueError, "parent folder", id="file-as-ancestor"),
        pytest.param(["data/"], ValueError, "normalized relative path", id="trailing-slash"),
        pytest.param(["./data/aaa"], ValueError, "normalized relative path", id="leading-dot"),
        pytest.param(["data/./aaa"], ValueError, "normalized relative path", id="internal-dot"),
        pytest.param(["../data/aa"], ValueError, "normalized relative path", id="leading-parent"),
        pytest.param(["b/../aa"], ValueError, "normalized relative path", id="internal-parent"),
        pytest.param("README", TypeError, "collection of file paths", id="single-string"),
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
    ],
)
def test_is_valid_path_component(name, expected):
    assert is_valid_path_component(name) is expected
