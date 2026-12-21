"""Download a Blender release for CI, check its SHA-256, unpack it, and set BLENDER for later steps.

    python .github/scripts/get_blender.py 5.3.1 ~/blender

Works on the Linux (x64), macOS (arm64) and Windows (x64) runners. Standard library only.
"""

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

BASE = 'https://download.blender.org/release'


def fetch(url, dest):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=120) as r, open(dest, 'wb') as fh:
                shutil.copyfileobj(r, fh, 1 << 20)
            return
        except OSError as e:
            print(f'download failed ({e}), retrying', flush=True)
    raise SystemExit(f'could not download {url}')


def main():
    version, dest = sys.argv[1], os.path.abspath(os.path.expanduser(sys.argv[2]))
    series = '.'.join(version.split('.')[:2])
    system = platform.system()
    kind = {'Linux': 'linux-x64.tar.xz', 'Darwin': 'macos-arm64.dmg', 'Windows': 'windows-x64.zip'}[system]
    name = f'blender-{version}-{kind}'
    folder = f'{BASE}/Blender{series}'

    exe = executable(dest, system)
    if not os.path.isfile(exe):            # not restored from the cache
        os.makedirs(dest, exist_ok=True)
        archive = os.path.join(dest, name)
        fetch(f'{folder}/{name}', archive)
        sums = urllib.request.urlopen(f'{folder}/blender-{version}.sha256', timeout=60).read().decode()
        want = next((line.split()[0] for line in sums.splitlines() if line.strip().endswith(name)), None)
        h = hashlib.sha256()
        with open(archive, 'rb') as fh:
            for block in iter(lambda: fh.read(1 << 20), b''):
                h.update(block)
        if not want or h.hexdigest() != want:
            raise SystemExit(f'checksum mismatch for {name}')
        unpack(archive, dest, system)
        os.remove(archive)
    if not os.path.isfile(exe):
        raise SystemExit(f'Blender not found at {exe} after unpacking')
    print(f'Blender at {exe}')
    with open(os.environ.get('GITHUB_ENV', os.devnull), 'a', encoding='utf-8') as fh:
        fh.write(f'BLENDER={exe}\n')


def executable(dest, system):
    if system == 'Darwin':
        return os.path.join(dest, 'Blender.app', 'Contents', 'MacOS', 'Blender')
    return os.path.join(dest, 'blender.exe' if system == 'Windows' else 'blender')


def unpack(archive, dest, system):
    """Put the release's files straight into dest (no version-named folder in between)."""
    if system == 'Darwin':
        mount = os.path.join(dest, 'mnt')
        subprocess.run(['hdiutil', 'attach', '-nobrowse', '-readonly', '-mountpoint', mount, archive], check=True)
        try:
            subprocess.run(['cp', '-R', os.path.join(mount, 'Blender.app'), dest], check=True)
        finally:
            subprocess.run(['hdiutil', 'detach', mount], check=False)
        return
    tmp = os.path.join(dest, 'unpack')
    if system == 'Windows':
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
    else:
        with tarfile.open(archive) as t:
            t.extractall(tmp, filter='tar') if hasattr(tarfile, 'tar_filter') else t.extractall(tmp)
    (top,) = os.listdir(tmp)
    for item in os.listdir(os.path.join(tmp, top)):
        shutil.move(os.path.join(tmp, top, item), os.path.join(dest, item))
    shutil.rmtree(tmp)


if __name__ == '__main__':
    main()
