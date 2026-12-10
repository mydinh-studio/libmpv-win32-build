"""Checks a macOS libmpv build against media_kit's published one.

1. Every test file plays with the new build (video frames and audio).
2. AV1 (and VP9 on Intel) 4K software decoding needs clearly less CPU time
   than with the published build, which turns the SIMD code off.

Usage: python -I verify_libmpv_macos.py <new frameworks dir> <old frameworks dir> <media dir>
Run it with the interpreter of the architecture to test (arch -x86_64 ...).
"""
import ctypes
import os
import platform
import resource
import subprocess
import sys
import time

PLAY = {
    'prores.mov': ('prores', 'pcm_s16le'),
    'dnxhd.mov': ('dnxhd', 'pcm_s16le'),
    'truehd.mkv': ('mpeg4', 'truehd'),
    'mxf.mxf': ('mpeg2video', 'pcm_s16le'),
    'real.rm': ('rv20', 'ra_144'),
    'cinepak.avi': ('cinepak', None),
    'alac.caf': (None, 'alac'),
    'pcm.w64': (None, 'pcm_s16le'),
}
DEPS = ['Avutil', 'Swresample', 'Swscale', 'Dav1d', 'Xml2', 'Mbedcrypto',
        'Mbedx509', 'Mbedtls', 'Avcodec', 'Avformat', 'Avfilter', 'Png16',
        'Freetype', 'Fribidi', 'Harfbuzz', 'Uchardet', 'Ass']


def load(frameworks):
    left = list(DEPS)
    for _ in range(len(DEPS)):
        for name in list(left):
            try:
                ctypes.CDLL(f'{frameworks}/{name}.framework/{name}', mode=ctypes.RTLD_GLOBAL)
                left.remove(name)
            except OSError:
                pass
    mpv = ctypes.CDLL(f'{frameworks}/Mpv.framework/Mpv')
    mpv.mpv_create.restype = ctypes.c_void_p
    mpv.mpv_set_option_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    mpv.mpv_initialize.argtypes = [ctypes.c_void_p]
    mpv.mpv_command.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]
    mpv.mpv_get_property_string.restype = ctypes.c_void_p
    mpv.mpv_get_property_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    mpv.mpv_free.argtypes = [ctypes.c_void_p]
    mpv.mpv_terminate_destroy.argtypes = [ctypes.c_void_p]
    return mpv


def run(mpv, path, options, until_eof):
    def prop(name):
        p = mpv.mpv_get_property_string(h, name.encode())
        if not p:
            return None
        s = ctypes.cast(p, ctypes.c_char_p).value.decode()
        mpv.mpv_free(p)
        return s

    h = mpv.mpv_create()
    for k, v in options:
        mpv.mpv_set_option_string(h, k.encode(), v.encode())
    mpv.mpv_initialize(h)
    c0 = resource.getrusage(resource.RUSAGE_SELF)
    t0 = time.time()
    mpv.mpv_command(h, (ctypes.c_char_p * 3)(b'loadfile', path.encode(), None))
    while True:
        time.sleep(0.05)
        if until_eof and prop('eof-reached') == 'yes':
            break
        if not until_eof and time.time() - t0 > 2.0:
            break
        if time.time() - t0 > 300:
            break
    c1 = resource.getrusage(resource.RUSAGE_SELF)
    out = {
        'video': prop('current-tracks/video/codec'),
        'audio': prop('current-tracks/audio/codec'),
        'frames': int(prop('estimated-frame-number') or 0),
        'afmt': prop('audio-params/format'),
        'pos': float(prop('time-pos') or 0),
        'cpu': (c1.ru_utime - c0.ru_utime) + (c1.ru_stime - c0.ru_stime),
        'wall': time.time() - t0,
    }
    mpv.mpv_terminate_destroy(h)
    return out


def main():
    new_dir, old_dir, media = sys.argv[1:4]
    mode = sys.argv[4] if len(sys.argv) > 4 else 'both'
    arch = platform.machine()
    failed = []
    if mode in ('play', 'both'):
        mpv = load(new_dir)
        for name, (want_v, want_a) in PLAY.items():
            r = run(mpv, os.path.join(media, name),
                    [('vo', 'null'), ('ao', 'null'), ('terminal', 'no'), ('keep-open', 'yes')], False)
            print(f'[{arch}] {name:12} {r}')
            ok = (r['video'] == want_v and r['audio'] == want_a and r['pos'] > 0
                  and (want_v is None or r['frames'] > 0)
                  and (want_a is None or r['afmt'] is not None))
            if not ok:
                failed.append(name)
    if mode in ('bench', 'both'):
        # One process per build: both builds export the same symbols.
        here = os.path.abspath(__file__)
        res = {}
        for label, d in (('old', old_dir), ('new', new_dir)):
            out = subprocess.run([sys.executable, '-I', here, d, d, media, 'bench-one'],
                                 check=True, capture_output=True, text=True).stdout
            print(out, end='')
            res[label] = {l.split()[1]: float(l.split()[2]) for l in out.splitlines() if l.startswith('cpu ')}
        files = ['av1_4k.mkv'] + (['vp9_4k.webm'] if arch == 'x86_64' else [])
        for f in files:
            old, new = res['old'][f], res['new'][f]
            print(f'[{arch}] {f}: cpu old={old:.2f}s new={new:.2f}s ({new / old:.0%})')
            if new > old * 0.8:
                failed.append(f'{f} not faster')
    if mode == 'bench-one':
        mpv = load(new_dir)
        for f in ('av1_4k.mkv', 'vp9_4k.webm'):
            r = run(mpv, os.path.join(media, f),
                    [('vo', 'null'), ('ao', 'null'), ('hwdec', 'no'), ('untimed', 'yes'),
                     ('audio', 'no'), ('terminal', 'no'), ('keep-open', 'yes')], True)
            print(f'cpu {f} {r["cpu"]:.3f} frames={r["frames"]} wall={r["wall"]:.2f}s dir={new_dir}')
        return
    if failed:
        print('FAILED:', failed)
        sys.exit(1)
    print(f'[{arch}] all checks passed')


main()
