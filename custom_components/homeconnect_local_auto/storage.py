"""Keep profile file operations inside this integration's storage directory."""

from __future__ import annotations

import contextlib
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


def write_native_profile(
    storage_dir: Path,
    description_name: str,
    features_name: str,
    description: bytes,
    features: bytes,
) -> None:
    """Write a fresh native profile pair and roll it back if either write fails."""
    paths = [profile_path(storage_dir, description_name), profile_path(storage_dir, features_name)]
    if paths[0].parent != paths[1].parent:
        raise ValueError
    # Native onboarding owns a freshly generated directory; never overwrite another entry.
    paths[0].parent.mkdir(parents=True, exist_ok=False)
    try:
        paths[0].write_bytes(description)
        paths[1].write_bytes(features)
    except BaseException:
        remove_native_profile(storage_dir, description_name, features_name)
        raise


def remove_native_profile(storage_dir: Path, description_name: str, features_name: str) -> None:
    """Clean up only a new native flow's owned files on failure or cancellation."""
    paths = [profile_path(storage_dir, description_name), profile_path(storage_dir, features_name)]
    for path in paths:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
    with contextlib.suppress(FileNotFoundError, OSError):
        paths[0].parent.rmdir()
