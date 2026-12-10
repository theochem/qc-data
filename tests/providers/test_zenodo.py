"""Test listing and fetching registered datasets with ZenodoProvider."""

from hashlib import md5, sha256
from pathlib import Path
from unittest.mock import ANY, Mock

import pooch
import pytest
import requests

from qc_data.providers.zenodo import ZenodoProvider
from qc_data.registry import DatasetRegistry


@pytest.mark.parametrize("record_id", [0, True, "invalid"], ids=["zero", "boolean", "text"])
def test_list_and_fetch_raises_on_invalid_record_id(tmp_path, record_id):
    """Test that list and fetch raise ValueError when the record_id is not a positive integer."""
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "record_id": record_id}})
    provider = ZenodoProvider(registry, tmp_path)
    with pytest.raises(ValueError, match="record_id"):
        provider.list("nist")
    with pytest.raises(ValueError, match="record_id"):
        provider.fetch("nist")


def test_list_and_fetch_raises_without_doi_or_record_id(tmp_path, monkeypatch):
    """Both operations require a DOI or record ID before reading the cached manifest."""
    registry = DatasetRegistry({"nist": {"provider": "zenodo"}})
    provider = ZenodoProvider(registry, tmp_path)
    # monkeypatch read_manifest to raise AssertionError if called, since the provider should
    read_manifest = Mock(side_effect=AssertionError("Unexpected manifest lookup"))
    monkeypatch.setattr("qc_data.providers.base.read_manifest", read_manifest)
    # check that list and fetch without DOI nor record_id raise an error before reading the manifest
    with pytest.raises(ValueError, match="requires 'doi' or 'record_id'"):
        provider.list("nist")
    with pytest.raises(ValueError, match="requires 'doi' or 'record_id'"):
        provider.fetch("nist")


def test_list_and_fetch_propagates_http_error(tmp_path, monkeypatch):
    """Test that list and fetch raise HTTPError when the Zenodo record_id is not found (404)."""
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "record_id": 123}})
    provider = ZenodoProvider(registry, tmp_path)

    # monkeypatch requests.get to return a 404 response for the record_id endpoint
    response = requests.Response()
    response.status_code = 404
    monkeypatch.setattr(requests, "get", Mock(return_value=response))

    with pytest.raises(requests.HTTPError, match="404"):
        provider.list("nist")
    with pytest.raises(requests.HTTPError, match="404"):
        provider.fetch("nist")


def test_record_id_rejects_not_list_entries(tmp_path, monkeypatch):
    """Test that a record reply whose entries are not a list raises a ValueError."""
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "record_id": 1}})
    provider = ZenodoProvider(registry, tmp_path)
    # monkeypatch requests.get to return a record reply whose entries are not a list
    response = Mock()
    monkeypatch.setattr(requests, "get", Mock(return_value=response))

    # an empty dict would otherwise list as a record with no files
    response.json.return_value = {"entries": {}}
    with pytest.raises(ValueError, match="'entries' is not a list"):
        provider.list("nist")
    # an empty list is valid (no records)
    response.json.return_value = {"entries": []}
    assert provider.list("nist") == []


def test_list_uses_registered_dataset(tmp_path, monkeypatch):
    """Test that the ZenodoProvider uses the correct DOI for each registered dataset."""
    registry = DatasetRegistry(
        {
            "first": {"provider": "zenodo", "doi": "10.5281/zenodo.1"},
            "second": {"provider": "zenodo", "doi": "10.5281/zenodo.2"},
        }
    )
    provider = ZenodoProvider(registry, tmp_path)

    # monkeypatch Pooch's DOI registry loader to save the DOI URL instead of contacting Zenodo
    requested_urls = []

    def load_registry_from_doi(record):
        # save the requested URL for later assertion
        requested_urls.append(record.base_url)

    monkeypatch.setattr(pooch.Pooch, "load_registry_from_doi", load_registry_from_doi)

    # list each dataset and assert that the correct DOI URL was requested
    provider.list("first")
    assert requested_urls == ["doi:10.5281/zenodo.1/"]

    provider.list("second")
    assert requested_urls == ["doi:10.5281/zenodo.1/", "doi:10.5281/zenodo.2/"]


def test_doi_takes_precedence_over_record_id(tmp_path, monkeypatch):
    """Test that a dataset with both a DOI and record_id uses the DOI for listing."""
    # An invalid record_id would raise ValueError if the provider used it.
    registry = DatasetRegistry(
        {"nist": {"provider": "zenodo", "doi": "10.5281/zenodo.1", "record_id": 0}}
    )
    provider = ZenodoProvider(registry, tmp_path)

    def load_registry_from_doi(record):
        record.registry["H.dat"] = sha256(b"hydrogen").hexdigest()

    monkeypatch.setattr(pooch.Pooch, "load_registry_from_doi", load_registry_from_doi)

    # did not raise ValueError, so the DOI was used instead of the record_id
    assert provider.list("nist") == ["H.dat"]


def test_fetch_reuses_cached_file(tmp_path, monkeypatch):
    """Test that a file already in the cache is returned without downloading it again."""
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "doi": "10.5281/zenodo.2"}})
    provider = ZenodoProvider(registry, tmp_path)

    # put H.dat in the dataset's cache directory, so fetch finds it without downloading
    cached_file = tmp_path / "nist" / "H.dat"
    cached_file.parent.mkdir()
    cached_file.write_bytes(b"hydrogen")

    # monkeypatch Pooch's DOI registry loader to add H.dat to the registry with its checksum
    def load_registry_from_doi(record):
        record.registry["H.dat"] = sha256(b"hydrogen").hexdigest()

    monkeypatch.setattr(pooch.Pooch, "load_registry_from_doi", load_registry_from_doi)
    # monkeypatch Pooch's HTTPDownloader to raise error if called (indicates local cache not used)
    unexpected_request = Mock(side_effect=AssertionError("Unexpected HTTP request"))
    monkeypatch.setattr(requests.Session, "request", unexpected_request)
    # check that fetch returns the cached file without downloading it
    assert provider.fetch("nist", path="H.dat") == [cached_file]


def test_list_requests_files_for_record_id(tmp_path, monkeypatch):
    """Test that list requests the record's files and returns the filename from the response."""
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "record_id": "23916360"}})
    provider = ZenodoProvider(registry, tmp_path)

    record_file_entry = {
        "key": "H data.dat",
        "checksum": "md5:" + md5(b"hello").hexdigest(),
        "links": {"content": "https://example.invalid/download/asset-42"},
    }
    response = Mock()
    response.json.return_value = {"entries": [record_file_entry]}
    get = Mock(return_value=response)
    monkeypatch.setattr(requests, "get", get)

    files = provider.list("nist")
    # check that ZenodoProvider constructed the correct URL for getting the record's files
    get.assert_called_once_with("https://zenodo.org/api/records/23916360/files", timeout=ANY)
    # check that list returns the filename from the Zenodo response
    assert files == ["H data.dat"]


def test_fetch_uses_download_url_from_record_metadata(tmp_path, monkeypatch):
    """Test that fetch downloads files from the record's metadata."""
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "record_id": 23916360}})
    provider = ZenodoProvider(registry, tmp_path)

    # mock the Zenodo record's response to list a single file with its checksum and content URL
    content_url = "https://example.invalid/download/asset-42"
    record_file_entry = {
        "key": "H data.dat",
        "checksum": "md5:" + md5(b"hello").hexdigest(),
        "links": {"content": content_url},
    }
    response = Mock()
    response.json.return_value = {"entries": [record_file_entry]}
    monkeypatch.setattr(requests, "get", Mock(return_value=response))

    downloaded_urls = []

    # mock the HTTPDownloader to record the URL and write mock bytes to output_file
    def download(downloader, url, output_file, pooch):
        downloaded_urls.append(url)
        Path(output_file).write_bytes(b"hello")

    monkeypatch.setattr(pooch.HTTPDownloader, "__call__", download)

    cached_file = tmp_path / "nist" / "H data.dat"
    fetched_files = provider.fetch("nist", "H data.dat")
    assert downloaded_urls == [content_url]
    assert fetched_files == [cached_file]
    assert cached_file.read_bytes() == b"hello"


def test_fetch_rejects_corrupt_file_and_retry_caches_valid_file(tmp_path, monkeypatch):
    """Test that fetch rejects corrupt bytes and a second fetch can cache the correct bytes."""
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "record_id": 23916360}})
    provider = ZenodoProvider(registry, tmp_path)

    # mock metadata for single file with checksum for b"hello" content
    record_file_entry = {
        "key": "H data.dat",
        "checksum": "md5:" + md5(b"hello").hexdigest(),
        "links": {"content": "https://example.invalid/download/asset-42"},
    }
    response = Mock()
    response.json.return_value = {"entries": [record_file_entry]}
    # patch requests.get to return the record's metadata with the file's checksum and content URL
    monkeypatch.setattr(requests, "get", Mock(return_value=response))

    # mock the HTTPDownloader to write the bytes in downloaded_bytes to output_file
    def download(downloader, url, output_file, pooch):
        Path(output_file).write_bytes(downloaded_bytes)

    monkeypatch.setattr(pooch.HTTPDownloader, "__call__", download)
    cached_file = tmp_path / "nist" / "H data.dat"

    # downloaded_bytes has wrong content and checksum mocking a corrupt download
    downloaded_bytes = b"corrupt"
    # check that corrupt download raises ValueError and does not cache the file
    with pytest.raises(ValueError, match="hash"):
        provider.fetch("nist", "H data.dat")
    assert not cached_file.exists()

    # downloaded_bytes has correct content and checksum, mocking a successful download
    downloaded_bytes = b"hello"
    fetched_files = provider.fetch("nist", "H data.dat")
    # check that the correct file was cached and returned
    assert fetched_files == [cached_file]
    assert cached_file.read_bytes() == b"hello"


def test_fetch_downloads_files_from_doi_record(tmp_path, monkeypatch):
    """Test that fetch matches files from a DOI record with their expected contents."""
    doi = "10.5281/zenodo.1"
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "doi": doi}})
    provider = ZenodoProvider(registry, tmp_path)
    contents = {"H.dat": b"hydrogen", "O.dat": b"oxygen"}

    # patch Pooch's DOI registry loader to add the files with their checksums to the registry
    def load_registry_from_doi(record):
        for filename, data in contents.items():
            record.registry[filename] = "md5:" + md5(data).hexdigest()

    # patch Pooch's DOI downloader to write the file's contents to output_file
    def download(downloader, url, output_file, pooch):
        filename = url.removeprefix(f"doi:{doi}/")
        Path(output_file).write_bytes(contents[filename])

    monkeypatch.setattr(pooch.Pooch, "load_registry_from_doi", load_registry_from_doi)
    monkeypatch.setattr(pooch.DOIDownloader, "__call__", download)

    fetched_files = provider.fetch("nist")
    hydrogen = tmp_path / "nist" / "H.dat"
    oxygen = tmp_path / "nist" / "O.dat"
    assert fetched_files == [hydrogen, oxygen]
    assert hydrogen.read_bytes() == b"hydrogen"
    assert oxygen.read_bytes() == b"oxygen"


def test_doi_rejects_non_string_filename(tmp_path, monkeypatch):
    """Test that list raises ValueError when a DOI record contains an integer filename."""
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "doi": "10.5281/zenodo.1"}})
    provider = ZenodoProvider(registry, tmp_path)

    # monkeypatch Pooch's DOI registry loader to add a file whose name is the integer 7
    def load_registry_from_doi(record):
        record.registry[7] = "md5:" + "0" * 32

    monkeypatch.setattr(pooch.Pooch, "load_registry_from_doi", load_registry_from_doi)
    with pytest.raises(ValueError, match="Invalid dataset path 7"):
        provider.list("nist")


@pytest.mark.parametrize("error_type", [KeyError, TypeError])
def test_list_reports_malformed_doi_metadata(tmp_path, monkeypatch, error_type):
    """Test that list names the DOI and preserves the error raised by Pooch."""
    doi = "10.5281/zenodo.1"
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "doi": doi}})
    provider = ZenodoProvider(registry, tmp_path)

    # mock Pooch's DOI registry loader to raise an error simulating malformed metadata
    cause = error_type("invalid metadata")
    monkeypatch.setattr(pooch.Pooch, "load_registry_from_doi", Mock(side_effect=cause))

    with pytest.raises(ValueError, match="Could not read file metadata") as error:
        provider.list("nist")
    # check that the error message contains the DOI and its cause is the original error
    assert doi in str(error.value)
    assert error.value.__cause__ is cause
    # check that the dataset's cache directory was not created on failure
    assert not (tmp_path / "nist").exists()


def test_list_raises_on_duplicate_filenames(tmp_path, monkeypatch):
    """Test provider raises ValueError when a Zenodo record contains duplicate filenames."""
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "record_id": 1}})
    provider = ZenodoProvider(registry, tmp_path)
    entry = {
        "key": "H.dat",
        "checksum": "md5:" + md5(b"hydrogen").hexdigest(),
        "links": {"content": "https://example.invalid/H.dat"},
    }
    response = Mock()
    response.json.return_value = {"entries": [entry, entry]}
    monkeypatch.setattr(requests, "get", Mock(return_value=response))

    with pytest.raises(ValueError, match="Duplicate file 'H.dat'"):
        provider.list("nist")


def test_manifest_reuse_depends_on_selected_id(tmp_path, monkeypatch):
    """Test that equivalent record IDs reuse a manifest, and DOI takes precedence over record ID."""
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "record_id": 1}})
    settings = registry.datasets["nist"]
    provider = ZenodoProvider(registry, tmp_path)
    get_links = Mock(return_value={})
    monkeypatch.setattr(provider, "_get_download_links", get_links)

    # list calls _get_download_links to create the manifest for the first time
    provider.list("nist")
    get_links.assert_called_once()

    # record_id as equivalent string keeps manifest so _get_download_links is not called again
    settings["record_id"] = "1"
    provider.list("nist")
    get_links.assert_called_once()

    # list for different record_id creates new manifest so calls _get_download_links again
    settings["record_id"] = 2
    provider.list("nist")
    assert get_links.call_count == 2

    # doi wins over record_id, manifest identity now based on DOI, call _get_download_links
    settings["doi"] = "10.5281/zenodo.2"
    provider.list("nist")
    assert get_links.call_count == 3

    # doi wins over record_id, manifest identity based on DOI is not affected by record_id change
    settings["record_id"] = 3
    provider.list("nist")
    assert get_links.call_count == 3
