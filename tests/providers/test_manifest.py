"""Tests for the manifest module."""

import json
import os
from datetime import date

import pytest

from qc_data.providers.kernels import FileDownloadInfo
from qc_data.providers.manifest import (
    MANIFEST_SCHEMA,
    dataset_identity,
    read_manifest,
    write_manifest,
)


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
def test_dataset_identity_changes_with_settings(key, settings_v1, settings_v2):
    """Test that changing a setting changes the dataset identity."""
    assert dataset_identity("provider", {key: settings_v1}) != dataset_identity(
        "provider", {key: settings_v2}
    )


def test_dataset_identity_changes_with_provider():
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
def test_dataset_identity_ignores_key_order(before, after):
    """Test that the order of settings in a table does not affect the dataset identity."""
    assert dataset_identity("provider", before) == dataset_identity("provider", after)


@pytest.mark.parametrize(
    "manifest_content",
    [
        pytest.param(b"{not json", id="invalid-json"),
        pytest.param(b"[]", id="array-instead-of-object"),
        pytest.param(b"\xff", id="invalid-utf8"),
    ],
)
def test_read_manifest_cache_miss_for_malformed_data(tmp_path, manifest_content):
    """Test that malformed manifest data is ignored and returns a cache miss."""
    manifest = tmp_path / "manifest.json"
    manifest.write_bytes(manifest_content)

    assert read_manifest(manifest) == (None, {})


def test_read_manifest_cache_miss_for_deeply_nested_json(tmp_path):
    """Test that deeply nested manifest data is ignored and returns a cache miss."""
    manifest = tmp_path / "manifest.json"
    # write a list nested 100,000 times
    manifest.write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")

    assert read_manifest(manifest) == (None, {})


@pytest.mark.parametrize("missing_field", ["identity", "files"])
def test_read_manifest_cache_miss_for_missing_field(tmp_path, missing_field):
    """A manifest missing either required field is a cache miss."""
    manifest = tmp_path / "manifest.json"
    data = {
        "schema": MANIFEST_SCHEMA,
        "identity": "0" * 64,
        "files": {"a": {"url": "https://example.org/a", "checksum": "md5:" + "a" * 32}},
    }
    del data[missing_field]
    manifest.write_text(json.dumps(data), encoding="utf-8")

    assert read_manifest(manifest) == (None, {})


def test_read_manifest_cache_miss_for_file_and_directory_conflict(tmp_path):
    """Test that a manifest with a file and directory with the same path is a cache miss."""
    manifest = tmp_path / "manifest.json"
    entry = {"url": "https://example.org/a", "checksum": "md5:" + "a" * 32}
    data = {
        "schema": MANIFEST_SCHEMA,
        "identity": "0" * 64,
        "files": {"a": entry, "a/b": entry},
    }
    manifest.write_text(json.dumps(data), encoding="utf-8")

    assert read_manifest(manifest) == (None, {})


def test_manifest_read_write_consistency(tmp_path):
    """Test that writing a manifest and reading it back gives the same information."""
    manifest_path = tmp_path / ".qc-data" / "manifest.json"
    info_a = FileDownloadInfo(url="https://example.org/a", checksum="md5:" + "a" * 32)
    info_b = FileDownloadInfo(url="https://example.org/b", checksum="md5:" + "b" * 32)
    identity = dataset_identity("provider", {})
    write_manifest(manifest_path, identity, {"b": info_b, "a": info_a})
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["schema"] == 1
    assert set(manifest["files"]) == {"a", "b"}
    # reading the manifest back gives each path its own download information
    assert read_manifest(manifest_path) == (identity, {"a": info_a, "b": info_b})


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
