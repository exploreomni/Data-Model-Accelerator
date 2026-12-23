"""Local API credential setup. Never source .env, print secrets, or grant remote access."""
import argparse
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from urllib.parse import urlsplit


# Profiles match connector contracts, not a claim of live support in every host.
KEYS = {
    'sigma': ('SIGMA_CLIENT_ID', 'SIGMA_CLIENT_SECRET'),
    'omni': ('OMNI_API_TOKEN',),
    'looker': ('LOOKER_ACCESS_TOKEN', 'LOOKER_CLIENT_ID', 'LOOKER_CLIENT_SECRET'),
    'lightdash': ('LIGHTDASH_API_KEY',),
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
    """Only known diagnostic codes may leave this boundary."""

    CODES = frozenset({
        'invalid_profile', 'invalid_origin', 'invalid_environment', 'invalid_action',
        'invalid_entry_method', 'prepare_required', 'private_storage_required', 'app_storage_unverified',
        'local_unsynced_storage_required', 'outside_project_required', 'local_session_required',
        'unexpected_or_duplicate_setting', 'profile_origin_mismatch', 'profile_encoding', 'invalid_credential',
        'credentials_incomplete', 'profile_missing_or_unsafe', 'editor_unavailable', 'editor_denied',
    })

    def __init__(self, code):
        super().__init__(code if code in self.CODES else 'local_setup_unavailable')


def require(condition, code='private_storage_required'):
    if not condition:
        raise SetupError(code)


def _binding(provider, profile, origin):
    require(isinstance(provider, str) and provider in KEYS and isinstance(profile, str)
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
    win = _win()
    expanded, short = win.directory_spellings(root)
    # The declared sync path may use either spelling at each level. Do not
    # traverse environment-supplied paths, which can include network shares.
    levels = [set(part.casefold() for part in variants)
              for variants in zip(root.parts, expanded.parts, short.parts)]
    for synced in sync_roots:
        parts = type(root)(ntpath.normpath(synced).removeprefix('\\\\?\\')).parts
        inside = len(parts) <= len(levels) and all(part.casefold() in choices
                                                   for part, choices in zip(parts, levels))
        require(not inside, 'local_unsynced_storage_required')
    try:
        win.check_durable_location(root, expanded, short)
    except ValueError:
        raise SetupError('app_storage_unverified') from None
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


def _valid(provider, values):
    populated = set(values)
    if provider == 'looker':
        return populated in ({'LOOKER_ACCESS_TOKEN'}, {'LOOKER_CLIENT_ID', 'LOOKER_CLIENT_SECRET'})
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
    try:
        lines = raw.decode('utf-8-sig').splitlines()
    except UnicodeDecodeError:
        # Never offer to edit a profile visibly bound to another origin.
        for line in raw.removeprefix(b'\xef\xbb\xbf').splitlines():
            if line.startswith(b'API_ORIGIN='):
                require(line == b'API_ORIGIN=' + origin.encode('utf-8'), 'profile_origin_mismatch')
        raise SetupError('profile_encoding') from None
    for line in lines:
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


# A syntactically valid filename can still be a poor public label. Do not
# return obvious credential markers or long token-like strings to a host.
_PRIVATE_LABEL = re.compile(r'(?:^|[-_.])(?:bearer|password|token|secret|api[-_]?key|sk[-_][a-z0-9]+)'
                            r'(?:$|[-_.])|[a-z0-9_-]{40}')


def profile_reference(provider, profile, origin):
    """Public binding for a managed host that holds the credential itself."""
    _binding(provider, profile, origin)
    return {'provider': provider, 'profile': profile, 'origin': origin}


def public_profile_reference(provider, profile, origin):
    """Apply the chat-safe alias rules without renaming existing managed profiles."""
    ref = profile_reference(provider, profile, origin)
    require(not _PRIVATE_LABEL.search(profile) and not _PRIVATE_LABEL.search(urlsplit(origin).hostname),
            'invalid_profile')
    return ref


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


def _active_windows_desktop():
    """GUI hosts may omit SESSIONNAME. Require a visible, attached console."""
    if getattr(os, 'name', None) != 'nt':
        return False
    import ctypes as C
    try:
        kernel = C.WinDLL('kernel32.dll', winmode=0x800)
        kernel.WTSGetActiveConsoleSessionId.restype = C.c_uint32
        attached = kernel.WTSGetActiveConsoleSessionId()
        if attached in (0, 0xffffffff):
            return False
        kernel.ProcessIdToSessionId.argtypes = [C.c_uint32, C.POINTER(C.c_uint32)]
        kernel.ProcessIdToSessionId.restype = C.c_int
        current = C.c_uint32()
        return bool(kernel.ProcessIdToSessionId(os.getpid(), C.byref(current))
                    and current.value == attached and _visible_windows_station())
    except (OSError, AttributeError, ValueError):
        return False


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
    elif ((sys.platform == 'win32' and (env.get('SESSIONNAME', '').casefold() == 'console'
                                         or ('SESSIONNAME' not in env and _active_windows_desktop())))
          or (sys.platform == 'darwin' and env.get('TERM_PROGRAM') in ('Apple_Terminal', 'iTerm.app'))):
        mode = 'local'
    else:
        # A host name, OS, shell or interactive PTY alone cannot establish locality.
        mode = 'unknown'

    methods = ['host_secret_store']
    if mode == 'local':
        methods.append('private_env')
        message = ('Use an approved secret store if available. I can also open a private file on this computer '
                   'with your permission. It stores values as plain text. Never paste credentials in chat.')
    else:
        reason = {'cloud': 'This session runs in the cloud.',
                  'restricted': 'This session has restricted or remote access.',
                  'unknown': 'I can’t confirm where this session runs.'}[mode]
        message = (reason + ' Keep the current connection for what it can do. '
                   'For missing access, use an approved host secret store if available '
                   'or provide an approved export. Never paste credentials in chat.')
    return {'environment': mode, 'methods': methods, 'message': message}


def _local(reported='auto'):
    require(migration_environment(reported)['environment'] == 'local', 'local_session_required')


# Display hints only. These names are never consulted during a credential read.
_FIELD_HINTS = {
    'looker': {
        'LOOKER_CLIENT_ID': ('LOOKERSDK_CLIENT_ID', 'LOOKER_API_CLIENT_ID'),
        'LOOKER_CLIENT_SECRET': ('LOOKERSDK_CLIENT_SECRET', 'LOOKER_API_CLIENT_SECRET'),
        'LOOKER_ACCESS_TOKEN': ('LOOKER_API_ACCESS_TOKEN',),
    },
    'omni': {'OMNI_API_TOKEN': ('OMNI_API_KEY', 'OMNI_ORG_API_KEY')},
}
_ADDRESS_HINTS = {
    'looker': ('LOOKERSDK_BASE_URL', 'LOOKER_BASE_URL', 'LOOKER_API_URL'),
    'omni': ('OMNI_BASE_URL', 'OMNI_API_URL', 'OMNI_HOST'),
}


def profile_field_guide(provider, *, credential_names=None, compare=False):
    """Public field names only. No file access, credential matching or authority."""
    require(isinstance(provider, str) and provider in KEYS, 'invalid_profile')
    fields = list(KEYS[provider])
    guide = dict(origin_field='API_ORIGIN', fields=fields)
    if provider == 'looker':
        guide['options'] = [fields[:1], fields[1:]]
        entry = ('Use LOOKER_ACCESS_TOKEN alone, or LOOKER_CLIENT_ID and LOOKER_CLIENT_SECRET '
                 'together if the approved connection supports Looker login. Leave the other option blank.')
    elif provider == 'omni':
        entry = 'Use OMNI_API_TOKEN for the selected Omni account.'
    else:
        entry = 'Use the fields for the selected operation from this private template.'
    guide['message'] = ('Keep API_ORIGIN unchanged. ' + entry +
                        ' An existing engagement file follows its own requested names. '
                        'Keep the files separate. Never share values in chat.')
    if not compare and credential_names is None:
        return guide
    # Only return known constants. Never echo a supplied string, even on error.
    names = None
    if credential_names is not None:
        require(type(credential_names) is list and len(credential_names) <= 128
                and all(type(name) is str and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}', name)
                        for name in credential_names)
                and len(set(credential_names)) == len(credential_names), 'invalid_profile')
        names = set(credential_names)
    hints = _FIELD_HINTS.get(provider, {})
    pairs, conflicts = {}, []
    for target in fields:
        aliases = hints.get(target, ())
        if names is None:
            matches = aliases or (target,)
        else:
            matches = tuple(key for key in (target, *aliases) if key in names)
            if len(matches) > 1:
                conflicts.append(target)
                continue
        pairs.update((key, target) for key in matches)
    addresses = [key for key in _ADDRESS_HINTS.get(provider, ()) if names is None or key in names]
    guide.update(name_hints=pairs, ambiguous_fields=conflicts, address_checks=addresses)
    details = ['Compare names locally for the same account.']
    if pairs:
        details.append('In the private file, ' +
                       ', '.join(f'{key} may match {target}' for key, target in pairs.items()) + '.')
    if conflicts:
        details.append('Multiple names may match ' + ', '.join(conflicts) +
                       '. Confirm the intended field with your lead before continuing.')
    if addresses:
        details.append('Use ' + ', '.join(addresses) + ' only to check the approved address.')
    details.append('If a name is missing, confirm its meaning first. This guide only compares names.')
    guide['message'] = ' '.join(details) + ' ' + guide['message']
    return guide


def _template(provider, origin):
    lines = ['# Private credentials. Enter raw values locally. Never share, commit or source this file.',
             '# Leave unused optional fields empty. Keep the approved HTTPS origin unchanged.',
             'API_ORIGIN=' + origin]
    if provider == 'powerbi':
        lines.append('# Supply the Power BI or Fabric token needed by the selected operation, or both.')
    if provider == 'domo':
        lines.append('# Use an ID and secret pair or a bearer token. Fill other tokens only when required.')
    if provider == 'looker':
        lines.append('# Use a current token OR both client fields for an approved Looker login. Never mix them.')
    lines.extend(key + '=' for key in KEYS[provider])
    return ('\n'.join(lines) + '\n').encode()


def _open_editor(path, *, environment='auto'):
    # Fixed local app, no shell, file association or inherited credentials.
    _local(environment)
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
    except PermissionError:
        raise SetupError('editor_denied') from None
    except OSError:
        raise SetupError('editor_unavailable') from None


def prepare(provider, profile, origin, *, open_local=False, environment='auto'):
    name = _binding(provider, profile, origin)
    require(type(open_local) is bool, 'invalid_entry_method')
    _local(environment)
    root = _safe_location(_directory())
    created = False
    if not os.path.lexists(root / name):
        _create(root, name, _template(provider, origin))
        created = True
    raw = _read(root, name)
    try:
        _parse(provider, origin, raw, partial=True)
    except SetupError as exc:
        # Only the existing private editor can repair a malformed profile.
        # Do not interpret another encoding, disclose lines or create a copy.
        if str(exc) != 'profile_encoding' or not open_local:
            raise
        _open_editor(root / name, environment=environment)
        return 'review_encoding'
    if open_local:
        _open_editor(root / name, environment=environment)
    return 'template_created' if created else 'existing_preserved'


_ALTERNATIVES = ('Use approved secret store', 'Use approved export', 'Continue without connecting')


def editor_recovery(*, different_file, environment='auto'):
    """Handle editor feedback without opening a file or assuming the user can see it."""
    state = migration_environment(environment)
    choices = ['Use approved connection', *_ALTERNATIVES]
    if different_file:
        message = ('Leave that tab unchanged. Confirm the account and private folder with your lead '
                   'before trying again. You can use an approved connection or continue offline.')
    else:
        message = ('I couldn’t confirm the private file opened. Leave any empty tab unchanged. '
                   'You can use an approved connection or continue offline.')
        if 'private_env' in state['methods']:
            choices.insert(0, 'Reopen private file')
            message += ' I can also retry opening the private file on this device.'
    return dict(status='editor_unconfirmed', next_action='choose_connection_or_retry',
                message=message + ' Keep all values out of chat.', choices=choices,
                credentials_checked=False, access_verified=False, query_authorized=False,
                write_authorized=False)


def setup_action(action, provider, profile, origin, *, environment='auto', open_local=False):
    """Run one host-selected setup step. Accept only public metadata and return redacted guidance."""
    result = {'credentials_checked': False, 'access_verified': False,
              'query_authorized': False, 'write_authorized': False}
    try:
        reference = public_profile_reference(provider, profile, origin)
        require(action in ('plan', 'prepare', 'check'), 'invalid_action')
        require(type(open_local) is bool and (action == 'prepare' or not open_local), 'prepare_required')
        result.update(provider=provider, **migration_environment(environment))
        if action == 'plan':
            result.update(status='check_connector_first', fields=list(KEYS[provider]),
                          field_guide=profile_field_guide(provider),
                          next_action='check_connector_first', choices=list(_ALTERNATIVES))
            if result['environment'] == 'local':
                result['choices'].insert(1, 'Open private file')
        elif action == 'prepare':
            status = prepare(provider, profile, origin, open_local=open_local, environment=environment)
            result['status'] = status
            if status == 'review_encoding':
                result.update(next_action='confirm_editor_visible_save_then_check',
                              message='Save this private file in UTF-8 and check the API address. '
                                      'Keep all values here on this device. Tell me when saved.',
                              choices=['Saved', 'It didn’t open', 'Continue without connecting'])
            elif open_local:
                result.update(next_action='confirm_editor_visible_save_then_check',
                              message='Did the private file open? Fill in the required values there. '
                                      + profile_field_guide(provider)['message'] + ' Save in place and tell me when saved.',
                              choices=['Saved', 'It didn’t open', 'Continue without connecting'])
            elif status == 'existing_preserved':
                result.update(next_action='check_existing_profile',
                              message='Your existing private file is unchanged. Should I check it or reopen it for edits?',
                              choices=['Check saved file', 'Reopen private file', 'Continue without connecting'])
            else:
                result.update(next_action='offer_open_private_file',
                              message='The private file is ready. Would you like me to open it on this computer?',
                              choices=['Open private file', 'Continue without connecting'])
            if open_local and sys.platform == 'win32':
                result['message'] = ('In Notepad, first check that API_ORIGIN shows the expected address. '
                                     'If the tab is empty or different, leave it unchanged and choose '
                                     '“The file looks different”. If it matches, ' +
                                     ('save in place as UTF-8 and tell me when saved.' if status == 'review_encoding'
                                      else 'fill in the required fields. ' + profile_field_guide(provider)['message']
                                      + ' Save in place and tell me when saved.'))
                result['choices'].insert(2, 'The file looks different')
        else:
            _local(environment)
            values = credentials(provider, profile, origin)
            # Never reflect a saved secret accidentally used as a public nickname.
            hostname = urlsplit(origin).hostname
            require(not any(value in (profile, hostname) or
                            (len(value) >= 6 and (value in profile or value in hostname))
                            for value in values.values()), 'invalid_profile')
            # Host-only binding for a subsequent approved connector call.
            result.update(status='local_values_present', credentials_checked=True,
                          api_profile=reference,
                          next_action='verify_selected_identity_and_scope_read_only',
                          message='The required values are present. Account and read access still need verification.',
                          choices=[])
            if provider == 'looker':
                result['credential_mode'] = 'access_token' if 'LOOKER_ACCESS_TOKEN' in values else 'client_login'
    except (ValueError, OSError, RuntimeError) as error:
        status = str(error) if isinstance(error, SetupError) else 'local_setup_unavailable'
        result.update(status=status, next_action='offer_managed_or_offline', choices=list(_ALTERNATIVES))
        if status == 'app_storage_unverified':
            result.update(message='I can’t verify that this app and your editor share a lasting private folder. '
                          'I left your files in place. Use an approved connection or secret store, '
                          'or continue offline.', choices=['Use approved connection', *_ALTERNATIVES])
        elif status == 'editor_unavailable':
            result.update(next_action='retry_editor_or_use_alternative',
                          message='I couldn’t open the editor. I kept your file. Would you like me to try again?',
                          choices=['Reopen private file', *_ALTERNATIVES])
        elif status == 'editor_denied':
            result['message'] = 'Opening the editor was denied. I kept the file and won’t try again automatically.'
        elif status == 'profile_encoding':
            result.update(next_action='review_existing_profile_locally',
                          message='I couldn’t read the private API file as UTF-8. Would you like to reopen '
                                  'it locally to save as UTF-8? Keep keys out of chat.',
                          choices=['Reopen private file', *_ALTERNATIVES])
        elif status in ('credentials_incomplete', 'invalid_credential'):
            result.update(next_action='review_existing_profile_locally',
                          message='Some required values are missing or invalid. '
                                  + profile_field_guide(provider)['message'] + ' Would you like me to reopen the private file?',
                          choices=['Reopen private file', *_ALTERNATIVES])
        elif status == 'profile_origin_mismatch':
            result.update(next_action='confirm_profile_and_origin',
                          message='This file belongs to a different API address. I left it unchanged.',
                          choices=['Confirm account and profile', *_ALTERNATIVES])
        elif status == 'unexpected_or_duplicate_setting':
            result.update(message='A field is duplicated or belongs to another format. I left the file unchanged. '
                          + profile_field_guide(provider)['message'])
        elif status == 'local_session_required':
            # Refresh guidance if the host became remote between steps.
            result.update(migration_environment(environment))
        else:
            result['message'] = 'I couldn’t verify a safe private file for this step. Keep credentials out of chat.'
    return result


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, 'Invalid setup arguments. Use --help. Never pass secrets as arguments.\n')


def main(argv=None):
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument('action', choices=('plan', 'prepare', 'check'))
    parser.add_argument('--environment', choices=ENVIRONMENTS, default='auto',
                        help='Execution environment reported by the host. Remote restrictions always apply.')
    parser.add_argument('--provider', choices=sorted(KEYS), required=True)
    parser.add_argument('--profile', required=True, help='Nonsecret local label, e.g. sales-demo')
    parser.add_argument('--origin', required=True, help='Confirmed HTTPS origin. No path or credentials.')
    parser.add_argument('--open-local', action='store_true', help='Open the private file on this computer')
    result = setup_action(**vars(parser.parse_args(argv)))
    print(json.dumps(result))
    return 0 if result['status'] in ('check_connector_first', 'existing_preserved', 'template_created',
                                     'local_values_present', 'review_encoding') else 2


if __name__ == '__main__':
    raise SystemExit(main())
