"""Read-only inspection of explicitly supplied skills directories. No candidate code runs."""
from contextlib import nullcontext
from functools import lru_cache
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tokenize

OAA = 'omni-artifact-accelerator'
DMA = 'data-model-accelerator'
PROTOCOL = 'omni-start-v1'
# Installed roots can contain many other skills. Never discover them by glob.
OAA_SKILLS = tuple('omni-' + name for name in """
artifact-accelerator product-owner data-analyst bi-engineer qa-analyst
app-engineer app-designer dashboard-designer report-designer report-builder
data-storyteller motion-designer branding design-systems artifact-translator
domo-migrator sigma-migrator periscope-migrator metabase-migrator webfocus-migrator
thoughtspot-migrator qlik-migrator microstrategy-migrator cognos-migrator
businessobjects-migrator ssrs-migrator powerbi-paginated-migrator
crystal-reports-migrator backend-handoff 3d-modeler
""".split())
DMA_OPTIONAL = tuple('data-model-' + name for name in
                     'design implement semantic validate deploy package migration-plan'.split())
SHARED = ('scripts/accelerator_start.py', 'scripts/accelerator_setup.py', 'scripts/windows_files.py',
          'references/start-omni.md', 'references/migration-routing.md',
          'scripts/task_routing.py', 'references/task-routing.md')
REQUIRED = {
    OAA: SHARED + ('scripts/analyst_project.py', 'scripts/stage_gates.py', 'scripts/migration_route.py',
                   'references/engagement-entry.md', 'references/work-intent.md',
                   'references/execution-workflow.md', 'references/stage-gates.md', 'references/refactor-impact.md'),
    DMA: SHARED + ('scripts/guided_workflow.py', 'scripts/check_installation.py',
                   'scripts/migration_routing.py', 'references/local-setup.md', 'references/guided-workflow.md',
                   'references/requested-scope-and-consumers.md'),
}
IGNORE = {'.git', '.venv', 'venv', 'node_modules', '__pycache__', '.pytest_cache', '.ruff_cache', '.DS_Store'}
MAX_ENTRIES = 4096
MAX_BYTES = 64 * 1024 * 1024
MAX_FILE = 10 * 1024 * 1024
RECOVERY = {
    'ready': 'Confirm the actual host entry and requested operation before dispatch.',
    'missing': 'Point to the intended existing checkout or installed skills directory.',
    'incomplete': 'Use a complete copy from the selected release. Keep the existing engagement.',
    'drift': 'Review the differences against the chosen reference and preserve local edits.',
    'blocked': 'Resolve unsafe paths, conflicting copies or incompatible startup files before dispatch.',
}


@lru_cache(maxsize=1)
def _windows():
    if os.name != 'nt':
        return None
    # Only trust the verifier's own sibling, never code at --inspect-root.
    spec = importlib.util.spec_from_file_location('_entry_windows', Path(__file__).with_name('windows_files.py'))
    win = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(win)
    return win


def _stat(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError('link or reparse point')
    return info


def _directory(path):
    info = _stat(path)
    if info and not stat.S_ISDIR(info.st_mode):
        raise ValueError('expected directory')
    return bool(info)


def _root(value):
    path = Path(value)
    if '..' in path.parts or (os.name == 'nt' and (path.drive.startswith('\\\\') or
            any(':' in part or part.endswith((' ', '.')) for part in path.parts if part != path.anchor))):
        raise ValueError('unsafe root')
    win = _windows()
    if win:
        if path.anchor and not path.is_absolute() or path.drive and not path.root:
            raise ValueError('ambiguous Windows path')
        path = win.no_links(path)
    path = path.absolute()
    for parent in (*reversed(path.parents), path):
        if not _directory(parent):
            break
    return path


def _read(path, info, limit=MAX_FILE):
    if not info or not stat.S_ISREG(info.st_mode) or info.st_size > limit or info.st_nlink > 1:
        raise ValueError('unsafe or oversized file')
    win = _windows()
    if win:
        raw = win.read_path(path, limit)
        current = _stat(path)
        if (not current or len(raw) != info.st_size or not os.path.samestat(info, current)
                or info.st_mtime_ns != current.st_mtime_ns):
            raise ValueError('file changed')
        return raw
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0)
    with os.fdopen(os.open(path, flags), 'rb') as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not os.path.samestat(before, info):
            raise ValueError('file replaced')
        data = stream.read(info.st_size + 1)
        after = os.fstat(stream.fileno())
    if len(data) != info.st_size or info.st_mtime_ns != after.st_mtime_ns or after.st_size != info.st_size:
        raise ValueError('file changed')
    return data


def _metadata(root):
    path = root.parent / 'package.json'
    info = _stat(path)
    if not info:
        return None, OAA_SKILLS
    manifest = json.loads(_read(path, info, 64 * 1024))
    if not isinstance(manifest, dict) or manifest.get('name') != OAA:
        return None, OAA_SKILLS  # An installed directory can live inside another package.
    names, version = manifest.get('skills'), manifest.get('version')
    if (not isinstance(names, list) or len(names) != len(OAA_SKILLS) or set(names) != set(OAA_SKILLS)
            or not isinstance(version, str) or not re.fullmatch(r'[0-9][\w.+-]{0,63}', version)):
        raise ValueError('incompatible manifest')
    return version, names


def _files(root, names):
    """Walk only portable bundle content, without following directory links."""
    budget = MAX_ENTRIES
    for name in names:
        base = root / name
        if not _directory(base):
            continue
        pending = [(base, 0)]
        while pending:
            folder, depth = pending.pop()
            if depth > 32:
                raise ValueError('depth limit')
            win = _windows()
            pin = win.pinned_directory(folder) if win else nullcontext()
            with pin, os.scandir(folder) as entries:
                for entry in entries:
                    budget -= 1
                    if budget < 0:
                        raise ValueError('entry limit')
                    if depth == 0 and entry.name not in ('SKILL.md', 'scripts', 'references', 'agents', 'assets', 'schemas'):
                        continue
                    path = folder / entry.name
                    info = _stat(path)
                    if info is None or entry.name.startswith('.env') or entry.name.endswith(('.pem', '.key')):
                        raise ValueError('unexpected or sensitive file')
                    if entry.name in IGNORE or entry.name.endswith(('.pyc', '.pyo')):
                        continue
                    if depth == 0 and stat.S_ISDIR(info.st_mode) != (entry.name != 'SKILL.md'):
                        raise ValueError('invalid skill layout')
                    if stat.S_ISDIR(info.st_mode):
                        pending.append((path, depth + 1))
                    else:
                        yield path, info


def _protocol(raw):
    # Ignore examples inside docstrings and comments. Tokenization never imports
    # the inspected module or honors a candidate-supplied source encoding.
    lines = io.StringIO(raw.decode('utf-8-sig')).readline
    matches = [re.fullmatch(r"START_PROTOCOL = '([a-z0-9-]{1,64})'", token.line.rstrip('\r\n'))
               for token in tokenize.generate_tokens(lines)
               if token.type == tokenize.NAME and token.string == 'START_PROTOCOL' and token.start[1] == 0]
    return matches[0][1] if len(matches) == 1 and matches[0] else None


def _snapshot(root, main):
    version, names = _metadata(root) if main == OAA else (None, (DMA,))
    required = {main + '/' + key for key in REQUIRED[main]} | {name + '/SKILL.md' for name in names}
    hashes, invalid, protocol = {}, [], None
    remaining = MAX_BYTES
    for path, info in _files(root, names):
        key = path.relative_to(root).as_posix()
        remaining -= info.st_size
        if remaining < 0:
            raise ValueError('byte limit')
        raw = _read(path, info)
        hashes[key] = hashlib.sha256(raw).hexdigest()
        if key in required and raw.strip():
            required.remove(key)
            if path.name == 'SKILL.md':
                header = raw.decode('utf-8-sig').splitlines()
                if (not header or header[0] != '---' or '---' not in header[1:] or
                        [line for line in header[1:header.index('---', 1)] if line.startswith('name:')]
                        != ['name: ' + path.parent.name]):
                    invalid.append(key)
            elif path.name == 'accelerator_start.py':
                protocol = _protocol(raw)
                if protocol != PROTOCOL:
                    invalid.append(key)
    optional = {}
    if main == DMA:
        for name in DMA_OPTIONAL:
            present = _directory(root / name) and _stat(root / name / 'SKILL.md')
            optional[name] = bool(present and stat.S_ISREG(present.st_mode) and present.st_size)
    return dict(version=version, start_protocol=protocol, missing=sorted(required), invalid=sorted(invalid),
                optional_skills=optional, identity_sha256=hashlib.sha256(
                    json.dumps(hashes, sort_keys=True, separators=(',', ':')).encode()).hexdigest()), hashes


def _revision(root):
    """Read HEAD as an informational label only. Never invoke Git in a candidate."""
    try:
        git = root.parent / '.git'
        if root.name != 'skills' or not _directory(git):
            return None
        def text(path, limit=1024):
            return _read(path, _stat(path), limit).decode('ascii').strip()

        value = text(git / 'HEAD')
        if value.startswith('ref: '):
            ref = value[5:]
            if not re.fullmatch(r'refs/heads/[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*', ref):
                return None
            if any(part.startswith('.') or part.endswith('.') for part in ref.split('/')):
                return None
            path = _root((git / ref).parent) / Path(ref).name
            if _stat(path):
                value = text(path)
            else:
                value = next((line.split(' ', 1)[0] for line in text(git / 'packed-refs', 1048576).splitlines()
                              if line.partition(' ')[2] == ref), '')
        return value if re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', value) else None
    except (OSError, ValueError):
        return None


def _inspect(main, supplied, references):
    result = dict(skill=main, root=None, revision=None, version=None, start_protocol=None, identity_sha256=None,
                  missing=[], changed=[], extra=[], invalid=[], optional_skills={}, duplicates=[],
                  comparison='unknown', status='missing')
    try:
        roots = [path for path in dict.fromkeys(map(_root, supplied)) if _directory(path / main)]
        if not roots:
            result['missing'] = [main]
            return result
        result['root'] = str(roots[0])
        info, files = _snapshot(roots[0], main)
        result.update(info)
        result['revision'] = _revision(roots[0])
        # Both releases must carry the exact same first-party startup code.
        result['entry_hashes'] = [files.get(main + '/scripts/' + f)
                                  for f in ('accelerator_start.py', 'accelerator_setup.py')]
        for root in roots[1:]:
            other, alternate = _snapshot(root, main)
            conflict = files != alternate or _version_differs(info, other)
            result['duplicates'].append(dict(root=str(root), conflict=conflict))
            if conflict:
                result['root'] = None
                result['status'] = 'blocked'
                return result
        result['status'] = 'blocked' if info['invalid'] else 'incomplete' if info['missing'] else 'ready'
        if references:
            paths = list(dict.fromkeys(map(_root, references)))
            expected = [path for path in paths if _directory(path / main)]
            if not expected:
                # One reference can be scoped to just the other installed bundle.
                other = DMA if main == OAA else OAA
                if not (all(_directory(p / other) for p in paths)
                        and any(_directory(_root(p) / other) for p in supplied)):
                    raise ValueError('missing reference')
                return result
            reference, verified = _snapshot(expected[0], main)
            if reference['missing'] or reference['invalid']:
                raise ValueError('incomplete or conflicting references')
            for path in expected[1:]:
                other, alternate = _snapshot(path, main)
                if verified != alternate or _version_differs(reference, other):
                    raise ValueError('conflicting references')
            missing = sorted(set(info['missing']) | (verified.keys() - files.keys()))
            extra = sorted(files.keys() - verified.keys())
            changed = sorted(key for key in files.keys() & verified.keys() if files[key] != verified[key])
            if _version_differs(info, reference):
                changed.append('package.json')
            result.update(reference_root=str(expected[0]), reference_sha256=reference['identity_sha256'],
                          reference_version=reference['version'], missing=missing, extra=extra, changed=changed,
                          comparison='different' if missing or changed or extra else 'match')
            if result['status'] == 'ready' and result['comparison'] == 'different':
                result['status'] = 'drift'
    except (OSError, ValueError, TypeError, RecursionError, tokenize.TokenError, SyntaxError):
        result.update(status='blocked', comparison='unavailable')
    return result


def _distinct(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError('duplicate key')
    return result


def check_manifest(setup, path):
    """Check the operator-selected pair as data. Never load code or change an active project."""
    path = _root(Path(path).parent) / Path(path).name
    manifest = json.loads(_read(path, _stat(path), 16384), object_pairs_hook=_distinct)
    if (not isinstance(manifest, dict) or set(manifest) != {'schema', 'packages'}
            or manifest['schema'] != 'omni-pair.v1' or not isinstance(manifest['packages'], dict)
            or set(manifest['packages']) != {'oaa', 'dma'}):
        raise ValueError('invalid release pair')
    mismatch = []
    for name in ('oaa', 'dma'):
        expected = manifest['packages'][name]
        if (not isinstance(expected, dict) or set(expected) != {'revision', 'identity_sha256'}
                or not isinstance(expected['revision'], str)
                or not re.fullmatch(r'[a-f0-9]{40}|[a-f0-9]{64}', expected['revision'])
                or not isinstance(expected['identity_sha256'], str)
                or not re.fullmatch('[a-f0-9]{64}', expected['identity_sha256'])):
            raise ValueError('invalid release identity')
        actual = setup[name]
        # Installed copies may lack .git. Require the same reviewed bytes in either mode.
        if (actual['status'] != 'ready' or actual['identity_sha256'] != expected['identity_sha256']
                or actual['revision'] is not None and actual['revision'] != expected['revision']):
            mismatch.append(name)
    return {'status': 'drift' if mismatch else 'match', 'mismatch': mismatch,
            'revisions': {name: row['revision'] for name, row in manifest['packages'].items()}}


def _version_differs(left, right):
    return None not in (left['version'], right['version']) and left['version'] != right['version']


def inspect_setup(skills_root, *, companion_root=None, reference_root=None, companion_reference_root=None, host='unknown'):
    """Report local availability only. A supplied reference is a comparison, never an update."""
    roots = [skills_root] + ([companion_root] if companion_root is not None else [])
    references = [path for path in (reference_root, companion_reference_root) if path is not None]
    result = dict(host=host, host_activation='unknown', native_integration='unknown',
                  qualification='local_files_only', expected_protocol=PROTOCOL)
    for key, main in (('oaa', OAA), ('dma', DMA)):
        row = _inspect(main, roots, references)
        row['recovery'] = RECOVERY[row['status']]
        result[key] = row
    result['pair'] = 'unavailable'
    if all(result[k]['status'] == 'ready' for k in ('oaa', 'dma')):
        result['pair'] = ('compatible_entry' if result['oaa']['entry_hashes'] == result['dma']['entry_hashes']
                          else 'entry_mismatch')
    return result


# Evidence about tools is advisory. Do not run executables, read credentials,
# contact a service or dispatch work while determining the next step.
NEEDS = ('source-read', 'omni-read', 'query', 'model-update', 'dashboard-write',
         'app-write', 'publish', 'engineering-release', 'render')
ROUTES = ('auto', 'offline', 'mcp', 'cli', 'api')
OBSERVED = [route + ':' + key for key in NEEDS for route in ('mcp', 'cli', 'api', 'runner')]
WINDOWS_RUNNER = {'model-update', 'dashboard-write', 'app-write', 'publish', 'query', 'engineering-release'}


def _work_parent(path, setup):
    """Validate an existing parent. The owning workflow creates the private child."""
    if path is None:
        return None
    parent = _root(path)
    if not parent.is_dir():
        raise ValueError('missing work parent')
    for key in ('oaa', 'dma'):
        selected = setup[key]['root']
        if selected:
            skills = Path(selected)
            checkout = (skills.parent.name in ('Data-Model-Accelerator', 'Omni-Artifact-Accelerator')
                        or (skills.parent / '.git').exists() or (skills.parent / 'AGENTS.md').is_file())
            root = skills.parent if skills.name == 'skills' and checkout else skills
            if parent == root or root in parent.parents:
                raise ValueError('project inside checkout')
    win = _windows()
    if win:
        for name in ('OneDrive', 'OneDriveCommercial', 'OneDriveConsumer'):
            sync = os.environ.get(name)
            if sync and (parent == Path(sync) or Path(sync) in parent.parents):
                raise ValueError('use an unsynced work parent')
        win.check_workspace(parent)
    return str(parent)


def check_task(setup, parent, needs, observed, route):
    if route not in ROUTES or any(n not in NEEDS for n in needs) or any(o not in OBSERVED for o in observed):
        raise ValueError('unknown operation or route')
    holds = []
    def hold(step, message):
        holds.append({'step': step, 'recovery': message})

    win = _windows() is not None
    if sys.version_info < (3, 9):
        hold('python', 'Select an approved Python 3.9 or later interpreter.')
    if setup['host'] == 'unknown':
        hold('host', 'Identify the active assistant and verify the loaded copy before dispatch.')
    try:
        selected = _work_parent(parent, setup)
    except (ValueError, OSError):
        selected = None
    if not selected:
        hold('workspace', 'Select an existing local project parent outside the checkouts. Keep saved projects in place.')
    steps = {}
    for key in dict.fromkeys(needs):
        # A route describes one specific observed capability, never general access.
        choices = ('runner',) if key in ('render', 'engineering-release') else ('mcp', 'cli', 'api', 'runner')
        if route == 'offline' and key != 'render':
            choices = ()
        elif route != 'auto' and key not in ('render', 'engineering-release'):
            choices = (route,)
        matches = [r for r in choices if r + ':' + key in observed]
        selected_route = next(iter(matches), None)
        if win and route == 'auto' and selected_route == 'cli' and 'api' in matches:
            selected_route = 'api'
        # A verified runner can carry an explicitly selected connection, but
        # runner discovery must never substitute for a missing selected tool.
        has_runner = 'runner:' + key in observed and route != 'offline'
        if win and key in WINDOWS_RUNNER and 'runner' in matches:
            selected_route = 'runner'
        if win and key in WINDOWS_RUNNER and (not has_runner or not matches):
            status = 'runner_required'
            hold(key, 'Check the approved signed model runner and existing development branch.'
                 if key in ('model-update', 'query') else
                 'Keep the local candidate. Check the approved host for this exact operation.')
        elif not matches:
            status = 'unobserved'
            hold(key, 'Check the approved renderer and time zone support.' if key == 'render' else
                 'Use the approved release runner.' if key == 'engineering-release' else
                 'Use retained source evidence or confirm a read-only source connection.' if key == 'source-read' else
                 'Confirm a connection for this operation or continue with local evidence.')
        elif win and selected_route == 'cli' and not has_runner:
            status = 'windows_cli_preview'
            hold(key, 'Check the approved Windows host for this CLI operation. A version check alone is insufficient.')
        else:
            status = 'requires_verification'
        steps[key] = {'route': selected_route, 'status': status}
        if win and has_runner and matches:
            steps[key]['runner_observed'] = True
    return {'platform': sys.platform, 'python': '.'.join(map(str, sys.version_info[:3])),
            'work_parent': selected, 'operations': steps, 'route': route,
            'holds': holds, 'first_hold': holds[0] if holds else None,
            'verified_access': False, 'authorizes_write': False, 'workspace_created': False}
