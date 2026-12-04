"""Base data provider interface."""

# Keeps annotations as strings: in the class body, ``list`` is the method, not the builtin.
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from pathlib import Path

from ..registry import DatasetRegistry
from .kernels import is_valid_path_component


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
            A path with no matches yields an empty list.
        """

    @abstractmethod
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
        """

    def _dataset(self, name: str) -> tuple[dict, Path]:
        """Returns the dataset information and cache directory for a registered dataset.

        Parameters
        ----------
        name : str
            Dataset name in the provider's registry.

        Returns
        -------
        tuple[dict, Path]
            A tuple containing the dataset information and its cache directory.
        """
        dataset = self.registry.datasets[name]
        if not is_valid_path_component(name):
            raise ValueError(f"Invalid dataset name {name!r}: expected a single directory name")
        # check that the dataset's provider matches this provider
        declared = dataset.get("provider")
        if declared != self.provider:
            raise ValueError(f"Dataset {name!r} has provider {declared!r}, not {self.provider!r}")
        return dataset, self.cache_root / name
