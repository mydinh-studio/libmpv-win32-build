# libmpv for Save4k on Windows

This repository builds the `libmpv-2.dll` that the Save4k app (through
media_kit) uses on Windows. It is a copy of
[shinchiro/mpv-winbuild-cmake](https://github.com/shinchiro/mpv-winbuild-cmake)
with its full history, plus the changes below. All credit for the build system
goes to its authors.

## Why

media_kit's own Windows build (`media-kit/libmpv-win32-video-build`,
2023-09-24, archived) turns off most FFmpeg decoders and demuxers. Files such
as ProRes or DNxHD `.mov`, TrueHD audio, MXF, RealMedia, Cinepak, AMR, CAF and
W64 open to a black picture or no sound. This build keeps every FFmpeg decoder
and demuxer, the same way the macOS app now uses libmpv's "video-full" flavor.

## What differs from upstream

- **License: LGPL v3, no GPL part.** FFmpeg is configured with
  `--disable-gpl --disable-nonfree --enable-version3`; mpv with `-Dgpl=false`.
  GPL libraries are removed: x264, x265, rubberband, dvdnav/dvdread,
  davs2, avisynth, zvbi, and libarchive (it pulled in GPL lzo).
  subrandr (needs a nightly Rust toolchain) and VapourSynth input are off.
- **Pinned versions:** mpv v0.42.0 (`b0841e8c4d`), FFmpeg n9.1 (`74e4393595`).
  Other libraries are built from the revision current at build time;
  `SOURCES.txt` in each release records every exact revision.
- **One workflow, x86_64 only:** `.github/workflows/build.yml` builds with
  the gcc toolchain, checks the FFmpeg license string and the decoder and
  demuxer symbols, then plays test files with the built `libmpv-2.dll` on a
  Windows runner (`scripts/save4k/verify_libmpv.py`) before any release.

## Using a release

The release asset `mpv-dev-x86_64-*.7z` has the layout media_kit expects
(`libmpv-2.dll`, `libmpv.dll.a`, `include/mpv/*.h`). Save4k pins its URL and
MD5 in `third_party/media_kit_libs_windows_video/windows/CMakeLists.txt`.
The DLL is unsigned here; the Save4k Windows release pipeline signs it.

mpv is built without libcurl (`-Dlibcurl=disabled`): mpv 0.42 only uses it
for an optional extra network stream, FFmpeg already reads http/https with
OpenSSL, and the curl chain (ngtcp2, nghttp2/3, libssh, c-ares) tracks
upstream main branches and broke the build (ngtcp2 main requires an OpenSSL
QUIC API).

## LGPL source offer

This repository and the revisions in each release's `SOURCES.txt` are the
complete corresponding source of the published binaries.

## macOS (`darwin/`)

`darwin/` is [media-kit/libmpv-darwin-build](https://github.com/media-kit/libmpv-darwin-build)
at v0.6.0 (MIT for its default and full flavors), the build behind
media_kit_libs_macos_video 1.1.4. Same mpv 0.36.0, FFmpeg 6.0 and dav1d 1.2.1;
Save4k ships its "video-full" flavor. Changes:

- dav1d is built with its assembly on (`-Denable_asm=true`): NEON on Apple
  silicon, SSE/AVX2 on Intel. Upstream turned it off, so AV1 was decoded by
  plain C code on every Mac.
- FFmpeg keeps its x86 assembly and run-time CPU detection (upstream passed
  `--disable-x86asm --disable-runtime-cpudetect`), so VP9, HEVC and H.264
  software decoding on Intel Macs use SSE/AVX2.
- Build fixes for current Xcode: `-Wno-error=int-conversion` and two other
  clang 15+ default errors in the macOS cross files, and libpng 1.6.40's
  `<fp.h>` include removed inside freetype's subproject.
- Tools pinned as upstream recorded them: meson 1.2.1, cmake 3.27.4.

`.github/workflows/darwin.yml` builds the universal xcframeworks, plays the
same test formats and measures 4K AV1/VP9 CPU time against media-kit's
published v0.6.0 on both Apple silicon and Intel runners before a release.
