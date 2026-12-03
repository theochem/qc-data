"""Tests for the manifest module."""

import json
import os
from datetime import date

import pytest

from qc_data.providers.kernels import FileDownloadInfo
from qc_data.providers.manifest import MANIFEST_SCHEMA, dataset_identity, write_manifest


@pytest.mark.parametrize(
    "key, settings_v1, settings_v2",
    [
        pytest.param("ref", "v1", "v2", id="changed-ref"),
        pytest.param("value", 1, True, id="integer-to-boolean"),
        pytest.param("release", date(2025, 5, 27), "2025-05-27", id="date-to-string"),
        pytest.param("extra", {"a": 1}, {"a": 2}, id="dict-value-changed"),
        pytest.param("files", ["a", "b"], ["b", "a"], id="array-ordering"),
    ],
)
def test_setting_changes_affect_identity(key, settings_v1, settings_v2):
    """Test that changing a setting changes the dataset identity."""
    assert dataset_identity("provider", {key: settings_v1}) != dataset_identity(
        "provider", {key: settings_v2}
    )


def test_provider_changes_affect_identity():
    """Test that changing the provider changes the dataset identity."""
    settings = {"ref": "v1"}
    assert dataset_identity("provider_a", settings) != dataset_identity("provider_b", settings)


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


def test_write_manifest_consistency(tmp_path):
    """Test the manifest is written correctly."""
    manifest_path = tmp_path / ".qc-data" / "manifest.json"
    info_a = FileDownloadInfo(url="https://example.org/a", checksum="md5:" + "a" * 32)
    info_b = FileDownloadInfo(url="https://example.org/b", checksum="md5:" + "b" * 32)
    write_manifest(manifest_path, "identity", {"b": info_b, "a": info_a})

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    # this should be the current manifest format or SCHEMA
    assert data == {
        "schema": MANIFEST_SCHEMA,
        "identity": "identity",
        "files": {
            "a": {"url": info_a.url, "checksum": info_a.checksum},
            "b": {"url": info_b.url, "checksum": info_b.checksum},
        },
    }
    assert list(data["files"]) == ["a", "b"]


def test_failed_manifest_write(tmp_path, monkeypatch):
    """Test that failed write raises the error, keeps old manifest and leaves no temporary file."""
    # write an old manifest to check that it is not overwritten on failure
    manifest = tmp_path / "manifest.json"
    manifest.write_text("old manifest", encoding="utf-8")

    # monkeypatch os.replace to raise an OSError, simulating a disk full error
    def fail(source, destination):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)

    # check that error is raised, the old manifest is unchanged and no temporary file is left
    with pytest.raises(OSError, match="disk full"):
        write_manifest(manifest, "identity", {})
    assert list(tmp_path.iterdir()) == [manifest]
    assert manifest.read_text(encoding="utf-8") == "old manifest"
