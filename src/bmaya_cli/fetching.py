"""Pinned third-party archives: download one, check it, refuse member paths that leave it."""

from __future__ import annotations

import hashlib
import urllib.request
from collections.abc import Callable
from pathlib import PurePosixPath

from bmaya_cli.install import InstallError

DOWNLOAD_SECONDS = 60
USER_AGENT = "bmaya-cli"

Fetch = Callable[[str], bytes]


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=DOWNLOAD_SECONDS) as response:
        return response.read()


def checked(data: bytes, sha256: str, name: str) -> bytes:
    digest = hashlib.sha256(data).hexdigest()
    if digest != sha256:
        raise InstallError(
            f"The downloaded {name} archive has checksum {digest}, not the pinned {sha256}; "
            "it was not unpacked."
        )
    return data


def safe_member(member: str, name: str) -> PurePosixPath:
    path = PurePosixPath(member)
    if path.is_absolute() or ".." in path.parts or "\\" in member or ":" in member:
        raise InstallError(f"The {name} archive holds an unsafe path: {member}")
    return path
