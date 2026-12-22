"""Portable synthetic byte checks. Never load a project or require a Windows workstation."""
import csv
import hashlib
import io
import json
import locale
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = next((ROOT / 'skills').glob('*-accelerator/scripts/text_recovery.py')).parent
sys.path.insert(0, str(SCRIPTS))
import text_recovery as intake


def verify(condition):
    if not condition:
        raise ValueError('encoding_probe_failed')


def main():
    environment = {'system_codec': locale.getencoding(), 'utf8_mode': sys.flags.utf8_mode,
                   'python': sys.version.split()[0], 'platform': sys.platform}
    print(json.dumps(environment))
    if '--ci' in sys.argv:
        verify(sys.platform == 'win32' and sys.version_info[:2] == (3, 12) and not sys.flags.utf8_mode)
    title = 'Résidence · Spring ’27 — Move-in'
    content = title + '\n東京 e\u0301 🗺\n'
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / 'probe.txt'
        file.write_text(content, encoding='utf-8', newline='\n')
        raw = file.read_bytes()
        verify(raw == content.encode('utf-8') and file.read_text(encoding='utf-8') == content)
    legacy = b'Header,Note\r\n"R\xe9sidence \xb7 test","a,b\r\nc"\r\n'
    try:
        legacy.decode('utf-8')
    except UnicodeDecodeError:
        pass
    else:
        raise ValueError('negative_fixture_failed')
    utf8 = '\ufeffHeader,Note\r\n"Résidence · test","a,b\r\nc"\r\n'.encode('utf-8')
    text = intake._interpret(legacy, 'csv', ',')
    verify(text == utf8.decode('utf-8-sig'))
    verify(list(csv.reader(io.StringIO(text, newline=''))) == [['Header', 'Note'], ['Résidence · test', 'a,b\r\nc']])
    print(json.dumps({'status': 'passed', 'sha256': hashlib.sha256(raw).hexdigest()}))


if __name__ == '__main__':
    main()
