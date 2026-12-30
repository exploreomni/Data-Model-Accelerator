"""Test-only CPython profile. No installer, network, shell or site initialization.

The trusted worker owns consent, isolation, the reviewed checkout and interpreter.
Only its authenticated callback can start the optional run. Never accept bindings
or approvals from a migration, project, prompt, environment variable or CLI flag.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
from email.parser import BytesParser
from hashlib import sha256
from io import BytesIO
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys
import sysconfig
import tempfile
from zipfile import ZipFile, BadZipFile


ROOT = Path(__file__).resolve().parents[1]
PROFILE = 'dma-smoke-cpython312.v1'
SCRIPTS = ROOT / 'skills/data-model-accelerator/scripts'
_spec = importlib.util.spec_from_file_location('_profile_policy', SCRIPTS / 'dependency_review.py')
policy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(policy)
DEPLOY = SCRIPTS / 'requirements-deployment.txt'
CLOSURE = ROOT / '.github/requirements/deployment.txt'
PARSERS = SCRIPTS / 'requirements-migration-parsers.txt'
# The reviewed release lock supplies the missing signing closure. A change
# requires reviewing the closure (including platform markers) again.
LOCKS = {
    DEPLOY: 'dfc673abbe246297e1976f7afc2eacd891d8490fed2fdcb9322ce5de41683604',
    CLOSURE: '9336c2146d40f3ea6ee7bc5810d7d1dc261fe58f8705fb226a78eb1f8804dd8e',
    PARSERS: 'aab62cce22cbbd5f9b2378e5250fe75c9378924549e821402d2ee26e13a0bece',
}
# Ubuntu CI pins the Linux x64 wheel only. Keep the other reviewed cp311-abi3
# wheels local to this profile, with the same version, tag and consent checks.
SIGNING_WHEELS = {
    'win_amd64': '4cff43c6fde29acf0466adca952a9be5832e08fc4486d2e2bc500578b15c4854',
    'macosx_11_0_arm64': 'bd30acaa76c9f3a0037cb2a9250558bf207b98b9fc97dc1322654986f8a789c2',
    'manylinux_2_34_aarch64': '5aab91224c3816f77309554a2ffa0d00df12c335fee028e17d448678a2bd71c3',
}
REQUIRES = {'cryptography': {'cffi'}, 'cffi': {'pycparser'}, 'pycparser': set(),
            'pyyaml': set(), 'sqlglot': set()}
IMPORTS = {'cryptography': ('cryptography',), 'cffi': ('cffi', '_cffi_backend'),
           'pycparser': ('pycparser',), 'pyyaml': ('yaml', '_yaml'), 'sqlglot': ('sqlglot',)}
MODULES = ('test_engagement_stages', 'test_modeling_lints')


class Hold(ValueError):
    """Only fixed codes can leave the private worker."""


def need(ok, code):
    if not ok:
        raise Hold(code)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def locks():
    pins = {}
    for path, pin in LOCKS.items():
        raw = path.read_bytes().replace(b'\r\n', b'\n')
        need(sha256(raw).hexdigest() == pin, 'lock_changed')
        contents = raw.decode('utf-8').replace('\\\n', ' ')
        for line in contents.splitlines():
            if not line or line.startswith('#'):
                continue
            package, *parts = line.split()
            name, version = package.lower().split('==')
            if path == DEPLOY:
                signing = version
                continue
            hashes = [item.removeprefix('--hash=sha256:') for item in parts]
            need(name not in pins and hashes and all(re.fullmatch('[a-f0-9]{64}', h) for h in hashes),
                 'missing_locked_hash')
            pins[name] = (version, frozenset(hashes))
    need(pins.keys() == REQUIRES.keys() and pins['cryptography'][0] == signing, 'closure_changed')
    need(signing == '51.0.1', 'signing_wheel_review_required')
    pins['cryptography'] = (signing, pins['cryptography'][1].union(SIGNING_WHEELS.values()))
    return pins


def _venv():
    # On Python 3.12 -S skips the site code that would normally set sys.prefix.
    # Preserve the venv launcher path even when it is a symlink to base Python.
    exe = Path(sys.executable).absolute()
    return exe.parent.parent


def visibility(name):
    """Read directory names only. Do not search or execute user startup hooks."""
    label = name.replace('-', '_') + '-'
    roots = {_venv(), Path(sys.base_prefix)}
    for root in roots:
        folder = root / ('Lib' if sys.platform == 'win32' else
                         'lib/python%d.%d' % sys.version_info[:2]) / 'site-packages'
        try:
            with os.scandir(folder) as entries:
                if any(item.name.lower().startswith(label) and item.name.endswith('.dist-info')
                       for item in entries):
                    return 'hidden_by_isolation'
        except FileNotFoundError:
            continue
        except OSError:
            return 'unknown'
    return 'absent_from_checked_locations'


def runtime():
    need(sys.flags.no_site and sys.flags.isolated and sys.flags.dont_write_bytecode
         and not any('site-packages' in Path(p).parts or 'dist-packages' in Path(p).parts for p in sys.path),
         'isolated_runner_required')
    need(sys.implementation.name == 'cpython' and sys.version_info[:2] == (3, 12), 'python312_required')
    cfg = _venv() / 'pyvenv.cfg'
    need(cfg.is_file() and not cfg.is_symlink() and cfg.stat().st_size <= 65536, 'private_venv_required')
    text = cfg.read_text(encoding='utf-8')
    flags = re.findall(r'(?im)^include-system-site-packages\s*=\s*(\S+)\s*$', text)
    versions = re.findall(r'(?im)^version\s*=\s*(\S+)\s*$', text)
    need(not versions or (len(versions) == 1 and versions[0].startswith('3.12.')), 'python312_required')
    need([s.lower() for s in flags] == ['false'] and re.search(r'(?im)^home\s*=\s*\S', text),
         'private_venv_required')
    return dict(python=list(sys.version_info[:3]), platform=sysconfig.get_platform().lower().replace('-', '_'),
                executable_sha256=sha256(Path(sys.executable).read_bytes()).hexdigest(),
                environment_sha256=digest([str(_venv()), text]))


def _compatible(tag, platform):
    python, abi, os_tag = tag.split('-')
    if tag == 'py3-none-any':
        return True
    if not ((python, abi) == ('cp312', 'cp312') or
            abi == 'abi3' and python in {'cp38', 'cp39', 'cp310', 'cp311', 'cp312'}):
        return False
    if platform == 'win_amd64':
        return os_tag == platform
    if platform.startswith('macosx_'):
        return bool(re.fullmatch(r'macosx_\d+_\d+_(?:universal2|arm64|x86_64)', os_tag)
                    and (os_tag.endswith('universal2') or platform.endswith(os_tag.split('_', 3)[-1])))
    if platform.startswith('linux_'):
        return bool(re.fullmatch(r'manylinux(?:\d+|_\d+_\d+)_' + re.escape(platform[6:]), os_tag))
    return False


def _wheel(raw, name, version, platform):
    """Only examine locked archive bytes, never execute metadata."""
    with ZipFile(BytesIO(raw)) as archive:
        files = archive.infolist()
        need(0 < len(files) < 10000 and sum(i.file_size for i in files) <= 96 * 1024**2, 'invalid_wheel_size')
        metadata, tags = ([i for i in files if i.filename.endswith('.dist-info/' + kind)]
                          for kind in ('METADATA', 'WHEEL'))
        need(len(metadata) == len(tags) == 1, 'missing_wheel_metadata')
        message = BytesParser().parsebytes(archive.read(metadata[0]), headersonly=True)
        need(message.get('Name', '').lower() == name and message.get('Version') == version,
             'wheel_version_changed')
        tags = BytesParser().parsebytes(archive.read(tags[0]), headersonly=True).get_all('Tag', [])
        need(any(_compatible(tag, platform) for tag in tags), 'wrong_wheel_platform')
        dependencies = set()
        for requirement in message.get_all('Requires-Dist', []):
            spec, _, marker = requirement.partition(';')
            if re.search(r'\bextra\s*==', marker) or re.fullmatch(
                    r"""\s*python_(?:full_)?version\s*<\s*["']3\.(?:9|10|11|12)["']\s*""", marker):
                continue
            dependencies.add(re.split(r'[^a-z0-9_-]', spec.strip().lower(), maxsplit=1)[0])
        need(dependencies == REQUIRES[name], 'unsupported_wheel_dependencies')
        return tags


def review(directory, modules):
    """Bind exact bytes and revisions. Nothing is extracted during preflight."""
    current = runtime()
    pins = locks()
    folder = Path(directory).absolute()
    if os.name == 'nt':
        need(re.fullmatch(r'[A-Za-z]:', folder.drive), 'local_wheel_folder_required')
    need(folder.is_dir() and not folder.is_symlink() and folder.resolve() == folder,
         'local_wheel_folder_required')
    reviewed, payload = {}, {}
    for path in folder.iterdir():
        match = re.fullmatch(r'([A-Za-z0-9_]+)-([0-9.]+)-([A-Za-z0-9_]+-[A-Za-z0-9_]+-[A-Za-z0-9_.]+)\.whl',
                             path.name)
        need(match and path.is_file() and not path.is_symlink() and path.resolve() == path
             and path.stat().st_size <= 32 * 1024**2, 'unexpected_profile_file')
        name, version = match[1].lower(), match[2]
        need(name in pins and name not in reviewed, 'unexpected_package')
        need(pins[name][0] == version, 'wrong_package_version')
        raw = path.read_bytes()
        pin = sha256(raw).hexdigest()
        need(pin in pins[name][1], 'unapproved_wheel_hash')
        tags = _wheel(raw, name, version, current['platform'])
        python, abi, platforms = match[3].split('-')
        need(all(f'{python}-{abi}-{os_tag}' in tags for os_tag in platforms.split('.')), 'wheel_tag_changed')
        reviewed[name] = dict(version=version, sha256=pin, source=path.name)
        payload[name] = raw
    need(reviewed.keys() == pins.keys(), 'missing_wheel')
    files = [ROOT / 'tests' / (module + '.py') for module in modules]
    files += [Path(__file__), ROOT / 'tests/run_windows_smoke.py', SCRIPTS / 'dependency_review.py']
    return dict(profile=PROFILE, runtime=current, wheels=reviewed, modules=list(modules),
                source_sha256=digest(str(folder)), locks_sha256=digest(list(LOCKS.values())),
                code_sha256=digest([sha256(path.read_bytes()).hexdigest() for path in files])), payload


def check_grant(scope, grant):
    need(type(grant) is dict and grant.get('decision') == 'approved' and grant.get('scope_sha256') == digest(scope)
         and isinstance(grant.get('reference'), str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}', grant['reference'])
         and type(grant.get('expires_at')) is str, 'approval_required')
    try:
        expires = datetime.fromisoformat(grant['expires_at'].replace('Z', '+00:00'))
    except ValueError:
        raise Hold('approval_expired') from None
    need(expires.tzinfo and expires > datetime.now(timezone.utc), 'approval_expired')
    try:
        reviewed = policy.check_review(digest(scope), grant.get('review'))
    except (ValueError, TypeError, OverflowError):
        raise Hold('dependency_review_required') from None
    need(grant.get('review_sha256') == reviewed, 'dependency_review_required')


def _stage(root, payload):
    """Materialize the already hashed bytes without pip, hooks or arbitrary paths."""
    names = set()
    for package, data in payload.items():
        with ZipFile(BytesIO(data)) as archive:
            for item in archive.infolist():
                if item.is_dir():
                    continue
                parts = item.filename.split('/')
                need(all(re.fullmatch('[a-zA-Z0-9_.+-]+', p) and p not in ('.', '..')
                         and not p.endswith('.') for p in parts)
                     and not item.filename.lower().endswith(('.pth', '.pyc', '.pyo'))
                     and not stat.S_ISLNK(item.external_attr >> 16), 'invalid_wheel_member')
                metadata = parts[0].endswith('.dist-info')
                if metadata and parts[1:] != ['METADATA']:
                    continue
                need(metadata or parts[0] in IMPORTS[package] or
                     (package == 'cffi' and len(parts) == 1 and parts[0].startswith('_cffi_backend.')
                      and parts[0].endswith(('.pyd', '.so'))), 'unexpected_wheel_module')
                target = root.joinpath(*parts)
                need(item.filename.casefold() not in names, 'duplicate_wheel_member')
                names.add(item.filename.casefold())
                target.parent.mkdir(exist_ok=True, parents=True)
                with target.open('xb') as stream:
                    stream.write(archive.read(item))


@contextmanager
def _staging_directory():
    if sys.platform == 'win32':
        # windows_process pins the user-private cwd until the entire job exits.
        # An imported .pyd can remain locked until then. Its parent owns cleanup.
        work = Path.cwd()
        need(work.name == 'private' and all(Path(os.environ.get(key, '')) == work
                                          for key in ('TEMP', 'TMP', 'USERPROFILE')),
             'private_worker_directory_required')
        yield tempfile.mkdtemp(prefix='verified-', dir=work)
    else:
        with tempfile.TemporaryDirectory(prefix='verified-') as folder:
            yield folder


@contextmanager
def verified(directory, expected, grant):
    """This runs inside the isolated worker, after the host approved the scope."""
    scope, payload = review(directory, expected['modules'])
    need(scope == expected, 'profile_changed')
    check_grant(scope, grant)
    need(not any(name in sys.modules for names in IMPORTS.values() for name in names), 'dependency_already_loaded')
    with _staging_directory() as folder:
        _stage(Path(folder), payload)
        check_grant(scope, grant)
        sys.path.append(folder)
        try:
            yield
        finally:
            sys.path.remove(folder)
