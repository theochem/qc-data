"""Implementation of Zenodo data provider."""

from __future__ import annotations

import re
from pathlib import Path

import pooch
import requests

from .base import BaseProvider
from .kernels import FileDownloadInfo


class ZenodoProvider(BaseProvider):
    """List and fetch files from public Zenodo records.

    The Zenodo provider needs the :class:`qc_data.registry.DatasetRegistry` passed to
    :meth:`qc_data.providers.base.BaseProvider.__init__` to have a ``[datasets.<name>]`` table with
    ``provider = "zenodo"`` and either a version-specific ``doi`` or a ``record_id``. The
    ``record_id`` must be a positive integer and may be quoted in TOML. The provider uses ``doi``
    if both are present.

    Examples
    --------
    The following TOML is a valid registry entry for a Zenodo dataset.

    .. code-block:: toml

        [datasets.footstep_obesity]
        provider = "zenodo"
        doi = "10.5281/zenodo.23916360"
    """

    provider = "zenodo"

    def _get_download_links(self, dataset: dict) -> dict[str, FileDownloadInfo]:
        if "doi" in dataset:
            doi = dataset["doi"]
            record = pooch.create(path=Path(), base_url=f"doi:{doi}/")
            try:
                record.load_registry_from_doi()
            except (KeyError, TypeError) as error:
                raise ValueError(
                    f"Could not read file metadata for Zenodo record {doi!r}"
                ) from error

            files = {}
            for file_path, checksum in record.registry.items():
                if not isinstance(file_path, str):
                    raise ValueError(f"Invalid dataset path {file_path!r} in Zenodo record {doi!r}")
                # Pooch assumes SHA-256 when a registry checksum doesn't have algorithm prefix
                if isinstance(checksum, str) and ":" not in checksum:
                    checksum = f"sha256:{checksum}"
                file_url = record.get_url(file_path)
                files[file_path] = FileDownloadInfo(url=file_url, checksum=checksum)
            return files

        if "record_id" not in dataset:
            raise ValueError("A Zenodo dataset requires 'doi' or 'record_id'")

        record_id = dataset["record_id"]
        if not re.fullmatch(r"[1-9][0-9]*", str(record_id)):
            raise ValueError(f"Invalid Zenodo record_id {record_id!r}: expected a positive integer")

        files_url = f"https://zenodo.org/api/records/{record_id}/files"
        response = requests.get(files_url, timeout=30)
        # raise an error if the request failed, such as 404 Not Found for a missing record
        response.raise_for_status()
        files = {}
        try:
            entries = response.json()["entries"]
            # an empty dict or string would iterate as a record with no files
            if not isinstance(entries, list):
                raise TypeError("'entries' is not a list")
            for entry in entries:
                file_path = entry["key"]
                if file_path in files:
                    raise ValueError(f"Duplicate file {file_path!r} in Zenodo record {record_id}")
                files[file_path] = FileDownloadInfo(
                    url=entry["links"]["content"], checksum=entry["checksum"]
                )
        except (KeyError, TypeError) as error:
            raise ValueError(
                f"Invalid file metadata for Zenodo record {record_id}: {error}"
            ) from error
        return files
