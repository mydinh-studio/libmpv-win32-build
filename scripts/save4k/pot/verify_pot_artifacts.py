#!/usr/bin/env python3
"""Verify built POT archives and exercise a relocated, platform-native runtime."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat
import subprocess
import tempfile
import time
import zipfile

from build_brainicism_pot_components import (
    PACKAGING_REVISION, PLATFORMS, PROVIDER_PACKAGING_REVISIONS, REVISION,
    UPSTREAM_COMMIT, UPSTREAM_TAG, assert_native_arch, provider_revision, run,
)
from verify_windows_tool_payload import sha256_file


VERSION = UPSTREAM_TAG
DENO_VERSIONS = {"windows-x64": "2.9.5", "macos-arm64": "2.7.14", "macos-x64": "2.7.14"}
MARKERS = {"pot-provider": "provider.json", "pot-plugin": "plugin.json"}

# Draws through node-canvas the way the token helper reaches it (jsdom), from
# the relocated runtime with the same cached-only Deno. jsdom quietly runs
# without canvas when canvas.node cannot load, so the version and token
# smokes alone never proved canvas worked.
CANVAS_PROBE = """import { createCanvas } from "canvas";
import { JSDOM } from "jsdom";
const canvas = createCanvas(160, 48);
const ctx = canvas.getContext("2d");
ctx.fillStyle = "#ffffff";
ctx.fillRect(0, 0, 160, 48);
ctx.fillStyle = "#000000";
ctx.font = "28px sans-serif";
ctx.fillText("Save4k", 8, 36);
const data = ctx.getImageData(0, 0, 160, 48).data;
let ink = 0;
for (let i = 0; i < data.length; i += 4) if (data[i] < 128) ink++;
const dom = new JSDOM('<!DOCTYPE html><canvas width="8" height="8"></canvas>');
const jsdomCanvas = dom.window.document.querySelector("canvas")!.getContext("2d") !== null;
console.log(JSON.stringify({
  textWidth: Math.round(ctx.measureText("Save4k").width),
  inkPixels: ink,
  png: canvas.toBuffer("image/png").length,
  jpeg: canvas.toBuffer("image/jpeg").length,
  jsdomCanvas,
}));
"""


def load_contract(root: Path, platform: str) -> dict:
    revision = provider_revision(platform)
    metadata = json.loads((root / f"brainicism-pot-{platform}-{revision}.json").read_text())
    for key, value in {
        "schema_version": 1, "platform": platform, "revision": revision,
        "upstream_commit": UPSTREAM_COMMIT,
        "packaging_revision": PROVIDER_PACKAGING_REVISIONS[platform],
        "built_with_deno": DENO_VERSIONS[platform],
    }.items():
        if metadata.get(key) != value:
            raise ValueError(f"POT build metadata mismatch: {key}")
    components = metadata.get("components", [])
    if len(components) != 2 or {entry.get("component") for entry in components} != set(MARKERS):
        raise ValueError("POT build must contain exactly provider and plugin")
    contract = {}
    for entry in components:
        component = entry["component"]
        name = f"brainicism-pot-provider-{platform}-{revision}.zip" if component == "pot-provider" else f"brainicism-pot-plugin-{REVISION}.zip"
        if (entry.get("filename") != name or entry.get("version") != VERSION
                or not isinstance(entry.get("size"), int) or not 0 < entry["size"] <= 64 * 1024 * 1024
                or not re.fullmatch(r"[0-9a-f]{64}", str(entry.get("sha256", "")))):
            raise ValueError(f"Invalid POT component metadata: {component}")
        contract[component] = entry
    return contract


def verify_bytes(file: Path, expected: dict) -> dict:
    if not file.is_file():
        raise ValueError(f"POT artifact missing: {file.name}")
    actual = {"size": file.stat().st_size, "sha256": sha256_file(file)}
    if any(actual[field] != expected[field] for field in actual):
        raise ValueError(f"POT artifact mismatch; do not publish: {file.name}")
    return actual


def extract_archive(file: Path, target: Path) -> None:
    with zipfile.ZipFile(file) as archive:
        entries = archive.infolist()
        if len(entries) > 12000 or sum(entry.file_size for entry in entries) > 256 * 1024 * 1024:
            raise ValueError("POT archive exceeds app extraction limits")
        seen = set()
        for entry in entries:
            name = entry.filename.replace("\\", "/")
            if (
                PurePosixPath(name).is_absolute()
                or PureWindowsPath(name).drive
                or ".." in PurePosixPath(name).parts
                or stat.S_ISLNK(entry.external_attr >> 16)
            ):
                raise ValueError(f"Unsafe POT archive entry: {entry.filename}")
            if name in seen:
                raise ValueError(f"Duplicate POT archive entry: {entry.filename}")
            seen.add(name)
            if (target / name).exists():
                # The two components intentionally share the same license.
                if name == "LICENSE" and (target / name).read_bytes() == archive.read(entry):
                    continue
                raise ValueError(f"Duplicate POT archive entry: {entry.filename}")
            archive.extract(entry, target)


def verify_runtime(root: Path, deno: Path, platform: str, *, generate_token: bool = False) -> dict:
    # Deno resolves imports before checking file permissions (macOS /var -> /private/var).
    root = root.resolve()
    for component, marker in MARKERS.items():
        actual = json.loads((root / marker).read_text(encoding="utf-8"))
        expected = {
            "component": component,
            "packaging_revision": (PROVIDER_PACKAGING_REVISIONS[platform]
                                   if component == "pot-provider" else PACKAGING_REVISION),
            "provider": "brainicism-bgutil-script-deno",
            "runtime_mode": "cached-only",
            "schema_version": 1,
            "upstream_commit": UPSTREAM_COMMIT,
            "version": VERSION,
        }
        if actual != expected:
            raise ValueError(f"POT identity mismatch: {component}")
    plugin = root / "plugins/brainicism-bgutil/yt_dlp_plugins/extractor/getpot_bgutil_script.py"
    if b"'run', '--cached-only'" not in plugin.read_bytes():
        raise ValueError("POT plugin is not cached-only")
    modules = root / "server/node_modules"
    native = assert_native_arch(modules / "canvas/build/Release/canvas.node", platform)
    if not (root / "deno-cache").is_dir():
        raise ValueError("POT Deno cache is missing")
    runtime_cache = root / "runtime-cache"
    provider_cache = runtime_cache / "bgutil-ytdlp-pot-provider"
    provider_cache.mkdir(parents=True, exist_ok=True)
    environment = {
        **os.environ,
        "DENO_DIR": str(root / "deno-cache"),
        "XDG_CACHE_HOME": str(runtime_cache),
        "DENO_NO_PROMPT": "1",
        "DENO_NO_UPDATE_CHECK": "1",
        "FORCE_COLOR": "false",
    }
    def permission(*paths: Path) -> str:
        return ",".join(str(value).replace(",", ",,") for value in paths)

    command = [
        str(deno), "run", "--cached-only", "--allow-env", "--allow-net",
        f"--allow-ffi={permission(modules)}", f"--allow-write={permission(provider_cache)}",
        f"--allow-read={permission(provider_cache, modules)}",
        str(root / "server/src/generate_once.ts"),
    ]
    timings = {"native_arch": native}
    for label, timeout in (("cold_seconds", 120), ("warm_seconds", 15)):
        start = time.monotonic()
        output = run([*command, "--version"], env=environment, timeout_seconds=timeout)
        if output != VERSION:
            raise ValueError(f"POT runtime version mismatch: {output!r}")
        timings[label] = round(time.monotonic() - start, 3)
    probe_file = root / "server/src/save4k_canvas_probe.ts"
    probe_file.write_text(CANVAS_PROBE, encoding="utf-8")
    try:
        probe = run([*command[:-1], str(probe_file)], env=environment, timeout_seconds=60)
    finally:
        probe_file.unlink()
    try:
        canvas = json.loads(probe.splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as error:
        raise ValueError("POT canvas probe returned no result") from error
    if not (canvas.get("jsdomCanvas") is True and canvas.get("textWidth", 0) > 40
            and canvas.get("inkPixels", 0) > 100 and canvas.get("png", 0) > 0
            and canvas.get("jpeg", 0) > 0):
        raise ValueError(f"POT canvas does not load or draw: {canvas}")
    timings["canvas"] = canvas
    if generate_token:
        # Do not export tokens, visitor IDs, or provider diagnostic output.
        start = time.monotonic()
        result = subprocess.run([*command, "--bypass-cache"], env=environment,
                                capture_output=True, text=True, timeout=20, check=False)
        if result.returncode != 0:
            raise ValueError(f"POT token smoke failed (exit {result.returncode}); no token output exported")
        try:
            data = json.loads(result.stdout.strip().splitlines()[-1])
            token = data["poToken"]
            if not isinstance(token, str) or len(token) < 32:
                raise ValueError("POT token missing or incomplete")
        except (KeyError, IndexError, json.JSONDecodeError) as error:
            raise ValueError("POT token smoke returned an invalid response") from error
        timings["token_seconds"] = round(time.monotonic() - start, 3)
        timings["token_generated"] = True
    return timings


def verify(root: Path, deno: Path, proof: dict, platform: str, *, generate_token: bool = False) -> None:
    contract = load_contract(root, platform)
    proof["archives"] = {}
    # Both exact archives must pass before any extracted runtime is executed.
    for component, entry in contract.items():
        proof["archives"][component] = verify_bytes(root / entry["filename"], entry)
    expected_deno = f"deno {DENO_VERSIONS[platform]} (stable, release, {PLATFORMS[platform]})"
    if run([str(deno), "--version"]).splitlines()[0] != expected_deno:
        raise ValueError("POT verification requires the app-pinned platform Deno")
    with tempfile.TemporaryDirectory(prefix="pot-relocated-runtime-") as temp:
        extracted = Path(temp).resolve()
        for entry in contract.values():
            extract_archive(root / entry["filename"], extracted)
        proof["relocation_smoke"] = verify_runtime(extracted, deno, platform, generate_token=generate_token)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--deno", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--platform", choices=sorted(PLATFORMS), required=True)
    parser.add_argument("--generate-token", action="store_true")
    args = parser.parse_args()
    proof = {"revision": provider_revision(args.platform), "platform": args.platform, "status": "failed"}
    try:
        verify(args.root.resolve(), args.deno.resolve(), proof, args.platform, generate_token=args.generate_token)
        proof["status"] = "passed"
    finally:
        args.output.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
