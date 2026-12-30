"""Save a private, unassigned interview. Never read an answer from Markdown or infer a route."""
import argparse
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import unicodedata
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


def _read(path, maximum=LIMIT):
    if win:
        return win.read_private(path, maximum)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= maximum,
                'Expected a bounded private file.')
        data = stream.read(maximum + 1)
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
        require(type(link) is dict and set(link) in (
                    {'status', 'coordinator', 'project'}, {'status', 'coordinator', 'project', 'project_id'})
                and ('project_id' not in link or (type(link['project_id']) is str
                     and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}', link['project_id'])))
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


def _initial(document):
    require(type(document) is dict and set(document) == {'items'}, 'Supply the initial interview items.')
    state = dict(kind=notes.DRAFT_KIND, id=str(uuid.uuid4()), interview_log=[], continuation=None)
    notes.revise(state, dict(document, revision=notes.context(state)['revision']))
    _validate(state)
    return state


def build_items(document):
    """Keep only current, non-operational new-build answers. No file access or transfer."""
    if isinstance(document, dict) and document.get('status') == 'interview_draft':
        # The caller has just verified the draft with resume(). Never replay
        # its history, setup choices, access observations or continuation.
        notes.recap(document)
        items = []
        for decision in document['decisions']:
            key = decision['id'].removeprefix('interview.')
            if key not in notes.SETUP:
                item = dict(decision, id=key)
                del item['label']
                items.append(item)
        document = dict(items=items)
    require(type(document) is dict and type(document.get('items')) is list
            and all(type(item) is dict and item.get('id') not in ('source_platform', 'treatment', *notes.SETUP)
                    for item in document['items']), 'Keep setup and migration choices separate from this build.')
    state = _initial(document)
    work = _answers(state).get('work_type', {})
    require(work.get('status') == 'confirmed' and work['value'] == 'net-new',
            'Continue only the original new build.')
    return state['interview_log']


def save(folder, document):
    root = _path(folder)
    state = _initial(document)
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
            notes.revise(state, document, platform_id=_local('accelerator_setup').draft_platform_id)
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
                normalized = setup.draft_platform_id(expected)
                if normalized != 'other' and normalized == setup.draft_platform_id(answer['value']):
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
        reader, identifier, _ = _identity(target, _marker(target))
        require(reader == owner, 'Check the project with the original owner.')
        state['continuation'].update(status='continued', project_id=identifier)
        _store(root, state)


# Resolve only names inside one explicitly selected work parent. A marker
# identifies the owning reader. It never proves an active project is valid.
MARKERS = ('interview.json', 'project.json', 'state.json')
WORK_LIMIT = 4096


def _key(text):
    require(type(text) is str and 0 < len(text) <= 255 and text.isprintable()
            and not text.startswith('.') and not text.endswith((' ', '.'))
            and not re.search(r'[<>:"/\\|?*]', text) and not notes.SECRET.search(text)
            and not re.match(r'(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)', text),
            'Use a saved name, not a path.')
    key = re.sub(r'[-_\s]+', ' ', unicodedata.normalize('NFC', text).casefold()).strip()
    require(key, 'Use a saved name.')
    return key


def _accent_key(key):
    """Compare Latin accents for suggestions only. Keep other scripts and punctuation intact."""
    result = []
    latin = False
    for char in unicodedata.normalize('NFD', key):
        if not unicodedata.combining(char):
            latin = unicodedata.name(char, '').startswith('LATIN ')
        elif latin:
            continue
        result.append(char)
    return ''.join(result)


def _marker(folder):
    _path(folder)
    if win:
        win.check_private_project(folder)
    else:
        info = folder.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o022,
                'Use the original local work folder.')
    present = [name for name in MARKERS if os.path.lexists(folder / name)]
    require(len(present) == 1, 'Review the saved work folder with its owner.')
    if present[0] == RECORD and not win:
        require(not info.st_mode & 0o077, 'Select the private interview folder.')
    return present[0]


def _identity(folder, marker):
    record = _json(_read(folder / marker, 16 * 1024 * 1024))
    require(type(record) is dict and record.get('schema_version') == 1, 'Check the saved project version.')
    if marker == 'project.json':
        owner, identifier = 'oaa', record.get('id')
        require(record.get('kind') == 'omni_analyst_project', 'Check the original artifact project.')
    else:
        owner, identifier = 'dma', record.get('engagement_id')
        require(marker == 'state.json' and record.get('kind') in ('guided_engagement', 'guided_engagement_index'),
                'Check the original model project.')
    require(type(identifier) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}', identifier),
            'Check the original project identifier.')
    return owner, identifier, record


def _project_review(folder, marker, state=None):
    link = state['continuation'] if state else None
    if link:
        target = Path(link['project'])
        require(target.parent == folder.parent and target != folder and target.name
                and _key(target.name), 'Open the original project in its own workspace.')
        folder = target
        marker = _marker(folder)
    owner, identifier, record = _identity(folder, marker)
    if link:
        require(owner == link['coordinator'], 'Review the project with its original owner.')
        if 'project_id' in link:
            require(identifier == link['project_id'], 'Check the original project identity.')
        else:
            # First-generation and interrupted transfers did not pin a project ID.
            # Only recognize an exact retained interview, even after later updates.
            rows = [row for row in state['interview_log'] if row['id'] not in notes.DRAFT_TOPICS]
            require(rows and record.get('interview_policy') == 'resumed-v1'
                    and record.get('interview_log', [])[:len(rows)] == rows,
                    'Verify the original project with its owner.')
    return dict(next_action='review_project', project=str(folder), project_id=identifier,
                reader=owner, interrupted=bool(link and link['status'] == 'starting'),
                message='Check the original project’s saved decisions before continuing.')


def _find(parent, request):
    require(type(request) is dict and set(request) in ({'name'}, {'name', 'folder'}),
            'Supply a saved name and, if needed, the selected folder name.')
    root = _path(parent)
    require(root.is_absolute() and root.parent != root and root != Path.home()
            and not root.anchor.startswith(('\\\\', '//')), 'Select a local work folder.')
    key = _key(request['name'])
    candidates = []
    with os.scandir(root) as entries:
        for count, entry in enumerate(entries, 1):
            require(count <= WORK_LIMIT, 'Choose a narrower folder.')
            try:
                current = _key(entry.name)
            except ValueError:
                continue
            candidates.append((current, entry))
        selected = [entry for current, entry in candidates if current == key]
        suggestion = not selected
        if suggestion:
            # Only suggest spellings after a miss. Never inspect a marker to rank names.
            plain = _accent_key(key)
            selected = [entry for current, entry in candidates if _accent_key(current) == plain]
        matches = []
        for entry in selected:
            info = entry.stat(follow_symlinks=False)
            require(not stat.S_ISLNK(info.st_mode) and not getattr(info, 'st_file_attributes', 0)
                    & stat.FILE_ATTRIBUTE_REPARSE_POINT, 'Select a direct local folder.')
            if stat.S_ISDIR(info.st_mode):
                matches.append(entry.name)
    if not matches:
        return dict(next_action='locate_interview',
                    message='I couldn’t find that saved name here. Which folder did you save it in?')
    if 'folder' in request:
        require(request['folder'] in matches, 'Select one matching folder.')
        matches = [request['folder']]
    elif suggestion or len(matches) > 1:
        # Even a single accent variant needs an explicit choice before opening it.
        return dict(next_action='choose_interview', choices=sorted(matches),
                    message=('The spelling differs by an accent. Which folder should I open?' if suggestion else
                             'Several folders match. Which one did you mean?'))
    folder = root / matches[0]
    marker = _marker(folder)
    if marker != RECORD:
        return _project_review(folder, marker)
    # Lookup is read-only, including on a partial save without a lock file.
    state = _load(folder)
    if state['continuation']:
        result = _project_review(folder, marker, state)
    else:
        view = notes.context(state)
        recap = notes.recap(view)
        result = dict(next_action='resume_interview', folder=str(folder), revision=view['revision'],
                      recap=recap, message=recap['next_question'] or 'What would you like to do next?')
    require(_load(folder) == state, 'Interview changed. Check it again.')
    return result


def find(parent, request):
    try:
        return _find(parent, request)
    except (OSError, ValueError, KeyError, TypeError, RecursionError, AttributeError, RuntimeError):
        return dict(next_action='recover',
                    message='I couldn’t verify that saved work. Can you open the original folder?')


def project_recap(view, expected_id):
    """The original reader validates the native records before calling this."""
    if view.get('status') == 'legacy':
        return dict(status='legacy', authorizes_write=False, authorizes_read=False,
                    message='Continue with the original project. No interview summary was saved.')
    require(view['project_id'] == expected_id, 'The selected project changed. Check its folder again.')
    return dict(project_id=expected_id, coordinator=view['coordinator'], revision=view['revision'],
                recap=notes.recap(view), authorizes_read=False, authorizes_write=False, agents_dispatched=False)


def stdin_document():
    raw = sys.stdin.buffer.read(notes.MAX_BYTES + 1)
    require(len(raw) <= notes.MAX_BYTES, 'Narrow the interview update.')
    doc = _json(raw)
    require(type(doc) is dict, 'Supply the interview as an object.')
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('save', 'resume', 'update', 'refresh'))
    parser.add_argument('--folder', required=True, type=Path)
    args = parser.parse_args()
    try:
        doc = stdin_document() if args.action in ('save', 'update') else None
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
