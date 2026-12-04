"""Implementation of Zenodo data provider."""

from __future__ import annotations

from pathlib import Path

import pooch

from .base import BaseProvider
from .kernels import list_pooch_registry


class ZenodoProvider(BaseProvider):
    """Resolve files and their published MD5 checksums from one Zenodo record."""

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
        downloader = pooch.create(path=cache_dir, base_url=f"doi:{dataset['doi']}/")
        downloader.load_registry_from_doi()
        return downloader
