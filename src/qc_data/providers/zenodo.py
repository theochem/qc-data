"""Implementation of Zenodo data provider."""

from __future__ import annotations

import re
from pathlib import Path

import pooch
import requests

from .base import BaseProvider
from .kernels import FileDownloadInfo, list_pooch_registry, validate_paths


class ZenodoProvider(BaseProvider):
    """List and fetch files from public Zenodo records.

    The Zenodo provider needs the :class:`qc_data.registry.DatasetRegistry` passed to
    :meth:`qc_data.providers.base.BaseProvider.__init__` to have a ``[datasets.<name>]``
    table with ``provider = "zenodo"`` and either a version-specific ``doi`` or a positive
    integer ``record_id``. The ``record_id`` may be quoted in TOML. If both identifiers
    are present, the provider uses ``doi``.

    Examples
    --------
    The following TOML is a valid registry entry for a Zenodo dataset.

    .. code-block:: toml

        [datasets.footstep_obesity]
        provider = "zenodo"
        doi = "10.5281/zenodo.23916360"
    """

    provider = "zenodo"

    def list(self, name: str, path: str = "", recursive: bool = False) -> list[str]:
        # get dataset info and cache directory, check that provider matches
        dataset, cache_dir = self._dataset(name)
        downloader = self._create_pooch(dataset, cache_dir)
        return list_pooch_registry(downloader, path, recursive=recursive)

    def fetch(self, name: str, path: str = "", recursive: bool = True) -> list[Path]:
        # get dataset info and cache directory, check that provider matches
        dataset, cache_dir = self._dataset(name)
        downloader = self._create_pooch(dataset, cache_dir)
        # list and fetch only entries that are in the registry, ignores non-registered files
        entries = list_pooch_registry(downloader, path, recursive=recursive)
        return [Path(downloader.fetch(entry)) for entry in entries if entry in downloader.registry]

    def _create_pooch(self, dataset: dict, cache_dir: Path) -> pooch.Pooch:
        """Initialize Pooch for a Zenodo dataset.

        Parameters
        ----------
        dataset : dict
            The Zenodo dataset information.
        cache_dir : Path
            The directory to cache the dataset files.

        Returns
        -------
        pooch.Pooch
            The initialized Pooch instance.
        """
        if "doi" in dataset:
            downloader = pooch.create(path=cache_dir, base_url=f"doi:{dataset['doi']}/")
            downloader.load_registry_from_doi()
            return downloader

        if "record_id" not in dataset:
            raise ValueError("A Zenodo dataset requires 'doi' or 'record_id'")
        record_id = dataset["record_id"]
        # check that record_id is a positive integer (as a string or int)
        if not re.fullmatch(r"[1-9][0-9]*", str(record_id)):
            raise ValueError(f"Invalid Zenodo record_id {record_id!r}: expected a positive integer")

        # form Zenodo URL for files and fetch the files metadata
        files_url = f"https://zenodo.org/api/records/{record_id}/files"
        response = requests.get(files_url, timeout=30)
        response.raise_for_status()
        downloader = pooch.create(path=cache_dir, base_url=files_url + "/")
        try:
            # parse database metadata, each entry has three key fields:
            #  "key" -> filename, "links.content" -> url, and "checksum"
            for entry in response.json()["entries"]:
                name = entry["key"]
                info = FileDownloadInfo(url=entry["links"]["content"], checksum=entry["checksum"])
                # fill pooch resgistry and urls with the file checksum and url, respectively
                downloader.registry[name] = info.checksum
                downloader.urls[name] = info.url
        except (KeyError, TypeError) as error:
            raise ValueError(
                f"Invalid file metadata for Zenodo record {record_id}: {error}"
            ) from error
        validate_paths(downloader.registry)
        return downloader
