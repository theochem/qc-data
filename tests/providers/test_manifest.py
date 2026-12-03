"""Tests for dataset identity."""

from datetime import date

import pytest

from qc_data.providers.manifest import dataset_identity

RELEASE_TABLE = {"$type": "date", "$value": "2025-05-27"}


@pytest.mark.parametrize(
    "key, settings_v1, settings_v2",
    [
        pytest.param("ref", "v1", "v2", id="changed-ref"),
        pytest.param("value", 1, True, id="integer-to-boolean"),
        pytest.param("release", date(2025, 5, 27), "2025-05-27", id="date-to-string"),
        pytest.param("extra", {"a": 1}, {"a": 2}, id="dict_value_changed"),
        pytest.param("files", ["a", "b"], ["b", "a"], id="array-ordering"),
    ],
)
def test_settings_change_affect_identity(key, settings_v1, settings_v2):
    """Test that changing a setting changes the dataset identity."""
    assert dataset_identity("provider", {key: settings_v1}) != dataset_identity(
        "provider", {key: settings_v2}
    )


@pytest.mark.parametrize(
    "before, after",
    [
        pytest.param(
            {"ref": "v1", "root": "data"}, {"root": "data", "ref": "v1"}, id="top-level-keys"
        ),
        pytest.param({"extra": {"a": 1, "b": 2}}, {"extra": {"b": 2, "a": 1}}, id="nested-keys"),
    ],
)
def test_reordered_keys_maintain_identity(before, after):
    """Test that the order of settings in a table does not affect the dataset identity."""
    assert dataset_identity("provider", before) == dataset_identity("provider", after)
