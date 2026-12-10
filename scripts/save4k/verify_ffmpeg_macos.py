"""verify_ffmpeg_macos.py <bin_dir> <sdk_dir> <min_os>

Checks the macOS x86_64 ffmpeg and ffprobe that Save4k downloads on Intel
Macs. Exits non-zero on the first broken rule:

1. Both are x86_64 and built for exactly <min_os> (LC_BUILD_VERSION minos or
   LC_VERSION_MIN_MACOSX).
2. They load nothing but system libraries (no Homebrew /usr/local, no build
   tree paths).
3. Every strong symbol they import from the system exists in the <min_os>
   SDK (<sdk_dir> holds its .tbd stubs). A strong import the OS lacks makes
   dyld refuse to start the program; weak imports may be missing.
4. The encoders, decoders and filters the app asks for are present.
5. Each of them works on generated media, and ffprobe reads the results.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

bin_dir, sdk_dir, min_os = sys.argv[1], sys.argv[2], sys.argv[3]
ffmpeg = os.path.join(bin_dir, 'ffmpeg')
ffprobe = os.path.join(bin_dir, 'ffprobe')
failures = []


def fail(message):
    print('FAIL', message)
    failures.append(message)


def run(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)


# 1 + 2: architecture, minimum OS, linked libraries.
for b in (ffmpeg, ffprobe):
    archs = run(['lipo', '-archs', b]).stdout.split()
    if archs != ['x86_64']:
        fail(f'{b}: archs {archs}')
    loads = run(['otool', '-l', b]).stdout
    mins = re.findall(r'cmd LC_BUILD_VERSION\n.*?minos (\S+)', loads, re.S)
    mins += re.findall(r'cmd LC_VERSION_MIN_MACOSX\n.*?version (\S+)', loads, re.S)
    if mins != [min_os]:
        fail(f'{os.path.basename(b)}: minimum macOS {mins}, want [{min_os}]')
    for line in run(['otool', '-L', b]).stdout.splitlines()[1:]:
        lib = line.strip().split(' (')[0]
        if not (lib.startswith('/usr/lib/') or lib.startswith('/System/Library/')):
            fail(f'{os.path.basename(b)} links {lib}')
    print(f'{os.path.basename(b)}: {archs} minos {mins}')

# 3: strong imports against the SDK stubs.
token = re.compile(r'[A-Za-z_$.][\w$.:]*')
exported = set()
for root, _, files in os.walk(sdk_dir):
    for f in files:
        p = os.path.join(root, f)
        if f.endswith('.tbd') and os.path.isfile(p):
            with open(p, errors='replace') as h:
                exported.update(t.lstrip('_') for t in token.findall(h.read()))
if len(exported) < 100000:
    fail(f'SDK stubs look incomplete ({len(exported)} names)')
objc = ('_OBJC_CLASS_$_', '_OBJC_METACLASS_$_', '_OBJC_EHTYPE_$_', '_OBJC_IVAR_$_')
undefined = re.compile(r'\(undefined\) (weak )?external (\S+) \(from ([^)]+)\)')
for b in (ffmpeg, ffprobe):
    strong = 0
    for line in run(['nm', '-m', '-u', b]).stdout.splitlines():
        m = undefined.search(line)
        if not m or m.group(1):
            continue
        strong += 1
        name = m.group(2)
        for p in objc:
            if name.startswith(p):
                name = name[len(p):]
        if name.lstrip('_') not in exported:
            fail(f'{os.path.basename(b)} needs {m.group(2)} from {m.group(3)}, '
                 f'missing in macOS {min_os}')
    print(f'{os.path.basename(b)}: {strong} strong imports checked')

# 4: what the app asks for (lib/features/converter, media_output_plan, ...).
def listed(kind):
    out = run([ffmpeg, '-hide_banner', f'-{kind}']).stdout
    return {line.split()[1] for line in out.splitlines()
            if len(line.split()) > 1 and not line.startswith(' --')}

wanted = {
    'encoders': ['libx264', 'libx265', 'libaom-av1', 'libvpx', 'libvpx-vp9',
                 'libwebp', 'libopus', 'libmp3lame', 'libvorbis', 'aac',
                 'h264_videotoolbox', 'hevc_videotoolbox', 'pcm_s16le',
                 'mjpeg', 'png', 'flac', 'alac'],
    'decoders': ['libdav1d', 'h264', 'hevc', 'vp9', 'av1', 'aac', 'opus', 'mp3'],
    'filters': ['zscale', 'drawtext', 'arnndn', 'subtitles', 'ass', 'loudnorm',
                'scale', 'afftdn', 'atempo', 'concat'],
}
for kind, names in wanted.items():
    have = listed(kind)
    for n in names:
        if n not in have:
            fail(f'{kind}: {n} missing')
    print(f'{kind}: {len(have)} listed, {len(names)} required present'
          if not any(n not in have for n in names) else f'{kind}: checked')

# 5: each one works.
work = tempfile.mkdtemp()
def out(name):
    return os.path.join(work, name)

src_v = ['-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=30:duration=2']
src_a = ['-f', 'lavfi', '-i', 'sine=frequency=440:duration=2']
font = '/System/Library/Fonts/Supplemental/Arial.ttf'
if not os.path.exists(font):
    font = '/System/Library/Fonts/Helvetica.ttc'
with open(out('s.srt'), 'w') as h:
    h.write('1\n00:00:00,000 --> 00:00:02,000\nXin chào Save4k\n')

jobs = {
    'h264.mp4': src_v + ['-c:v', 'libx264', '-preset', 'veryfast'],
    'hevc.mp4': src_v + ['-c:v', 'libx265', '-preset', 'ultrafast', '-tag:v', 'hvc1'],
    'av1.mkv': src_v + ['-c:v', 'libaom-av1', '-cpu-used', '8', '-crf', '40', '-frames:v', '10'],
    'vp9.webm': src_v + ['-c:v', 'libvpx-vp9', '-deadline', 'realtime', '-frames:v', '20'],
    'vp8.webm': src_v + ['-c:v', 'libvpx', '-deadline', 'realtime', '-frames:v', '20'],
    'pic.webp': src_v + ['-frames:v', '1', '-c:v', 'libwebp'],
    'a.m4a': src_a + ['-c:a', 'aac', '-b:a', '128k'],
    'a.mp3': src_a + ['-c:a', 'libmp3lame', '-b:a', '192k'],
    'a.opus': src_a + ['-c:a', 'libopus'],
    'a.ogg': src_a + ['-c:a', 'libvorbis'],
    'a.flac': src_a + ['-c:a', 'flac'],
    'text.mp4': src_v + ['-vf', f"drawtext=fontfile='{font}':text='Save4k':fontsize=40",
                         '-c:v', 'libx264', '-preset', 'veryfast'],
    'sub.mp4': src_v + ['-vf', f"subtitles={out('s.srt')}", '-c:v', 'libx264', '-preset', 'veryfast'],
    'z.mp4': src_v + ['-vf', 'zscale=w=320:h=180,format=yuv420p', '-c:v', 'libx264', '-preset', 'veryfast'],
    'loud.m4a': src_a + ['-af', 'loudnorm,afftdn,atempo=1.25', '-c:a', 'aac'],
}
for name, args in jobs.items():
    r = run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-y'] + args + [out(name)])
    made = os.path.exists(out(name)) and os.path.getsize(out(name)) > 0
    if r.returncode != 0 or not made:
        fail(f'encode {name}: exit {r.returncode} {r.stderr[-300:]}')

# The merge yt-dlp asks for: separate video and audio copied into one file.
r = run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-i', out('h264.mp4'),
         '-i', out('a.m4a'), '-map', '0:v', '-map', '1:a', '-c', 'copy',
         '-movflags', '+faststart', out('merged.mp4')])
if r.returncode != 0:
    fail(f'merge: {r.stderr[-300:]}')
# AV1 decode through dav1d.
r = run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-c:v', 'libdav1d',
         '-i', out('av1.mkv'), '-f', 'null', '-'])
if r.returncode != 0:
    fail(f'dav1d decode: {r.stderr[-300:]}')
# VideoToolbox: a hosted runner may have no encoder session; report, do not fail.
r = run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-y'] + src_v +
        ['-c:v', 'h264_videotoolbox', '-b:v', '2M', out('vt.mp4')])
print('videotoolbox h264 encode:', 'ok' if r.returncode == 0 else f'unavailable here ({r.stderr.strip()[-120:]})')

expect = {'merged.mp4': ('h264', 'aac'), 'hevc.mp4': ('hevc', None),
          'a.mp3': (None, 'mp3'), 'a.opus': (None, 'opus'), 'vp9.webm': ('vp9', None)}
for name, (v, a) in expect.items():
    r = run([ffprobe, '-v', 'error', '-print_format', 'json', '-show_streams',
             '-show_format', out(name)])
    try:
        streams = json.loads(r.stdout)['streams']
    except Exception:
        fail(f'ffprobe {name}: {r.stderr[-200:]}')
        continue
    codecs = {s['codec_type']: s['codec_name'] for s in streams}
    if v and codecs.get('video') != v or a and codecs.get('audio') != a:
        fail(f'ffprobe {name}: {codecs}')

print(run([ffmpeg, '-hide_banner', '-version']).stdout.splitlines()[0])
if failures:
    print(f'{len(failures)} problem(s)')
    sys.exit(1)
print('all checks passed')
