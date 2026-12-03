"""Schema, identity and storage of dataset manifests, ``.qc-data/manifest.json``."""

import contextlib
import datetime
import hashlib
import json
import os
import tempfile
from pathlib import Path

from .kernels import RESERVED_DIR, FileDownloadInfo

# schema version of the manifest (how to read files and checksums), increment when format changes
MANIFEST_SCHEMA = 1
# path of the manifest file, relative to each dataset's cache directory
MANIFEST_PATH = Path(RESERVED_DIR) / "manifest.json"


def dataset_identity(provider: str, settings: dict) -> str:
    """Return a hash that identifies a provider and relevant settings.

    The passed settings dictionary is encoded with :func:`_typed` and hashed using SHA256. Table
    keys are sorted, so their order is not relevant.

    Parameters
    ----------
    provider : str
        Name of the provider implementation, such as ``"qc_data.providers.github.GitHubProvider"``.
    settings : dict
        Settings of the dataset, as returned by ``DatasetRegistry.from_toml``. If a setting is not
        relevant to the dataset identity (e.g. a description) it should not be included.

    Returns
    -------
    str
        SHA256 hex digest of the encoded provider and settings.
    """
    text = json.dumps([provider, _typed(settings)])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _typed(value):
    """Encode a TOML value recursively.

    Each value is encoded as a two-item list, ``[type, content]``. A Python ``dict`` represents a
    TOML table and is encoded as ``["table", entries]`` where the entries are encoded as
    ``[key, encoded_value]`` pairs sorted by key. Each ``encoded_value`` is a ``[type, content]``
    pair. Python lists become ``["array", items]``, with each item in its original order.

    Parameters
    ----------
    value : dict, list, datetime.date, datetime.datetime, datetime.time, str, bool, int, float
        The value to encode.

    Returns
    -------
    list
        The encoded value.

    Examples
    --------
    >>> _typed({"a": 1, "b": "hello"})
    ['table', [['a', ['int', 1]], ['b', ['str', 'hello']]]]
    """
    if isinstance(value, dict):
        return ["table", [[key, _typed(item)] for key, item in sorted(value.items())]]
    if isinstance(value, list):
        return ["array", [_typed(item) for item in value]]
    if isinstance(value, (datetime.date, datetime.time)):  # datetime.datetime is a date
        return [type(value).__name__, value.isoformat()]
    if isinstance(value, (str, bool, int, float)):
        return [type(value).__name__, value]
    raise TypeError(f"Can't encode {value!r} of type {type(value).__name__}")


def write_manifest(
    manifest: Path, identity: str, download_info: dict[str, FileDownloadInfo]
) -> None:
    """Publish a manifest from an identity and a mapping of file paths to download information.

    The data goes to a temporary file in the same folder, which ``os.replace`` then moves into
    place, so an incomplete manifest is never used. If writing fails, the temporary file is removed.

    Parameters
    ----------
    manifest : Path
        Path to the manifest file to write.
    identity : str
        Identity of the dataset, as returned by :func:`dataset_identity`.
    download_info : dict[str, FileDownloadInfo]
        Download information of each file, keyed by its path relative to the dataset's cache
        directory.
    """
    # dictionary defining the manifest format or schema; the "schema" key must stay in every version
    data = {
        "schema": MANIFEST_SCHEMA,
        "identity": identity,
        "files": {
            path: {"url": info.url, "checksum": info.checksum}
            for path, info in sorted(download_info.items())
        },
    }
    manifest.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_fname = tempfile.mkstemp(
        dir=manifest.parent, prefix=f"{manifest.stem}.", suffix=".tmp"
    )
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=1)
        os.replace(tmp_fname, manifest)
    except BaseException:
        # remove the temporary file; ignore errors here so the original error is raised
        with contextlib.suppress(OSError):
            os.unlink(tmp_fname)
        # raise original exception
        raise
