"""verify_macho_min_os.py <sdk_dir> <min_os> <path>...

Checks that every Mach-O file under the given paths (files or folders) can
start on macOS <min_os> on an Intel Mac:

1. x86_64 is among its architectures (checked for that slice).
2. Its minimum macOS (LC_BUILD_VERSION minos / LC_VERSION_MIN_MACOSX) is no
   newer than <min_os>.
3. It loads only system libraries or files inside the bundle
   (@rpath/@loader_path/@executable_path), never Homebrew or a build path.
4. Every strong symbol it imports exists in the <min_os> SDK stubs
   (<sdk_dir>) or is exported by another file of the bundle. A strong import
   the OS lacks stops dyld from starting the program.

Exits non-zero when any rule is broken.
"""
import os
import re
import subprocess
import sys

sdk_dir, min_os, paths = sys.argv[1], sys.argv[2], sys.argv[3:]
failures = []


def run(args):
    return subprocess.run(args, capture_output=True, text=True).stdout


def version(v):
    return tuple(int(x) for x in v.split('.'))


def is_macho(p):
    if not os.path.isfile(p) or os.path.islink(p):
        return False
    with open(p, 'rb') as h:
        magic = h.read(4)
    return magic in (b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe', b'\xca\xfe\xba\xbe',
                     b'\xbe\xba\xfe\xca')


files = []
for p in paths:
    if os.path.isdir(p):
        for root, _, names in os.walk(p):
            files += [os.path.join(root, n) for n in names if is_macho(os.path.join(root, n))]
    elif is_macho(p):
        files.append(p)
if not files:
    sys.exit('no Mach-O files found')

token = re.compile(r'[A-Za-z_$.][\w$.:]*')
exported = set()
for root, _, names in os.walk(sdk_dir):
    for n in names:
        p = os.path.join(root, n)
        if n.endswith('.tbd') and os.path.isfile(p):
            with open(p, errors='replace') as h:
                exported.update(t.lstrip('_') for t in token.findall(h.read()))
if len(exported) < 100000:
    sys.exit(f'SDK stubs look incomplete ({len(exported)} names)')
for f in files:
    for line in run(['nm', '-gU', '-arch', 'x86_64', f]).splitlines():
        parts = line.split()
        if parts:
            exported.add(parts[-1].lstrip('_'))

objc = ('_OBJC_CLASS_$_', '_OBJC_METACLASS_$_', '_OBJC_EHTYPE_$_', '_OBJC_IVAR_$_')
undefined = re.compile(r'\(undefined\) (weak )?external (\S+) \(from ([^)]+)\)')
for f in files:
    name = os.path.relpath(f)
    archs = run(['lipo', '-archs', f]).split()
    if 'x86_64' not in archs:
        failures.append(f'{name}: no x86_64 ({archs})')
        continue
    loads = run(['otool', '-arch', 'x86_64', '-l', f])
    mins = re.findall(r'cmd LC_BUILD_VERSION\n.*?minos (\S+)', loads, re.S)
    mins += re.findall(r'cmd LC_VERSION_MIN_MACOSX\n.*?version (\S+)', loads, re.S)
    if not mins:
        failures.append(f'{name}: no minimum macOS recorded')
    for m in mins:
        if version(m) > version(min_os):
            failures.append(f'{name}: built for macOS {m}')
    for line in run(['otool', '-arch', 'x86_64', '-L', f]).splitlines()[1:]:
        lib = line.strip().split(' (')[0]
        if not lib.startswith(('/usr/lib/', '/System/Library/', '@rpath/',
                               '@loader_path/', '@executable_path/')):
            failures.append(f'{name}: links {lib}')
    strong = 0
    for line in run(['nm', '-m', '-u', '-arch', 'x86_64', f]).splitlines():
        m = undefined.search(line)
        if not m or m.group(1):
            continue
        strong += 1
        sym = m.group(2)
        for p in objc:
            if sym.startswith(p):
                sym = sym[len(p):]
        if sym.lstrip('_') not in exported:
            failures.append(f'{name}: needs {m.group(2)} from {m.group(3)}')
    print(f'{name}: {archs} minos {mins}, {strong} strong imports')

print(f'{len(files)} Mach-O file(s) checked')
for problem in failures:
    print('FAIL', problem)
if failures:
    sys.exit(1)
print(f'all start on macOS {min_os}')
