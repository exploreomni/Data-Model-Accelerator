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


def _windows_profile_location(root, sync_roots):
    import ntpath
    require(re.fullmatch('[a-zA-Z]:', root.drive))
    expanded, short = _win().directory_spellings(root)
    # The declared sync path may use either spelling at each level. Do not
    # traverse environment-supplied paths, which can include network shares.
    levels = [set(part.casefold() for part in variants)
              for variants in zip(root.parts, expanded.parts, short.parts)]
    for synced in sync_roots:
        parts = type(root)(ntpath.normpath(synced).removeprefix('\\\\?\\')).parts
        inside = len(parts) <= len(levels) and all(part.casefold() in choices
                                                   for part, choices in zip(parts, levels))
        require(not inside, 'local_unsynced_storage_required')
    return expanded


def _safe_location(root):
    require(root.is_absolute() and '..' not in root.parts)
    sync_roots = (value for name in ('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial', 'Dropbox')
                  if (value := os.environ.get(name)))
    if os.name == 'nt':
        root = _windows_profile_location(root, sync_roots)
    else:
        require(not any(root.is_relative_to(Path(value)) for value in sync_roots),
                'local_unsynced_storage_required')
    require(root.parent.is_dir())
    for p in (root, *root.parents):
        require(not p.is_symlink() and not (hasattr(p, 'is_junction') and p.is_junction()))
        require(not p.name.lower().startswith(('onedrive', 'dropbox', 'mobile documents', 'cloudstorage',
                                              'google drive', 'icloud drive')), 'local_unsynced_storage_required')
        require(not any((p / f).exists() for f in ('.git', 'contracts/project.json', 'engagement.json')),
                'outside_project_required')
    return root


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
    root = _safe_location(root)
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
    root = _safe_location(root)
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


def _fill_blank(root, name, expected, data):
    """Recheck after prompting. A concurrent save takes precedence over the prompt."""
    root = _safe_location(root)
    require(_read(root, name) == expected, 'profile_changed')
    if os.name == 'nt':
        _win().fill_private_template(root / name, expected, data)
    else:
        import fcntl
        import secrets
        with _posix_parent(root, False) as parent:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, 'rb') as original:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                info = os.fstat(fd)
                require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                        and stat.S_IMODE(info.st_mode) == 0o600)
                temp = '.profile-' + secrets.token_hex(16)
                staged = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent)
                try:
                    with os.fdopen(staged, 'wb') as stream:
                        stream.write(data)
                        stream.flush()
                        os.fsync(stream.fileno())
                    require(original.read(len(expected) + 1) == expected, 'profile_changed')
                    after = os.stat(name, dir_fd=parent, follow_symlinks=False)
                    require(os.path.samestat(info, after) and after.st_ctime_ns == info.st_ctime_ns,
                            'profile_changed')
                    os.replace(temp, name, src_dir_fd=parent, dst_dir_fd=parent)
                except BaseException:
                    os.unlink(temp, dir_fd=parent)
                    raise
    require(_read(root, name) == data, 'profile_changed')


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


def _visible_windows_station():
    """Avoid sending a credential editor to a noninteractive window station."""
    import ctypes as C

    class UserObjectFlags(C.Structure):
        _fields_ = [('inherit', C.c_int), ('reserved', C.c_int), ('flags', C.c_uint32)]

    user = C.WinDLL('user32.dll', winmode=0x800)
    user.GetProcessWindowStation.restype = C.c_void_p
    user.GetUserObjectInformationW.argtypes = [C.c_void_p, C.c_int, C.c_void_p, C.c_uint32, C.c_void_p]
    station = user.GetProcessWindowStation()
    flags = UserObjectFlags()
    # UOI_FLAGS and WSF_VISIBLE
    return bool(station and user.GetUserObjectInformationW(station, 1, C.byref(flags), C.sizeof(flags), None)
                and flags.flags & 1)


def _editor(path):
    if os.name == 'nt':
        import ctypes
        require(_visible_windows_station(), 'editor_unavailable')
        buf = ctypes.create_unicode_buffer(32768)
        require(0 < ctypes.windll.kernel32.GetSystemDirectoryW(buf, len(buf)) < len(buf), 'editor_unavailable')
        return [str(Path(buf.value) / 'notepad.exe'), str(path)]
    require(sys.platform == 'darwin', 'editor_unavailable')
    return ['/usr/bin/open', '-a', '/System/Applications/TextEdit.app', str(path)]


ENVIRONMENTS = ('auto', 'local', 'cloud', 'restricted', 'unknown')


def migration_environment(reported='auto'):
    """Plan credential entry without inspecting credentials, files or live connectors."""
    require(reported in ENVIRONMENTS, 'invalid_environment')
    env = os.environ

    def enabled(name):
        return env.get(name, '').strip().casefold() not in ('', '0', 'false', 'off', 'no')

    # A desktop client can be driving a remote tool. A local claim cannot
    # override evidence from the process that would actually open the file.
    if (reported == 'cloud' or any(enabled(key) for key in (
            'CLAUDE_CODE_REMOTE', 'CLAUDE_CODE_REMOTE_ENVIRONMENT_TYPE', 'CODESPACES', 'CODEX_CLOUD'))
            or 'CLAUDE_CODE_REMOTE_SESSION_ID' in env):
        mode = 'cloud'
    elif (reported == 'restricted' or any(env.get(key) for key in (
            'SSH_CONNECTION', 'SSH_CLIENT', 'SSH_TTY', 'VSCODE_AGENT_FOLDER', 'REMOTE_CONTAINERS', 'CI'))
            or env.get('SESSIONNAME', '').upper().startswith('RDP-')):
        mode = 'restricted'
    elif reported != 'auto':
        mode = reported
    elif ((sys.platform == 'win32' and env.get('SESSIONNAME', '').casefold() == 'console')
          or (sys.platform == 'darwin' and env.get('TERM_PROGRAM') in ('Apple_Terminal', 'iTerm.app'))):
        mode = 'local'
    else:
        # A host name, OS, shell or interactive PTY alone cannot establish locality.
        mode = 'unknown'

    methods = ['host_secret_store']
    if mode == 'local':
        methods.extend(('masked_local_prompt', 'private_env'))
        message = ('Use an approved secret store if available. With your permission, '
                   'a private file or a masked prompt on this computer is also an option.')
    else:
        reason = {'cloud': 'This session runs in the cloud.',
                  'restricted': 'This session has restricted or remote access.',
                  'unknown': 'I can’t confirm where this session runs.'}[mode]
        message = (reason + ' Keep the current connection for what it can do. '
                   'For missing access, use an approved host secret store if available '
                   'or provide an approved export. Never paste credentials in chat.')
    return {'environment': mode, 'methods': methods, 'message': message}


def _local(reported='local'):
    require(migration_environment(reported)['environment'] == 'local', 'local_session_required')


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


def _open_editor(path):
    # Fixed local app, no shell, file association or inherited credentials.
    _local()
    env = {k: os.environ[k] for k in ('HOME', 'USER', 'SYSTEMROOT', 'WINDIR', 'LOCALAPPDATA',
                                     'TEMP', 'TMP', 'TMPDIR', 'USERPROFILE') if k in os.environ}
    try:
        launcher = subprocess.Popen(_editor(path), shell=False, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        if sys.platform == 'win32':
            # Notepad may stay open or hand off to an existing process.
            try:
                status = launcher.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                return
        else:
            status = launcher.wait()
        require(status == 0, 'editor_unavailable')
    except OSError:
        raise SetupError('editor_unavailable') from None


def prepare(provider, profile, origin, *, open_local=False, prompt_local=False, environment='local'):
    name = _binding(provider, profile, origin)
    require(not (open_local and prompt_local), 'choose_one_entry_method')
    _local(environment)
    root = _safe_location(_directory())
    created = False
    if not os.path.lexists(root / name):
        _create(root, name, _template(provider, origin, prompt_local))
        created = True
    raw = _read(root, name)
    _parse(provider, origin, raw, partial=True)
    if prompt_local and not created:
        # Only our untouched blank template can be filled. Accept editor-only
        # BOM/line-ending changes, but always compare the exact bytes on save.
        if raw.decode('utf-8-sig').replace('\r\n', '\n').encode() == _template(provider, origin, False):
            _fill_blank(root, name, raw, _template(provider, origin, True))
            return 'template_filled'
        _parse(provider, origin, raw)  # Report partial input without overwriting it.
    if open_local:
        _open_editor(root / name)
    return 'template_created' if created else 'existing_preserved'


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, 'Invalid setup arguments. Use --help. Never pass secrets as arguments.\n')


def main(argv=None):
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument('action', choices=('plan', 'prepare', 'check'))
    parser.add_argument('--environment', choices=ENVIRONMENTS,
                        help='Execution environment reported by the host. Remote restrictions always apply.')
    parser.add_argument('--provider', choices=sorted(KEYS), required=True)
    parser.add_argument('--profile', required=True, help='Nonsecret local label, e.g. sales-demo')
    parser.add_argument('--origin', required=True, help='Confirmed HTTPS origin. No path or credentials.')
    entry = parser.add_mutually_exclusive_group()
    entry.add_argument('--open-local', action='store_true', help='Open the private file on this computer')
    entry.add_argument('--prompt-local', action='store_true', help='Fill a new profile or unchanged blank template in a masked local terminal')
    args = parser.parse_args(argv)
    result = {'provider': args.provider, 'credentials_checked': False, 'access_verified': False,
              'query_authorized': False, 'write_authorized': False}
    try:
        _binding(args.provider, args.profile, args.origin)
        require(args.action == 'prepare' or not (args.open_local or args.prompt_local), 'prepare_required')
        # The standalone prepare/check commands predate the interview and
        # explicitly request a local profile. Preserve those commands while
        # honoring remote markers and every reported interview environment.
        environment = args.environment or ('auto' if args.action == 'plan' else 'local')
        result.update(migration_environment(environment))
        if args.action == 'plan':
            result.update(status='check_connector_first', fields=KEYS[args.provider])
        elif args.action == 'prepare':
            result['status'] = prepare(args.provider, args.profile, args.origin,
                                       open_local=args.open_local, prompt_local=args.prompt_local,
                                       environment=environment)
            if args.open_local:
                result['next_action'] = 'confirm_editor_visible_save_then_check'
            elif args.prompt_local:
                result['next_action'] = 'check_local_profile'
        else:
            _local(environment)
            credentials(args.provider, args.profile, args.origin)
            result.update(status='local_values_present', credentials_checked=True,
                          next_action='verify_selected_identity_and_scope_read_only')
    except (ValueError, OSError, RuntimeError, EOFError, getpass.GetPassWarning) as error:
        result['status'] = str(error) if isinstance(error, SetupError) else 'local_setup_unavailable'
        if result['status'] == 'editor_unavailable':
            result['next_action'] = 'retry_editor_or_prompt_locally_for_blank_template'
        elif result['status'] in ('credentials_incomplete', 'profile_changed'):
            result['next_action'] = 'review_existing_profile_locally'
    print(json.dumps(result))
    return 0 if result['status'] in ('check_connector_first', 'existing_preserved', 'template_created', 'template_filled',
                                     'local_values_present') else 2


if __name__ == '__main__':
    raise SystemExit(main())
