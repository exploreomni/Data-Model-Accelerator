"""A standalone copy of the main skill carries the project's exact licensing terms."""
import hashlib
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills' / 'data-model-accelerator'


class SkillDistributionNoticesTests(unittest.TestCase):
    def test_carried_forward_mit_grant_matches_the_public_snapshot(self):
        # LICENSE at 0337106d99d558e5907dd868cfe71babf56f3f7a, before the change.
        text = (ROOT / 'LICENSE-MIT').read_bytes().replace(b'\r\n', b'\n')
        self.assertEqual(hashlib.sha256(text).hexdigest(),
                         '8d3d8a26428a9e1a7d39b7d56b16135f3162df8f01b0aa6b4e6c0fe2a8731413')

    def test_portable_license_texts_match_the_repository(self):
        for name in ('LICENSE', 'LICENSE-MIT'):
            with self.subTest(name=name):
                packaged = SKILL / name
                self.assertFalse(packaged.is_symlink())
                self.assertEqual(packaged.read_bytes(), (ROOT / name).read_bytes())

    def test_notices_resolve_inside_a_standalone_skill(self):
        notice = (SKILL / 'NOTICE.md').read_text(encoding='utf-8')
        links = re.findall(r'\[[^\]]+\]\(([^)]+)\)', notice)
        local = {link for link in links if not link.startswith('https://')}
        self.assertTrue({'LICENSE', 'LICENSE-MIT'} <= local)
        for vendor in ('powerbi', 'tableau'):
            with self.subTest(vendor=vendor):
                folder = f'scripts/schemas/{vendor}'
                self.assertIn(f'{folder}/LICENSE.txt', local)
                self.assertIn(f'{folder}/provenance.json', local)
                provenance = json.loads((SKILL / folder / 'provenance.json').read_bytes())
                # Git may expose the upstream LF text as CRLF on a Windows checkout.
                license_bytes = (SKILL / folder / 'LICENSE.txt').read_bytes().replace(b'\r\n', b'\n')
                upstream = (provenance['license_sha256'] if vendor == 'powerbi'
                            else provenance['files']['LICENSE.txt'])
                self.assertEqual(hashlib.sha256(license_bytes).hexdigest(), upstream)
        for relative in local:
            with self.subTest(relative=relative):
                path = (SKILL / relative).resolve()
                self.assertTrue(path.is_relative_to(SKILL))
                self.assertTrue(path.is_file())
