"""Kernel functions for QC-Data providers."""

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
