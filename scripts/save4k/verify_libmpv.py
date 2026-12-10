"""Plays every test file with the built libmpv-2.dll (no window, no sound)
and fails unless each one decodes the expected video and audio codecs.

Usage: python -I verify_libmpv.py <path to libmpv-2.dll> <media dir>
"""
import ctypes
import os
import sys
import time

# file -> (video codec or None, audio codec or None)
EXPECTED = {
    'prores.mov': ('prores', 'pcm_s16le'),
    'dnxhd.mov': ('dnxhd', 'pcm_s16le'),
    'truehd.mkv': ('mpeg4', 'truehd'),
    'mxf.mxf': ('mpeg2video', 'pcm_s16le'),
    'real.rm': ('rv20', 'ra_144'),
    'cinepak.avi': ('cinepak', None),
    'alac.caf': (None, 'alac'),
    'pcm.w64': (None, 'pcm_s16le'),
}

dll, media = sys.argv[1], sys.argv[2]
os.add_dll_directory(os.path.dirname(os.path.abspath(dll)))
mpv = ctypes.CDLL(os.path.abspath(dll))
mpv.mpv_create.restype = ctypes.c_void_p
mpv.mpv_set_option_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
mpv.mpv_initialize.argtypes = [ctypes.c_void_p]
mpv.mpv_command.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]
mpv.mpv_get_property_string.restype = ctypes.c_void_p
mpv.mpv_get_property_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
mpv.mpv_free.argtypes = [ctypes.c_void_p]
mpv.mpv_terminate_destroy.argtypes = [ctypes.c_void_p]
mpv.mpv_client_api_version.restype = ctypes.c_ulong
print('client api', hex(mpv.mpv_client_api_version()))


def prop(h, name):
    p = mpv.mpv_get_property_string(h, name.encode())
    if not p:
        return None
    s = ctypes.cast(p, ctypes.c_char_p).value.decode()
    mpv.mpv_free(p)
    return s


failed = []
for name, (want_v, want_a) in EXPECTED.items():
    path = os.path.join(media, name)
    if not os.path.exists(path):
        failed.append(f'{name}: test file was not made')
        continue
    h = mpv.mpv_create()
    for k, v in [('vo', 'null'), ('ao', 'null'), ('terminal', 'no'),
                 ('pause', 'no'), ('keep-open', 'yes')]:
        mpv.mpv_set_option_string(h, k.encode(), v.encode())
    mpv.mpv_initialize(h)
    mpv.mpv_command(h, (ctypes.c_char_p * 3)(b'loadfile', path.encode(), None))
    time.sleep(2.0)
    got_v = prop(h, 'current-tracks/video/codec')
    got_a = prop(h, 'current-tracks/audio/codec')
    frames = prop(h, 'estimated-frame-number')
    afmt = prop(h, 'audio-params/format')
    pos = prop(h, 'time-pos')
    mpv.mpv_terminate_destroy(h)
    line = f'{name:12} video={got_v} frames={frames} audio={got_a} audio-out={afmt} pos={pos}'
    print(line)
    ok = (got_v == want_v and got_a == want_a
          and (want_v is None or (frames or '0') != '0')
          and (want_a is None or afmt is not None)
          and pos is not None and float(pos) > 0)
    if not ok:
        failed.append(line)

if failed:
    print('FAILED:')
    print('\n'.join(failed))
    sys.exit(1)
print('all files played')
