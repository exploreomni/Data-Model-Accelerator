"""Synthetic disclosure cases run without installed document or image packages."""
import builtins
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/data-model-accelerator/scripts'))
import sensitive_data as scanner
from reader_fixture import ReaderFixture, pin
from test_sensitive_data_ooxml import archive


def workbook(*images):
    return archive([('[Content_Types].xml', b'<Types/>'), ('_rels/.rels', b'<Relationships/>'),
                    ('xl/workbook.xml', b'<workbook/>'), *images])


PNG = ('xl/media/test.png', b'\x89PNG\r\n\x1a\n')
JPEG = ('docProps/thumbnail.jpeg', b'\xff\xd8sample')
PDF = b'%PDF-1.7\nsynthetic\n%%EOF'
CONTEXT = pin('test-only')


class DocumentReaders(unittest.TestCase):
    def setUp(self):
        self.host = ReaderFixture()

    def scan(self, data, name='book.xlsx'):
        with scanner.document_review(self.host, context_sha256=CONTEXT):
            return scanner.scan_bytes(data, name)

    def test_plain_office_text_and_guide_discovery_never_request_tools(self):
        with patch.dict(sys.modules, dict.fromkeys(('png', 'simplejpeg', 'numpy', 'pypdf'))):
            runpy.run_path(str(ROOT / 'docs/training/build_guide.py'))
            for data, name in ((workbook(), 'book.xlsx'), (b'item\n1', 'a.csv'),
                               (archive([('a.xlsx', workbook())]), 'a.zip')):
                self.assertEqual(self.scan(data, name)['status'], 'clear')
        self.assertFalse(self.host.requests)

    def test_disclosure_holds_without_host_or_after_a_denial(self):
        for data, name, kind in [(workbook(PNG), 'book.xlsx', 'png'), (workbook(JPEG), 'book.xlsx', 'jpeg'),
                                 (PDF, 'file.pdf', 'pdf')]:
            with self.subTest(kind=kind), patch.object(scanner, '_decode_image') as image, \
                    patch.object(scanner, '_run_pdf') as pdf:
                self.host.decision = 'declined'
                for result in (self.scan(data, name), scanner.scan_bytes(data, name)):
                    self.assertEqual(result['status'], 'unsupported')
                    self.assertFalse(result['coverage']['complete'])
                    self.assertIn('coverage.' + kind + '_review_required', str(result['findings']))
                    self.assertNotIn(name, json.dumps(result))
                image.assert_not_called()
                pdf.assert_not_called()

    def test_delivery_holds_only_affected_documents_without_revealing_names(self):
        import delivery_portal as portal
        self.host.decision = 'declined'
        with scanner.document_review(self.host, context_sha256=CONTEXT):
            for data, name, label in ((workbook(PNG), 'private.xlsx', 'PNG'),
                                      (workbook(JPEG), 'private.xlsx', 'JPEG'), (PDF, 'private.pdf', 'PDF')):
                with self.subTest(kind=label), self.assertRaisesRegex(ValueError, label) as error:
                    portal._check_disclosure_bytes(data, name)
                self.assertNotIn('private.', str(error.exception))
                self.assertIn('separate approval', str(error.exception))
            self.assertEqual(portal._check_disclosure_bytes(workbook(), 'plain.xlsx')['status'], 'clear')
            self.assertEqual(portal._check_disclosure_bytes(b'plain', 'notes.txt')['status'], 'clear')

    def test_approved_decoder_loads_only_its_own_exact_packages(self):
        for media, kind, names in ((PNG, 'png', {'png'}), (JPEG, 'jpeg', {'simplejpeg', 'numpy'})):
            imported = set()
            original = builtins.__import__

            def watch(name, *args, **kwargs):
                if name in {'png', 'simplejpeg', 'numpy', 'pypdf'}:
                    imported.add(name)
                    return SimpleNamespace(__version__=scanner._READERS[kind]['pypng' if name == 'png' else name])
                return original(name, *args, **kwargs)

            data = archive([('document.xlsx', workbook(media))])
            with patch('builtins.__import__', watch), patch.object(scanner, '_inspect_raster', return_value=[]) as read:
                self.assertEqual(self.scan(data, 'test.zip')['status'], 'clear')
                read.assert_called_once()
            self.assertEqual(imported, names)
            self.assertEqual(self.host.requests[-1]['artifact_sha256'], sha256(data).hexdigest())
            self.assertEqual(self.host.requests[-1]['versions'], scanner._READERS[kind])
            self.assertEqual(scanner.scan_bytes(data, 'test.zip')['status'], 'unsupported')

    def test_preflight_is_bound_to_needed_reader_bytes_context_and_action(self):
        def check(action, context=CONTEXT, data=PDF):
            return scanner.reader_preflight('pdf', action=action, context_sha256=context, host=self.host,
                                            artifact_sha256=sha256(data).hexdigest())
        cases = [check('acquire'), check('install'), check('import'), check('install', pin('other')),
                 check('install', data=b'another')]
        self.assertEqual(len({case['scope_sha256'] for case in cases}), len(cases))
        for case in cases:
            self.assertEqual(case['status'], 'verified')
            self.assertFalse(case['installs_dependencies'] or case['execution_authorized'])
        self.host.decision = 'declined'
        self.assertEqual(check('install')['status'], 'held')
        self.host.decision = 'approved'
        self.host.purpose = 'training-guide'
        self.assertEqual(check('install')['status'], 'held')
        self.host.purpose = None
        self.host.advisories = 1
        self.assertEqual(check('install')['status'], 'held')
        self.host.advisories = 0
        with patch.object(self.host, 'measured_dependencies', return_value=['0'*64]):
            self.assertEqual(check('install')['status'], 'held')
        with patch.object(self.host, 'reader_packages', side_effect=ValueError('private fixture')):
            self.assertNotIn('private fixture', str(check('install')))
            self.assertEqual(check('install')['status'], 'held')

    def test_incomplete_or_surplus_packages_and_changed_versions_hold(self):
        original = self.host.reader_packages
        for edit in (lambda rows: rows[:-1], lambda rows: [*rows, rows[0]],
                     lambda rows: [dict(rows[0], version='0.0.1'), rows[1]]):
            with patch.object(self.host, 'reader_packages', side_effect=lambda arg: edit(original(arg))), \
                    patch.object(scanner, '_decode_image') as decode:
                self.assertEqual(self.scan(workbook(JPEG))['status'], 'unsupported')
                decode.assert_not_called()

    def test_pdf_only_escalates_for_an_observed_jpeg_and_rechecks(self):
        clean = dict(decoded_bytes=5, objects_inspected=1, complete=True, findings=[])
        with patch.object(scanner, '_run_pdf', return_value=clean) as worker:
            self.assertEqual(self.scan(PDF, 'file.pdf')['status'], 'clear')
            self.assertEqual([req['purpose'] for req in self.host.requests], ['disclosure-pdf'])
            self.assertFalse(worker.call_args.kwargs['jpeg'])
        self.host.requests.clear()
        jpeg = scanner._UnsupportedDocument('coverage.pdf_jpeg_required')
        with patch.object(scanner, '_run_pdf', side_effect=[jpeg, clean]) as worker:
            self.assertEqual(self.scan(PDF, 'file.pdf')['status'], 'clear')
            self.assertEqual([req['purpose'] for req in self.host.requests],
                             ['disclosure-pdf', 'disclosure-jpeg', 'disclosure-pdf'])
            self.assertTrue(worker.call_args.kwargs['jpeg'])
            self.assertLessEqual(worker.call_args.args[2], scanner.PDF_TIMEOUT_SECONDS)
        self.host.purpose = 'disclosure-pdf'
        with patch.object(scanner, '_run_pdf', side_effect=jpeg) as worker:
            self.assertEqual(self.scan(PDF, 'file.pdf')['status'], 'unsupported')
            worker.assert_called_once()

    def test_corrupt_or_unapproved_input_never_achieves_clear(self):
        with patch.object(scanner, '_decode_image') as decode:
            self.assertEqual(self.scan(workbook((PNG[0], b'bad')))['status'], 'unsupported')
            self.assertEqual(self.scan(b'bad', 'file.pdf')['status'], 'unsupported')
            self.assertFalse(self.host.requests)
            self.host.advisories = 1
            self.assertEqual(self.scan(workbook(PNG))['status'], 'unsupported')
            decode.assert_not_called()

    def test_review_accepts_normalized_names_but_binds_supplied_bytes(self):
        original = self.host.reader_packages
        def mixed(need):
            return [dict(row, name='PyPNG') for row in original(need)]
        with patch.object(self.host, 'reader_packages', side_effect=mixed), \
                patch.object(scanner, '_decode_image', return_value=[]):
            self.assertEqual(self.scan(workbook(PNG))['status'], 'clear')

    def test_pdf_worker_protocol_and_deferred_jpeg(self):
        def response(payload):
            return SimpleNamespace(returncode=0, stdout=json.dumps(payload).encode('utf-8'))
        for invalid in (None, {}, {'error': 'sensitive details'}, ['error'],
                        dict(decoded_bytes=-1, objects_inspected=1, complete=True, findings=[]),
                        dict(decoded_bytes=1, objects_inspected=1, complete=True, findings=[{}])):
            with patch.object(scanner.subprocess, 'run', return_value=response(invalid)):
                result = self.scan(PDF, 'file.pdf')
                self.assertEqual(result['status'], 'unsupported')
                self.assertNotIn('sensitive details', str(result))
        replies = [response({'error': 'coverage.pdf_jpeg_required'}),
                   response(dict(decoded_bytes=10, objects_inspected=2, complete=True, findings=[]))]
        with patch.object(scanner.subprocess, 'run', side_effect=replies) as child:
            self.assertEqual(self.scan(PDF, 'file.pdf')['status'], 'clear')
            self.assertEqual(child.call_count, 2)
            for call, jpeg in zip(child.call_args_list, (False, True)):
                self.assertEqual(call.kwargs['input'], PDF)
                self.assertIn('-I', call.args[0])
                self.assertIn('jpeg=' + str(jpeg), ' '.join(call.args[0]))
                self.assertNotIn('synthetic', ' '.join(call.args[0]))

    def test_reader_pins_match_full_qualification(self):
        manifest = Path(scanner.__file__).with_name('requirements-documents.txt')
        versions = dict(line.split('==') for line in manifest.read_text(encoding='utf-8').splitlines() if '==' in line)
        self.assertEqual(versions, {k: v for group in scanner._READERS.values() for k, v in group.items()})


if __name__ == '__main__':
    unittest.main()
