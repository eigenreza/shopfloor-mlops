"""Where the repository's files (prompts, docs, examples, results) live: next to the source
tree in a checkout, or in the working directory (or /app) when the package is installed."""

from __future__ import annotations

from pathlib import Path


def repo_root() -> Path:
    here = Path(__file__).resolve().parents[3]
    for base in (here, Path.cwd(), Path("/app")):
        if (base / "prompts").is_dir():
            return base
    return here
