"""Resolve wheel-only CPython 3.12 / Ubuntu 24.04 x86_64 CI requirements.

Use the reviewed pip wheel on the target with Python 3.12. Review changed package versions and hashes
before committing. --check is offline and detects changed inputs or lockfiles;
it does not replace pip's dependency, wheel-compatibility or hash verification.

Native dbt packages use the official wheel URLs and SHA-256 values embedded in
their PyPI source archives, recorded in native-wheels.json. These constraints
avoid executing the packages' download-at-install source build backends.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from email.parser import Parser
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tarfile
import tempfile
import runpy
from types import SimpleNamespace
from urllib.parse import urlsplit
import zipfile

HELPER = Path(__file__).resolve().with_name('offline_wheels.py')
wheels = SimpleNamespace(**runpy.run_path(str(HELPER)))
ROOT = Path(__file__).resolve().parents[2]
LOCKS = ROOT / '.github/requirements'
SCRIPTS = 'skills/data-model-accelerator/scripts/'
# Maintainer-only resolver. Never import from PATH or the checkout.
PIP_VERSION = '26.3.1'
PIP_SHA256 = '5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb'
RESOLVER = {'name': 'pip', 'version': PIP_VERSION, 'wheel_sha256': PIP_SHA256}
PYTHON_VERSION = '3.12'
PLATFORM = 'x86_64-manylinux_2_39'
NATIVE = {'dbt-v2': 'dbt', 'dbt-oss': 'dbt-oss', 'qualification': 'dbt-core-experimental-parser'}
LANES = {
    'bootstrap': ['.github/requirements/bootstrap.in'],
    'development': ['requirements-dev.txt'],
    'qualification': ['requirements-qualification.txt'],
    'hex': [SCRIPTS + 'requirements-hex-e2e.txt'],
    'deployment': [SCRIPTS + 'requirements-deployment.txt'],
    'source-adapters': [SCRIPTS + 'requirements-source-adapters.txt'],
    'lint': [SCRIPTS + 'requirements-lint.txt', SCRIPTS + 'requirements-deployment.txt'],
    'tableau': [SCRIPTS + 'requirements-tableau-e2e.txt'],
    'powerbi': [SCRIPTS + 'requirements-powerbi-e2e.txt'],
    'dbt-v2': [SCRIPTS + 'requirements-dbt-v2.txt'],
    'dbt-oss': [SCRIPTS + 'requirements-dbt-oss.txt'],
    'dbt-metadata': [SCRIPTS + 'requirements-dbt-metadata.txt'],
    'security': ['.github/requirements/security.in'],
    'browser': ['.github/requirements/browser.in'],
    'training': ['docs/training/requirements-build.txt'],
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def input_hashes(lanes=None):
    paths = {Path(__file__).resolve(), HELPER, LOCKS / 'native-wheels.json'}

    def visit(path):
        path = path.resolve()
        path.relative_to(ROOT)
        if path in paths:
            return
        paths.add(path)
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.strip().startswith('-r '):
                visit(path.parent / line.strip()[3:].strip())

    for sources in (LANES if lanes is None else lanes).values():
        for source in sources:
            visit(ROOT / source)
    return {path.relative_to(ROOT).as_posix(): digest(path) for path in sorted(paths)}


def check_development_scope(path):
    """Hold the lean CI environment before install, including transitive changes."""
    optional = {'numpy', 'pandas', 'simplejpeg', 'pypng', 'pypdf', 'pillow', 'python-docx', 'dbt-core'}
    for line in path.read_text(encoding='utf-8').splitlines():
        match = re.match(r'\s*([a-zA-Z0-9._-]+)', line)
        if match and re.sub(r'[-_.]+', '-', match[1]).lower() in optional:
            raise ValueError('Optional package in development lock: ' + match[1])


def check():
    metadata = json.loads((LOCKS / 'lock-metadata.json').read_text(encoding='utf-8'))
    if (metadata.get('schema_version') != 2 or metadata.get('resolver') != RESOLVER
            or metadata.get('python') != PYTHON_VERSION or metadata.get('platform') != PLATFORM):
        raise ValueError('Unexpected CI lock generator or target')
    if metadata['inputs'] != input_hashes():
        raise ValueError('CI dependency inputs changed; regenerate and review lockfiles')
    if set(metadata['locks']) != {name + '.txt' for name in LANES}:
        raise ValueError('CI lockfile inventory differs from the configured environments')
    for name, expected in metadata['locks'].items():
        if digest(LOCKS / name) != expected:
            raise ValueError('CI lockfile changed without regeneration: ' + name)
    check_development_scope(LOCKS / 'development.txt')
    print('Verified all CI lock inputs and generated file digests (offline)')


def native_constraints(packages):
    lines = []
    for package in packages:
        url, checksum = package['wheel_url'], package['wheel_sha256']
        if not re.fullmatch('[0-9a-f]{64}', checksum):
            raise ValueError('Invalid native wheel SHA-256')
        if not url.startswith(('https://public.cdn.getdbt.com/fs/wheels/',
                               'https://github.com/dbt-labs/dbt/releases/download/')):
            raise ValueError('Native wheel must use a reviewed official publisher URL')
        if not url.endswith('-manylinux_2_28_x86_64.whl'):
            raise ValueError('Native wheel is not the selected Linux x86_64 target')
        lines.append(package['name'] + ' @ ' + url + '#sha256=' + checksum)
    return '\n'.join(lines) + '\n'


def verify_native_wheels(directory, packages, target):
    """Verify publisher provenance and wheel identity without executing packages."""

    def fetch(url, checksum, limit):
        if not re.fullmatch('[0-9a-f]{64}', checksum):
            raise ValueError('Invalid publisher SHA-256')
        path = directory / checksum
        if not path.exists() or digest(path) != checksum:
            path.write_bytes(wheels.fetch(url, limit, checksum))
        if digest(path) != checksum:
            raise ValueError('Publisher package SHA-256 mismatch')
        return path

    for package in packages:
        if not package['source_url'].startswith('https://files.pythonhosted.org/packages/'):
            raise ValueError('Native source archive must be published by PyPI')
        source = fetch(package['source_url'], package['source_sha256'], 2 * 1024 * 1024)
        with tarfile.open(source) as archive:
            member = archive.getmember(package['source_manifest'])
            if not member.isfile() or member.size > 100_000:
                raise ValueError('Invalid publisher wheel manifest')
            embedded = json.load(archive.extractfile(member))
        wheel = embedded['wheels'][target]
        if (embedded['name'] != package['name'] or embedded['version'] != package['version']
                or embedded['base_url'].rstrip('/') + '/' + wheel['filename'] != package['wheel_url']
                or wheel['sha256'] != package['wheel_sha256']):
            raise ValueError('Native wheel differs from the pinned publisher archive')
        path = fetch(package['wheel_url'], package['wheel_sha256'], 200 * 1024 * 1024)
        with zipfile.ZipFile(path) as archive:
            members = [item for item in archive.infolist() if item.filename.endswith('.dist-info/METADATA')]
            if len(members) != 1 or members[0].file_size > 1024 * 1024:
                raise ValueError('Invalid native wheel metadata')
            metadata = Parser().parsestr(archive.read(members[0]).decode('utf-8'))
        if (metadata.get_all('Name') is None or len(metadata.get_all('Name')) != 1
                or canonical(metadata['Name']) != canonical(package['name'])
                or metadata.get_all('Version') != [package['version']]):
            raise ValueError('Native wheel metadata differs from the selected distribution/version')
        print('Verified publisher archive, wheel SHA-256 and metadata: ' + package['name'])


def stage_resolver(wheel, temporary):
    """Check the very bytes we run, before any import, even a version check."""
    if not wheel or not wheel.is_file() or wheel.stat().st_size > 8 * 1024 * 1024:
        raise ValueError('Provide the approved local pip wheel with --pip-wheel')
    data = wheel.read_bytes()
    if hashlib.sha256(data).hexdigest() != PIP_SHA256:
        raise ValueError('Unexpected pip wheel SHA-256')
    staged = temporary / 'resolver.whl'
    with staged.open('xb') as stream:
        stream.write(data)
    return staged


def canonical(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def previous_blocks(path):
    if not path.exists():
        return {}
    body = path.read_text(encoding='utf-8').split('\n\n', 1)[-1]
    entries = {}
    for block in re.split(r'(?m)(?=^[a-z0-9][a-z0-9.-]*(?:==| @ ))', body):
        if not block:
            continue
        name = re.split('==| @ ', block, 1)[0]
        if name in entries or not re.fullmatch(r'[a-z0-9][a-z0-9.-]*', name):
            raise ValueError('Unexpected existing lock entry')
        entries[name] = block
    return entries


def render(report, previous, native):
    """Keep reviewed hash sets only when they include the selected wheel."""
    if report['version'] != '1' or report['pip_version'] != PIP_VERSION or not report['install']:
        raise ValueError('Missing or unexpected resolver report')
    blocks = {}
    for item in report['install']:
        metadata = item['metadata']
        name, version = canonical(metadata['name']), metadata['version']
        info = item['download_info']
        url = urlsplit(info['url'])
        sha = info['archive_info']['hashes']['sha256']
        if (not re.fullmatch(r'[a-z0-9][a-z0-9.-]*', name) or name in blocks
                or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.+!-]*', version)
                or not re.fullmatch('[0-9a-f]{64}', sha) or item.get('is_yanked')
                or url.scheme != 'https' or not url.path.endswith('.whl')):
            raise ValueError('Invalid, duplicate or yanked wheel in resolver report')
        if name in native:
            spec = native[name]
            if (version != spec['version'] or sha != spec['wheel_sha256']
                    or info['url'].split('#')[0] != spec['wheel_url']):
                raise ValueError('Native wheel differs from the reviewed publisher artifact')
            pin = name + ' @ ' + spec['wheel_url'] + '#sha256=' + sha
        else:
            if url.netloc != 'files.pythonhosted.org' or item['is_direct']:
                raise ValueError('Unexpected wheel origin')
            pin = name + '==' + version
        block = previous.get(name, '')
        if block.startswith(pin + ' '):
            if '--hash=sha256:' + sha not in block.split():
                raise ValueError('Selected wheel absent from the reviewed hashes: ' + name)
        else:
            block = pin + ' \\\n    --hash=sha256:' + sha + '\n'
        blocks[name] = block
    return ''.join(blocks[name] for name in sorted(blocks))


def restore_origin(item, staged):
    # Only a local file with the exact reviewed bytes can recover a publisher URL.
    info = item['download_info']
    entry = staged.get(info['url'])
    if (not entry or entry[0] != canonical(item['metadata']['name'])
            or info['archive_info']['hashes']['sha256'] != entry[2] or item['is_direct']):
        raise ValueError('Resolver selected an unexpected wheel')
    info['url'] = entry[1]


def resolve(wheel, directory, sources, previous, native=None, verified=None, approved=()):
    # Reject pip options, extra indexes, editable installs and direct references
    # in inputs. Flatten reviewed relative includes before invoking the resolver.
    requirements = []
    direct = {}
    requested = set()

    def visit(path):
        path = path.resolve()
        path.relative_to(ROOT)
        for line in path.read_text(encoding='utf-8').replace('\\\n', ' ').splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if line.startswith('-r '):
                visit(path.parent / line[3:].strip())
                continue
            match = re.fullmatch(r'([a-zA-Z0-9][\w.-]*)(?:\[[\w,.-]+\])?(==|>=)([\w.+!-]+)'
                                 r'(?:\s+--hash=sha256:[0-9a-f]{64})*', line, re.ASCII)
            if not match:
                raise ValueError('Unsupported CI requirement in ' + path.name)
            name = canonical(match[1])
            requested.add(name)
            if match[2] == '==' and direct.setdefault(name, match[3]) != match[3]:
                raise ValueError('Conflicting dependency pins: ' + name)
            requirements.append(line)

    for source in sources:
        visit(ROOT / source)
    pins = {name: (entry.split()[0].split('==')[1], set(re.findall('--hash=sha256:([a-f0-9]{64})', entry)))
            for name, entry in previous.items() if entry.startswith(name + '==')}
    for name, version in direct.items():
        if name not in pins or pins[name][0] != version:
            pins[name] = (version, set(approved))
    if native:
        pins[native['name']] = (native['version'], {native['wheel_sha256']})
    if not requested.issubset(pins):
        raise ValueError('New requirements must have exact reviewed versions')
    staged = wheels.stage(directory / 'wheels', pins, wheels.supported_tags(wheel), verified)
    inputs, limits, output = (directory / name for name in ('inputs.txt', 'limits.txt', 'report.json'))
    inputs.write_text('\n'.join(requirements) + '\n', encoding='utf-8', newline='\n')
    limits.write_text(''.join(f'{name}=={v}\n' for name, (v, _) in pins.items()), encoding='utf-8', newline='\n')
    # Load only the private, verified wheel and the isolated standard library.
    runner = wheels.DENY_NETWORK + "\nimport runpy\nsys.argv.pop(0)\nrunpy.run_path(sys.argv[0], run_name='__main__')"
    command = [sys.executable, '-I', '-S', '-B', '-c', runner, str(wheel / 'pip'),
               '--isolated', '--disable-pip-version-check', '--no-input', '--no-cache-dir',
               'install', '--dry-run', '--ignore-installed', '--only-binary=:all:', '--keyring-provider=disabled',
               '--no-index', '--find-links', str(directory / 'wheels'), '--quiet', '--report', str(output),
               '--constraint', str(limits), '--requirement', str(inputs)]
    subprocess.run(command, cwd=directory, check=True, timeout=600,
                   env={'HOME': str(directory), 'NETRC': os.devnull, 'PIP_CONFIG_FILE': os.devnull,
                        'PATH': os.defpath, 'TMPDIR': str(directory)})
    report = json.loads(output.read_text(encoding='utf-8'))
    resolved = {canonical(row['metadata']['name']): row['metadata']['version'] for row in report['install']}
    if not requested.issubset(resolved) or any(resolved[name] != version for name, version in direct.items()):
        raise ValueError('Resolver omitted or changed a requested package')
    for item in report['install']:
        restore_origin(item, staged)
    return report


def write_metadata(inputs, locks):
    if input_hashes() != inputs or any(digest(LOCKS / name) != value for name, value in locks.items()):
        raise ValueError('CI inputs or locks changed during generation')
    metadata = {'schema_version': 2, 'python': PYTHON_VERSION, 'platform': PLATFORM,
                'resolver': RESOLVER, 'inputs': inputs, 'locks': dict(sorted(locks.items()))}
    (LOCKS / 'lock-metadata.json').write_text(json.dumps(metadata, indent=2) + '\n',
                                            encoding='utf-8', newline='\n')


def generate(pip_wheel, cache_dir, lanes=None, approved=()):
    if sys.version_info[:2] != (3, 12) or sys.implementation.name != 'cpython':
        raise ValueError('Generate locks with CPython 3.12')
    selected = {name: LANES[name] for name in lanes} if lanes else LANES
    # pip evaluates environment markers on its host, even with --platform.
    # The standalone bootstrap is a universal pip wheel without dependencies.
    if set(selected) != {'bootstrap'} and (sys.platform != 'linux' or platform.machine() != 'x86_64'
                                          or platform.libc_ver() != ('glibc', '2.39')):
        raise ValueError('Resolve target-specific locks on Ubuntu 24.04 x86_64')
    inputs = input_hashes()
    previous = json.loads((LOCKS / 'lock-metadata.json').read_text(encoding='utf-8'))
    for name in LANES:
        path = LOCKS / (name + '.txt')
        if path.name in previous['locks'] and digest(path) != previous['locks'][path.name]:
            raise ValueError('Unreviewed existing lock: ' + name)
    if lanes:
        unselected = {name: sources for name, sources in LANES.items() if name not in selected}
        # Reusing a lane is safe only when its requirement inputs and bytes have
        # not changed. The generator itself is reviewed code and may gain lanes.
        for path, checksum in input_hashes(unselected).items():
            if path not in ('.github/scripts/update_locks.py', HELPER.relative_to(ROOT).as_posix()) and previous['inputs'].get(path) != checksum:
                raise ValueError('Unselected CI dependency input changed: ' + path)
        expected = {name + '.txt' for name in unselected}
        if set(previous['locks']) - {name + '.txt' for name in selected} != expected:
            raise ValueError('Unselected CI lock inventory changed; regenerate all lanes')
    with tempfile.TemporaryDirectory(prefix='dma-ci-locks-') as directory:
        temporary = Path(directory).resolve()
        wheel = stage_resolver(pip_wheel, temporary)
        manifest = json.loads((LOCKS / 'native-wheels.json').read_text(encoding='utf-8'))
        native = {pkg['name']: pkg for pkg in manifest['packages']}
        needed = {lane: native[NATIVE[lane]] for lane in selected if lane in NATIVE}
        native_cache = None
        if needed:
            native_constraints(needed.values())  # Validate publisher and platform before fetching.
            native_cache = cache_dir / 'verified-native' if cache_dir else temporary / 'verified-native'
            native_cache.mkdir(parents=True, exist_ok=True)
            verify_native_wheels(native_cache, needed.values(), manifest['platform'])

        def compile_lane(item):
            name, sources = item
            lane = temporary / name
            lane.mkdir()
            existing = LOCKS / (name + '.txt')
            entries = previous_blocks(existing) if existing.name in previous['locks'] else {}
            report = resolve(wheel, lane, sources, entries, needed.get(name), native_cache, approved)
            body = render(report, entries, native)
            if name == 'bootstrap' and (len(report['install']) != 1 or
                    not report['install'][0]['download_info']['url'].endswith('-py3-none-any.whl')
                    or not body.startswith('pip==')):
                raise ValueError('Bootstrap must be the universal standalone pip wheel')
            # Identical selections retain the previous generator attribution
            # and every byte covered by the existing installation approvals.
            if entries and body == ''.join(entries.values()):
                return name, existing
            output = lane / existing.name
            header = ('# Generated by python .github/scripts/update_locks.py; do not edit.\n'
                      '# Target: CPython 3.12, Ubuntu 24.04 x86_64; pip ' + PIP_VERSION + '.\n'
                      '# Install with --require-hashes --only-binary=:all:.\n'
                      '# Native wheel provenance: native-wheels.json.\n\n')
            output.write_text(header + body, encoding='utf-8', newline='\n')
            if name == 'development':
                check_development_scope(output)
            return name, output

        with ThreadPoolExecutor(max_workers=4) as executor:
            outputs = dict(executor.map(compile_lane, selected.items()))
        if input_hashes() != inputs:
            raise ValueError('CI inputs changed during generation')
        for name in LANES:
            path = LOCKS / (name + '.txt')
            if path.name in previous['locks'] and digest(path) != previous['locks'][path.name]:
                raise ValueError('Concurrent lock edit: ' + name)
        locks = {name + '.txt': previous['locks'][name + '.txt'] for name in LANES if name not in selected}
        locks.update({name + '.txt': digest(path) for name, path in outputs.items()})
        for name, path in outputs.items():
            if path != LOCKS / (name + '.txt'):
                (LOCKS / (name + '.txt')).write_bytes(path.read_bytes())
        write_metadata(inputs, locks)
    check()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Check input/output digests offline')
    parser.add_argument('--pip-wheel', type=Path, help='Approved pip ' + PIP_VERSION + ' wheel')
    parser.add_argument('--cache-dir', type=Path)
    parser.add_argument('--wheel-sha256', action='append', default=[], help='Approved digest for a new wheel')
    parser.add_argument('--lane', action='append', choices=sorted(LANES),
                        help='Regenerate only this lane; unchanged lanes must pass input/hash checks')
    args = parser.parse_args()
    try:
        check() if args.check else generate(args.pip_wheel, args.cache_dir, args.lane, args.wheel_sha256)
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    main()
