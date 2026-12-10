"""Fails unless a Windows DLL imports only DLLs every Windows 10 x64 has.

A DLL that imports something a driver or a runtime installs (vulkan-1.dll,
nvcuda.dll, VCRUNTIME140.dll ...) does not load at all on a machine without
it, and the Save4k app cannot start its player. Run 48523926775 shipped a
libmpv-2.dll importing vulkan-1.dll; the Windows runner has a Vulkan driver,
so playing files there did not catch it.

Usage: python -I check_pe_imports.py <dll>
"""
import struct
import sys

# Present on every Windows 10 x64 install (System32), including VMs and the
# Basic Display driver. api-ms-win-* API sets resolve on Windows 10 too.
SYSTEM = {
    'advapi32.dll', 'avicap32.dll', 'avrt.dll', 'bcrypt.dll', 'cfgmgr32.dll',
    'comctl32.dll', 'comdlg32.dll', 'crypt32.dll', 'd2d1.dll', 'd3d11.dll',
    'd3d9.dll', 'd3dcompiler_47.dll', 'dbghelp.dll', 'dwmapi.dll',
    'dwrite.dll', 'dxgi.dll', 'gdi32.dll', 'hid.dll', 'imm32.dll',
    'iphlpapi.dll', 'kernel32.dll', 'mf.dll', 'mfplat.dll', 'msvcrt.dll',
    'ncrypt.dll', 'ntdll.dll', 'ole32.dll', 'oleaut32.dll', 'opengl32.dll',
    'powrprof.dll', 'psapi.dll', 'secur32.dll', 'setupapi.dll', 'shcore.dll',
    'shell32.dll', 'shlwapi.dll', 'user32.dll', 'userenv.dll', 'uxtheme.dll',
    'version.dll', 'winmm.dll', 'ws2_32.dll', 'wsock32.dll',
}


def imports(path):
    d = open(path, 'rb').read()
    pe = struct.unpack_from('<I', d, 0x3c)[0]
    count = struct.unpack_from('<H', d, pe + 6)[0]
    opt_size = struct.unpack_from('<H', d, pe + 20)[0]
    opt = pe + 24
    magic = struct.unpack_from('<H', d, opt)[0]
    dirs = opt + (112 if magic == 0x20b else 96)
    sections = []
    for i in range(count):
        o = opt + opt_size + 40 * i
        vsize, va, rsize, rptr = struct.unpack_from('<IIII', d, o + 8)
        sections.append((va, max(vsize, rsize), rptr))

    def off(rva):
        for va, size, ptr in sections:
            if va <= rva < va + size:
                return rva - va + ptr
        raise ValueError(hex(rva))

    def name_at(o):
        return d[o:d.index(b'\0', o)].decode()

    names = []
    # (data directory index, descriptor size, offset of the name RVA)
    for index, size, name_field in ((1, 20, 12), (13, 32, 4)):
        rva = struct.unpack_from('<I', d, dirs + 8 * index)[0]
        if not rva:
            continue
        o = off(rva)
        while True:
            name_rva = struct.unpack_from('<I', d, o + name_field)[0]
            if not name_rva:
                break
            names.append(name_at(off(name_rva)))
            o += size
    return names


found = imports(sys.argv[1])
bad = [n for n in found
       if n.lower() not in SYSTEM and not n.lower().startswith('api-ms-win-')]
print('imports:', ', '.join(sorted(found, key=str.lower)))
if bad:
    print('::error::imports DLLs a Windows machine may lack:', ', '.join(bad))
    sys.exit(1)
print('only system DLLs')
