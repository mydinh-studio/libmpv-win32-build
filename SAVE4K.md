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

## LGPL source offer

This repository and the revisions in each release's `SOURCES.txt` are the
complete corresponding source of the published binaries.
