"""Base data provider interface."""

# Keeps annotations as strings: in the class body, ``list`` is the method, not the builtin.
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import final

import pooch

from ..registry import DatasetRegistry
from .kernels import FileDownloadInfo, is_valid_path_component, list_paths, validate_paths


class BaseProvider(ABC):
    """Manage registered datasets under ``<cache_root>/<dataset name>/``."""

    provider: str

    def __init__(self, registry: DatasetRegistry, cache_root: str | Path):
        """Initialize the provider with a dataset registry and a local cache root.

        Parameters
        ----------
        registry : DatasetRegistry
            Registry used to look up datasets by name. It may contain entries
            for several providers.
        cache_root : str or Path
            Parent directory for registered dataset caches. Each dataset uses
            ``<cache_root>/<dataset name>/``. A leading ``~`` expands to the
            user's home directory. Relative paths are interpreted from the
            working directory at initialization.
        """
        self.registry = registry
        # expand ~ as user home, and convert to absolute path for consistency
        root_path = Path(cache_root).expanduser()
        self.cache_root = Path(os.path.abspath(root_path))

    @abstractmethod
    def _get_download_links(self, dataset: dict) -> dict[str, FileDownloadInfo]:
        """Resolve the download URLs and checksums for each file in a dataset.

        Parameters
        ----------
        dataset : dict
            Settings of the dataset, from ``registry.datasets[name]``.

        Returns
        -------
        dict[str, FileDownloadInfo]
            Each dataset-relative file path, mapped to its download URL and checksum.
        """

    @final
    def list(self, name: str, path: str = "", recursive: bool = False) -> list[str]:
        """List paths in a registered dataset.

        Parameters
        ----------
        name : str
            Dataset name in the provider's registry.
        path : str, optional
            File or directory relative to the dataset root. The default, ``""``, selects the root.
        recursive : bool, optional
            If True, list all files beneath the specified path, otherwise list only immediate
            children. Defaults to False.

        Returns
        -------
        list[str]
            Sorted paths relative to the dataset root. A file yields a single entry.

        Raises
        ------
        FileNotFoundError
            If ``path`` is not a file or folder of the dataset.
        """
        dataset, _ = self._get_dataset_info(name)
        file_paths = self._get_download_links(dataset).keys()
        validate_paths(file_paths)
        return list_paths(file_paths, path, recursive=recursive)

    @final
    def fetch(self, name: str, path: str = "", recursive: bool = True) -> list[Path]:
        """Fetch files into the registered dataset's cache directory.

        Parameters
        ----------
        name : str
            Dataset name in the provider's registry. Files are cached in ``<cache_root>/<name>/``.
        path : str, optional
            File or directory relative to the dataset root. Default is ``""`` (selects the root).
        recursive : bool, optional
            Fetch all files beneath a directory by default. Set to False to fetch only its
            immediate files. This option has no effect when ``path`` names a file.

        Returns
        -------
        list[Path]
            Local paths to the fetched files. Fetching one file returns a one-element list.

        Raises
        ------
        FileNotFoundError
            If ``path`` is not a file or folder of the dataset.
        """
        dataset_info, cache_dir = self._get_dataset_info(name)
        # map file names to download URLs and checksums, ignore directories
        files2urls = self._get_download_links(dataset_info)
        validate_paths(files2urls)

        file_paths = list_paths(files2urls, path, recursive=recursive)
        # keep only requested files, skip directories returned by list_paths
        files2fetch = {file: files2urls[file] for file in file_paths if file in files2urls}

        downloader = pooch.create(
            path=cache_dir,
            base_url="",
            registry={entry: info.checksum for entry, info in files2fetch.items()},
            urls={entry: info.url for entry, info in files2fetch.items()},
        )
        local_paths = []
        for entry in files2fetch:
            try:
                local_paths.append(Path(downloader.fetch(entry)))
            except KeyError as error:
                # show dataset name, entry name and original error (so file and key are visible)
                raise ValueError(f"Could not download {entry!r} from dataset {name!r}.") from error
        return local_paths

    def _get_dataset_info(self, name: str) -> tuple[dict, Path]:
        """Retrieve the dataset information and its cache directory

        Parameters
        ----------
        name : str
            Dataset name in the provider's registry.

        Returns
        -------
        tuple[dict, Path]
            A tuple with its first element being the dataset information as a dictionary and its
            second element being the cache directory path.
        """
        dataset = self.registry.datasets[name]
        if not is_valid_path_component(name):
            raise ValueError(f"Invalid dataset name {name!r}: expected a single directory name")
        # check that the dataset's provider matches this provider
        declared = dataset.get("provider")
        if declared != self.provider:
            raise ValueError(
                f"Dataset {name!r} needs provider {declared!r}, current provider is {self.provider!r}"
            )
        return dataset, self.cache_root / name
