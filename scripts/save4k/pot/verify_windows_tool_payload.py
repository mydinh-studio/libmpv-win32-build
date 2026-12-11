#!/usr/bin/env python3
"""Verify split Windows installer/managed media-tool payloads."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

try:
    from scripts.verify_published_windows_media_tools import (
        CHANNEL_BASE_URLS,
        DEFAULT_CHANNEL,
        channel_manifest_url,
    )
except ImportError:  # run as scripts/verify_windows_tool_payload.py
    from verify_published_windows_media_tools import (  # type: ignore
        CHANNEL_BASE_URLS,
        DEFAULT_CHANNEL,
        channel_manifest_url,
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_installer(root: Path) -> None:
    expected: set[str] = set()
    signed = json.loads((root / "signed-tools-manifest.json").read_text())
    upstream_path = root / "bundled-tools-manifest.json"
    if signed.get("upstream_manifest_sha256") != sha256_file(upstream_path):
        raise ValueError("installer provenance digest mismatch")
    entries = {item["filename"]: item for item in signed.get("tools", [])}
    if set(entries) != expected:
        raise ValueError("installer tool set mismatch")
    for filename, entry in entries.items():
        file = root / filename
        if file.stat().st_size != entry["size"] or sha256_file(file) != entry[
            "sha256_after_signing"
        ]:
            raise ValueError(f"installer tool mismatch: {filename}")


def verify_managed(root: Path) -> None:
    manifest = json.loads((root / "manifest.json").read_text())
    if manifest.get("schema_version") != 1 or manifest.get("platform") != "windows-x64":
        raise ValueError("managed manifest contract mismatch")
    entries = {item["id"]: item for item in manifest.get("tools", [])}
    if set(entries) != {"yt-dlp", "ffmpeg", "gallery-dl", "deno"}:
        raise ValueError("managed tool set mismatch")
    for tool_id, entry in entries.items():
        file = root / tool_id / entry["version"] / entry["filename"]
        if file.stat().st_size != entry["size"] or sha256_file(file) != entry[
            "sha256_after_signing"
        ]:
            raise ValueError(f"managed tool mismatch: {tool_id}")


def verify_published(
    root: Path, opener=urlopen, channel: str = DEFAULT_CHANNEL
) -> None:
    local_manifest = json.loads((root / "manifest.json").read_text())
    manifest_url = channel_manifest_url(channel)
    with opener(manifest_url, timeout=30) as response:
        remote_manifest = json.loads(response.read().decode("utf-8"))
    if remote_manifest != local_manifest:
        raise ValueError("published managed manifest does not match signed payload")

    for entry in local_manifest.get("tools", []):
        digest = hashlib.sha256()
        size = 0
        with opener(entry["url"], timeout=60) as response:
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > entry["size"]:
                    raise ValueError(f"published tool exceeds manifest size: {entry['id']}")
                digest.update(chunk)
        if size != entry["size"] or digest.hexdigest() != entry[
            "sha256_after_signing"
        ]:
            raise ValueError(f"published tool mismatch: {entry['id']}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", choices=("installer", "managed", "published"))
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "--channel", choices=sorted(CHANNEL_BASE_URLS), default=DEFAULT_CHANNEL
    )
    args = parser.parse_args()
    if args.profile == "published":
        verify_published(args.root, channel=args.channel)
    else:
        {"installer": verify_installer, "managed": verify_managed}[args.profile](
            args.root
        )
    print(f"verified Windows {args.profile} tool payload: {args.root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
