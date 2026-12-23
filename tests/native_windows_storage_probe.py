"""Operator-only cross-host test on a disposable Windows account. No profile reads."""
import argparse
import ctypes as C
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import sys


SCRIPT = Path(__file__).resolve().parents[1] / 'skills' / 'data-model-accelerator' / 'scripts/windows_files.py'


def _digest(values):
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def _verify_save(raw, sample, expected_location, location):
    if expected_location != location:
        raise ValueError('different test location')
    # Notepad may add a UTF-8 signature, a final newline or CRLF line endings.
    text = raw.decode('utf-8-sig').replace('\r\n', '\n')
    expected = sample.decode('ascii') + '\nOK'
    if text not in (expected, expected + '\n'):
        raise ValueError('editor save unconfirmed')


def observe(win, base, marker, *, create=False, expected_location=None):
    if not re.fullmatch('[a-f0-9]{32}', marker) or not base.is_absolute():
        raise ValueError('invalid probe')
    root = base / ('OmniStorageTest-' + marker)
    filename = 'synthetic.txt'
    sample = ('Synthetic storage test ' + marker).encode('ascii')
    verify = expected_location is not None
    if verify and (create or not re.fullmatch('[a-f0-9]{64}', expected_location)):
        raise ValueError('invalid location check')
    if create:
        win.mkdir_private(root)
    with win.pinned_directory(root, private_root=True) as parent:
        if create:
            win.atomic_write(parent, filename, sample, replace=False)
        with win._child(parent.handle, filename, win.READ_DATA | win.READ_ATTR | win.READ_CONTROL,
                        directory=False, share=win.SHARE_READ) as handle:
            win._private(handle, False, editor_save=verify)
            raw = win._read_handle(handle, 128)
            win._private(handle, False, editor_save=verify)
            win._private(parent.handle, True)
            folder = win._info(parent.handle, directory=True)
            info = win._info(handle, directory=False)
            final = C.create_unicode_buffer(32768)
            size = win._api().GetFinalPathNameByHandleW(handle, final, len(final), 0)
            if not 0 < size < len(final):
                raise ValueError('no verified final path')
            # Compare identity without disclosing account names, paths or machine identifiers.
            values = [marker, final.value.casefold(), info.volume, info.index_high, info.index_low]
            # Saving can replace a file. Bind the folder and final path across the save,
            # then compare the new file identity independently across both processes.
            location = _digest([marker, final.value.casefold(), folder.volume, folder.index_high, folder.index_low])
            if verify:
                _verify_save(raw, sample, expected_location, location)
            elif raw != sample:
                raise ValueError('different test marker')
            return dict(marker=marker, identity=_digest(values), location=location, editor_save_verified=verify)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--create-disposable-marker', action='store_true')
    action.add_argument('--inspect-marker')
    action.add_argument('--verify-editor-save')
    parser.add_argument('--expected-location')
    args = parser.parse_args()
    if (args.verify_editor_save is None) != (args.expected_location is None):
        parser.error('Provide the original location digest only with an editor save check.')
    if sys.platform != 'win32' or not sys.flags.isolated:
        parser.exit(2, 'Use the approved isolated Windows test host.\n')
    spec = importlib.util.spec_from_file_location('probe_files', SCRIPT)
    win = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(win)
    try:
        marker = secrets.token_hex(16) if args.create_disposable_marker else (
            args.inspect_marker if args.inspect_marker is not None else args.verify_editor_save)
        result = observe(win, Path(os.environ.get('LOCALAPPDATA', '')), marker,
                         create=args.create_disposable_marker, expected_location=args.expected_location)
    except (OSError, ValueError, RuntimeError):
        parser.exit(1, 'Cannot confirm the same private test marker. Hold storage qualification.\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
