"""Kernel functions for QC-Data providers."""

from collections.abc import Collection
from dataclasses import dataclass
from string import hexdigits

import pooch

# Top-level folder with qc-data's own files (the manifest) in each dataset cache directory
RESERVED_DIR = ".qc-data"

# Hex digest length of each supported checksum algorithm.
DIGEST_LENGTHS = {"md5": 32, "sha256": 64}


@dataclass(frozen=True)
class FileDownloadInfo:
    """Download URL and expected checksum for one file in a dataset.

    Attributes
    ----------
    url : str
        Download URL of the file, such as an HTTPS URL or a Pooch DOI URL,
        ``doi:<doi>/<file name>``.
    checksum : str
        Checksum of the file, as ``<algorithm>:<hex digest>``, such as ``"sha256:..."``. The
        algorithm must be ``md5`` or ``sha256``, and the digest must have its length.

    Raises
    ------
    ValueError
        If the URL is empty or the checksum is malformed.
    """

    url: str
    checksum: str

    def __post_init__(self):
        """Check that the URL and checksum are valid."""
        if not isinstance(self.url, str) or not self.url:
            raise ValueError(f"Invalid URL {self.url!r}: expected a non-empty string")

        if isinstance(self.checksum, str):
            algorithm, _, digest = self.checksum.partition(":")
            # check that algorthm is supported, digest has the expected length, and only hex digits
            expected_length = DIGEST_LENGTHS.get(algorithm.lower())
            if len(digest) == expected_length and all(char in hexdigits for char in digest):
                return
        raise ValueError(
            f"Invalid checksum {self.checksum!r}: expected 'md5:<hex digest>' or "
            "'sha256:<hex digest>'"
        )


def list_pooch_registry(
    downloader: pooch.Pooch, path: str = "", recursive: bool = False
) -> list[str]:
    """List files and directories from a Pooch registry.

    Parameters
    ----------
    downloader : pooch.Pooch
        An initialized Pooch instance.
    path : str, optional
        The path within the registry to list. Defaults to "" (root).
    recursive : bool, optional
        Whether to list files recursively. Defaults to False.

    Returns
    -------
    list[str]
        A list of file and directory paths within the registry.
    """
    files = downloader.registry_files
    path = path.strip("/")

    # single file case
    if path in files:
        return [path]

    # directory case
    prefix = f"{path}/" if path else ""
    files = [name for name in files if name.startswith(prefix)]

    # if not recursive, only return the immediate children of the directory
    if not recursive:
        files = [prefix + name[len(prefix) :].split("/")[0] for name in files]

    return sorted(set(files))


def list_paths(
    file_paths: Collection[str], target_path: str = "", recursive: bool = False
) -> list[str]:
    """List the files and folders from a collection of paths inside a requested path.

    Parameters
    ----------
    file_paths : Collection[str]
        Collection of relative paths to files and folders.
    target_path : str, optional
        File or folder to list. Defaults to "" (the collection's root).
    recursive : bool, optional
        List all descendant files if True, or only immediate children if False. Defaults to False.

    Returns
    -------
    list[str]
        Sorted paths relative to the collection's root. If the request names a file, return its path
        as the only entry.

    Raises
    ------
    FileNotFoundError
        If ``target_path`` is not a file or folder of the dataset.
    TypeError
        If ``file_paths`` is not a collection of strings, or is a string itself.
    """
    if not isinstance(file_paths, Collection) or isinstance(file_paths, str):
        raise TypeError("Expected a collection of file paths, such as ['data/a.csv'].")

    target_path = target_path.strip("/")
    # if requesting a file, return it as only entry
    if target_path in file_paths:
        return [target_path]

    # add / to prefix if not root ""
    prefix = f"{target_path}/" if target_path else ""
    entries = set()
    for file_path in file_paths:
        if not file_path.startswith(prefix):
            continue
        if recursive:
            entries.add(file_path)
        else:
            relative_path = file_path.removeprefix(prefix)
            # get only immediate children of the requested folder
            child_name = relative_path.split("/", 1)[0]
            entries.add(prefix + child_name)

    if target_path and not entries:
        raise FileNotFoundError(f"{target_path!r} is not a file or folder in the dataset")
    return sorted(entries)


def validate_paths(file_paths: Collection[str]) -> None:
    """Check that every file path of a collection can be saved safely in cache directory.

    Each path must name a file and be relative, with no empty components, ``.``, or ``..``. Paths
    cannot contain backslashes, colons, or NUL, and no component can end with a dot or a space,
    as Windows drops it. Files cannot be in the reserved :const:`RESERVED_DIR` folder. Paths are
    compared case-insensitively, so the cache looks the same on every file system.

    Parameters
    ----------
    file_paths : Collection[str]
        Paths to files relative to a common root.

    Raises
    ------
    TypeError
        If ``file_paths`` is a single string.
    ValueError
        If a path is invalid or two entries conflict. The message names the paths involved.
    """
    if isinstance(file_paths, str):
        raise TypeError("Expected a collection of file paths, such as ['data/a.csv'].")

    seen_paths = {}
    for path in sorted(file_paths):
        parts = path.split("/")
        if parts[0].casefold() == RESERVED_DIR.casefold():
            raise ValueError(
                f"Invalid dataset path {path!r}, it is inside the reserved {RESERVED_DIR!r} folder"
            )
        if not all(is_valid_path_component(part) for part in parts):
            raise ValueError(f"Invalid dataset path {path!r}. Use a normalized relative path.")

        # check that file paths are distinct case-insensitively
        path_key = path.casefold()
        previous_path = seen_paths.get(path_key)
        if previous_path is not None and previous_path != path:
            raise ValueError(f"{previous_path!r} and {path!r} collide case-insensitively.")
        seen_paths[path_key] = path

    # for each parent folder of each path, check that the folder is not a file in file_paths,
    # and that it is spelled the same in every path (e.g. "data/a" and "Data/b" collide)
    seen_folders = {}
    for path in seen_paths.values():
        parent_dir = path
        while "/" in parent_dir:
            parent_dir = parent_dir.rsplit("/", 1)[0]
            parent_key = parent_dir.casefold()
            conflicting_file = seen_paths.get(parent_key)
            if conflicting_file is not None:
                raise ValueError(f"File {conflicting_file!r} is also a parent folder of {path!r}.")

            # check that the parent folder is spelled the same in every path
            seen_parent = seen_folders.get(parent_key)
            if seen_parent is not None and seen_parent != parent_dir:
                raise ValueError(
                    f"Folders {seen_parent!r} and {parent_dir!r} collide case-insensitively."
                )
            seen_folders[parent_key] = parent_dir


def is_valid_path_component(name: str) -> bool:
    """Return True if name is a valid path component (valid file or folder name), False otherwise.

    Parameters
    ----------
    name : str
        Name of a file or folder.

    Returns
    -------
    bool
        True if the name is valid, False otherwise.
    """
    # filename not empty, not . or .., and does not contain / \ : NUL
    # ending with . or space is dropped on Windows so it is not allowed
    return (
        name not in ("", ".", "..")
        and not name.endswith((".", " "))
        and not any(char in name for char in ("/", "\\", ":", "\0"))
    )
