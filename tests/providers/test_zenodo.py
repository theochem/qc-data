"""Test listing and fetching registered datasets with ZenodoProvider."""

from hashlib import md5, sha256
from pathlib import Path
from unittest.mock import ANY, Mock

import pooch
import pytest
import requests

from qc_data.providers.kernels import FileDownloadInfo
from qc_data.providers.zenodo import ZenodoProvider
from qc_data.registry import DatasetRegistry


@pytest.mark.parametrize("record_id", [0, True, "invalid"], ids=["zero", "boolean", "text"])
def test_get_download_links_rejects_invalid_record_id(tmp_path, record_id):
    """A Zenodo record ID must be a positive integer."""
    provider = ZenodoProvider(DatasetRegistry(), tmp_path)

    with pytest.raises(ValueError, match="Invalid Zenodo record_id"):
        provider._get_download_links({"record_id": record_id})


def test_dataset_identity_requires_doi_or_record_id(tmp_path):
    """Test that a Zenodo dataset must have either a DOI or a record ID to identify it."""
    provider = ZenodoProvider(DatasetRegistry(), tmp_path)

    with pytest.raises(ValueError, match="requires 'doi' or 'record_id'"):
        provider._dataset_identity("nist", {"provider": "zenodo"})


def test_get_download_links_propagates_record_http_error(tmp_path, monkeypatch):
    """A missing Zenodo record raises the HTTP error from its files endpoint."""
    provider = ZenodoProvider(DatasetRegistry(), tmp_path)
    response = requests.Response()
    response.status_code = 404
    monkeypatch.setattr(requests, "get", Mock(return_value=response))

    with pytest.raises(requests.HTTPError, match="404"):
        provider._get_download_links({"record_id": 123})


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


def test_doi_takes_precedence_over_record_id(tmp_path, monkeypatch):
    """Test that a dataset with both a DOI and record_id uses the DOI for listing."""
    doi = "10.5281/zenodo.2"
    # add invalid record_id (if used raises an error) to check that the DOI is used
    settings = {"provider": "zenodo", "doi": doi, "record_id": 0}
    provider = ZenodoProvider(DatasetRegistry({"nist": settings}), tmp_path)
    digest = sha256(b"hydrogen").hexdigest()

    # patch the registry to check that the DOI is and add a file with its checksum to the registry
    def load_registry_from_doi(record):
        assert record.base_url == f"doi:{doi}/"
        record.registry["H.dat"] = digest

    monkeypatch.setattr(pooch.Pooch, "load_registry_from_doi", load_registry_from_doi)

    files = provider._get_download_links(settings)
    assert files["H.dat"].checksum == f"sha256:{digest}"


def test_get_download_links_reads_record_metadata(tmp_path, monkeypatch):
    """Test that the provider reads the record metadata from Zenodo."""
    settings = {"provider": "zenodo", "record_id": "23916360"}
    provider = ZenodoProvider(DatasetRegistry({"nist": settings}), tmp_path)
    # monkeypatch requests.get to return zenodo record metadata with a file and its checksum
    content_url = "https://example.invalid/download/asset-42"
    checksum = "md5:" + md5(b"hello").hexdigest()
    entry = {"key": "H data.dat", "checksum": checksum, "links": {"content": content_url}}
    response = Mock()
    response.json.return_value = {"entries": [entry]}
    get = Mock(return_value=response)
    monkeypatch.setattr(requests, "get", get)

    files = provider._get_download_links(settings)
    # check that _get_download_links gives expected return value
    get.assert_called_once_with("https://zenodo.org/api/records/23916360/files", timeout=ANY)
    assert files == {"H data.dat": FileDownloadInfo(url=content_url, checksum=checksum)}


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
