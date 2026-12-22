"""Portable file encoding gate and synthetic conformance cases. No product imports."""
import ast
import importlib.util
from pathlib import Path
from runpy import run_path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('encoding_gate', ROOT / 'scripts/check_text_encoding.py')
L = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(L)


def issues(source):
    return list(L.inspect_source(source, 'synthetic.py'))


class EncodingTests(unittest.TestCase):
    def test_required_scope_covers_the_priority_runner_cases(self):
        oaa = (ROOT / 'skills/omni-artifact-accelerator').is_dir()
        runner, name = (('scripts/validate_source.py', 'CASES') if oaa else
                        ('tests/run_windows_smoke.py', 'GROUPS'))
        tree = ast.parse((ROOT / runner).read_text(encoding='utf-8'))
        mapping = ast.literal_eval(next(node.value for node in tree.body if isinstance(node, ast.Assign)
                                        and getattr(node.targets[0], 'id', None) == name))
        if oaa:
            cases = ('wave-parity-bridge', 'migration-batch-intake', 'looker-parity', 'looker-workbook-audit',
                     'looker-row-limits', 'looker-maps', 'looker-presentation', 'dashboard-render', 'custom-chart-rules',
                     'custom-chart-render', 'custom-chart-publication', 'custom-chart-repair', 'custom-chart-inventory',
                     'dashboard-rebuild', 'dashboard-visual-native')
            expected = {mapping[case] for case in cases}
        else:
            expected = {'tests/' + module + '.py' for group in mapping.values() for module in group}
        required = {path for path, legacy in L.paths(ROOT, review=False) if not legacy}
        self.assertEqual(expected - required, set())

    def test_synthetic_text_is_utf8_with_no_platform_newline_translation(self):
        helpers = run_path(str(Path(__file__).with_name('text_fixtures.py')))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'sample.txt'
            text = 'Résidence · Spring ’27 — Move-in\n東京 e\u0301\n'
            self.assertEqual(helpers['write_utf8'](path, text), len(text))
            self.assertEqual(path.read_bytes(), text.encode('utf-8'))
            self.assertEqual(helpers['read_utf8'](path), text)
            csv = 'key,note\n7,"a\r\nb"\n'
            helpers['write_utf8'](path, csv)
            self.assertEqual(path.read_bytes(), csv.encode('utf-8'))
            path.write_bytes(b'bad \xb7 input')
            with self.assertRaises(UnicodeDecodeError):
                helpers['read_utf8'](path)

    def test_product_and_converted_test_sources(self):
        report = L.scan()
        self.assertTrue(report['passed'], report['findings'])

    def test_missing_encoding_including_omitted_or_keyword_mode(self):
        for source in ("p.read_text()", "path.write_text('x')", "open(filename)", "open(file=f, mode='x')",
                       "open(f, 'w')", "io.open(f)", "Path('foo').open()", "(root / name).open(mode='r')",
                       "self.path.open(newline='')", "path.open('x')", "p.open('rb' if binary else 'r')",
                       "from io import open as stream\nstream(p)"):
            with self.subTest(source=source):
                finding, = issues(source)
                self.assertEqual(finding['reason'], 'missing_encoding')
                self.assertIn('utf-8', finding['fix'])

    def test_positional_and_keyword_codecs_cover_external_sources(self):
        for source in ("p.read_text('utf-8')", "p.write_text('x', 'utf8')", "p.open('r', -1, 'utf-8')",
                       "open(f, 'w', 1, 'utf-8')", "io.open(f, 'r', -1, 'utf-8')",
                       "Path.open(p, 'r', -1, 'utf-8')", "Path.write_text(p, 'x', 'utf-8')",
                       "p.open(newline='', encoding='utf-8-sig')", "open(p, encoding='cp1252')"):
            with self.subTest(source=source):
                self.assertEqual(issues(source), [])

    def test_binary_and_non_file_apis_are_excluded(self):
        for source in ("open(p, 'rb')", "open(p, mode='w+b')", "p.open('wb' if replace else 'xb')",
                       "(p / name).open(mode='br')", "os.open(p, os.O_RDONLY)", "tarfile.open(fileobj=f)",
                       "with zipfile.ZipFile(p) as z:\n    z.open(member)", "client.open()", "Image.open(f)",
                       "build_opener().open(req)", "self._opener.open(req, timeout=5)", "webbrowser.open(url)",
                       "from os import open as descriptor\ndescriptor(p, flags)"):
            with self.subTest(source=source):
                self.assertEqual(issues(source), [])

    def test_empty_invalid_and_unresolved_codecs_are_reported(self):
        for value in ('None', "''", "'   '", "'locale'", "'made-up-codec'", 'selected', 'choose()'):
            with self.subTest(value=value):
                row, = issues('p.open(encoding=' + value + ')')
                self.assertIn(row['reason'], ('invalid_encoding', 'unresolved_encoding'))
                self.assertNotIn('exemption', row)

    def test_only_one_dynamic_codec_with_a_real_trailing_reason_can_be_exempted(self):
        note = '# encoding-review: selected from reviewed external CSV codec list'
        row, = issues('p.read_text(encoding=codec)  ' + note)
        self.assertEqual(row['exemption'], note.partition(': ')[2])
        for source in ('p.read_text()  ' + note, 'open(p, encoding=None)  ' + note,
                       'p.read_text(codec)  # encoding-review: ignore', note + '\np.read_text(codec)',
                       'p.read_text(codec); p.read_text(codec)  ' + note, 'p.write_text("' + note + '", codec)'):
            with self.subTest(source=source):
                findings = issues(source)
                self.assertTrue(findings)
                self.assertFalse(any('exemption' in row for row in findings))

    def test_reverting_the_middle_dot_fixture_fails_at_line_188_regardless_of_locale(self):
        line = "path.write_text('Garden · 2025 · Unavailable', encoding='utf-8')"
        self.assertEqual(issues(line), [])
        row, = issues('\n' * 187 + line.replace(", encoding='utf-8'", ''))
        self.assertEqual((row['file'], row['line'], row['call']), ('synthetic.py', 188, 'write_text'))
        if (ROOT / 'skills/omni-artifact-accelerator').is_dir():
            fixture = ROOT / 'tests/stage_gate_fixture.py'
            original = fixture.read_text(encoding='utf-8')
            fragment = "· Unavailable</text></svg>', encoding='utf-8')"
            self.assertIn(fragment, original)
            reverted = original.replace(fragment, "· Unavailable</text></svg>')", 1)
            row, = L.inspect_source(reverted, fixture.name)
            self.assertEqual((row['file'], row['reason'], row['call']),
                             (fixture.name, 'missing_encoding', 'write_text'))

    def test_scan_fails_closed_on_missing_unreadable_and_unparseable_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertFalse(L.scan(root)['passed'])
            kind = 'omni-artifact-accelerator'
            for directory in ('scripts', 'skills/' + kind, 'tests'):
                (root / directory).mkdir(parents=True)
            (root / 'scripts/check_text_encoding.py').write_bytes(b'')
            product = root / 'skills' / kind / 'example.py'
            product.write_bytes(b'')
            for name in L.COMMON + L.CONVERTED[kind]:
                (root / 'tests' / name).write_bytes(b'')
            legacy = root / 'tests/legacy.py'
            legacy.write_bytes(b'p.read_text()')
            self.assertTrue(L.scan(root)['passed'])
            self.assertEqual(L.scan(root, review=True)['legacy'][0]['file'], 'tests/legacy.py')
            for bad in (b'\xff', b'invalid(', b'p.open()'):
                product.write_bytes(bad)
                report = L.scan(root, review=True)
                self.assertFalse(report['passed'])
                self.assertEqual(report['findings'][0]['file'], product.relative_to(root).as_posix())
            product.write_bytes(b'')
            (root / 'tests/stage_gate_fixture.py').unlink()
            self.assertEqual(L.scan(root)['findings'][0]['reason'], 'scan_failed')


if __name__ == '__main__':
    unittest.main()
