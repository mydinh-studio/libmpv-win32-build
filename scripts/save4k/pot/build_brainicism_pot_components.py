#!/usr/bin/env python3
"""Build deterministic Brainicism POT provider/plugin components per platform.

The provider archive carries a prewarmed Deno cache and native node modules
(`canvas.node`), so it is built once per target platform with the exact Deno
binary the app provisions there. The plugin archive is platform-independent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path


UPSTREAM_URL = "https://github.com/Brainicism/bgutil-ytdlp-pot-provider.git"
# 2.0.0 (2026-09-08) carries the server-mode RCE fix (GHSA-qpv9-8xfj-xx9m);
# the app runs script mode, but the 1.3.2 provider bytes pinned before were
# never published and are lost, so the re-pin starts from the current tag.
UPSTREAM_TAG = "2.0.0"
UPSTREAM_COMMIT = "37169ee2656e08c5c2e5dc9df4c598c0cb4c88a8"
# The shared plugin's revision, and every provider's unless listed below.
PACKAGING_REVISION = 1
REVISION = f"{UPSTREAM_TAG}-ssvid.{PACKAGING_REVISION}"
# macos-x64 2 (2026-12-11): node-canvas and its libraries are built from
# source for macOS 10.15 (mydinh-studio/libmpv-win32-build,
# pot-provider-macos-intel.yml). The npm prebuild it replaces needs macOS 11
# and bundles Homebrew libraries that import a macOS 11 symbol, so on 10.15
# jsdom ran without canvas. Published bytes never change in place: a
# rebuilt provider gets the next revision.
PROVIDER_PACKAGING_REVISIONS = {"windows-x64": 1, "macos-arm64": 1, "macos-x64": 2}


def provider_revision(platform: str) -> str:
    return f"{UPSTREAM_TAG}-ssvid.{PROVIDER_PACKAGING_REVISIONS[platform]}"
FIXED_ZIP_TIME = (2026, 9, 11, 0, 0, 0)

# Target platform -> the Deno target triple its shipped binary reports.
PLATFORMS = {
    "windows-x64": "x86_64-pc-windows-msvc",
    "macos-arm64": "aarch64-apple-darwin",
    "macos-x64": "x86_64-apple-darwin",
}


def run(
    command: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout_seconds: int = 180,
) -> str:
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"{result.stdout}\n{result.stderr}"
        )
    return result.stdout.strip()


def copy_tree(source: Path, destination: Path) -> None:
    shutil.copytree(source, destination, symlinks=False)


# Native module architectures, keyed by the target platform. `canvas` ships
# prebuilt binaries chosen by the npm host, so building macos-x64 on an Apple
# Silicon machine silently produces an arm64 `canvas.node` inside an archive
# named for Intel — it installs and then crashes on the machines it targets.
# Build each platform on its own architecture; this check fails closed when
# that did not happen.
MACHO_CPU_TYPES = {
    0x0100000C: "arm64",
    0x01000007: "x86_64",
}
EXPECTED_NATIVE_ARCH = {
    "windows-x64": "x86_64-pe",
    "macos-arm64": "arm64",
    "macos-x64": "x86_64",
}


def native_arch(binary: Path) -> str:
    header = binary.read_bytes()[:64]
    if header[:2] == b"MZ":
        offset = int.from_bytes(header[60:64], "little")
        machine = int.from_bytes(binary.read_bytes()[offset + 4 : offset + 6], "little")
        if machine != 0x8664:
            raise ValueError(f"unsupported PE machine type: {machine:#x}")
        return "x86_64-pe"
    magic = int.from_bytes(header[:4], "little")
    if magic in (0xBEBAFECA, 0xCAFEBABE):
        raise ValueError("universal (fat) native module is not supported")
    if magic not in (0xFEEDFACF, 0xFEEDFACE):
        raise ValueError(f"unrecognised native module header: {magic:#x}")
    cpu_type = int.from_bytes(header[4:8], "little")
    arch = MACHO_CPU_TYPES.get(cpu_type)
    if arch is None:
        raise ValueError(f"unsupported Mach-O cpu type: {cpu_type:#x}")
    return arch


def assert_native_arch(binary: Path, platform: str) -> str:
    if not binary.is_file():
        raise ValueError(f"native canvas module is missing: {binary}")
    actual = native_arch(binary)
    expected = EXPECTED_NATIVE_ARCH[platform]
    if actual != expected:
        raise ValueError(
            f"native module architecture mismatch for {platform}: "
            f"expected={expected} actual={actual}; build this platform on its "
            "own architecture instead of emulating the toolchain"
        )
    return actual


def write_identity(
    path: Path, component: str, packaging_revision: int = PACKAGING_REVISION
) -> None:
    payload = {
        "component": component,
        "packaging_revision": packaging_revision,
        "provider": "brainicism-bgutil-script-deno",
        "runtime_mode": "cached-only",
        "schema_version": 1,
        "upstream_commit": UPSTREAM_COMMIT,
        "version": UPSTREAM_TAG,
    }
    path.write_bytes((json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def deterministic_zip(source: Path, destination: Path) -> None:
    with zipfile.ZipFile(
        destination,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=9,
        allowZip64=True,
    ) as archive:
        for file_path in sorted(path for path in source.rglob("*") if path.is_file()):
            if file_path.is_symlink():
                raise ValueError(f"symbolic link is not allowed: {file_path}")
            relative = file_path.relative_to(source).as_posix()
            info = zipfile.ZipInfo(relative, FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            with file_path.open("rb") as input_file, archive.open(info, "w") as output_file:
                shutil.copyfileobj(input_file, output_file, length=1024 * 1024)


def artifact_record(component: str, artifact: Path) -> dict[str, object]:
    digest = hashlib.sha256()
    with artifact.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {
        "component": component,
        "filename": artifact.name,
        "sha256": digest.hexdigest(),
        "size": artifact.stat().st_size,
        "version": UPSTREAM_TAG,
    }


def patch_cached_only(plugin_file: Path) -> None:
    old = b"'run', '--allow-env', '--allow-net',"
    new = b"'run', '--cached-only', '--allow-env', '--allow-net',"
    contents = plugin_file.read_bytes()
    if contents.count(old) != 1 or new in contents:
        raise ValueError("unexpected Brainicism Deno argument layout")
    plugin_file.write_bytes(contents.replace(old, new))


def prepare_checkout(work: Path, source_checkout: Path | None) -> Path:
    if source_checkout is not None:
        checkout = source_checkout.resolve()
    else:
        checkout = work / "upstream"
        run(
            [
                "git",
                "-c",
                "core.autocrlf=false",
                "clone",
                "--depth",
                "1",
                "--branch",
                UPSTREAM_TAG,
                UPSTREAM_URL,
                str(checkout),
            ]
        )
    commit = run(["git", "rev-parse", "HEAD"], cwd=checkout)
    if commit != UPSTREAM_COMMIT:
        raise ValueError(f"upstream commit mismatch: expected={UPSTREAM_COMMIT} actual={commit}")
    if source_checkout is None:
        npm = "npm.cmd" if os.name == "nt" else "npm"
        run([npm, "ci", "--omit=dev", "--no-audit", "--no-fund"], cwd=checkout / "server")
    if not (checkout / "server" / "node_modules").is_dir():
        raise ValueError("production node_modules is missing")
    return checkout


def strip_path_keyed_cache(deno_cache: Path) -> None:
    """Remove everything the prewarm keyed to this machine's build path.

    `gen/` holds compiled output and the `*_analysis_cache_v2` databases record
    analysed file paths, so neither can match on a user's machine. Both also
    made the archive unreproducible, which is why the lost 1.3.2 provider could
    never be rebuilt byte-for-byte. The trailing wildcard matters: SQLite
    leaves `-wal`/`-shm` sidecars whose presence at packaging time depends on
    when it checkpoints, and matching only the database name left a race that
    changed the archive between otherwise identical builds.

    The runtime needs none of it: `--node-modules-dir=manual` resolves every
    dependency from the shipped `server/node_modules` and the sources are
    local, so `--cached-only` has nothing to fetch. Any cached module sources
    are kept in case a future dependency needs them; a marker keeps the
    directory itself in the archive, because a ZIP carries only files and the
    app's health check requires the directory to exist.
    """
    shutil.rmtree(deno_cache / "gen", ignore_errors=True)
    for analysis_cache in sorted(deno_cache.glob("*_analysis_cache_v2*")):
        analysis_cache.unlink()
    (deno_cache / ".keep").write_bytes(b"")


def build(
    checkout: Path, work: Path, output: Path, deno: Path, platform: str
) -> tuple[list[dict[str, object]], dict[str, float]]:
    provider = work / "pot-provider"
    plugin = work / "pot-plugin"
    provider.mkdir()
    plugin.mkdir()

    server_target = provider / "server"
    server_target.mkdir()
    for directory in ("src", "types", "node_modules"):
        copy_tree(checkout / "server" / directory, server_target / directory)
    for filename in ("package.json", "package-lock.json", "deno.lock", "tsconfig.json"):
        shutil.copy2(checkout / "server" / filename, server_target / filename)
    shutil.copy2(checkout / "LICENSE", provider / "LICENSE")
    shutil.copy2(checkout / "LICENSE", plugin / "LICENSE")

    extractor = plugin / "plugins" / "brainicism-bgutil" / "yt_dlp_plugins" / "extractor"
    extractor.mkdir(parents=True)
    for filename in ("getpot_bgutil.py", "getpot_bgutil_script.py"):
        shutil.copy2(
            checkout / "plugin" / "yt_dlp_plugins" / "extractor" / filename,
            extractor / filename,
        )
    patch_cached_only(extractor / "getpot_bgutil_script.py")
    write_identity(
        provider / "provider.json", "pot-provider", PROVIDER_PACKAGING_REVISIONS[platform]
    )
    write_identity(plugin / "plugin.json", "pot-plugin")

    native_canvas = assert_native_arch(
        server_target / "node_modules" / "canvas" / "build" / "Release" / "canvas.node",
        platform,
    )

    deno_cache = provider / "deno-cache"
    deno_cache.mkdir()
    cache_env = os.environ.copy()
    cache_env.update(
        {
            "DENO_DIR": str(deno_cache),
            "DENO_NO_PROMPT": "1",
            "DENO_NO_UPDATE_CHECK": "1",
        }
    )
    run(
        [
            str(deno),
            "cache",
            "--frozen",
            "--node-modules-dir=manual",
            str(server_target / "src" / "generate_once.ts"),
        ],
        env=cache_env,
    )
    # `gen/` holds compiled output keyed by the absolute build path, so it can
    # never match on a user's machine — it is dead weight there. Keeping it
    # also made the archive unreproducible: three builds of the same commit at
    # three different paths produced three different digests and sizes, which
    # is why the 1.3.2 provider could not be rebuilt byte-for-byte after its
    # published copy was lost. Dropping it leaves the module sources that
    # `--cached-only` actually needs; the relocation smoke below runs on this
    # exact shipped layout.
    strip_path_keyed_cache(deno_cache)

    relocated = work / "relocated"
    copy_tree(provider, relocated)
    copy_tree(plugin / "plugins", relocated / "plugins")
    provider_cache = relocated / "runtime-cache" / "bgutil-ytdlp-pot-provider"
    provider_cache.mkdir(parents=True)
    node_modules = relocated / "server" / "node_modules"
    smoke_env = os.environ.copy()
    smoke_env.update(
        {
            "DENO_DIR": str(relocated / "deno-cache"),
            "DENO_NO_PROMPT": "1",
            "DENO_NO_UPDATE_CHECK": "1",
            "FORCE_COLOR": "false",
            "XDG_CACHE_HOME": str(relocated / "runtime-cache"),
        }
    )
    smoke_command = [
        str(deno),
        "run",
        "--cached-only",
        "--allow-env",
        "--allow-net",
        f"--allow-ffi={node_modules}",
        f"--allow-write={provider_cache}",
        f"--allow-read={provider_cache},{node_modules}",
        str(relocated / "server" / "src" / "generate_once.ts"),
        "--version",
    ]
    timings: dict[str, float] = {}
    for name, timeout_seconds in (("cold_seconds", 120), ("warm_seconds", 15)):
        started = time.monotonic()
        smoke = run(
            smoke_command,
            env=smoke_env,
            timeout_seconds=timeout_seconds,
        )
        timings[name] = round(time.monotonic() - started, 3)
        if smoke != UPSTREAM_TAG:
            raise ValueError(f"relocated cached-only smoke mismatch: {smoke!r}")

    output.mkdir(parents=True, exist_ok=True)
    provider_zip = output / f"brainicism-pot-provider-{platform}-{provider_revision(platform)}.zip"
    plugin_zip = output / f"brainicism-pot-plugin-{REVISION}.zip"
    deterministic_zip(provider, provider_zip)
    deterministic_zip(plugin, plugin_zip)
    return (
        [
            artifact_record("pot-provider", provider_zip),
            artifact_record("pot-plugin", plugin_zip),
        ],
        {**timings, "native_arch": native_canvas},
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--deno", type=Path, required=True)
    parser.add_argument("--source-checkout", type=Path)
    parser.add_argument("--work-dir", type=Path)
    parser.add_argument(
        "--platform",
        choices=sorted(PLATFORMS),
        default="windows-x64",
        help="target platform; the --deno binary must be that platform's build",
    )
    args = parser.parse_args()

    temporary = None
    if args.work_dir is None:
        temporary = tempfile.TemporaryDirectory(prefix="save4k-brainicism-build-")
        work = Path(temporary.name).resolve()
    else:
        work = args.work_dir.resolve()
        if work.exists():
            raise ValueError(f"work directory already exists: {work}")
        work.mkdir(parents=True)

    try:
        checkout = prepare_checkout(work, args.source_checkout)
        deno_path = args.deno.resolve()
        deno_version_output = run([str(deno_path), "--version"])
        deno_first_line = deno_version_output.splitlines()[0]
        deno_version = deno_first_line.split()[1]
        expected_triple = PLATFORMS[args.platform]
        if expected_triple not in deno_first_line:
            raise ValueError(
                f"--deno is not a {args.platform} build ({expected_triple}): "
                f"{deno_first_line}"
            )
        components, relocation_smoke = build(
            checkout, work, args.output_dir.resolve(), deno_path, args.platform
        )
        metadata = {
            "built_with_deno": deno_version,
            "components": components,
            "packaging_revision": PROVIDER_PACKAGING_REVISIONS[args.platform],
            "platform": args.platform,
            "relocation_smoke": relocation_smoke,
            "revision": provider_revision(args.platform),
            "schema_version": 1,
            "upstream_commit": UPSTREAM_COMMIT,
        }
        metadata_path = (
            args.output_dir.resolve()
            / f"brainicism-pot-{args.platform}-{provider_revision(args.platform)}.json"
        )
        metadata_path.write_text(
            json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(metadata_path.read_text(encoding="utf-8"), end="")
    finally:
        if temporary is not None:
            temporary.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
