"""Identify dataset versions from their provider and settings."""

import datetime
import hashlib
import json


def dataset_identity(provider: str, settings: dict) -> str:
    """Return a hash that identifies a provider and relevant settings.

    The passed settings dictionary is encoded as TOML and hashed using SHA256. Table keys are
    sorted, so their order is not relevant.

    Parameters
    ----------
    provider : str
        Name of the provider implementation, such as ``"qc_data.providers.github.GitHubProvider"``.
    settings : dict
        Settings used to identify the dataset ``DatasetRegistry.from_toml`` returns them. If a
        setting is not relevant to the dataset identity (e.g. a description) it should not be
        included.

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
