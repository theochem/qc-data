"""Base data provider interface."""

# Keeps annotations as strings: in the class body, ``list`` is the method, not the builtin.
from __future__ import annotations

import os
import stat
from abc import ABC, abstractmethod
from pathlib import Path
from typing import final

import pooch
from pooch.hashes import hash_matches

from ..registry import DatasetRegistry
from .kernels import FileDownloadInfo, is_valid_path_component, list_paths, validate_paths
from .manifest import MANIFEST_PATH, dataset_identity, read_manifest, write_manifest


class BaseProvider(ABC):
    """Manage registered datasets under ``<cache_root>/<dataset name>/``.

    Each subclass should set ``provider``, ``required_settings``, ``setting_types``, and implement
    :meth:`_get_download_links`. The ``provider`` string identifies the provider in the registry.
    Each entry in ``required_settings`` names a required registry key, or a tuple of alternatives,
    of which at least one must be present. ``setting_types`` gives the type used for each selected
    value when computing the cache identity.

    Examples
    --------
    Here is a minimal provider that requires either ``key1`` or ``key2``, and also ``key3``.
    When both ``key1`` and ``key2`` are present, the cache identity uses ``key1``. The
    ``_get_download_links`` method must return a dictionary mapping each dataset-relative file path
    to a :class:`FileDownloadInfo` with its download URL and checksum.

    .. code-block:: python

        class MyProvider(BaseProvider):
            provider = "my_provider"
            required_settings = (("key1", "key2"), "key3")
            setting_types = {"key1": str, "key2": int, "key3": float}

            def _get_download_links(self, dataset: dict) -> dict[str, FileDownloadInfo]:
                ...
    """

    provider: str
    required_settings: tuple[str | tuple[str, ...], ...] = ()
    setting_types: dict[str, type] = {}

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
        """List the files and folders in a dataset, without downloading any data file.

        Listing files from a new version of dataset will clean cached files and update the cached
        manifest. If only the dataset identity changes, cache cleanup is skipped.

        Parameters
        ----------
        name : str
            Name of the dataset in the registry.
        path : str, optional
            File or folder in the dataset to list. Defaults to the whole dataset.
        recursive : bool, optional
            If False (the default), list the files and folders directly in ``path``. If True,
            list every file below ``path``, and no folders.

        Returns
        -------
        list[str]
            Sorted paths relative to the dataset. If ``path`` is a file, only that path.

        Raises
        ------
        KeyError
            If the registry has no dataset called ``name``.
        FileNotFoundError
            If ``path`` is not a file or folder in the dataset. The cache is unchanged.
        ValueError
            If the registered name is invalid, the dataset has another ``provider`` or lacks a
            setting that this one needs, or the source lists an invalid path, URL or checksum.
        OSError
            If the manifest can't be read or written, or the old cache can't be cleaned.
        """
        _, _, listed_paths = self._sync_cache_and_list_paths(name, path, recursive)
        return listed_paths

    @final
    def fetch(self, name: str, path: str = "", recursive: bool = True) -> list[Path]:
        """Fetch files into the registered dataset's cache directory.

        Fetching files from a new version of dataset will clean cached files and update the cached
        manifest. If only the dataset identity changes, cache cleanup is skipped.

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
        cache_dir, files2urls, file_paths = self._sync_cache_and_list_paths(name, path, recursive)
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

    def _sync_cache_and_list_paths(
        self, name: str, path: str, recursive: bool
    ) -> tuple[Path, dict[str, FileDownloadInfo], list[str]]:
        """Return the cache directory, download information, and paths for the requested listing.

        Parameters
        ----------
        name : str
            Dataset name in the provider's registry.
        path : str
            File or folder in the dataset to list.
        recursive : bool
            If False, list the files and folders directly in ``path``. If True, list every file
            below ``path``, and no folders.

        Returns
        -------
        tuple[Path, dict[str, FileDownloadInfo], list[str]]
            The cache directory, download information for each file, and the sorted paths relative
            to the dataset. If ``path`` is a file, only that path.
        """
        dataset_info, cache_dir, db_identity = self._get_dataset_info(name)
        # if cached manifest matches current dataset identity, use it to list
        manifest = cache_dir / MANIFEST_PATH
        cached_db_identity, cached_files2urls = read_manifest(manifest)

        if db_identity == cached_db_identity:
            listed_paths = list_paths(cached_files2urls, path, recursive=recursive)
            return cache_dir, cached_files2urls, listed_paths

        remote_files2urls = self._get_download_links(dataset_info)
        validate_paths(remote_files2urls)
        listed_paths = list_paths(remote_files2urls, path, recursive=recursive)
        # if identity is not None and the file lists differ, clean the cache of obsolete downloads
        if cached_db_identity is not None and remote_files2urls != cached_files2urls:
            self._clean_cache(cache_dir, cached_files2urls, remote_files2urls)

        write_manifest(manifest, db_identity, remote_files2urls)
        return cache_dir, remote_files2urls, listed_paths

    @staticmethod
    def _clean_cache(
        cache_dir: Path,
        old_files: dict[str, FileDownloadInfo],
        new_files: dict[str, FileDownloadInfo],
    ) -> None:
        """Remove obsolete files at paths listed in the previous manifest, then prune empty folders.

        Parameters
        ----------
        cache_dir : Path
            Dataset cache directory containing the files to inspect.
        old_files : dict[str, FileDownloadInfo]
            Mapping of file paths to download information, as read from the previous manifest.
        new_files : dict[str, FileDownloadInfo]
            Mapping of file paths to download information, as returned by the provider.
        """
        metadata_dir = cache_dir / MANIFEST_PATH.parent
        folders_to_inspect = [cache_dir]
        folders_to_check_for_removal = []
        while folders_to_inspect:
            folder = folders_to_inspect.pop()
            for path in folder.iterdir():
                # skip the metadata folder so it is not inspected or removed, even if empty
                if path == metadata_dir:
                    continue
                # value storing type (file, folder, symlink) and permissions of the path
                file_mode_bits = path.lstat().st_mode
                if stat.S_ISDIR(file_mode_bits):
                    folders_to_inspect.append(path)
                    folders_to_check_for_removal.append(path)
                # check for regular files only, skip symlinks and other special files
                elif stat.S_ISREG(file_mode_bits):
                    filename = path.relative_to(cache_dir).as_posix()
                    legacy_file_data = old_files.get(filename)
                    new_file_data = new_files.get(filename)
                    if legacy_file_data is None:
                        continue

                    old_checksum = legacy_file_data.checksum
                    if new_file_data is not None:
                        new_checksum = new_file_data.checksum
                        if old_checksum.lower() == new_checksum.lower():
                            continue
                        # a change from MD5 to SHA-256 can give the same file a different checksum
                        if hash_matches(path, new_checksum):
                            continue
                    # remove the cached file
                    path.unlink()

        # removing children first lets us remove their newly empty parents
        for folder in reversed(folders_to_check_for_removal):
            if not any(folder.iterdir()):
                folder.rmdir()

    def _get_dataset_info(self, name: str) -> tuple[dict, Path, str]:
        """Retrieve the dataset information, its cache directory, and its identity.

        Parameters
        ----------
        name : str
            Dataset name in the provider's registry.

        Returns
        -------
        tuple[dict, Path, str]
            A tuple with the dataset information as a dictionary, the cache directory
            path, and the dataset identity, in that order.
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
        db_identity = self._dataset_identity(name, dataset)

        cache_dir = self.cache_root / name
        manifest = cache_dir / MANIFEST_PATH
        for location in (manifest.parent, manifest):
            if location.is_symlink():
                raise OSError(f"Cache metadata path is a symlink: {location}")
        return dataset, cache_dir, db_identity

    def _dataset_identity(self, name: str, dataset: dict) -> str:
        """Identify the version this provider would fetch.

        Parameters
        ----------
        name : str
            Dataset name in the provider's registry.
        dataset : dict
            Settings of the dataset, from ``registry.datasets[name]``.

        Returns
        -------
        str
            Hash of the provider class name and the selected settings. Each group of alternatives
            contributes its first available key, with its value converted using ``setting_types``.
        """
        # settings is a dictionary of the dataset settings that uniquely identify it.
        settings = {}
        for required in self.required_settings:
            # wrap a single string key in a tuple to avoid iterating over its characters.
            keys = (required,) if isinstance(required, str) else required
            # iterate over the alternatives in order, select the first one found
            for key in keys:
                if key in dataset:
                    break
            # no break, did not find any of the required alternative settings in the dataset
            else:
                expected = " or ".join(repr(key) for key in keys)
                raise ValueError(
                    f"Dataset {name!r} requires {expected} for provider {self.provider!r}"
                )

            # convert selected setting value to the type specified in ``setting_types`` so
            # equivalent TOML settings, e.g. id = 123 and id = "123", produce the same identity.
            setting_type = self.setting_types[key]
            try:
                settings[key] = setting_type(dataset[key])
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError(
                    f"Could not convert setting {key!r} to {setting_type.__name__} "
                    f"for dataset {name!r}"
                ) from error

        provider_class = type(self)
        # make identity hash with full class name and the selected settings
        # e.g. ("qc_data.providers.github.GitHubProvider", {"repo": "my-repo"})
        return dataset_identity(
            f"{provider_class.__module__}.{provider_class.__qualname__}",
            settings,
        )
