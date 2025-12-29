"""Load .env from the repository root into environment variables.

Use this at the top of scripts that need environment configuration so they find
the `.env` file regardless of the current working directory.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional


def load_dotenv(dotenv_path: Optional[Path] = None) -> None:
    """Load key=value pairs from a .env file into os.environ.

    This is intentionally minimal to avoid adding a dependency; if `python-dotenv`
    is available it will be used instead.
    """
    # If python-dotenv is available, prefer it
    try:
        from dotenv import load_dotenv as _load
        # If a path is provided, use it; otherwise attempt repo root
        if dotenv_path:
            _load(str(dotenv_path))
            return
        # find repo root (two parents up from this file)
        repo_root = Path(__file__).resolve().parents[1]
        candidate = repo_root / '.env'
        if candidate.exists():
            _load(str(candidate))
            return
    except Exception:
        pass

    # fallback: manual parse
    if dotenv_path is None:
        repo_root = Path(__file__).resolve().parents[1]
        dotenv_path = repo_root / '.env'

    if not dotenv_path.exists():
        return

    for line in dotenv_path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if '=' not in line:
            continue
        k, v = line.split('=', 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        # Only set if not already present to allow env overrides
        if k and os.environ.get(k) is None:
            os.environ[k] = v


__all__ = ["load_dotenv"]
