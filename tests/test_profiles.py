"""Validate the boundaries of manual profile imports."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from custom_components.homeconnect_local_auto import config_flow

if TYPE_CHECKING:
    from pathlib import Path


def test_reject_oversized_profile_documents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Check expanded size before decompressing the contents."""
    path = tmp_path / "profile.zip"
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("profile.json", b"x" * 10_000)
    monkeypatch.setattr(config_flow, "MAX_PROFILE_BYTES", 1_000)
    with pytest.raises(ValueError, match="Invalid profile archive contents"):
        config_flow._process_zip_file(path)


def test_reject_duplicate_appliance_ids(tmp_path: Path) -> None:
    """Avoid silently assigning another appliance's profile to an existing ID."""
    path = tmp_path / "profile.zip"
    profile = {
        "haId": "synthetic-id",
        "deviceDescriptionFileName": "description.xml",
        "featureMappingFileName": "feature.xml",
    }
    with ZipFile(path, "w") as archive:
        archive.writestr("first.json", json.dumps(profile))
        archive.writestr("second.json", json.dumps(profile))
        archive.writestr("description.xml", b"synthetic description")
        archive.writestr("feature.xml", b"synthetic feature")
    with pytest.raises(ValueError, match="Invalid appliance ID"):
        config_flow._process_zip_file(path)
