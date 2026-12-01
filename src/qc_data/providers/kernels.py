"""Kernel functions for QC-Data providers."""

from collections.abc import Collection
from dataclasses import dataclass
from string import hexdigits

import pooch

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
