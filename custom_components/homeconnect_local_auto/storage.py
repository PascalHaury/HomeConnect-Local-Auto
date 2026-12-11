"""Keep profile file operations inside this integration's storage directory."""

from __future__ import annotations

from pathlib import Path


def profile_path(storage_dir: Path, name: str) -> Path:
    """Reject absolute, escaping and symlinked references to another store."""
    relative = Path(name)
    root = storage_dir.resolve()
    path = (root / relative).resolve()
    if (
        storage_dir.is_symlink()
        or relative.is_absolute()
        or path == root
        or not path.is_relative_to(root)
    ):
        msg = "Profile path must stay inside integration storage"
        raise ValueError(msg)
    return path
