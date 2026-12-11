"""bundle_macos_dylibs.py <module> <prefix_lib_dir>

Makes a Node-API module self-contained, the way node-canvas's prebuilt
binaries ship: every library it loads from <prefix_lib_dir> (directly or
through another bundled library) is copied next to <module> under the name
it is referenced by, its id and every reference become @loader_path/<name>,
rpaths into the build prefix are dropped, and each file is signed ad hoc
again (install_name_tool invalidates the signature).

Exits non-zero when a library outside the prefix is neither a system
library nor already bundled.
"""
import os
import shutil
import subprocess
import sys

module, prefix_lib = os.path.abspath(sys.argv[1]), os.path.realpath(sys.argv[2])
dest = os.path.dirname(module)


def run(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def deps(path):
    lines = run('otool', '-L', path).splitlines()[1:]
    out = [line.strip().split(' (')[0] for line in lines]
    own_id = run('otool', '-D', path).splitlines()[1:]  # empty for a bundle
    if own_id and out and out[0] == own_id[0].strip():
        out = out[1:]  # a dylib lists its own id first
    return out


def rpaths(path):
    lines = run('otool', '-l', path).splitlines()
    found = []
    for i, line in enumerate(lines):
        if line.strip() == 'cmd LC_RPATH':
            found.append(lines[i + 2].split()[1])
    return found


def resolve(ref, current):
    """The file a load command refers to, or None."""
    if ref.startswith('@rpath/'):
        rest = ref[len('@rpath/'):]
        candidates = [rp.replace('@loader_path', os.path.dirname(current))
                      for rp in rpaths(current)] + [prefix_lib]
        for directory in candidates:
            path = os.path.join(directory, rest)
            if os.path.exists(path):
                return path
        return None
    if ref.startswith('@loader_path/'):
        return os.path.join(os.path.dirname(current), ref[len('@loader_path/'):])
    return ref if os.path.exists(ref) else None


def in_prefix(path):
    return path is not None and os.path.realpath(path).startswith(prefix_lib + os.sep)


queue, bundled = [module], {}
while queue:
    current = queue.pop()
    for ref in deps(current):
        if ref.startswith(('/usr/lib/', '/System/Library/')):
            continue
        if ref.startswith('@loader_path/') and os.path.basename(ref) in bundled.values():
            continue
        source = resolve(ref, current)
        if not in_prefix(source):
            sys.exit(f'{current}: loads {ref} ({source}), outside {prefix_lib}')
        name = os.path.basename(ref)
        if ref not in bundled:
            target = os.path.join(dest, name)
            if not os.path.exists(target):
                shutil.copy2(os.path.realpath(source), target)
                os.chmod(target, 0o644)
                queue.append(target)
            bundled[ref] = name

files = [module] + sorted({os.path.join(dest, n) for n in bundled.values()})
for f in files:
    if f != module:
        run('install_name_tool', '-id', '@loader_path/' + os.path.basename(f), f)
    for ref in deps(f):
        if ref in bundled:
            run('install_name_tool', '-change', ref, '@loader_path/' + bundled[ref], f)
    for rp in rpaths(f):
        if rp.startswith('/'):  # a build machine path; nothing lives there
            run('install_name_tool', '-delete_rpath', rp, f)
    run('codesign', '--force', '--sign', '-', f)

for f in files:
    for ref in deps(f):
        if not ref.startswith(('/usr/lib/', '/System/Library/', '@loader_path/')):
            sys.exit(f'{f}: still loads {ref}')
print(f'bundled {len(files) - 1} libraries next to {os.path.basename(module)}:')
for f in files[1:]:
    print('  ' + os.path.basename(f))
