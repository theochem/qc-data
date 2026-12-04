"""Parse TOML dataset registries provided by client packages."""

import tomllib
from dataclasses import dataclass, field
from typing import Any


@dataclass
class DatasetRegistry:
    """Datasets registry of client packages, each with their providers and settings.

    The registry is read from a TOML string with all settings needed by the provider to fetch
    the datasets. Each ``[datasets.<name>]`` table corresponds to a dataset where ``<name>`` is the
    dataset name. A registry can have several datasets, each one with its own provider. A dataset
    ``provider`` key names its corresponding provider class, e.g., ``"zenodo"`` for
    ``ZenodoProvider``. The other keys are dataset-specific provider settings. Each provider's
    settings are described in its documentation. This class only parses and stores the data.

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
        doi = "10.5281/zenodo.23916360"  # Zenodo DOI of the dataset (needed by the Zenodo provider)
    """

    datasets: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def from_toml(cls, toml_string: str) -> "DatasetRegistry":
        """Create a DatasetRegistry from a TOML string after validating its table structure.

        Parameters
        ----------
        toml_string : str
            A string containing the TOML representation of the dataset registry.

        Returns
        -------
        DatasetRegistry
            Registry holding the settings of each dataset in the ``datasets`` table. It is empty
            if the TOML string has no ``datasets`` table.

        Raises
        ------
        tomllib.TOMLDecodeError
            If the input is not valid TOML. It is a subclass of ``ValueError``.
        ValueError
            If ``datasets`` is not a table, a dataset's settings are not a table, or two dataset
            names differ only in letter case.
        """
        data = tomllib.loads(toml_string)

        datasets = data.get("datasets", {})

        if not isinstance(datasets, dict):
            raise ValueError("'datasets' must be a TOML table.")

        # dict with map of casefolded dataset names to their original names, to check for duplicates
        folded2full_names = {}
        for name, settings in datasets.items():
            if not isinstance(settings, dict):
                raise ValueError(f"Dataset {name!r} must be a TOML table.")
            key = name.casefold()
            # if key in folded2full_names, names differ only in letter case
            if key not in folded2full_names:
                folded2full_names[key] = name
            stored_name = folded2full_names[key]
            if stored_name != name:
                raise ValueError(
                    f"Datasets {stored_name!r} and {name!r} differ only in letter case."
                )

        return cls(datasets=datasets)
