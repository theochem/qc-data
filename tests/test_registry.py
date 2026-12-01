import pytest

from qc_data.registry import DatasetRegistry


def test_from_toml():
    """Test parsing a TOML dataset registry."""
    toml = """
    [datasets.spherical]
    provider = "zenodo"
    record_id = "example_record_id"

    [datasets.atomic]
    provider = "federated"
    record_id = "1234567"
    """
    registry = DatasetRegistry.from_toml(toml)

    expected = {
        "spherical": {"provider": "zenodo", "record_id": "example_record_id"},
        "atomic": {"provider": "federated", "record_id": "1234567"},
    }

    assert registry.datasets == expected


def test_raise_equivalent_dataset_names():
    """Test that a ValueError is raised when two dataset names differ only in letter case."""
    name1, name2 = "nist", "NIST"
    toml = f"""
    [datasets.{name1}]
    provider = "github"

    [datasets.{name2}]
    provider = "github"
    """

    with pytest.raises(ValueError, match=f"'{name1}' and '{name2}' differ only in letter case"):
        DatasetRegistry.from_toml(toml)
