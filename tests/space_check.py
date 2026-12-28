"""CLI checks for the advisory output-volume space preflight."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile


def run(exe, args):
    return subprocess.run([str(exe)] + args, capture_output=True, timeout=30)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--exe', type=Path, required=True)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()

    help_result = run(args.exe, ['--help', '--lang', 'zh'])
    assert help_result.returncode == 0, help_result.stderr.decode('utf-8', 'replace')
    assert b'--space-check warn|strict|off' in help_result.stdout, 'Help omits space check option'

    with tempfile.TemporaryDirectory(prefix='evihcra-space-') as tmp:
        root = Path(tmp).resolve()
        source = root / 'source.bin'
        source.write_bytes(b'payload' * 16)
        checks = []
        for mode in ('warn', 'strict', 'off'):
            output = root / ('plan-' + mode + '.zip')
            result = run(args.exe, ['plan', str(source), '-o', str(output),
                                    '--json', '--space-check', mode])
            assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
            value = json.loads(result.stdout.decode('utf-8'))
            assert 'space_check' in value, 'plan JSON lacks space_check'
            space = value['space_check']
            assert space['mode'] == mode, space
            assert space['status'] in ('off', 'unknown', 'sufficient', 'insufficient'), space
            assert space['required_bytes'] == value['archive_bytes'], space
            assert 'warnings' in value and isinstance(value['warnings'], list)
            checks.append({'mode': mode, 'status': space['status']})

        create_out = root / 'created.zip'
        result = run(args.exe, ['create', str(source), '-o', str(create_out),
                                '--json', '--space-check', 'strict'])
        assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
        assert json.loads(result.stdout.decode('utf-8'))['ok'] is True
        assert create_out.exists(), 'Strict mode with sufficient space must create output'

        bad = run(args.exe, ['plan', str(source), '-o', str(root / 'bad.zip'),
                             '--json', '--space-check', 'bogus'])
        assert bad.returncode == 2
        assert json.loads(bad.stderr.decode('utf-8'))['error'] == 'argument'
        checks.append({'mode': 'bogus', 'error': 'argument'})

        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps({'status': 'PASS', 'checks': checks},
                                              ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'status': 'PASS', 'checks': len(checks)}))


if __name__ == '__main__':
    main()
