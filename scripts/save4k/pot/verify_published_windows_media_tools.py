#!/usr/bin/env python3
"""Verify the public Windows managed-media-tools channel contract."""

from __future__ import annotations

import argparse
import json
import time
from typing import Any
from urllib.request import Request, urlopen


# The public catalogs. v1 holds tools signed by Bui Xuan Mai (Sectigo,
# YubiKey) and is read by every build before 2.0.0; v2 holds the same tool
# versions signed by BlueDots Media LLC (Azure Artifact Signing) and is read
# from 2.0.0 (lib/core/binaries/windows_managed_tools_manifest.dart). Builds
# before 2.0.0 refuse BlueDots-signed tools, so nothing signed by BlueDots
# may ever be listed in v1. Keep in step with windows_media_tools_base_url in
# scripts/windows_signing_common.sh.
CHANNEL_BASE_URLS = {
    "v1": "https://download.ssvid.app/media-tools/windows-x64",
    "v2": "https://download.ssvid.app/media-tools/windows-x64/v2",
}
DEFAULT_CHANNEL = "v2"


def channel_manifest_url(channel: str) -> str:
    return f"{CHANNEL_BASE_URLS[channel]}/manifest.json"


DEFAULT_MANIFEST_URL = channel_manifest_url(DEFAULT_CHANNEL)
EXPECTED_IDS = {"yt-dlp", "ffmpeg", "gallery-dl", "deno"}
# Read only by Save4k 1.0.17 and later (one-dir yt-dlp: yt-dlp.exe beside its
# _internal runtime, every PE signed); older builds skip the id.
OPTIONAL_IDS = {"yt-dlp-onedir"}
EXPECTED_FILENAMES = {
    "yt-dlp": "yt-dlp.exe",
    "ffmpeg": "ffmpeg-windows-x64.zip",
    "gallery-dl": "gallery-dl.exe",
    "deno": "deno.exe",
    "yt-dlp-onedir": "yt-dlp_win.zip",
}


def validate_manifest(value: Any, channel: str = DEFAULT_CHANNEL) -> None:
    base = CHANNEL_BASE_URLS[channel]
    if not isinstance(value, dict):
        raise ValueError("managed tools manifest must be an object")
    if (
        value.get("schema_version") != 1
        or value.get("platform") != "windows-x64"
    ):
        raise ValueError("managed tools manifest contract mismatch")
    tools = value.get("tools")
    if not isinstance(tools, list):
        raise ValueError("managed tools list is missing")

    entries: dict[str, dict[str, Any]] = {}
    for entry in tools:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            raise ValueError("invalid managed tool entry")
        tool_id = entry["id"]
        if tool_id in entries:
            raise ValueError(f"duplicate managed tool entry: {tool_id}")
        entries[tool_id] = entry
    if not EXPECTED_IDS <= set(entries) <= EXPECTED_IDS | OPTIONAL_IDS:
        raise ValueError("managed tool inventory mismatch")

    for tool_id, entry in entries.items():
        version = entry.get("version")
        filename = entry.get("filename")
        url = entry.get("url")
        digest = entry.get("sha256_after_signing")
        size = entry.get("size")
        expected_url = f"{base}/{tool_id}/{version}/{EXPECTED_FILENAMES[tool_id]}"
        if not isinstance(version, str) or not version:
            raise ValueError(f"invalid managed tool version: {tool_id}")
        if filename != EXPECTED_FILENAMES[tool_id]:
            raise ValueError(f"invalid managed tool filename: {tool_id}")
        # Exactly the channel's own path: a v1 entry pointing into v2 (or
        # the reverse) would hand one signer's tool to builds of the other.
        if url != expected_url:
            raise ValueError(f"invalid managed tool URL: {tool_id}")
        if not isinstance(digest, str) or len(digest) != 64:
            raise ValueError(f"invalid managed tool digest: {tool_id}")
        try:
            int(digest, 16)
        except ValueError as error:
            raise ValueError(f"invalid managed tool digest: {tool_id}") from error
        if not isinstance(size, int) or size <= 0:
            raise ValueError(f"invalid managed tool size: {tool_id}")

    # The app uses the one-dir pack only at the single-file's version, and the
    # catalog server refuses anything else (backend manifest.go, same-version
    # rule): a pack that lags makes every one-dir PC reinstall the single-file.
    onedir = entries.get("yt-dlp-onedir")
    if onedir is not None and onedir.get("version") != entries["yt-dlp"].get("version"):
        raise ValueError(
            "yt-dlp-onedir version must equal yt-dlp's "
            f"({onedir.get('version')} != {entries['yt-dlp'].get('version')})"
        )


def validate_cache_control(value: str | None) -> None:
    """The catalog changes in place at a fixed URL, so nothing between the
    server and the app (Cloudflare, a company proxy, an antivirus) may keep a
    copy. 2026-11-20: v2 was served "public, max-age=31536000, immutable"
    because only v1 had the nginx exception; this makes a lost exception fail
    the next release instead of stranding 2.0.x on an old yt-dlp."""
    lowered = (value or "").lower()
    if "no-store" not in lowered or "immutable" in lowered:
        raise ValueError(
            f"catalog Cache-Control must be no-store, got {value!r}"
        )


def fetch_manifest(
    url: str, attempts: int = 3, channel: str = DEFAULT_CHANNEL
) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            request = Request(
                url,
                headers={
                    "Accept": "application/json",
                    "User-Agent": "Snakeloader-Release-Gate/1.0",
                },
            )
            with urlopen(request, timeout=20) as response:
                validate_cache_control(response.headers.get("Cache-Control"))
                value = json.loads(response.read().decode("utf-8"))
            validate_manifest(value, channel)
            return value
        except Exception as error:  # network and contract failures are retried
            last_error = error
            if attempt < attempts:
                time.sleep(attempt * 2)
    raise RuntimeError(
        f"published Windows media-tools channel is unavailable: {last_error}"
    ) from last_error


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--channel", choices=sorted(CHANNEL_BASE_URLS), default=DEFAULT_CHANNEL
    )
    parser.add_argument(
        "--manifest-url",
        help="defaults to the channel's manifest.json",
    )
    args = parser.parse_args()
    manifest_url = args.manifest_url or channel_manifest_url(args.channel)
    manifest = fetch_manifest(manifest_url, channel=args.channel)
    versions = ", ".join(
        f"{entry['id']}={entry['version']}" for entry in manifest["tools"]
    )
    print(
        f"published Windows media-tools channel {args.channel}: PASS ({versions})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
