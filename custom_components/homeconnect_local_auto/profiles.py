"""Validate downloaded native profiles before storage or local connection."""

from __future__ import annotations

import base64
import io
import re
from pathlib import PurePosixPath
from typing import TypedDict
from zipfile import BadZipFile, ZipFile

from homeconnect_websocket import ParserError, parse_device_description

from .cloud import MAX_PROFILE_BYTES, CloudError


class ProfileData(TypedDict):
    """The same in-memory profile shape used by manual ZIP onboarding."""

    info: dict
    device_description: bytes
    feature_mapping: bytes


def _key(value: object, size: int) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_+/=-]{1,128}", value):
        raise ValueError
    decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    if len(decoded) != size:
        raise ValueError
    return value


def native_profile(metadata: dict, encryption: dict, archive: bytes) -> ProfileData:
    """Reject malformed keys, unsafe archives, ambiguous XML and unsupported profiles."""
    try:
        return _native_profile(metadata, encryption, archive)
    except (BadZipFile, KeyError, TypeError, ValueError, ParserError, OSError, RuntimeError):
        msg = "invalid_profile"
        raise CloudError(msg, "profile") from None


def _native_profile(metadata: dict, encryption: dict, archive: bytes) -> ProfileData:  # noqa: PLR0912
    ha_id = metadata["haId"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", ha_id):
        raise ValueError
    info = {"haId": ha_id}
    for field, source in (("brand", "brand"), ("type", "haType"), ("vib", "vib")):
        value = metadata.get(source, metadata.get(field))
        if not isinstance(value, str) or not value or len(value) > 256:
            raise ValueError
        info[field] = value
    if isinstance(metadata.get("mac"), str):
        info["mac"] = metadata["mac"]
    if isinstance(tls := encryption.get("tls"), dict) and tls.get("key"):
        info.update(connectionType="TLS", key=_key(tls["key"], 32))
    elif isinstance(aes := encryption.get("aes"), dict):
        info.update(connectionType="AES", key=_key(aes["key"], 32), iv=_key(aes["iv"], 16))
    else:
        raise ValueError
    if not archive or len(archive) > MAX_PROFILE_BYTES:
        raise ValueError
    with ZipFile(io.BytesIO(archive)) as zipped:
        members = zipped.infolist()
        if (
            len(members) > 32
            or len({member.filename for member in members}) != len(members)
            or sum(member.file_size for member in members) > MAX_PROFILE_BYTES
            or any(
                PurePosixPath(member.filename).is_absolute()
                or ".." in PurePosixPath(member.filename).parts
                or "\\" in member.filename
                or member.flag_bits & 1
                for member in members
            )
        ):
            raise ValueError
        documents = []
        for suffix in ("DeviceDescription.xml", "FeatureMapping.xml"):
            matches = [
                member
                for member in members
                if PurePosixPath(member.filename).name == f"{ha_id}_{suffix}"
            ]
            if len(matches) != 1:
                raise ValueError
            document = zipped.read(matches[0])
            markup = document.replace(b"\x00", b"").upper()
            if not document or b"<!DOCTYPE" in markup or b"<!ENTITY" in markup:
                raise ValueError
            documents.append(document)
        description, features = documents
    parsed = parse_device_description(description, features)
    if not parsed.get("info"):
        raise ValueError
    # The authenticated account ID is the discovery/config-entry identity.
    # DeviceDescription XML has no verified appliance ID; never guess one from a MAC.
    return ProfileData(info=info, device_description=description, feature_mapping=features)
