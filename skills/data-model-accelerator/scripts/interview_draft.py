"""Save a private, unassigned interview. Never read an answer from Markdown or infer a route."""
import argparse
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import uuid


def _local(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


notes = _local('interview_decisions')
win = _local('windows_files') if os.name == 'nt' else None
RECORD = 'interview.json'
LIMIT = 4 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _path(value):
    path = Path(value).absolute()
    require('..' not in path.parts, 'Use a canonical private folder.')
    if win:
        return win.no_links(path)
    require(not any(p.is_symlink() for p in (path, *path.parents)), 'Use a local folder without links.')
    return path


def _read(path):
    if win:
        return win.read_private(path, LIMIT)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= LIMIT,
                'Expected a bounded private file.')
        data = stream.read(LIMIT + 1)
        require(len(data) == info.st_size, 'Interview changed while reading.')
        return data


def _write(path, data, replace):
    if win:
        return win.private_write(path, data, replace=replace)
    if not replace:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as stream:
            stream.write(data)
        return
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextmanager
def _lock(root):
    if win:
        win.check_private_project(root)
        with win.locked_path(root / '.interview.lock'):
            yield
    else:
        import fcntl
        info = root.stat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077,
                'Use the original private interview folder.')
        fd = os.open(root / '.interview.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            info = os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'Unsafe lock file.')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)


def _json(raw):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), 'Duplicate interview key.')
        return result
    return json.loads(raw, object_pairs_hook=unique)


def _answers(state):
    return {item['id']: item for item in state['interview_log']}


def _validate(state):
    require(set(state) == {'kind', 'id', 'interview_log', 'continuation'}
            and state['kind'] == notes.DRAFT_KIND and str(uuid.UUID(state['id'])) == state['id']
            and type(state['interview_log']) is list and 0 < len(state['interview_log']) <= 512,
            'Expected a saved interview.')
    link = state['continuation']
    if link is not None:
        require(type(link) is dict and set(link) == {'status', 'coordinator', 'project'}
                and link['status'] in ('starting', 'continued') and link['coordinator'] in ('oaa', 'dma')
                and isinstance(link['project'], str) and Path(link['project']).is_absolute(),
                'Check the saved continuation with its original owner.')
    notes.context(state)
    latest = _answers(state)
    require(latest.get('brief', {}).get('status') == 'confirmed', 'Save the user’s stated request first.')
    platform = latest.get('source_platform', {})
    if platform.get('status') == 'confirmed':
        setup = _local('accelerator_setup')
        source = platform['value']
        require(setup.platform_id(source) != 'other' or not setup._source_question(source),
                'Keep uncertain sources open until the tool is confirmed.')
    choices = {'work_type': ('net-new', 'migration', 'refactor'),
               'treatment': ('preserve', 'redesign'),
               'destination': ('report', 'dashboard', 'app', 'both', 'workbook')}
    for key, allowed in choices.items():
        row = latest.get(key, {})
        if row.get('status') == 'confirmed':
            require(row['value'] in allowed, 'Record only explicit choices. Keep uncertainty open.')


def _store(root, state, *, create=False):
    _validate(state)
    summary = notes.render(state)
    data = json.dumps(dict(state, checksum=notes._hash(state)), ensure_ascii=False).encode()
    require(len(data) <= LIMIT, 'Shorten the interview before saving.')
    _write(root / RECORD, data, not create)
    if create or _read(root / notes.NAME) != summary:
        _write(root / notes.NAME, summary, not create)


def _load(root, *, refresh=False):
    state = _json(_read(root / RECORD))
    require(type(state) is dict and state.pop('checksum', None) == notes._hash(state),
            'Review the original interview. The saved record has changed.')
    _validate(state)
    summary = root / notes.NAME
    if refresh:
        require(not state['continuation'], 'Use the existing project.')
        exists = os.path.lexists(summary)
        if exists:
            _read(summary)
        _write(summary, notes.render(state), exists)
    notes.verify(state, _read(summary))
    return state


def _view(state):
    if state['continuation']:
        return dict(state['continuation'], authorizes_read=False, authorizes_write=False,
                    agents_dispatched=False, next_action='resume_existing')
    return notes.context(state)


def save(folder, document):
    root = _path(folder)
    require(type(document) is dict and set(document) == {'items'}, 'Supply the initial interview items.')
    state = dict(kind=notes.DRAFT_KIND, id=str(uuid.uuid4()), interview_log=[], continuation=None)
    notes.revise(state, dict(document, revision=notes.context(state)['revision']))
    _validate(state)
    notes.render(state)
    package = Path(__file__).resolve().parents[2]
    if package.name == 'skills':
        package = package.parent
    require(root != package and package not in root.parents, 'Save outside the accelerator.')
    require(root.parent.is_dir() and not os.path.lexists(root), 'Use a new folder or resume the existing interview.')
    if win:
        win.check_workspace(root.parent)
        win.mkdir_private(root)
    else:
        root.mkdir(mode=0o700)
    with _lock(root):
        _store(root, state, create=True)
        return _view(_load(root))


def resume(folder, document=None, *, refresh=False):
    root = _path(folder)
    require(not (refresh and document is not None), 'Review the interview before refreshing.')
    require((root / RECORD).is_file(), 'Select a saved interview. Existing projects use their own resume command.')
    with _lock(root):
        state = _load(root, refresh=refresh)
        if document is not None:
            require(not state['continuation'], 'Update the existing project instead.')
            notes.revise(state, document)
            _store(root, state)
        return _view(state)


@contextmanager
def transfer(folder, revision, destination, owner, choices):
    """Bind one reviewed interview to one new project, never a second intake or an approval."""
    require(folder and revision and destination, 'Supply the interview folder, reviewed revision and new project.')
    root, target = _path(folder), _path(destination)
    require(root != target and root not in target.parents and not os.path.lexists(target)
            and target.parent.is_dir(), 'Select a new project folder outside the draft.')
    require((root / RECORD).is_file(), 'Select a saved interview.')
    with _lock(root):
        state = _load(root)
        require(not state['continuation'], 'This interview already has a project. Resume it.')
        require(notes.context(state)['revision'] == revision, 'Interview changed. Read current decisions first.')
        latest = _answers(state)
        for key in notes.DRAFT_TOPICS:
            answer = latest.get(key, {})
            expected = choices.get(key)
            if key == 'source_platform' and expected and answer.get('status') == 'confirmed':
                setup = _local('accelerator_setup')
                normalized = setup.platform_id(expected)
                if normalized != 'other' and normalized == setup.platform_id(answer['value']):
                    continue
            if answer.get('status') == 'confirmed' or expected is not None:
                require(answer.get('status') == 'confirmed' and expected == answer['value'],
                        'Reconcile the confirmed interview choice for ' + key + ' before starting.')
        # Keep the original scope and notes. The ordinary project owns operational choices.
        require(choices.get('work_type') and owner in ('oaa', 'dma'), 'Confirm the work requested first.')
        state['continuation'] = dict(status='starting', coordinator=owner, project=str(target))
        _store(root, state)
        try:
            yield [row for row in state['interview_log'] if row['id'] not in notes.DRAFT_TOPICS]
        except Exception:
            # A failed model assessment may leave an empty private run folder and lock.
            if (not os.path.lexists(target) or (target.is_dir() and not target.is_symlink()
                    and all(p.name == '.workflow.lock' for p in target.iterdir()))):
                state['continuation'] = None
                _store(root, state)
            raise
        state['continuation']['status'] = 'continued'
        _store(root, state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('save', 'resume', 'update', 'refresh'))
    parser.add_argument('--folder', required=True, type=Path)
    args = parser.parse_args()
    try:
        doc = None
        if args.action in ('save', 'update'):
            raw = sys.stdin.buffer.read(notes.MAX_BYTES + 1)
            require(len(raw) <= notes.MAX_BYTES, 'Narrow the interview update.')
            doc = _json(raw)
            require(type(doc) is dict, 'Supply the interview as an object.')
        result = (save(args.folder, doc) if args.action == 'save' else
                  resume(args.folder, doc, refresh=args.action == 'refresh'))
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        message = str(exc) if type(exc) is ValueError else 'Check the private folder and interview record.'
        print(json.dumps(dict(error=message, authorizes_write=False)), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
