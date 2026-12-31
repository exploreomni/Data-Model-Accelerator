"""Read-only inspection of explicitly supplied skills directories. No candidate code runs."""
from contextlib import nullcontext
from datetime import datetime, timezone
from functools import lru_cache
import errno
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
import tempfile
import tokenize

OAA = 'omni-artifact-accelerator'
DMA = 'data-model-accelerator'
PROTOCOL = 'omni-start-v1'
# Setup runs independently of the managed workflow. Keep this portable copy
# in sync with the managed rule without importing code from inspected skills.
DEPENDENCY_RULE = 'For all migrations, refactors and new builds, vet direct, transitive and bundled dependencies before adding, changing or loading them. Check reuse, provenance, license, advisories and exact version and SHA-256 pins. Require scoped human approval. Hold the affected step if evidence is missing.'
QA_DEBUG_RULE = (
    "Never run diagnostics on third-party pages or load scripts from a CDN to debug. "
    "Use synthetic data only in an approved, isolated offline runner with outbound traffic blocked. "
    "Require explicit approval for exact version and integrity pins before loading dependencies. "
    "If unavailable, stop that test and report it unverified. Preserve authorized native Omni App resources and governed QA."
)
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
          'scripts/dependency_review.py', 'references/dependency-vetting.md',
          'references/start-omni.md', 'references/migration-routing.md',
          'scripts/interview_decisions.py', 'scripts/interview_draft.py', 'references/interview-decisions.md',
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


# Compatibility forecast only. Long-path-aware readers can open larger paths.
# Lengths are UTF-16 units below skills/ for a full release, including examples.
SKILL_TAIL = {'dma': 123, 'oaa': 71}
# Only estimate the previous layout when we cannot identify a complete copy.
PREVIOUS_DMA_TAIL = 145
WINDOWS_PATH_HELP = (
    'Windows could not open a path this long. I can check a shorter private local folder '
    'and retry with the same reviewed versions. Your original files, saved work and '
    'credentials stay in place. Would you like me to check a shorter folder?')
# Include the full candidate digest and the Windows atomic writer's temporary
# leaf. Counting just intent.json misses the longest part of a managed preview.
_NATIVE_WRITE = '.omni-native/executions/' + '0' * 64 + '/.oaa-' + '0' * 32
WORK_TAIL = 'engagement/' + _NATIVE_WRITE
TEMP_TAIL = 'o-00000000/p/tmp00000000/p/' + _NATIVE_WRITE


def windows_path_error(error):
    if sys.platform != 'win32' or not isinstance(error, OSError):
        return False
    code = getattr(error, 'winerror', None)
    return code == 206 or (code is None and error.errno == errno.ENAMETOOLONG)


def windows_path_advice(*, dma=None, oaa=None, work_parent=None, temporary=None, unverified=()):
    """Estimate a proposed layout without probing, creating or disclosing any paths."""
    # Leave space for the terminating NUL. Use representative staging and
    # validation paths, not a hard limit on existing projects or user names.
    risks = {}
    dma_tail = max(PREVIOUS_DMA_TAIL, SKILL_TAIL['dma']) if 'dma' in unverified else SKILL_TAIL['dma']
    for area, base, tail in (('dma', dma, dma_tail), ('oaa', oaa, SKILL_TAIL['oaa']),
                             ('workspace', work_parent, len(WORK_TAIL)), ('temporary', temporary, len(TEMP_TAIL))):
        if not base:
            continue
        path = PureWindowsPath(os.fsdecode(base)) / ('x' * tail)
        units = len(str(path).encode('utf-16-le', errors='surrogatepass')) // 2
        if units >= 260:
            risks[area] = units - 259
    if risks:
        return dict(reason='windows_path_risk', excess_units=risks, blocking=False,
                    recovery='Some tools may need shorter paths. I can check a shorter private local '
                             'folder before the next step. Your existing files stay in place.')


def _temporary_hint():
    # gettempdir() can write a probe. Use only cached or configured locations.
    hint = tempfile.tempdir or next((os.environ[k] for k in ('TMPDIR', 'TEMP', 'TMP') if os.environ.get(k)), None)
    return os.path.abspath(os.fsdecode(hint)) if hint else None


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


def _read(path, info, limit=MAX_FILE, *, parent=None):
    if not info or not stat.S_ISREG(info.st_mode) or info.st_size > limit or info.st_nlink > 1:
        raise ValueError('unsafe or oversized file')
    win = _windows()
    if win:
        if parent is None:
            raw = win.read_path(path, limit)
        else:
            # The scan holds this directory open through the read. Revalidate
            # the leaf and use the same bounded child reader as read_path.
            checked = win.canonical_path(path)
            if checked.parent != parent.path:
                raise ValueError('unexpected directory')
            raw = win.read(parent, checked.name, limit)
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
            with pin as parent, os.scandir(folder) as entries:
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
                        yield path, info, parent


def _protocol(raw):
    # Ignore examples inside docstrings and comments. Tokenization never imports
    # the inspected module or honors a candidate-supplied source encoding.
    lines = io.StringIO(raw.decode('utf-8-sig')).readline
    matches = [re.fullmatch(r"START_PROTOCOL = '([a-z0-9-]{1,64})'", token.line.rstrip('\r\n'))
               for token in tokenize.generate_tokens(lines)
               if token.type == tokenize.NAME and token.string == 'START_PROTOCOL' and token.start[1] == 0]
    return matches[0][1] if len(matches) == 1 and matches[0] else None


# Only these reviewed fixture manifests can nominate additional synthetic files.
# Never walk examples, accept a replacement manifest's paths or run its oracle.
FIXTURES = {
    'looker-omni-e2e/test-plan.json': '7e4ae4b2410bf715ef84ec5d3e2affe125526b09df6a01167d6b4d240bd7fd83',
    'hex-omni-e2e/test-plan.json': 'ecdff275f89e47772974c87d920f8f9b33046a468979f3384bbc7b95ff78f148',
    'pbi/test-plan.json': '670c227999dd4e52dd3ffaf12def2dba9483e0b5a941336722415f5e93bb353b',
    'tableau-omni-e2e/test-plan.json': '6e57e2bf402cb362aee406977f9634f93cb3ebd2835a458ebc55265024a4451b',
    'dbt-rental-trial/fixture-pins.json': '949da545e29bee2fcc6bbc37449a4f8746d6fdcf0065d37edb4ebe7014ebdeb6',
    'dbt-retail-holdout/holdout-pins.json': '25b64ec2ec9a4fbf33aef4dcbeb1b5d9e30ba7303198c390a76e377ad29ce384',
    'dbt-retail-holdout/expected/oracle-manifest.json': '10b1d921bd16490a000d1dbede1464b7152151f01e0f599c223e1ee3e3c548b1',
}
CHECKOUT_HELP = ('This copy has changed file contents or line endings. I can open a clean copy beside it '
                 'and check it against the reviewed release. Keep your edits and saved work in place. '
                 'Would you like me to do that?')


def _fixtures(folder):
    if not _directory(folder):
        return 'absent'
    seen = 0
    remaining = MAX_BYTES
    checked = set()

    def verify(path, pin):
        nonlocal remaining
        if path.parent not in checked:
            _root(path.parent)
            checked.add(path.parent)
        info = _stat(path)
        if info is None or info.st_size > remaining:
            return None
        remaining -= info.st_size
        raw = _read(path, info)
        return raw if hashlib.sha256(raw).hexdigest() == pin else None

    plans = FIXTURES
    # Saved releases may still use the previous layout. Verify its own exact
    # manifest. A partial update containing both layouts needs a clean copy.
    if _directory(folder / 'powerbi-omni-e2e'):
        if _directory(folder / 'pbi'):
            return 'different'
        plans = dict(FIXTURES)
        plans.pop('pbi/test-plan.json')
        plans['powerbi-omni-e2e/test-plan.json'] = 'c2f6c28b76c2836874157a99ced3c7df60caf69956740539f84d2fdde2db329b'

    for relative, pin in plans.items():
        plan = folder / relative
        if not _directory(folder / Path(relative).parts[0]):
            continue  # Some skill installations exclude whole example sets.
        raw = verify(plan, pin)
        if raw is None:
            return 'different'
        seen += 1
        obj = json.loads(raw)
        files = obj.get('frozen_input_hashes', obj.get('files'))
        items = files.items() if isinstance(files, dict) else ((x['path'], x['sha256']) for x in files)
        if any(verify(plan.parent / name, digest) is None for name, digest in items):
            return 'different'
    return 'match' if seen == len(FIXTURES) else 'partial' if seen else 'absent'


def _snapshot(root, main):
    version, names = _metadata(root) if main == OAA else (None, (DMA,))
    required = {main + '/' + key for key in REQUIRED[main]} | {name + '/SKILL.md' for name in names}
    hashes, invalid, protocol = {}, [], None
    crlf = 0
    remaining = MAX_BYTES
    for path, info, parent in _files(root, names):
        key = path.relative_to(root).as_posix()
        remaining -= info.st_size
        if remaining < 0:
            raise ValueError('byte limit')
        raw = _read(path, info, parent=parent)
        hashes[key] = hashlib.sha256(raw).hexdigest()
        if path.suffix.lower() in {'.md', '.py', '.txt', '.json', '.yaml', '.yml', '.js', '.css', '.html', '.svg'}:
            crlf += int(b'\r\n' in raw)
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
                crlf_files=crlf, fixture_pins=_fixtures(root / DMA / 'examples') if main == DMA else 'absent',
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
    except (OSError, ValueError) as error:
        if windows_path_error(error):
            raise
        return None


def _stage_comparison(roots, references):
    """Compare only known DMA stages, as data, during installation review."""
    def snapshot(root):
        stages = {name: {} for name in DMA_OPTIONAL}
        remaining = MAX_BYTES
        for path, info, parent in _files(root, DMA_OPTIONAL):
            remaining -= info.st_size
            if remaining < 0:
                raise ValueError('byte limit')
            name = path.relative_to(root).parts[0]
            raw = _read(path, info, parent=parent)
            key = path.relative_to(root / name).as_posix()
            if key == 'SKILL.md' and not raw.strip():
                continue
            stages[name][key] = hashlib.sha256(raw).digest()
        return stages

    installed = [snapshot(root) for root in roots]
    reviewed = [snapshot(path) for path in references]
    result = {}
    for name in DMA_OPTIONAL:
        reference = reviewed[0][name]
        if 'SKILL.md' not in reference or any(row[name] != reference for row in reviewed[1:]):
            result[name] = 'unverified'
        elif not any(row[name] for row in installed):
            result[name] = 'missing'
        else:
            result[name] = 'match' if all(row[name] == reference for row in installed) else 'different'
    return result


def _inspect(main, supplied, references, *, compare_stages=False, aibi=False):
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
        # A joint interview must interpret corrections and handoffs identically.
        # Compare only the shared contract, using hashes from this inspection.
        result['entry_hashes'] = [files.get(main + '/' + f) for f in (
            'scripts/accelerator_start.py', 'scripts/accelerator_setup.py', 'scripts/dependency_review.py',
            'scripts/interview_decisions.py', 'scripts/interview_draft.py',
            'references/interview-decisions.md', 'references/dependency-vetting.md')]
        # Compare the migration setup pair separately. Other workflows and
        # pinned projects don't acquire a new credential prerequisite.
        result['profile_hashes'] = [files.get(main + '/' + name)
                                    for name in ('scripts/api_setup.py', 'references/api-setup.md')]
        if aibi:
            result['aibi_hashes'] = [files.get(main + '/' + name)
                                     for name in ('references/source-catalog.md', AIBI_GUIDE,
                                                  'scripts/databricks_aibi_migration.py', 'scripts/databricks_aibi_review.py',
                                                  'scripts/databricks_aibi_reader.py', 'scripts/databricks_aibi_access.py',
                                                  'scripts/databricks_aibi_cases.py', 'scripts/databricks_aibi_results.py',
                                                  'scripts/databricks_aibi_visual.py', 'scripts/databricks_aibi_validation.py',
                                                  'scripts/databricks_aibi_readback.py', 'scripts/databricks_aibi_build.py',
                                                  'scripts/migration_chat_review.py')]
            readers = (('omni-artifact-translator/scripts/databricks_aibi_capture.py',
                        'omni-artifact-translator/scripts/databricks_aibi_content.py',
                        main + '/scripts/databricks_aibi_proposal.py', main + '/scripts/databricks_aibi_drift.py',
                        main + '/scripts/databricks_aibi_source.py', main + '/scripts/databricks_aibi_exports.py',
                        main + '/scripts/databricks_aibi_candidate.py', main + '/scripts/databricks_aibi_authoring.py')
                       if main == OAA else
                       (main + '/scripts/databricks_aibi_model.py', main + '/scripts/databricks_aibi_branch.py',
                        main + '/scripts/source_adapters/databricks.py'))
            result['aibi_available'] = all(files.get(key) not in (None, hashlib.sha256(b'').hexdigest())
                                           for key in readers)
        for root in roots[1:]:
            other, alternate = _snapshot(root, main)
            conflict = (files != alternate or _version_differs(info, other)
                        or other['fixture_pins'] == 'different')
            result['duplicates'].append(dict(root=str(root), conflict=conflict))
            if conflict:
                result['root'] = None
                result['status'] = 'blocked'
                return result
        result['status'] = 'blocked' if info['invalid'] else 'incomplete' if info['missing'] else 'ready'
        if result['status'] == 'ready' and (info['crlf_files'] or info['fixture_pins'] == 'different'):
            result['status'] = 'drift'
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
            if (reference['missing'] or reference['invalid'] or reference['crlf_files']
                    or reference['fixture_pins'] == 'different'):
                raise ValueError('incomplete or conflicting references')
            for path in expected[1:]:
                other, alternate = _snapshot(path, main)
                if (verified != alternate or _version_differs(reference, other)
                        or other['fixture_pins'] == 'different'):
                    raise ValueError('conflicting references')
            if compare_stages and main == DMA:
                result['stage_comparison'] = _stage_comparison(roots, expected)
            missing = sorted(set(info['missing']) | (verified.keys() - files.keys()))
            extra = sorted(files.keys() - verified.keys())
            changed = sorted(key for key in files.keys() & verified.keys() if files[key] != verified[key])
            if _version_differs(info, reference):
                changed.append('package.json')
            result.update(reference_root=str(expected[0]), reference_sha256=reference['identity_sha256'],
                          reference_version=reference['version'], missing=missing, extra=extra, changed=changed,
                          comparison='different' if missing or changed or extra or result['status'] == 'drift' else 'match')
            if result['status'] == 'ready' and result['comparison'] == 'different':
                result['status'] = 'drift'
    except (OSError, ValueError, TypeError, RecursionError, tokenize.TokenError, SyntaxError) as exc:
        result.update(status='blocked', comparison='unavailable')
        if windows_path_error(exc):
            result['reason'] = 'windows_path_too_long'
    return result


def _distinct(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError('duplicate key')
    return result


def check_manifest(setup, path, *, include_digests=False):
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
    result = {'status': 'drift' if mismatch else 'match', 'mismatch': mismatch,
              'revisions': {name: row['revision'] for name, row in manifest['packages'].items()}}
    if include_digests:
        result['digests'] = {name: row['identity_sha256'] for name, row in manifest['packages'].items()}
    return result


def _version_differs(left, right):
    return None not in (left['version'], right['version']) and left['version'] != right['version']


def inspect_setup(skills_root, *, companion_root=None, reference_root=None, companion_reference_root=None,
                  host='unknown', compare_stages=False, aibi=False):
    """Report local availability only. A supplied reference is a comparison, never an update."""
    roots = [skills_root] + ([companion_root] if companion_root is not None else [])
    references = [path for path in (reference_root, companion_reference_root) if path is not None]
    result = dict(host=host, host_activation='unknown', native_integration='unknown',
                  qualification='local_files_only', expected_protocol=PROTOCOL,
                  dependency_policy=dict(rule=DEPENDENCY_RULE, review='required_before_use',
                                         execution_authorized=False, install_authorized=False))
    for key, main in (('oaa', OAA), ('dma', DMA)):
        row = _inspect(main, roots, references, compare_stages=compare_stages, aibi=aibi)
        row['integrity'] = ('changed' if row['status'] == 'drift' else
                            'reference_match' if row['comparison'] == 'match' else 'unverified')
        row['recovery'] = CHECKOUT_HELP if row['status'] == 'drift' else RECOVERY[row['status']]
        if row.get('reason') == 'windows_path_too_long':
            row['recovery'] = WINDOWS_PATH_HELP
        result[key] = row
    result['pair'] = 'unavailable'
    if all(result[k]['status'] == 'ready' for k in ('oaa', 'dma')):
        result['pair'] = ('compatible_entry' if result['oaa']['entry_hashes'] == result['dma']['entry_hashes']
                          else 'entry_mismatch')
    elif all(result[k]['status'] in ('ready', 'drift') for k in ('oaa', 'dma')):
        result['pair'] = 'entry_mismatch'
    if aibi and result['pair'] == 'compatible_entry':
        shared = result['oaa']['aibi_hashes']
        if (not all(shared) or hashlib.sha256(b'').hexdigest() in shared or shared != result['dma']['aibi_hashes']
                or not all(result[k]['aibi_available'] for k in ('dma', 'oaa'))):
            result['pair'] = 'entry_mismatch'
    return result


# Evidence about tools is advisory. Do not run executables, read credentials,
# contact a service or dispatch work while determining the next step.
SOURCE_READS = ('source-read', 'source-definition', 'source-sql', 'source-lineage')
NEEDS = (*SOURCE_READS, 'omni-read', 'omni-query', 'query', 'model-update', 'dashboard-write',
         'app-write', 'publish', 'engineering-release', 'render')
ROUTES = ('auto', 'offline', 'mcp', 'cli', 'api')
OBSERVED = [route + ':' + key for key in NEEDS for route in ('mcp', 'cli', 'api', 'runner')]
WINDOWS_RUNNER = {'model-update', 'dashboard-write', 'app-write', 'publish', 'query', 'engineering-release'}

# Platforms are independent of connectors, product availability and delivery surfaces.
AIBI_GUIDE = 'references/databricks-aibi-migration.md'
BI_SOURCES = {
    'businessobjects':'SAP BusinessObjects', 'cognos':'IBM Cognos Analytics', 'crystal':'Crystal Reports',
    'databricks_aibi':'Databricks AI/BI',
    'domo':'Domo', 'hex':'Hex', 'lightdash':'Lightdash', 'looker':'Looker', 'metabase':'Metabase',
    'microstrategy':'MicroStrategy / Strategy', 'periscope':'Periscope / Sisense CDT',
    'powerbi':'Power BI', 'powerbi_paginated':'Power BI paginated', 'qlik':'Qlik Cloud / Sense',
    'sigma':'Sigma', 'ssrs':'SSRS', 'tableau':'Tableau', 'thoughtspot':'ThoughtSpot', 'webfocus':'WebFOCUS',
}
MODEL_SOURCES = {
    'bigquery':'BigQuery', 'clickhouse':'ClickHouse', 'coalesce':'Coalesce', 'databricks':'Databricks',
    'dbt':'dbt', 'fabric':'Microsoft Fabric', 'motherduck':'MotherDuck', 'redshift':'Redshift',
    'snowflake':'Snowflake', 'sqlserver':'SQL Server / T-SQL',
}
SOURCES = {**BI_SOURCES, **MODEL_SOURCES, 'other':'Other or unsure'}
READ_LABELS = {'source-read':'source metadata', 'source-definition':'source definitions',
               'source-sql':'existing SQL text', 'source-lineage':'source lineage', 'omni-read':'Omni metadata'}


def platform_id(value):
    """Accept free text without echoing unknown input or inferring an adapter from a substring."""
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ValueError('expected a source platform')
    def token(text):
        return re.sub(r'[\s_./-]+', '', text.casefold())
    aliases = {'databrickslakeview':'databricks_aibi',
               'strategy':'microstrategy', 'sisensecdt':'periscope', 'qliksense':'qlik',
               'qlikcloud':'qlik', 'ibmcognos':'cognos', 'pbix':'powerbi', 'tsql':'sqlserver'}
    for key, label in SOURCES.items():
        if token(value) in (token(label), token(key)):
            return key
    return aliases.get(token(value), 'other')


def draft_platform_id(value):
    """An unlisted name saved before this pilot must not select it on transfer."""
    key = platform_id(value)
    return 'other' if key == 'databricks_aibi' and value != key else key


def aibi_request(source, connections, guided, intent):
    """Redesign and an explicitly chosen importer retain the regular workflow."""
    return (guided and intent == 'migration' and source is not None and platform_id(source) == 'databricks_aibi'
            and not (isinstance(connections, dict) and 'workflow' in connections))


def operation_routes(route, source_route=None, omni_route=None, operation_route=()):
    """Explicit operation wins over side, then the original global policy."""
    if route not in ROUTES or any(r is not None and r not in ROUTES for r in (source_route, omni_route)):
        raise ValueError('unknown route')
    result = {}
    for name in NEEDS:
        side = source_route if name in SOURCE_READS else omni_route
        if side and name not in ('render', 'engineering-release'):
            result[name] = side
    explicit = operation_route.items() if isinstance(operation_route, dict) else (
        item.split('=', 1) for item in operation_route)
    seen = set()
    for key, value in explicit:
        if (key in seen or key not in NEEDS or value not in ROUTES
                or key in ('render', 'engineering-release')):
            raise ValueError('unknown or duplicate operation override')
        seen.add(key)
        result[key] = value
    if route == 'offline' and any(value != 'offline' for value in result.values()):
        raise ValueError('offline route excludes live operations')
    return result


def _account(value, allowed):
    """Parse host-reported public metadata only. Never read connector data or credentials."""
    if (not isinstance(value, dict) or not {'id','route','platform','operations'} <= value.keys()
            or value.keys() - {'id','route','platform','operations','label','identity','scope','api_profile'}
            or value['route'] not in ('mcp','cli','api')
            or value.get('identity', 'unknown') not in ('unknown','verified','mismatch')
            or not isinstance(value['operations'], list)
            or any(key not in allowed for key in value['operations'])):
        raise ValueError('invalid connection metadata')
    for name in ('id','platform','scope','label'):
        if name not in value:
            continue
        text = value[name]
        if (not isinstance(text, str) or not text.strip() or len(text) > 96
                or not re.fullmatch(r'[\w .(),·/-]+', text)
                or re.search(r'(?i)\b(bearer|password|token|secret|api[_ -]?key)\b|[A-Za-z0-9_-]{40}', text)):
            raise ValueError('use short public aliases only')
    if 'api_profile' in value:
        # Only the public, origin-bound reference returned by a local check.
        ref = value['api_profile']
        provider = 'omni' if value['platform'].casefold() == 'omni' else platform_id(value['platform'])
        if (value['route'] != 'api' or type(ref) is not dict or set(ref) != {'provider','profile','origin'}
                or ref['provider'] != provider):
            raise ValueError('invalid profile binding')
        _api_helper().public_profile_reference(provider, ref['profile'], ref['origin'])
    return value


def _side(report, side, platform):
    if not isinstance(report, dict) or report.keys() - {'accounts','selected','consent','api_available','declined_api'}:
        raise ValueError('unsupported connection report')
    accounts = report.get('accounts')
    allowed = SOURCE_READS if side == 'source' else ('omni-read',)
    if not isinstance(accounts, list) or len(accounts) > 32:
        raise ValueError('invalid connection scope')
    for key, expected in (('api_available', list), ('declined_api', list), ('selected', dict), ('consent', dict)):
        field = report.get(key, expected())
        if not isinstance(field, expected) or any(op not in allowed for op in field):
            raise ValueError('invalid connection scope')
        if expected is dict and any(not isinstance(value, str) or not value for value in field.values()):
            raise ValueError('invalid selection or consent')
    scoped = [_account(account, allowed) for account in accounts]
    if len({a['id'] for a in scoped}) != len(scoped):
        raise ValueError('duplicate connection identity')
    return [a for a in scoped if (a['platform'].casefold() == 'omni' if side == 'omni' else
            platform != 'other' and platform_id(a['platform']) == platform)]


def _omni_options(routes):
    """A method choice is advice only. The host must still check the operation and access."""
    return ['Use Omni MCP' if 'mcp' in routes else 'Connect Omni MCP',
            'Use Omni CLI' if 'cli' in routes else 'Set up Omni CLI (install if needed)']


def _read_choice(key, route, platform, side, report, accounts, scope=None, *, observed=(), environment='auto'):
    if route == 'offline':
        return {'status':'retained_evidence'}
    if report is None:
        return {'status':'inspect_tools'}
    if route == 'api' and key in report.get('declined_api', []):
        return {'status':'deferred'}
    available = [a for a in accounts if key in a['operations']]
    requested = report.get('selected', {}).get(key)
    # Never change a selected account or default to a new API integration.
    if requested is not None:
        available = [a for a in available if a['id'] == requested]
    # Keep a detected Omni CLI visible, but never ask for consent to use an
    # unqualified operation. Source-tool selection retains its own priority.
    blocked_cli = (_windows() is not None and 'runner:' + key not in observed
                   and any(a['route'] == 'cli' for a in available))
    show_cli = (blocked_cli and side == 'omni' and route == 'auto' and requested is None
                and any(a['route'] == 'mcp' for a in available))
    if blocked_cli and not show_cli:
        available = [a for a in available if a['route'] != 'cli']
        if route == 'cli' or (route == 'auto' and requested is not None):
            return {'status':'connection_unavailable'}
    # A previously selected private profile follows this operation only.
    # Seeing an API in an inventory is never consent to switch methods.
    if (route == 'auto' and requested is not None and available and 'api_profile' in available[0]):
        if key in report.get('declined_api', []):
            return {'status':'deferred'}
        route = 'api'
    methods = ('mcp','cli') if route == 'auto' else (route,)
    matches = []
    for method in methods:
        matches.extend(a for a in available if a['route'] == method)
        if matches and side == 'source':
            break  # Leave source connector routing unchanged.
    if not matches:
        if requested is not None:
            return {'status':'selection_unavailable'}
        if key in report.get('declined_api', []):
            return {'status':'deferred'}
        if route == 'api' and key in report.get('api_available', []):
            return {'status':'prepare_api'}
        if route == 'auto' and (key in report.get('api_available', [])
                               or any(a['route'] == 'api' for a in available)):
            return {'status':'offer_api'}
        if blocked_cli and route == 'auto':
            return {'status':'connection_unavailable'}
        return {'status':'missing_capability'}
    if len(matches) > 1:
        if side == 'omni':
            # Discovery of another method must not invalidate a confirmed account.
            if report.get('consent', {}).get(key):
                for account in matches:
                    if show_cli and account['route'] == 'cli':
                        continue
                    row = _account_choice(account, key, platform, side, report, scope, environment)
                    if row['status'] in ('reported_match', 'verify_identity'):
                        return row
            return {'status':'select_account', 'methods':sorted({a['route'] for a in matches}), 'choices':{
                a['id']: 'Omni ' + a['route'].upper() + ' · ' + (a.get('label') or 'Unlabelled account')
                         + (' (setup needed for this step)' if show_cli and a['route'] == 'cli' else '')
                for a in matches}}
        return {'status':'select_account', 'choices':{a['id']:a.get('label') or 'Unlabelled account' for a in matches}}
    return _account_choice(matches[0], key, platform, side, report, scope, environment)


def _account_choice(account, key, platform, side, report, scope, environment):
    result = {'account':account['id'], 'label':account.get('label') or 'Unlabelled account',
              'route':account['route']}
    if account.get('identity') == 'mismatch':
        return dict(result, status='identity_mismatch')
    if 'api_profile' in account:
        if _api_helper().migration_environment(environment)['environment'] != 'local':
            return {'status':'connection_unavailable'}
        # Include the binding in the consent digest. A different provider,
        # nickname or origin invalidates stale answers in both accelerators.
        result['api_profile'] = dict(account['api_profile'])
    # This is a stale-answer check only. The host owns consent, identity and grants.
    account_pin = hashlib.sha256(json.dumps([side, platform, key, result, account.get('scope')],
                                            sort_keys=True).encode()).hexdigest()
    pin = hashlib.sha256((scope + account_pin).encode()).hexdigest() if scope is not None else account_pin
    status = 'confirm_read'
    if report.get('consent', {}).get(key) == pin:
        status = 'reported_match' if account.get('identity') == 'verified' else 'verify_identity'
    return dict(result, status=status, consent_key=pin, account_pin=account_pin)


def _api_helper():
    # Use only the selected entry's own reviewed helper, never an inspected candidate.
    spec = importlib.util.spec_from_file_location('_entry_api', Path(__file__).with_name('api_setup.py'))
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    return api


def migration_review_actions(context, host):
    """Opt-in host surface after scope confirmation. Never register tools during discovery."""
    if (type(context) is dict and context.get('source_platform') == 'databricks_aibi'
            and context.get('mode') == 'migration' and context.get('method') == 'accelerator'
            and context.get('treatment') == 'preserve'):
        if context.get('schema') == 'databricks-aibi-inspection.v1':
            path = Path(__file__).with_name('databricks_aibi_access.py')
            spec = importlib.util.spec_from_file_location('_entry_databricks_aibi_access', path)
            access = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(access)
            return access.actions(context, host)
        if 'review_checkpoint' not in context:
            if (Path(__file__).resolve().parents[1].name == DMA and 'wave_sha256' in context
                    and 'report_sha256' in context and callable(getattr(host, 'read_databricks_aibi_branch', None))):
                path = Path(__file__).with_name('databricks_aibi_branch.py')
                spec = importlib.util.spec_from_file_location('_entry_databricks_aibi_branch', path)
                branch = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(branch)
                return branch.actions(context, host)
            return {}
        path = Path(__file__).with_name('databricks_aibi_review.py')
        spec = importlib.util.spec_from_file_location('_entry_databricks_aibi', path)
        review = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(review)
        actions = review.actions(context, host)
        if actions and callable(getattr(host, 'describe_databricks_aibi_validation', None)):
            actions.update(review.pilot._local('databricks_aibi_validation').actions(context, host))
        if actions and callable(getattr(host, 'describe_databricks_aibi_build', None)):
            actions.update(review.pilot._local('databricks_aibi_build').actions(context, host))
        return actions
    if (type(context) is not dict or context.get('mode') != 'migration' or context.get('method') != 'accelerator'
            or context.get('source_platform') != 'lightdash'):
        return {}
    spec = importlib.util.spec_from_file_location('_entry_lightdash', Path(__file__).with_name('lightdash_migration.py'))
    pilot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pilot)
    actions = pilot.review_actions(context, host)
    if actions and callable(getattr(host, 'authorize_lightdash_validation', None)):
        actions.update(pilot._sibling('lightdash_validation').actions(host, context))
    return actions


def _sigma_report(report):
    """A host summary of one selection. No URLs, credentials, saved grants or customer content."""
    fields = {'scope_sha256', 'custom_sql', 'hidden_dependencies', 'input_tables', 'preference',
              'checks', 'resume', 'delivery', 'input_source', 'requested_at'}
    if (not isinstance(report, dict) or report.keys() - fields
            or not isinstance(report.get('scope_sha256'), str)
            or not re.fullmatch('[0-9a-f]{64}', report['scope_sha256'])
            or any(type(report[k]) is not bool for k in ('custom_sql', 'hidden_dependencies') if k in report)
            or report.get('input_tables', 'unknown') not in ('none', 'read_only', 'editable', 'unknown')
            or report.get('input_source', 'pending') not in ('pending', 'governed', 'snapshot_with_owner')
            or report.get('delivery', 'unknown') not in ('unknown', 'review_only', 'draft_available')):
        raise ValueError('invalid report observations')
    checks = report.get('checks', {})
    if (not isinstance(checks, dict) or any(key not in READ_LABELS or
            state not in ('checked', 'unavailable', 'export') for key, state in checks.items())):
        raise ValueError('invalid read observations')
    resume = report.get('resume', {})
    if (not isinstance(resume, dict) or resume.keys() - {'scope_sha256', 'preference', 'declined_api',
                                                         'requested_at', 'first_blocked_at'}):
        raise ValueError('invalid resume summary')
    if resume.get('scope_sha256') != report['scope_sha256']:
        resume = {}
    preference = report.get('preference', resume.get('preference', 'undecided'))
    declined = resume.get('declined_api', [])
    if (preference not in ('undecided', 'workbook', 'dashboard', 'app') or not isinstance(declined, list)
            or any(key not in READ_LABELS for key in declined)):
        raise ValueError('invalid saved preference')
    summary = dict(scope_sha256=report['scope_sha256'], preference=preference, declined_api=sorted(set(declined)))
    # A new session may continue the original clock, but cannot restart it.
    start = None
    if 'requested_at' in report or 'requested_at' in resume:
        start = _request_instant(report.get('requested_at', resume.get('requested_at')))
        if 'requested_at' in resume and start != _request_instant(resume['requested_at']):
            raise ValueError('inconsistent request time')
        summary['requested_at'] = start.isoformat()
    if 'first_blocked_at' in resume:
        blocked = _request_instant(resume['first_blocked_at'])
        if start is None or blocked < start:
            raise ValueError('invalid blocker time')
        summary['first_blocked_at'] = blocked.isoformat()
    required = ['source-definition']
    if report.get('hidden_dependencies') or report.get('input_tables', 'none') != 'none':
        required.append('source-lineage')
    if report.get('custom_sql'):
        required.append('source-sql')
    return summary, required


def _request_instant(value):
    """Accept only offset-aware observation times, including UTC on Python 3.9."""
    if not isinstance(value, str) or not re.fullmatch(
            r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:[0-5]\d)', value):
        raise ValueError('expected an instant with a time zone')
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(timezone.utc)
    except (OverflowError, ValueError):
        raise ValueError('invalid request time') from None


def _sigma_progress(result, question):
    """Setup is read-only guidance. No query comparison or draft is implied."""
    summary = result['resume']
    blocked = question['step'] in ('request_evidence', 'selection_unavailable', 'identity_mismatch',
                                   'input_usage', 'input_source',
                                   'offer_api', 'prepare_api', 'missing_capability')
    elapsed = first_blocker = None
    if 'requested_at' in summary:
        now = datetime.now(timezone.utc)
        start = _request_instant(summary['requested_at'])
        if blocked:
            summary.setdefault('first_blocked_at', now.isoformat())
        if 'first_blocked_at' in summary:
            first_blocker = (_request_instant(summary['first_blocked_at']) - start).total_seconds()
        elapsed = (now - start).total_seconds()
        if elapsed < 0 or (first_blocker is not None and first_blocker > elapsed):
            raise ValueError('invalid observation time')
    due = elapsed is not None and elapsed >= 300 and first_blocker is None
    within_target = first_blocker <= 300 if first_blocker is not None else None
    if due and elapsed > 300:
        within_target = False
    pending = result['pending_reads']
    if not pending:
        completed = 'The requested report information is available.'
    elif not {'source-read', 'omni-read', 'source-definition'}.intersection(pending):
        completed = 'The report definition and Omni information are available.'
    elif len(pending) < len(result['operations']):
        completed = 'Some report information is available.'
    else:
        completed = 'One report selected.'
    preference = summary['preference']
    result['progress'] = dict(destination_preference=preference, last_completed=completed,
                              next_step=question['step'], blocked=blocked, elapsed_seconds=elapsed,
                              request_to_blocker=first_blocker, target_seconds=300, progress_due=due,
                              within_target=within_target,
                              result_checked=False, target_written=False)
    label = {'undecided': 'Destination pending', 'workbook': 'Workbook preferred',
             'dashboard': 'Dashboard preferred', 'app': 'App preferred'}[preference]
    update = 'Five minutes have passed without a checked result. ' if due else ''
    question['message'] = (f'Sigma report · {label} · No Omni changes in this check. '
                           f'{completed} {update}' + question['message'])


def _sigma_next(report, result, question):
    """Return one next action. Capability, consent, observed reads and write approval are separate."""
    operations = result['operations']
    checks = report.get('checks', {})
    missing = [key for key, row in operations.items() if not (
        row['status'] == 'reported_match' and checks.get(key) == 'checked'
        or row['status'] == 'retained_evidence' and checks.get(key) == 'export')]
    result.update(pending_reads=missing, delivery=report.get('delivery', 'unknown'))
    if result['delivery'] == 'review_only':
        result['delivery_notice'] = 'I can prepare a comparison here. Creating a draft needs a separate approved path.'
    elif result['delivery'] == 'unknown':
        result['delivery_notice'] = 'I have not confirmed a draft destination yet. This review makes no changes.'
    # Finish available reads before asking for another connection. Never
    # delay a primary-account decision, mismatch or host inspection.
    if (question['step'] in ('offer_api', 'prepare_api', 'missing_capability', 'scope')
            and question.get('operation') not in ('source-read', 'omni-read')):
        for key in missing:
            row = operations[key]
            if row['status'] == 'reported_match':
                return dict(step='check_read', operation=key,
                            message='Check ' + READ_LABELS[key] + ' for this report with the confirmed account.')
            if row['status'] in ('confirm_read', 'verify_identity') and row['route'] != 'api':
                question = _question('sigma', {key: row, 'omni-read': operations['omni-read']})
                break
    if question['step'] == 'confirm_read':
        # Combine only the reads on the same selected accounts, listing each requested scope.
        primary = operations['source-read']
        extra = [key for key in missing if key in SOURCE_READS and key != 'source-read'
                 and operations[key]['status'] == 'confirm_read'
                 and all(operations[key][k] == primary.get(k) for k in ('account', 'route'))]
        if extra and 'source-read' in question['confirm']:
            question['confirm'].extend(extra)
            question['message'] = ('This report also needs ' + ', '.join(READ_LABELS[k] for k in extra)
                                   + '. ' + question['message'])
    if question['step'] != 'scope':
        return question
    if missing:
        key = missing[0]
        return dict(step='request_evidence', operation=key,
                    message='I still need ' + READ_LABELS[key] +
                    '. Can you provide one approved export covering the missing information?',
                    choices=['Use an approved export', 'Ask an administrator', 'Pause here'])
    if not {'custom_sql', 'hidden_dependencies', 'input_tables'} <= report.keys():
        return dict(step='inspect_report',
                    message='Check this report for hidden pages, custom SQL and manually entered tables.')
    inputs = report['input_tables']
    if inputs == 'unknown':
        return dict(step='input_usage', message='Will people need to edit the table values after the move?',
                    choices=['Only view them', 'Keep editing them'])
    if inputs == 'read_only' and report.get('input_source', 'pending') == 'pending':
        return dict(step='input_source', message='Where should these table values come from?',
                    choices=['Existing managed data', 'An approved snapshot with someone to refresh it'])
    return dict(step='assess_destination',
                message='Compare the existing Omni model with this report and confirm the simplest matching '
                        'destination before any build or model change.')


def _migration_preferences(value):
    """Only short choices can cross hosts. Browser handles, scope data and grants stay with the host."""
    if (not isinstance(value, dict) or value.keys() - {'key', 'browser_qa', 'template', 'template_handled'}
            or ('template_handled' in value and value['template_handled'] not in ('create', 'use_existing', 'note'))
            or ('browser_qa' in value and value['browser_qa'] not in ('setup', 'existing', 'skip', 'unavailable'))
            or ('template' in value and value['template'] not in ('create', 'use_existing', 'continue'))
            or (value and (not isinstance(value.get('key'), str)
                           or not re.fullmatch('[0-9a-f]{64}', value['key'])))):
        raise ValueError('invalid migration setup choices')
    return value


def _migration_configuration(result, saved, route, overrides, single, account_pins):
    """Offer optional help without introducing a required step or authorizing a connection."""
    reads = [result['operations'][key] for key in ('source-read', 'omni-read')]
    if any(row['status'] != 'reported_match' for row in reads):
        return None
    # Only the two setup preferences follow the account pair across reports.
    # Older clients bound them to this exact report's read keys instead.
    key = hashlib.sha256(json.dumps(account_pins).encode()).hexdigest()
    previous = hashlib.sha256(json.dumps([row['consent_key'] for row in reads]).encode()).hexdigest()
    choices = dict(saved, key=key) if saved.get('key') in (key, previous) else {'key': key}
    platform = BI_SOURCES[result['source']]
    browser = choices.get('browser_qa')
    if any(overrides.get(side, route) in ('cli', 'api') for side in ('source-read', 'omni-read')):
        browser = 'unavailable'
    tracker = choices.get('template')
    qa = dict(dependency_rule=DEPENDENCY_RULE, mode=browser, status='unverified', read_only=True, requires_host_confirmation=True,
              diagnostics=dict(rule=QA_DEBUG_RULE, execution_authorized=False,
                               browser_script_injection_allowed=False, host_isolation_verified=False),
              checks=['layout', 'filters', 'displayed_totals', 'tooltips', 'interactions', 'reset'])
    if browser in ('existing', 'setup'):
        qa['next_action'] = ('Confirm the selected tabs in ' + platform + ' and Omni.'
                             if browser == 'existing' else
                             'Help the user open ' + platform + ' and Omni and sign in privately.')
        qa['next_action'] += (' Verify the accounts and report scope on each side. Ask before QA uses either tab.'
                              ' Keep missing browser checks unverified.')
    else:
        qa['next_action'] = 'Continue with authorized evidence. Keep unobserved browser checks unverified.'
    plan = dict(preferences=choices, qa_handoff=qa, authorizes_read=False, authorizes_write=False,
                starts_work=False, template=tracker)
    # Suppress only the follow-up already answered for this account pair.
    # A reminder is never a grant or evidence of a completed inventory.
    handled = choices.get('template_handled')
    if handled != (tracker or 'note'):
        choices.pop('template_handled', None)
    if tracker == 'create' and handled != tracker:
        plan['template_next'] = ('May I use the selected report’s metadata to prefill the Excel template?'
                                 if single else
                                 f'Which {platform} folder or reports should I include? I’ll confirm the scope '
                                 'with you before reading the inventory.')
    elif tracker == 'use_existing' and handled != tracker:
        plan['template_next'] = ('Which tracker should I use? I’ll review the column mapping with you '
                                 'before matching it to the approved inventory.')
    if browser is None:
        plan['offer'] = dict(
            step='browser_qa',
            message=f'Would you like the QA agent to run a read-only comparison of {platform} and Omni '
                    'in your browser? It can check layouts, filters and displayed totals. You sign in privately.',
            choices={'setup': 'Help me set up both', 'existing': 'Use existing tabs', 'skip': 'Skip for now'})
    elif tracker is None and not single:
        plan['offer'] = dict(
            step='template',
            message=f'Would you like me to prefill an Excel migration template with your {platform} reports? '
                    'You can set priorities, name owners and add business context in the yellow cells.',
            choices={'create': 'Prefill the template', 'use_existing': 'Use my tracker', 'continue': 'Continue without one'})
    if single and tracker is None and browser is not None and handled != 'note':
        plan['template_note'] = ('I can also prefill an optional Excel template for priorities and business '
                                 'context. We can keep this to one report.')
    return plan


def _source_question(value):
    """Clarify guesses and delivery clues before considering an unlisted tool.

    Exact catalog names and aliases have already been resolved. Never infer a
    platform from a partial name, delivery method or visible connection.
    """
    text = ' '.join(value.casefold().replace('’', "'").split())
    if re.search(r'\b(e-?mail(?:ed)?|pdfs?|attachments?)\b', text):
        return 'When you open it, what service name, if any, appears on the report or email?'
    if re.search(r'\b(links?|browser|bookmark|website|intranet|click|log in)\b', text):
        return 'What app or site name do you see when you open it?'
    uncertain = re.search(r"\b(unsure|uncertain|maybe|unknown|probably|possibly|perhaps|might|could be|"
                          r"no idea|no clue|not (?:really |100% )?(?:sure|certain)|do(?: not|n'?t) (?:know|remember)|"
                          r"can(?:not|'?t) (?:tell|remember)|i (?:think|guess|believe|see)|idk|tbd|"
                          r"connections?|connectors?|or|(?:several|multiple|a few) (?:tools|systems))\b|\?", text)
    unnamed = re.fullmatch(r'(?:(?:my|our|the|local|some|internal) )*'
                           r'(?:reports?|dashboards?|systems?|tools?|portal|other|n/a|none)\.?', text)
    if uncertain or unnamed:
        return 'How do you usually open it? An app or site name is enough.'
    # Two names can also be given with no separator. Use complete words only
    # and never infer a single source from these matches.
    words = re.findall(r'\w+', value)
    matches = {platform_id(' '.join(words[i:i+n])) for i in range(len(words))
               for n in (1, 2, 3) if i + n <= len(words)}
    if 'databricks' in matches:
        matches.discard('databricks_aibi')  # One BI label may also contain the data platform.
    if len(matches - {'other'}) > 1 or re.search(r'\b(and|vs|versus)\b|[,;&+|/]', text):
        return 'Which report or source should we focus on first?'
    return None


def _aibi_interview(result, answers, needs, route, overrides):
    """Ask only for confirmed offline choices. The host keeps the private source and revision."""
    allowed = {'selection', 'scope_sha256', 'method', 'treatment', 'source_version', 'coordinator'}
    if (not isinstance(answers, dict) or answers.keys() - allowed or needs
            or any(r not in ('auto', 'offline') for r in (route, *overrides.values()))):
        raise ValueError('offline assessment requires only confirmed interview choices')
    for key, choices in (('selection', ('single', 'batch', 'later', 'selected')),
                         ('method', ('accelerator',)), ('treatment', ('preserve',)),
                         ('source_version', ('draft', 'published')), ('coordinator', ('oaa', 'dma'))):
        if key in answers and answers[key] not in choices:
            raise ValueError('invalid offline assessment choice')
    selection = answers.get('selection')
    scope = answers.get('scope_sha256')
    if 'scope_sha256' in answers and (selection not in ('selected', 'batch') or not isinstance(scope, str)
                                     or not re.fullmatch('[0-9a-f]{64}', scope)):
        raise ValueError('invalid migration scope')
    result.update(source='databricks_aibi', offline_only=True)
    if 'coordinator' in answers:
        result['coordinator'] = answers['coordinator']
    if selection == 'single':
        return dict(result, step='choose_report',
                    message='Which Databricks AI/BI dashboard would you like to move? A name is enough.')
    if 'method' not in answers:
        return dict(result, step='choose_method',
                    message='Would you like to use the accelerator to assess this dashboard? We can start with an export.')
    if 'treatment' not in answers:
        return dict(result, step='choose_treatment',
                    message='Should we preserve the existing behavior or redesign the experience?')
    result['pilot'] = dict(source='databricks_aibi', guide=AIBI_GUIDE, method='accelerator', treatment='preserve',
                           stages=['inventory', 'confirmed_scope', 'model_review', 'private_review'], offline_only=True,
                           read_only=True, target_write_authority=False)
    if selection not in ('batch', 'selected'):
        return dict(result, step='scope',
                    message='Which Databricks AI/BI dashboard should we assess?')
    result['pilot']['selection'] = selection
    if 'source_version' not in answers:
        return dict(result, step='choose_source_version',
                    message='Which version do people use? An exported draft cannot establish published behavior.')
    result['pilot']['source_version'] = answers['source_version']
    if answers['source_version'] == 'published':
        return dict(result, step='published_evidence_required',
                    message='Keep the published version in scope. A draft export cannot verify it. '
                            'Hold the comparison until separate evidence is available.')
    if not scope:
        return dict(result, step='capture_inventory',
                    message=('For the migration register, would you like to supply the approved drafts or '
                              'check for an approved read-only connection?'
                             if selection == 'batch' else
                             'Would you like to supply a draft export or check for an approved read-only connection?'))
    result['pilot']['scope_sha256'] = scope
    return dict(result, step='offline_inventory',
                message='Reuse the verified inventory for the selected version and scope. '
                        'After private review, you can request a separate read-only comparison.')


def migration_interview(source, connections, needs, observed, route, overrides, *, guided=False, environment='auto',
                        intent='migration'):
    """Plan one next question. Tool inventory comes from the agent's actual host registry."""
    result = {'authorizes_read':False, 'authorizes_write':False, 'verified_access':False}
    platform = platform_id(source) if source is not None else None
    if (platform is None and guided and intent == 'migration' and isinstance(connections, dict)
            and connections.get('selection') == 'single' and 'report' not in connections):
        return dict(result, step='choose_report',
                    message='Which report would you like to move? Share its name or link.'), observed
    question = _source_question(source) if platform == 'other' else None
    if guided and intent == 'migration' and platform == 'other' and re.fullmatch(
            r'(?:(?:we use |(?:our |the )?)(?:databricks(?: dashboards?)?|(?:ai[ /_-]*bi|lakeview)(?: dashboards?)?)'
            r'|databricks (?:ai[ /_-]*bi|lakeview) dashboards?)[.?]?', ' '.join(source.casefold().split())):
        question = 'Are you moving a dashboard, working on the data behind it, or doing both?'
    if platform is None or question:
        # A detected connection is never a tie-breaker. Do not process account
        # observations until the user identifies the source for this review.
        return dict(result, step='choose_source' if platform is None else 'clarify_source',
                    choices=dict(SOURCES), choices_on_request=True, model_sources=list(MODEL_SOURCES),
                    message=question or 'Which tool do you use today?'), observed
    # Cleanup retains the original platform for read-only comparison. Only a
    # requested report migration can select a pilot or offer migration setup.
    guided = guided and intent == 'migration'
    if connections is None:
        connections = {}
    if aibi_request(source, connections, guided, intent):
        return _aibi_interview(result, connections, needs, route, overrides), []
    configuration = guided and platform in BI_SOURCES
    selectable = configuration or (guided and platform == 'other')
    # Only an explicit choice can opt out of the source's preservation
    # interview. This changes the question, never the execution route.
    workflow = None
    scope = None
    if selectable and isinstance(connections, dict):
        connections = dict(connections)
        if 'workflow' in connections:
            workflow = connections.pop('workflow')
            if workflow not in ('redesign', 'importer'):
                raise ValueError('invalid migration workflow')
        if 'scope_sha256' in connections:
            scope = connections.pop('scope_sha256')
            if (connections.get('selection') not in ('selected', 'batch')
                    or not isinstance(scope, str) or not re.fullmatch('[0-9a-f]{64}', scope)):
                raise ValueError('invalid migration scope')
        if workflow and connections.get('selection') in ('selected', 'batch') and scope is None:
            raise ValueError('bind the selected scope')
        if workflow or scope:
            scope = hashlib.sha256(json.dumps([workflow, scope, connections.get('selection'),
                                               source if platform == 'other' else platform]).encode()).hexdigest()
    sigma = guided and platform == 'sigma' and not workflow
    preferences = {}
    if configuration and isinstance(connections, dict) and 'configuration' in connections:
        connections = dict(connections)
        preferences = _migration_preferences(connections.pop('configuration'))
    report = None
    selection = None
    if selectable and isinstance(connections, dict) and 'selection' in connections:
        connections = dict(connections)
        selection = connections.pop('selection')
        if selection not in ('single', 'batch', 'later') and not (selection == 'selected' and not sigma):
            raise ValueError('invalid selection')
    if sigma:
        result['guide'] = 'references/sigma-interview.md'
        result['execution'] = _api_helper().migration_environment(environment)
        if isinstance(connections, dict) and 'report' in connections:
            connections = dict(connections)
            report = connections.pop('report')
            summary, required = _sigma_report(report)
            result['resume'] = summary
            needs = (*required, *needs)
    if not isinstance(connections, dict) or connections.keys() - {'source','omni'}:
        raise ValueError('expected separate source and Omni observations')
    accounts = {side:_side(report, side, platform) for side, report in connections.items()}
    # Ask once, before broad account prompts. A supplied report always takes
    # precedence. Preserve in-progress interviews from earlier clients.
    new_sigma = (sigma and selection is None and not preferences
                 and not any(side.get('consent') for side in connections.values()))
    if guided and platform == 'lightdash' and not workflow:
        result['pilot'] = dict(source='lightdash', read_only=True, guide='references/lightdash-migration.md',
                               stages=['inventory', 'confirmed_scope', 'model_review', 'content_proposal', 'private_review',
                                       'read_only_validation'],
                               target_write_authority=False)
        if not connections and selection is None:
            selection = 'single'
    if report is not None and scope is not None:
        raise ValueError('ambiguous migration scope')
    if report is None and (selection == 'single' or new_sigma):
        return dict(result, source=platform, step='choose_report',
                    message=f'Which {SOURCES[platform]} report would you like to move? Share its name or link, '
                            'or tell me if you want to move several.',
                    choices={'batch': 'Plan several reports', 'later': 'Set up connections first'}), observed
    if report is not None:
        for side, inventory in connections.items():
            if 'declined_api' in inventory:
                side_keys = set(SOURCE_READS) if side == 'source' else {'omni-read'}
                summary['declined_api'] = sorted((set(summary['declined_api']) - side_keys)
                                                 | set(inventory['declined_api']))
    operations = {}
    account_pins = []
    result.update(source=platform, operations=operations)
    evidence = list(observed)
    for key in dict.fromkeys(('source-read','omni-read', *(k for k in needs if k in READ_LABELS))):
        side = 'source' if key in SOURCE_READS else 'omni'
        method = overrides.get(key, route)
        inventory = connections.get(side)
        available = accounts.get(side, [])
        failed = report is not None and report.get('checks', {}).get(key) == 'unavailable'
        if report is not None and inventory is not None:
            inventory = dict(inventory, declined_api=summary['declined_api'])
        choice = _read_choice(key, method, platform, side, inventory, available,
                              summary['scope_sha256'] if report is not None else scope,
                              observed=observed, environment=environment)
        pin = choice.pop('account_pin', None)
        if key in ('source-read', 'omni-read') and pin:
            account_pins.append(pin)
        # A failed probe belongs to the previous connector. Allow an
        # explicit opt-in to prepare a different, as-yet untested profile.
        if failed and choice['status'] == 'reported_match':
            # A verified identity can still lack access to one definition.
            alternative = (method == 'auto' and choice.get('route') != 'api' and (key in inventory.get('api_available', [])
                           or any(a['route'] == 'api' and key in a['operations'] for a in available)))
            choice = {'status': 'offer_api' if alternative and key not in summary['declined_api'] else 'deferred'}
        operations[key] = choice
        if side in connections:
            # An explicit account inventory supersedes coarse observations for that read.
            evidence = [o for o in evidence if o not in ('mcp:'+key, 'cli:'+key, 'api:'+key, 'runner:'+key)]
            if choice.get('consent_key'):
                evidence.append(choice['route']+':'+key)
                if 'runner:'+key in observed:
                    evidence.append('runner:'+key)
    question = _question(platform, operations)
    if (configuration or question.get('operation') == 'omni-read') and question['step'] in (
            'missing_capability', 'offer_api'):
        question = _connection_help(platform, question, operations, route, overrides)
    omni_route = overrides.get('omni-read', route)
    if omni_route == 'auto' and 'omni-read' not in connections.get('omni', {}).get('selected', {}):
        _offer_omni_alternative(question, operations['omni-read'])
    if question['step'] == 'prepare_api' and 'execution' not in result:
        result['execution'] = _api_helper().migration_environment(environment)
    if report is not None:
        question = _sigma_next(report, result, question)
        _sigma_progress(result, question)
    elif sigma and question['step'] == 'scope':
        question['message'] = ('Which Sigma folder or reports should we review?' if selection == 'batch' else
                               'When you’re ready, share the name or link of the Sigma report you want to move.')
    elif selection == 'selected' and question['step'] == 'scope':
        question['message'] = 'Keep the review to the selected report and its dependencies.'
    if result.get('pilot', {}).get('source') == 'lightdash' and question['step'] == 'scope' and selection != 'selected':
        question['message'] = 'Which Lightdash project, space or reports should I include in the read-only inventory?'
    if question['step'] == 'prepare_api':
        question['message'] += ' ' + result['execution']['message']
        local = 'private_env' in result['execution']['methods']
        provider = 'omni' if question['operation'] == 'omni-read' else platform
        if local and provider in ('looker', 'omni'):
            question['field_guide'] = _api_helper().profile_field_guide(provider)
        question['choices'] = ['Open private .env'] if local else []
        if 'field_guide' in question:
            question['choices'].append('Compare field names')
        question['choices'] += ['Use approved secret store', 'Continue without connecting']
    result.update(question)
    if configuration and question['step'] in ('scope', 'assess_destination'):
        single = report is not None or selection == 'selected'
        options = _migration_configuration(result, preferences, route, overrides, single, account_pins)
        if options:
            result['configuration'] = options
    return result, evidence


def _offer_omni_alternative(question, row):
    """Keep one account confirmation, including when the source is confirmed together."""
    if 'omni-read' in question.get('confirm', ()) and row['route'] in ('mcp', 'cli'):
        method = row['route']
        alternative = _omni_options(())[1 if method == 'mcp' else 0]
        question['message'] += ' The Omni account uses ' + method.upper() + '. You can also choose “' + alternative + '”.'
        question['choices'].insert(-1, alternative)
    elif question.get('operation') != 'omni-read':
        return
    elif question['step'] == 'connection_unavailable':
        question['choices'] = ['Connect Omni MCP', 'Check Omni CLI host support', 'Plan without connecting']
        question['message'] += ' The CLI needs a qualified host for this step.'
    elif question['step'] == 'select_account' and len(row['methods']) == 1:
        # Keep method actions separate from host account IDs.
        alternative = _omni_options(())[1 if row['methods'] == ['mcp'] else 0]
        question['method_alternative'] = alternative
        question['message'] += ' You can also choose “' + alternative + '”.'
    elif question['step'] == 'identity_mismatch':
        question['choices'] = [*_omni_options(()), 'Plan without connecting']


def _connection_help(platform, question, operations, route, overrides):
    """Offer recovery for a missing primary connection, without changing the selected route."""
    key = question['operation']
    if key not in ('source-read', 'omni-read'):
        return question
    source = key == 'source-read'
    provider = platform if source else 'omni'
    name = SOURCES[platform] if source else 'Omni'
    method = overrides.get(key, route)
    available = question['step'] == 'offer_api'
    # A profile format is evidence that setup can be checked, never that the
    # requested operation or a connector is available on this machine.
    can_check = method == 'auto' and provider in _api_helper().KEYS
    if available and method != 'auto':
        question = dict(question, step='missing_capability')
        available = False
    choices = ['Help me connect ' + name] if source else [
        choice for candidate, choice in zip(('mcp', 'cli'), _omni_options(()))
        if method in ('auto', candidate)]
    if not source and method == 'api':
        choices = ['Check API setup']
    if available or can_check:
        choices.append('Add API access' if available else 'Check API setup')
    if source:
        choices.append('Provide an approved export')
    choices.append('Plan without connecting')
    help_text = ('Open your assistant’s connection settings and look for ' + name + '. '
                 'Sign in privately if it is available. I’ll check the account with you before reading anything.')
    if method == 'cli':
        help_text = 'I’ll check whether this connection supports the requested step here.'
    if not source and method in ('auto', 'cli'):
        help_text = ('For Omni CLI, check for an approved copy on the intended machine first. '
                     'If needed, review the exact installation separately. Sign in privately. '
                     'I’ll confirm the account and read scope with you before using it.')
        if method == 'auto':
            help_text = 'For Omni MCP, sign in privately in the assistant’s connection settings. ' + help_text
    other = 'omni-read' if source else 'source-read'
    if operations[other].get('account'):
        help_text += ' We can keep the other account selected.'
    message = ('I couldn’t find a working ' + name + ' connection for this step. '
               'Would you like help connecting? Keep passwords and keys out of chat.')
    if not source and method == 'auto':
        message = ('How would you like to connect to Omni? You can use the assistant’s connector (MCP), '
                   'set up the Omni CLI on your computer, or plan offline. Keep passwords and keys out of chat.')
    return dict(question, message=message, choices=choices, guidance=help_text,
                reference='references/api-setup.md' if source or method == 'api' else
                          'references/start-omni.md#choose-an-omni-connection')


def _question(platform, operations):
    pending = [(op, row) for op, row in operations.items()
               if row['status'] not in ('reported_match','retained_evidence','deferred')]
    if not pending:
        return {'step':'scope', 'message':'Which assets should we include in the review?'}
    # Inspect both sides first. Resolve a bad primary account before asking for
    # consent. Supplementary API requests come after primary access selection.
    key, row = min(pending, key=lambda item: (item[1]['status'] != 'inspect_tools',
                    item[0] not in ('source-read','omni-read'),
                    item[1]['status'] in ('confirm_read','verify_identity')))
    status = row['status']
    source = key in SOURCE_READS
    side = SOURCES[platform] if source else 'Omni'
    reply = {'step':status, 'operation':key}
    if status == 'inspect_tools':
        if key == 'omni-read':
            return dict(reply, message='Check Omni MCP and Omni CLI availability, read capabilities and public '
                        'account labels without connecting. Report an empty accounts list if none are available.')
        return dict(reply, message='Inspect available host tools, exact read capabilities and public account labels for '
                    + side + '. Report an empty accounts list if none are available.')
    if status == 'connection_unavailable':
        alternatives = ['Choose another connection']
        if source:
            alternatives.append('Use an approved export')
        return dict(reply, message=f'I can’t use this {side} connection for {READ_LABELS[key]} here. '
                    'I’ve kept your other choices. How would you like to continue?',
                    choices=[*alternatives, 'Plan without connecting'])
    if status == 'select_account':
        message = ('Which Omni connection and account should I check?' if not source else
                   'Which ' + side + ' account should I check?')
        return dict(reply, message=message, choices=row['choices'])
    if status == 'confirm_read':
        both = key == 'source-read' and operations['omni-read']['status'] == 'confirm_read'
        names = side + ' for ' + row['label']
        if both:
            names += ' and Omni for ' + operations['omni-read']['label']
        message = ('I found ' + names + '. Are these the right accounts, and may I use both for read-only checks?'
                   if both else 'I found ' + names + '. May I use this account for a read-only check of '
                   + READ_LABELS[key] + '?')
        return dict(reply, message=message, confirm=['source-read','omni-read'] if both else [key],
                    choices=['Use both','Change source','Change Omni','Set up another method'] if both else
                    ['Use this account','Change account','Set up another method'])
    if status == 'verify_identity':
        return dict(reply, message='Verify the selected ' + side + ' account, organization, environment and read scope.')
    if status == 'prepare_api':
        return dict(reply, message='I can help connect ' + side + ' for ' + READ_LABELS[key] +
                    '. Keep credentials out of chat.', reference='references/api-setup.md')
    alternatives = ['Continue with current access']
    if source:
        alternatives.append('Provide an approved export')
    if status == 'offer_api':
        return dict(reply, message='The selected ' + side + ' connection lacks verified access to ' + READ_LABELS[key] +
                    '. Would you like to add API access for this step?', choices=['Add API access', *alternatives])
    reason = {'identity_mismatch':'The observed account or tenant differs from the intended scope.',
              'selection_unavailable':'The selected account does not cover this operation.',
              'missing_capability':'No matching connection was observed.'}[status]
    return dict(reply, message=reason + ' How should I obtain ' + READ_LABELS[key] + ' for ' + side + '?',
                choices=['Choose another connection', *alternatives])


APP_STORAGE_HELP = ('I can’t verify that this app keeps work in a lasting folder. Choose a private, '
                    'unsynced local folder outside app storage. Your saved work stays in place.')
ARTIFACT_PARENT_HELP = ('Use the folder containing the Artifact Accelerator checkout for a new project. '
                        'Keep any saved interview in place.')


def artifact_parent_matches(parent, setup):
    # New artifacts live beside a repository checkout, including renamed copies.
    if not setup['oaa']['root']:
        return True
    skills = Path(setup['oaa']['root'])
    checkout = (skills.name == 'skills' and (skills.parent.name == 'Omni-Artifact-Accelerator'
                                             or setup['oaa'].get('version')))
    return not checkout or Path(parent) == skills.parent.parent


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
            checkout = (setup[key].get('version') or skills.parent.name in ('Data-Model-Accelerator', 'Omni-Artifact-Accelerator')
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


def check_task(setup, parent, needs, observed, route, *, overrides=None, new_artifact=False,
               offer_methods=True, draft=False, clarify_save=False, app_publish=False):
    if type(app_publish) is not bool or app_publish and (draft or list(needs) != ['publish']):
        raise ValueError('Check publishing one App draft separately.')
    overrides = operation_routes(route, operation_route=overrides or {})
    if route not in ROUTES or any(n not in NEEDS for n in needs) or any(o not in OBSERVED for o in observed):
        raise ValueError('unknown operation or route')
    if 'omni-query' in needs and len(needs) != 1:
        raise ValueError('Check the published query separately from other operations.')
    holds = []
    def hold(step, message):
        holds.append({'step': step, 'recovery': message})

    win = _windows() is not None
    if sys.version_info < (3, 9):
        hold('python', 'Select an approved Python 3.9 or later interpreter.')
    if setup['host'] == 'unknown':
        hold('host', 'Identify the active assistant and verify the loaded copy before dispatch.')
    location_reason = None
    recovery = 'Select an existing local project parent outside the checkouts. Keep saved projects in place.'
    try:
        selected = _work_parent(parent, setup)
    except (ValueError, OSError) as exc:
        if windows_path_error(exc):
            location_reason = 'windows_path_too_long'
            recovery = WINDOWS_PATH_HELP
        elif str(exc) == 'app_storage_unverified':
            location_reason = 'app_storage_unverified'
            recovery = APP_STORAGE_HELP
        selected = None
    if not selected:
        hold('workspace', recovery)
        if location_reason:
            holds[-1]['reason'] = location_reason
    elif new_artifact and not artifact_parent_matches(selected, setup):
        selected = None
        hold('workspace', ARTIFACT_PARENT_HELP)
    steps = {}
    for key in dict.fromkeys(needs):
        selected_policy = overrides.get(key, route)
        # A route describes one specific observed capability, never general access.
        choices = ('runner',) if key in ('render', 'engineering-release') else ('mcp', 'cli', 'api', 'runner')
        if selected_policy == 'offline' and key != 'render':
            choices = ()
        elif selected_policy != 'auto' and key not in ('render', 'engineering-release'):
            choices = (selected_policy,)
        matches = [r for r in choices if r + ':' + key in observed]
        selected_route = next(iter(matches), None)
        auto_read = selected_policy == 'auto' and key in ('omni-read', 'omni-query', 'query')
        if win and not auto_read and selected_policy == 'auto' and selected_route == 'cli' and 'api' in matches:
            selected_route = 'api'
        # A verified runner can carry an explicitly selected connection, but
        # runner discovery must never substitute for a missing selected tool.
        has_runner = 'runner:' + key in observed and selected_policy != 'offline'
        if win and key in WINDOWS_RUNNER and 'runner' in matches:
            selected_route = 'runner'
        ask_method = auto_read and 'cli' in matches and ('mcp' in matches or win and 'api' in matches)
        connector_query = key == 'omni-query'
        local_draft = (win and draft and key in ('app-write', 'dashboard-write')
                       and selected_policy == selected_route == 'api')
        local_app_publish = (win and app_publish and key == 'publish' and selected_policy == selected_route == 'api')
        if local_draft or local_app_publish:
            # The built-in path checks the selected user profile and permissions separately.
            status = 'requires_verification'
        elif ask_method or (connector_query and selected_policy == 'auto'):
            selected_route = None
            status = 'choose_connection'
            hold(key, 'Both Omni MCP and Omni CLI were found. Which should I check for this step?'
                 if 'mcp' in matches and 'cli' in matches else 'Which Omni connection should I check for this step?')
        elif connector_query and (selected_policy == 'offline' or not matches):
            selected_route = None
            status = 'unobserved'
            hold(key, 'Keep working locally or check access to a read-only query on the published model.')
        elif (win and key in ('app-write', 'dashboard-write') and clarify_save and not draft
              and len(needs) == 1 and selected_policy != 'offline'):
            status = 'choose_save'
            hold(key, 'Save a draft or publish?')
        elif win and draft and key == 'app-write' and selected_policy == 'api' and not matches:
            status = 'unavailable'
            hold(key, 'Check the selected Omni user connection and Windows Hello before saving this draft.')
        elif win and app_publish and (selected_policy == 'auto' or not has_runner or not matches):
            if selected_policy == 'auto':
                selected_route = None
            status = ('choose_connection' if selected_policy == 'auto' else
                      'offline' if selected_policy == 'offline' else 'unavailable')
            hold(key, 'Keep this draft. You can check App publishing with your Omni API connection '
                 'and Windows Hello or publish manually in Omni.')
        elif win and key in WINDOWS_RUNNER and (not has_runner or not matches):
            status = 'runner_required'
            hold(key, 'Use a read-only connection for published data. To verify model changes, check the approved runner and branch.'
                 if key == 'query' else 'Check the approved signed model runner and existing development branch.'
                 if key == 'model-update' else
                 'Keep your work. For an App draft, ask Start Omni to check publishing separately using '
                 'your Omni API connection and Windows Hello. You can also publish manually in Omni.'
                 if key == 'publish' else
                 'Keep the local candidate. Check the approved host for this exact operation.')
        elif not matches:
            status = 'unobserved'
            hold(key, 'Check the approved renderer and time zone support.' if key == 'render' else
                 'Use the approved release runner.' if key == 'engineering-release' else
                 'Use retained source evidence or confirm a read-only source connection.' if key in SOURCE_READS else
                 'How would you like to connect to Omni? Use the assistant’s connector (MCP), '
                 'set up Omni CLI on your computer, or plan offline.' if auto_read and offer_methods else
                 'Confirm a connection for this operation or continue with local evidence.')
        elif win and selected_route == 'cli' and not has_runner:
            status = 'windows_cli_preview'
            hold(key, 'Check the approved Windows host for this CLI operation. A version check alone is insufficient.')
        else:
            status = 'requires_verification'
        steps[key] = {'route': selected_route, 'status': status}
        if status == 'choose_save':
            steps[key]['choices'] = ['Create a draft', 'Update a draft', 'Publish separately', 'Keep working locally']
        if ((offer_methods or connector_query) and auto_read and status != 'runner_required'
                and (not matches or status == 'choose_connection' or selected_route in ('mcp', 'cli'))):
            options = _omni_options(matches)
            if win and not has_runner:
                options[1] = 'Omni CLI (check support for this step)'
            if (win or connector_query) and 'api' in matches:
                options.append('Use my Omni API connection')
            steps[key]['choices'] = [*options, 'Plan without connecting']
        if win and key in ('app-write', 'dashboard-write'):
            steps[key]['draft_route'] = selected_policy
            if status == 'runner_required':
                holds[-1]['recovery'] = ('Keep this work in its original project. Check the selected connection for '
                                         'draft access or continue locally.')
        if local_draft:
            steps[key]['local_draft'] = True
        elif local_app_publish:
            steps[key]['local_app_publish'] = True
        elif win and has_runner and matches and (not app_publish or selected_route):
            steps[key]['runner_observed'] = True
    return {'platform': sys.platform, 'python': '.'.join(map(str, sys.version_info[:3])),
            'work_parent': selected, 'operations': steps, 'route': route,
            'holds': holds, 'first_hold': holds[0] if holds else None,
            'verified_access': False, 'authorizes_write': False, 'workspace_created': False}
