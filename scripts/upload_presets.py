"""Presets for uploader scripts.

Each preset maps to a dict of arguments to apply to the uploader CLI, such as
`match` (comma-separated substrings) and `only_cleaned` for track uploader.

Add additional presets here as needed.
"""
from __future__ import annotations

from typing import Dict

# Preset keys map to argument dicts consumed by upload scripts
PRESETS: Dict[str, Dict[str, str]] = {
    # Notebook preset: only upload files used by the notebooks in this task
    'notebook_files': {
        # match substrings (comma-separated) — use repo-relative paths where practical
        'match': 'data\\lap_jsons,data\\track_reference,data\\2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race\\stints.json',
    },
}


def get_preset(name: str) -> Dict[str, str]:
    return PRESETS.get(name, {})
