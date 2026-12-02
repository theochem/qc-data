"""Tests for provider kernel functions"""

import pytest

from qc_data.providers.kernels import (
    list_paths,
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
