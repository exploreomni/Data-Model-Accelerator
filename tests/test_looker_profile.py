"""Private profile and field guide checks with synthetic in-memory inputs only."""
import importlib.util
import json
import os
from pathlib import Path
import secrets
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / 'skills' / 'data-model-accelerator' / 'scripts'
spec = importlib.util.spec_from_file_location('profile_test_local', SCRIPTS / 'api_setup.py')
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)
ORIGIN = 'https://looker.example.invalid:19999'
# Unique markers let each run check that profile values stay out of chat.
ACCESS_FIELD = 'LOOKER_ACCESS_TOKEN'
PAIR_FIELDS = ('LOOKER_CLIENT_ID', 'LOOKER_CLIENT_SECRET')
ACCESS_MARKER = secrets.token_hex(12)
CLIENT_MARKER = secrets.token_hex(12)
PAIR_MARKER = secrets.token_hex(12)


def profile(**fields):
    return ('API_ORIGIN=' + ORIGIN + '\r\n' + ''.join(k + '=' + v + '\r\n' for k, v in fields.items())).encode()


class LookerProfileTests(unittest.TestCase):
    def test_plan_gives_names_without_files_or_authority(self):
        with patch.object(api, '_read', side_effect=AssertionError), patch.object(api, '_create', side_effect=AssertionError):
            result = api.setup_action('plan', 'looker', 'sales', ORIGIN, environment='restricted')
            guide = result['field_guide']
            self.assertEqual(guide['origin_field'], 'API_ORIGIN')
            self.assertEqual(guide['options'], [['LOOKER_ACCESS_TOKEN'], ['LOOKER_CLIENT_ID', 'LOOKER_CLIENT_SECRET']])
            self.assertEqual(guide['fields'], result['fields'])
            self.assertIn('engagement', guide['message'])
            self.assertEqual(api.profile_field_guide('omni')['fields'], ['OMNI_API_TOKEN'])
            self.assertNotIn('private_env', result['methods'])
            self.assertFalse(any(result[k] for k in ('credentials_checked','access_verified','query_authorized','write_authorized')))
        with self.assertRaisesRegex(api.SetupError, 'invalid_profile'):
            api.profile_field_guide(PAIR_MARKER)

    def test_existing_token_profile_or_new_pair_never_both(self):
        pair = dict(zip(PAIR_FIELDS, (CLIENT_MARKER, PAIR_MARKER)))
        token = {ACCESS_FIELD: ACCESS_MARKER}
        self.assertEqual(api._parse('looker', ORIGIN, profile(**token)), token)
        template = api._template('looker', ORIGIN)
        for key in (*token, *pair):
            self.assertIn(key.encode() + b'=\n', template)
        for fields in (token, pair):
            raw = template
            for name, value in fields.items():
                raw = raw.replace((name+'=').encode(), (name+'='+value).encode())
            self.assertEqual(api._parse('looker', ORIGIN, raw), fields)
            with patch.object(api, '_read', return_value=raw), patch.object(api, '_local'):
                result = api.setup_action('check', 'looker', 'sales', ORIGIN)
                self.assertTrue(result['credentials_checked'])
                self.assertEqual(result['credential_mode'], 'access_token' if fields == token else 'client_login')
                self.assertFalse(result['access_verified'])
                self.assertFalse(result['query_authorized'] or result['write_authorized'])
                self.assertEqual(result['api_profile'], dict(provider='looker', profile='sales', origin=ORIGIN))
                for value in (CLIENT_MARKER, PAIR_MARKER, ACCESS_MARKER):
                    self.assertNotIn(value, json.dumps(result))
        for fields in ({}, {**token, **pair}, {PAIR_FIELDS[0]: CLIENT_MARKER},
                       {PAIR_FIELDS[1]: PAIR_MARKER}, {**token, PAIR_FIELDS[0]: CLIENT_MARKER}):
            with self.assertRaisesRegex(api.SetupError, 'credentials_incomplete'):
                api._parse('looker', ORIGIN, profile(**fields))

    def test_wrong_origin_generic_names_and_ambient_input_do_not_rebind(self):
        with self.assertRaisesRegex(api.SetupError, 'profile_origin_mismatch'):
            api._parse('looker', 'https://another.example.invalid', profile(**{ACCESS_FIELD: ACCESS_MARKER}))
        with patch.dict(os.environ, dict(zip(PAIR_FIELDS, (CLIENT_MARKER, PAIR_MARKER)))):
            with self.assertRaisesRegex(api.SetupError, 'credentials_incomplete'):
                api._parse('looker', ORIGIN, profile())
        other_field = api.profile_field_guide('omni')['fields'][0]
        for raw in [profile(SOURCE_ACCESS=PAIR_MARKER), profile(**{other_field: ACCESS_MARKER}),
                    profile(LOOKER_CLIENT_ID=CLIENT_MARKER) + b'LOOKER_CLIENT_ID=x']:
            with patch.object(api, '_read', return_value=raw), patch.object(api, '_local'):
                result = api.setup_action('check', 'looker', 'sales', ORIGIN)
            self.assertEqual(result['status'], 'unexpected_or_duplicate_setting')
            self.assertIn('LOOKER_CLIENT_ID', result['message'])
            self.assertNotIn('SOURCE_ACCESS', result['message'])
            self.assertFalse(result['credentials_checked'])
            for value in (CLIENT_MARKER, PAIR_MARKER, ACCESS_MARKER):
                self.assertNotIn(value, json.dumps(result))
