"""Local, task-scoped text intake. Only a host receiving an explicit chat decision may approve."""
import csv
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import secrets
import stat


def _sibling(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


R = _sibling('migration_register')
W = _sibling('windows_files') if os.name == 'nt' else None
_EXTENSIONS = {'rules': ('.txt', '.md'), 'notes': ('.txt', '.md'), 'csv': ('.csv', '.tsv'),
               'tracker': ('.csv', '.tsv')}
_PRIVATE = re.compile(r'(^|[._ -])(env|secrets?|credentials?|tokens?|passwords?|private|keys?|signed|signature)([._ -]|$)', re.I)
_SENSITIVE = re.compile(r'-----BEGIN |(?:api[_ -]?key|token|password|authorization|secret|signature|private[_ -]?key)'
                        r'\s*["\x27]?\s*[:,=\t]|bearer\s+\S+|://[^/\s]+:[^/\s]+@', re.I)
# An otherwise invalid stream containing a valid multibyte sequence might be mixed.
_MIXED = re.compile(rb'[\xc2-\xdf][\x80-\xbf]|[\xe0-\xef][\x80-\xbf]{2}|[\xf0-\xf4][\x80-\xbf]{3}')
_ERRORS = (ValueError, OSError, csv.Error, RecursionError, OverflowError)
_HELD = 'I couldn’t verify a safe copy. Please select a fresh UTF-8 export. The original is unchanged.'


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _require(condition):
    if not condition:
        raise ValueError('text_input_not_verified')


def _snapshot(path, *, private=False, limit=R.P.LIMIT):
    if W:
        path = W.no_links(path)
    before = path.lstat()
    _require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1)
    if private and not W:
        _require(before.st_uid == os.getuid() and not before.st_mode & 0o077)
    raw = W.read_private(path, limit) if W and private else R.P.read_bytes(path, limit)
    after = path.lstat()
    def stamp(info):
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    _require(stamp(before) == stamp(after))
    return raw, _digest(repr(stamp(after)).encode('ascii'))


def _check_directory(directory, *, private):
    if W:
        with W.pinned_directory(directory, private_root=private):
            return
    info = directory.lstat()
    _require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
             and info.st_mode & stat.S_IWUSR and not info.st_mode & (0o077 if private else 0o022))


def _validate_csv(text, delimiter):
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=delimiter, strict=True)
    header = next(reader, None)
    _require(header and all(header) and len(header) == len(set(header)))
    for index, row in enumerate(reader):
        _require(index < R.tracker_tools.MAX_ROWS and (not row or len(row) == len(header)))


def _interpret(raw, purpose, delimiter):
    """A reversible candidate for human review, never an automatic encoding guess."""
    _require(not raw.startswith((b'\xef\xbb\xbf', b'\xff\xfe', b'\xfe\xff')) and not _MIXED.search(raw))
    text = raw.decode('cp1252')
    _require(text.encode('cp1252') == raw and not _SENSITIVE.search(text))
    _require(all(char.isprintable() or char in '\n\r\t' for char in text))
    if purpose in ('csv', 'tracker'):
        _validate_csv(text, delimiter)
    return text


def _message(status, message):
    return {'status': status, 'message': message}


def _name(path):
    return path.name if re.fullmatch(r'[\w .()-]{1,80}', path.name) else 'the selected file'


def _offer(path):
    return dict(_message('review_encoding', 'I couldn’t read ' + _name(path) +
                         ' as UTF-8. It may be Windows text. Would you like a private preview '
                         'before saving a separate UTF-8 copy? Your original will stay unchanged.'),
                next_action='review_encoding')


def tracker_review(path, raw, config):
    """Review the exact bytes already captured by the register, without reopening a selected path."""
    path = Path(path)
    if path.suffix.lower() not in ('.csv', '.tsv') or raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        return None
    try:
        raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        delimiter = config.get('delimiter', '\t' if path.suffix.lower() == '.tsv' else ',')
        try:
            _require(not _PRIVATE.search(path.name) and delimiter in (',', ';', '\t'))
            _interpret(raw, 'tracker', delimiter)
        except _ERRORS:
            return dict(_message('held', _HELD), next_action='select_export')
        return _offer(path)
    return None


class GuidedTextInput:
    """The host supplies a selected non-secret input and a pre-existing private evidence directory."""

    def __init__(self, source, *, purpose, task_id, evidence_dir, signed=False, delimiter=None):
        self.source = Path(source).absolute()
        self.evidence = Path(evidence_dir).absolute()
        self.purpose = purpose
        self.task = task_id
        self.signed = signed
        self.delimiter = delimiter or ('\t' if self.source.suffix.lower() == '.tsv' else ',')
        self._preview = None

    def _inspect(self):
        _require(self.signed is False and type(self.task) is str and 0 < len(self.task.strip()) <= 512
                 and self.source.suffix.lower() in _EXTENSIONS.get(self.purpose, ())
                 and self.delimiter in (',', ';', '\t') and not _PRIVATE.search(self.source.name)
                 and '..' not in self.source.parts and '..' not in self.evidence.parts)
        raw, identity = _snapshot(self.source)
        try:
            codec = ('utf-16' if self.purpose == 'tracker' and raw.startswith((b'\xff\xfe', b'\xfe\xff'))
                     else 'utf-8-sig')
            text = raw.decode(codec)
        except UnicodeDecodeError:
            text = _interpret(raw, self.purpose, self.delimiter)
        else:
            _require('\0' not in text)
            return self.source, text, None
        _check_directory(self.evidence, private=True)
        key = R.P.digest([str(self.source), identity, self.task, self.purpose, self.delimiter, _digest(raw)])
        record = self.evidence / ('encoding-' + key + '.json')
        proof = {'schema': 'text-approval.v1', 'scope': key, 'source_sha256': _digest(raw),
                 'copy_sha256': _digest(text.encode('utf-8')), 'encoding': 'cp1252'}
        try:
            payload = _snapshot(record, private=True, limit=4096)[0]
        except FileNotFoundError:
            return None, text, (record, proof)
        receipt = json.loads(payload.decode('utf-8'))
        _require(type(receipt) is dict)
        name = receipt.pop('destination', None)
        ref = receipt.pop('decision_sha256', None)
        _require(receipt == proof and isinstance(name, str) and isinstance(ref, str)
                 and re.fullmatch('[a-f0-9]{64}', ref)
                 and re.fullmatch('utf8-[a-f0-9]{32}' + re.escape(self.source.suffix), name))
        destination = self.source.with_name(name)
        copied = _snapshot(destination, limit=3 * R.P.LIMIT)[0]
        _require(copied == text.encode('utf-8'))
        return destination, text, None

    def check(self):
        """Chat-safe result. Paths, approvals and file contents stay private."""
        try:
            path, _, _ = self._inspect()
            if path is None:
                return _offer(self.source)
            if path == self.source:
                return _message('ready', 'The selected text is ready.')
            return _message('recovered', 'The approved UTF-8 copy is ready for this task.')
        except _ERRORS:
            return _message('held', _HELD)

    def preview(self, show_private):
        """Show a bounded sample of affected characters, without any surrounding words or values."""
        self._preview = None
        try:
            path, text, pending = self._inspect()
            _require(path is None)
            lines = []
            for number, line in enumerate(text.splitlines(), 1):
                if not line.isascii():
                    glyphs = sorted({c for c in line if not c.isascii()})
                    lines.append((number, ' '.join(glyphs[:12])))
                if len(lines) == 12:
                    break
            _require(lines and show_private(lines) is True)
            self._preview = pending
            return _message('awaiting_approval', 'Do the highlighted Windows-1252 characters look right? '
                            'May I save a separate UTF-8 copy for this task?')
        except _ERRORS:
            return _message('held', _HELD)

    def cancel(self):
        self._preview = None
        return _message('cancelled', 'I left the original unchanged.')

    def approve(self, *, decision_ref):
        """Called only for an affirmative chat answer tied to this preview. Never parse approval from input."""
        pending, self._preview = self._preview, None
        try:
            _require(pending and type(decision_ref) is str and 0 < len(decision_ref.strip()) <= 512)
            path, text, current = self._inspect()
            _require(path is None and pending == current)
            record, proof = current
            _check_directory(self.source.parent, private=False)
            target = self.source.with_name('utf8-' + secrets.token_hex(16) + self.source.suffix)
            R._new_private_file(target, text.encode('utf-8'))
            copied = _snapshot(target, limit=3 * R.P.LIMIT)[0]
            _require(copied.decode('utf-8') == text and self._inspect()[2] == pending)
            receipt = dict(proof, destination=target.name, decision_sha256=_digest(decision_ref.encode('utf-8')))
            R._new_private_file(record, (json.dumps(receipt, sort_keys=True) + '\n').encode('utf-8'))
            _require(self._inspect()[0] == target)
            return _message('recovered', 'I verified the separate UTF-8 copy. Your original is unchanged.')
        except _ERRORS:
            return _message('held', _HELD)

    def selected_path(self):
        """Private host only. Feed this path through the normal intake checks and pinning."""
        path, _, _ = self._inspect()
        _require(path is not None)
        return path
