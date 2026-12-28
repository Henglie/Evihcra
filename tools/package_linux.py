"""Package and verify the static Linux CLI using the common distribution manifest."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from distribution import digest, package_export, user_inventory


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--exe', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if sys.platform != 'linux':
        parser.error('Run on Linux to verify the actual packaged executable')
    root = Path(__file__).resolve().parents[1]
    exe = args.exe.resolve()
    version = (root / 'VERSION').read_text(encoding='utf-8').strip()
    if not exe.is_file():
        parser.error('Missing executable')
    headers = subprocess.check_output(['readelf', '-l', str(exe)], text=True)
    if 'INTERP' in headers:
        raise ValueError('Linux release executable must be statically linked')
    manifest = json.loads((root / 'distribution/manifest.json').read_text(encoding='utf-8'))
    inventory = user_inventory(root, manifest)
    target = 'linux-x64-cli'
    binary = root / manifest['user_package']['targets'][target][0]['source']
    if binary.resolve() != exe:
        raise ValueError('Executable must match the distribution manifest source')
    packages = package_export(root, manifest, {target: inventory[target]},
                              args.output, version, exe, 10 * 1024 * 1024)
    package = packages[0]
    archive = Path(package['archive'])
    with tempfile.TemporaryDirectory(prefix='evihcra-linux-verify-') as temporary:
        work = Path(temporary)
        with tarfile.open(archive, 'r:xz') as bundle:
            bundle.extractall(work, filter='data')
        stage = work / Path(package['stage']).name
        packaged = stage / 'evihcra-cli'
        if digest(packaged) != digest(exe) or not packaged.stat().st_mode & 0o111:
            raise ValueError('Packaged executable or permissions differ')
        actual_version = subprocess.check_output([str(packaged), '--version'], text=True).strip()
        if actual_version != version:
            raise ValueError('Packaged CLI version differs')
        for row in (stage / 'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines():
            checksum, name = row.split('  ', 1)
            if digest(stage / name) != checksum:
                raise ValueError('Extracted file checksum differs: ' + name)
        for test in ('interop', 'localization', 'regression_011'):
            command = [sys.executable, str(root / 'tests' / (test + '.py')),
                       '--exe', str(packaged), '--report', str(args.output / (test + '.json'))]
            if test == 'interop':
                seven = shutil.which('7zz') or shutil.which('7z')
                if not seven:
                    raise ValueError('7-Zip is required for independent interoperability checks')
                command += ['--sevenzip', seven]
            subprocess.run(command, check=True)
    result = {'status': 'PASS', 'packages': packages, 'version': version,
              'packaged_runtime': True, 'static_elf': True, 'exe_sha256': digest(exe)}
    (args.output / 'packages.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': 'PASS', 'archive': archive.name, 'bytes': archive.stat().st_size}))


if __name__ == '__main__':
    main()
