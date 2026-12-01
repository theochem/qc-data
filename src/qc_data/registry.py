"""Parse TOML dataset registries provided by client packages."""

import tomllib
from dataclasses import dataclass, field
from typing import Any


@dataclass
class DatasetRegistry:
    """Datasets regristry of client packages, each with their providers and settings.

    The registry is read from a TOML string with all settings needed by the provider to fetch
    the dataset. This class only parses and stores the data. Each ``[datasets.<name>]`` table
    corresponds to a dataset, ``<name>`` is the dataset name. Each dataset's ``provider`` key names
    its corresponding provider class, e.g., ``"zenodo"``. The other keys are dataset-specific
    provider settings. Each provider docstring describes its corresponding settings.

    Attributes
    ----------
    datasets : dict[str, dict[str, Any]]
        Settings corresponding to each dataset, keys are the dataset names, values are the dataset
        settings as a dictionary.

    Examples
    --------
    .. code-block:: toml

        [datasets.footstep_obesity]
        provider = "zenodo"
        doi = "10.5281/zenodo.23916360"  # zenodo DOI of the dataset (needed by the Zenodo provider)
    """

    datasets: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def from_toml(cls, toml_string: str) -> "DatasetRegistry":
        """Create a DatasetRegistry instance from a TOML string.

        Parameters
        ----------
        toml_string : str
            A string containing the TOML representation of the dataset registry.

        Returns
        -------
        DatasetRegistry
            An instance of DatasetRegistry populated with the datasets from the TOML string."""
        data = tomllib.loads(toml_string)
        return cls(datasets=data.get("datasets", {}), cache=data.get("cache", {}))
