"""Test listing and fetching registered datasets with ZenodoProvider."""

import json
from hashlib import md5, sha256
from pathlib import Path
from unittest.mock import Mock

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


def test_list_and_fetch_raises_without_doi_or_record_id(tmp_path):
    """Test that list and fetch raise ValueError when the dataset has no DOI or record_id."""
    registry = DatasetRegistry({"nist": {"provider": "zenodo"}})
    provider = ZenodoProvider(registry, tmp_path)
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
    def load_registry_from_doi(downloader):
        downloader.registry["H.dat"] = sha256(b"hydrogen").hexdigest()

    monkeypatch.setattr(pooch.Pooch, "load_registry_from_doi", load_registry_from_doi)
    # monkeypatch Pooch's HTTPDownloader to raise error if called (indicates local cache not used)
    unexpected_request = Mock(side_effect=AssertionError("Unexpected HTTP request"))
    monkeypatch.setattr(requests.Session, "request", unexpected_request)
    # check that fetch returns the cached file without downloading it
    assert provider.fetch("nist", path="H.dat") == [cached_file]


def test_fetch_directory_recursion(tmp_path, monkeypatch):
    """Test a recursive directory fetch behaviour with a mocked Pooch registry and downloader."""
    # fake zenodo dataset
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "doi": "10.5281/zenodo.2"}})
    provider = ZenodoProvider(registry, tmp_path)

    # Expected cache paths for the direct, nested, and unrelated files
    cache_dir = tmp_path / "nist"
    file1 = cache_dir / "data" / "a.dat"
    file2 = cache_dir / "data" / "sub" / "b.dat"
    file3 = cache_dir / "other" / "c.dat"

    def load_record(record):
        """Mock Pooch's DOI registry loader to add a fake Zenodo record to the registry."""
        for name in ("data/a.dat", "data/sub/b.dat", "other/c.dat"):
            record.registry[name] = sha256(name.encode()).hexdigest()
            record.urls[name] = f"https://example.invalid/{name}"

    # monkeypatch Pooch's DOI registry loader to add mocked zenodo record to the registry
    monkeypatch.setattr(pooch.Pooch, "load_registry_from_doi", load_record)

    def download(downloader, url, output_file, pooch):
        """Mock Pooch's HTTPDownloader to write file name into file instead of downloading it."""
        name = url.removeprefix("https://example.invalid/")
        Path(output_file).write_bytes(name.encode())

    monkeypatch.setattr(pooch.HTTPDownloader, "__call__", download)

    # non-recursive fetch of "data" fetches only the direct file
    assert provider.fetch("nist", path="data", recursive=False) == [file1]
    assert file1.read_bytes() == b"data/a.dat"
    assert not file2.exists()

    # recursive fetch of "data" fetches all files beneath it
    assert provider.fetch("nist", path="data") == [file1, file2]
    assert file2.read_bytes() == b"data/sub/b.dat"
    # unrelated file outside "data" is not fetched
    assert not file3.exists()


@pytest.mark.parametrize("record_id", [23916360, "23916360"], ids=["integer", "string"])
def test_record_id_list_and_fetch(tmp_path, monkeypatch, record_id):
    """Test that a record_id uses the record's file link and checksum without resolving a DOI."""
    # fake zenodo dataset given by record_id instead of DOI
    registry = DatasetRegistry({"nist": {"provider": "zenodo", "record_id": record_id}})
    provider = ZenodoProvider(registry, tmp_path)

    # fake Zenodo files metadata with one file, its download link and its md5 checksum
    files_url = "https://zenodo.org/api/records/23916360/files"
    content_url = f"{files_url}/H%20data.dat/content"
    metadata = {
        "entries": [
            {
                "key": "H data.dat",
                "checksum": "md5:" + md5(b"hello").hexdigest(),
                "links": {"content": content_url},
            }
        ]
    }

    # monkeypatch requests.get to save the requested URL and return the fake metadata
    requested_url = [None]

    def get(url, timeout):
        """Mock requests.get to return the fake metadata instead of contacting Zenodo."""
        requested_url[0] = url
        # create a fake response object with the metadata as JSON
        response = requests.Response()
        # set status to 200 OK and set the content to the JSON-encoded metadata
        response.status_code = 200
        response._content = json.dumps(metadata).encode()
        return response

    monkeypatch.setattr(requests, "get", get)

    # list the dataset and assert that the record's files URL was requested
    assert provider.list("nist") == ["H data.dat"]
    assert requested_url[0] == files_url

    # monkeypatch Pooch's HTTPDownloader to save the downloaded URL and write payload to the file
    downloaded_url = [None]
    # wrong payload to simulate a corrupted download
    payload = b"corrupt"

    def download(downloader, url, output_file, pooch):
        """Mock Pooch's HTTPDownloader to write payload instead of downloading."""
        downloaded_url[0] = url
        Path(output_file).write_bytes(payload)

    monkeypatch.setattr(pooch.HTTPDownloader, "__call__", download)

    # fetch wrong content and assert that the checksum check fails
    with pytest.raises(ValueError, match="hash"):
        provider.fetch("nist", "H data.dat")

    # fetch with the correct payload
    payload = b"hello"
    cached_file = tmp_path / "nist" / "H data.dat"
    # file is fetched and cached, and the correct content is returned
    assert provider.fetch("nist", "H data.dat") == [cached_file]
    assert cached_file.read_bytes() == b"hello"
    # assert that the file was downloaded from the record's file link
    assert downloaded_url[0] == content_url
