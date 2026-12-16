"""Local API credential setup. Never source .env, print secrets, or grant remote access."""
import argparse
from contextlib import contextmanager
import getpass
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import warnings
from urllib.parse import urlsplit


# Profiles match connector contracts, not a claim of live support in every host.
KEYS = {
    'sigma': ('SIGMA_CLIENT_ID', 'SIGMA_CLIENT_SECRET'),
    'omni': ('OMNI_API_TOKEN',),
    'looker': ('LOOKER_ACCESS_TOKEN',),
    'tableau': ('TABLEAU_SESSION_TOKEN',),
    'hex': ('HEX_ACCESS_TOKEN',),
    'powerbi': ('POWERBI_ACCESS_TOKEN', 'FABRIC_ACCESS_TOKEN'),
    'metabase': ('METABASE_API_KEY',),
    'qlik': ('QLIK_ACCESS_TOKEN',),
    'thoughtspot': ('THOUGHTSPOT_ACCESS_TOKEN',),
    'webfocus': ('WEBFOCUS_SESSION',),
    'microstrategy': ('MICROSTRATEGY_AUTH_TOKEN', 'MICROSTRATEGY_COOKIES'),
    'periscope': ('PERISCOPE_API_KEY',),
    'domo': ('DOMO_CLIENT_ID', 'DOMO_CLIENT_SECRET', 'DOMO_BEARER_TOKEN',
             'DOMO_PRODUCT_TOKEN', 'DOMO_DATAFLOW_TOKEN'),
}
FIXED = {'powerbi': 'https://api.powerbi.com', 'periscope': 'https://app.periscopedata.com'}
LIMIT = 65536


class SetupError(ValueError):
    """Only fixed diagnostic codes may leave this boundary."""


def require(condition, code='private_storage_required'):
    if not condition:
        raise SetupError(code)


def _binding(provider, profile, origin):
    require(provider in KEYS and isinstance(profile, str)
            and re.fullmatch('[a-z][a-z0-9_-]{0,47}', profile), 'invalid_profile')
    require(isinstance(origin, str) and len(origin) <= 270
            and re.fullmatch(r'https://[a-z0-9][a-z0-9.-]*(?::(?:443|19999))?', origin), 'invalid_origin')
    parsed = urlsplit(origin)
    require(all(re.fullmatch('[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part)
                for part in parsed.hostname.split('.'))
            and (parsed.port != 19999 or provider == 'looker')
            and FIXED.get(provider, origin) == origin, 'invalid_origin')
    return provider + '-' + profile + '.env'


def _win():
    spec = importlib.util.spec_from_file_location('setup_windows', Path(__file__).with_name('windows_files.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _directory():
    if os.name == 'nt':
        parent = Path(os.environ.get('LOCALAPPDATA', ''))
    elif sys.platform == 'darwin':
        parent = Path.home() / 'Library' / 'Application Support'
    else:
        parent = Path.home()
    return parent / '.omni-accelerator-credentials'


def _safe_location(root):
    require(root.is_absolute() and '..' not in root.parts)
    if os.name == 'nt':
        require(re.fullmatch('[a-zA-Z]:', root.drive))
        _win().check_workspace(root.parent)
    require(root.parent.is_dir())
    for name in ('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial', 'Dropbox'):
        synced = os.environ.get(name)
        require(not synced or not root.is_relative_to(Path(synced)), 'local_unsynced_storage_required')
    for p in (root, *root.parents):
        require(not p.is_symlink() and not (hasattr(p, 'is_junction') and p.is_junction()))
        require(not p.name.lower().startswith(('onedrive', 'dropbox', 'mobile documents', 'cloudstorage',
                                              'google drive', 'icloud drive')), 'local_unsynced_storage_required')
        require(not any((p / f).exists() for f in ('.git', 'contracts/project.json', 'engagement.json')),
                'outside_project_required')


@contextmanager
def _posix_parent(root, create):
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    fd = os.open(root.anchor, flags)
    try:
        for part in root.parent.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        require(info.st_uid == os.getuid() and not info.st_mode & 0o022)
        if create:
            try:
                os.mkdir(root.name, 0o700, dir_fd=fd)
            except FileExistsError:
                pass
        child = os.open(root.name, flags, dir_fd=fd)
        os.close(fd)
        fd = child
        info = os.fstat(fd)
        require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700)
        yield fd
    finally:
        os.close(fd)


def _read(root, name):
    _safe_location(root)
    if os.name == 'nt':
        return _win().read_private(root / name, LIMIT)
    with _posix_parent(root, False) as parent:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                    and stat.S_IMODE(info.st_mode) in (0o400, 0o600) and info.st_size <= LIMIT)
            raw = stream.read(LIMIT + 1)
            after = os.stat(name, dir_fd=parent, follow_symlinks=False)
            require(len(raw) == info.st_size and after.st_ino == info.st_ino
                    and after.st_ctime_ns == info.st_ctime_ns)
            return raw


def _create(root, name, data):
    _safe_location(root)
    if os.name == 'nt':
        win = _win()
        if not root.exists():
            win.mkdir_private(root)
        with win.pinned_directory(root, private_root=True) as folder:
            win.atomic_write(folder, name, data, replace=False)
    else:
        with _posix_parent(root, True) as parent:
            fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=parent)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(data)


def _valid(provider, values):
    populated = set(values)
    if provider == 'powerbi':
        return bool(populated)
    if provider == 'domo':
        pair = {'DOMO_CLIENT_ID', 'DOMO_CLIENT_SECRET'}
        return (not pair & populated or pair <= populated and 'DOMO_BEARER_TOKEN' not in populated) and bool(
            populated - {'DOMO_DATAFLOW_TOKEN'})
    return populated == set(KEYS[provider])


def _parse(provider, origin, raw, *, partial=False):
    # A deliberately small data format. No shell, interpolation, export or implicit global environment.
    parsed = {}
    for line in raw.decode('utf-8-sig').splitlines():
        if not line or line.startswith('#'):
            continue
        key, delimiter, val = line.partition('=')
        require(delimiter and key in ('API_ORIGIN', *KEYS[provider]) and key not in parsed,
                'unexpected_or_duplicate_setting')
        parsed[key] = val
    require(parsed.pop('API_ORIGIN', None) == origin, 'profile_origin_mismatch')
    if partial:
        return
    values = {}
    for key, value in parsed.items():
        if not value:
            continue
        require(value.casefold() not in ('replace_locally', 'changeme', 'replace_me', 'your_token', 'placeholder')
                and len(value) <= (16384 if provider in ('powerbi', 'looker') else 8192)
                and all((32 if key == 'MICROSTRATEGY_COOKIES' else 33) <= ord(c) <= 126 for c in value)
                and not value.startswith(('$(', chr(96), chr(34), chr(39), '<')), 'invalid_credential')
        values[key] = value
    require(_valid(provider, values), 'credentials_incomplete')
    return values


def profile_reference(provider, profile, origin):
    """Public binding for a managed host that holds the credential itself."""
    _binding(provider, profile, origin)
    return {'provider': provider, 'profile': profile, 'origin': origin}


def credentials(provider, profile, origin):
    """Called inside the authorized adapter with its own verified request origin. Never serialize."""
    name = _binding(provider, profile, origin)
    try:
        return _parse(provider, origin, _read(_directory(), name))
    except SetupError:
        raise
    except (OSError, ValueError, RuntimeError):
        raise SetupError('profile_missing_or_unsafe') from None


def _editor(path):
    if os.name == 'nt':
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        require(0 < ctypes.windll.kernel32.GetSystemDirectoryW(buf, len(buf)) < len(buf), 'editor_unavailable')
        return [str(Path(buf.value) / 'notepad.exe'), str(path)]
    require(sys.platform == 'darwin', 'editor_unavailable')
    return ['/usr/bin/open', '-a', '/System/Applications/TextEdit.app', str(path)]


def _local():
    require(not any(os.environ.get(k) for k in ('SSH_CONNECTION', 'SSH_CLIENT', 'SSH_TTY', 'CODESPACES',
                                                 'VSCODE_AGENT_FOLDER', 'REMOTE_CONTAINERS', 'CI')),
            'local_session_required')


def _template(provider, origin, prompt):
    lines = ['# Private credentials. Enter raw values locally. Never share, commit or source this file.',
             '# Leave unused optional fields empty. Keep the approved HTTPS origin unchanged.',
             'API_ORIGIN=' + origin]
    if provider == 'powerbi':
        lines.append('# Supply the Power BI or Fabric token needed by the selected operation, or both.')
    if provider == 'domo':
        lines.append('# Use an ID and secret pair or a bearer token. Fill other tokens only when required.')
    if prompt:
        _local()
        require(sys.stdin.isatty() and sys.stderr.isatty(), 'local_terminal_required')
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        for key in KEYS[provider]:
            value = getpass.getpass(key + ' (saved to private file) ') if prompt else ''
            lines.append(key + '=' + value)
    content = ('\n'.join(lines) + '\n').encode()
    if prompt:
        _parse(provider, origin, content)
    return content


def prepare(provider, profile, origin, *, open_local=False, prompt_local=False):
    name = _binding(provider, profile, origin)
    require(not (open_local and prompt_local), 'choose_one_entry_method')
    root = _directory()
    _safe_location(root)
    _local()
    created = False
    if not os.path.lexists(root / name):
        _create(root, name, _template(provider, origin, prompt_local))
        created = True
    _parse(provider, origin, _read(root, name), partial=True)
    if open_local:
        # No file association, shell, editor from PATH, or secret material in the argument vector.
        env = {k: os.environ[k] for k in ('HOME', 'USER', 'SYSTEMROOT', 'WINDIR', 'LOCALAPPDATA',
                                         'TEMP', 'TMP', 'TMPDIR', 'USERPROFILE') if k in os.environ}
        launcher = subprocess.Popen(_editor(root / name), shell=False, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        if sys.platform == 'darwin':
            # The open utility exits after handing off to the local app.
            require(launcher.wait() == 0, 'editor_unavailable')
    return 'template_created' if created else 'existing_preserved'


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, 'Invalid setup arguments. Use --help. Never pass secrets as arguments.\n')


def main(argv=None):
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument('action', choices=('plan', 'prepare', 'check'))
    parser.add_argument('--provider', choices=sorted(KEYS), required=True)
    parser.add_argument('--profile', required=True, help='Nonsecret local label, e.g. sales-demo')
    parser.add_argument('--origin', required=True, help='Confirmed HTTPS origin. No path or credentials.')
    entry = parser.add_mutually_exclusive_group()
    entry.add_argument('--open-local', action='store_true', help='Open the private file on this computer')
    entry.add_argument('--prompt-local', action='store_true', help='Fill a new private file from a masked local terminal')
    args = parser.parse_args(argv)
    result = {'provider': args.provider, 'credentials_checked': False, 'access_verified': False,
              'query_authorized': False, 'write_authorized': False}
    try:
        _binding(args.provider, args.profile, args.origin)
        require(args.action == 'prepare' or not (args.open_local or args.prompt_local), 'prepare_required')
        if args.action == 'plan':
            result.update(status='check_connector_first', fields=KEYS[args.provider],
                          methods=['host_secret_store', 'masked_local_prompt', 'private_env'])
        elif args.action == 'prepare':
            result['status'] = prepare(args.provider, args.profile, args.origin,
                                       open_local=args.open_local, prompt_local=args.prompt_local)
        else:
            credentials(args.provider, args.profile, args.origin)
            result.update(status='local_values_present', credentials_checked=True,
                          next_action='verify_selected_identity_and_scope_read_only')
    except (ValueError, OSError, RuntimeError, EOFError, getpass.GetPassWarning) as error:
        result['status'] = str(error) if isinstance(error, SetupError) else 'local_setup_unavailable'
    print(json.dumps(result))
    return 0 if result['status'] in ('check_connector_first', 'existing_preserved', 'template_created',
                                     'local_values_present') else 2


if __name__ == '__main__':
    raise SystemExit(main())
