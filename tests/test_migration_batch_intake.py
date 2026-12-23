"""Dependency-free coverage shared by both standalone accelerator distributions."""
import copy
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


write_utf8 = run_path(str(Path(__file__).with_name('text_fixtures.py')))['write_utf8']

ROOT = Path(__file__).resolve().parents[1]
SCRIPT, = ROOT.glob('skills/*/scripts/migration_tracker.py')
spec = importlib.util.spec_from_file_location('tested_tracker', SCRIPT)
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)
P = T.P
TARGET = dict(drive='drive', item='book', worksheet='sheet', table='table')
COLS = dict(asset_type='Kind', asset_id='Number', topic='Topic', notes='Remarks')
REQUEST = dict(target=TARGET, columns=COLS, updates=[
    dict(asset_type='report', asset_id='007', fields={'topic':'activity', 'notes':'Reviewed'})])
OBS = dict(principal_ref='source-user', evidence_ref='read-1', groups=['operators'],
           attributes={'region':dict(value='east', predicate='source restriction', complete=True, visible_members=['2','1'])})
CONFIG = {'schema':'migration-preflight-request.v1', 'source_mode':'retained_capture',
          'source_capture_sha256':'1'*64, 'access_mappings':[{'key':'region','source':'region','target':'region'}],
          'source':OBS, 'target':{**OBS,'principal_ref':'target-user'}}


class Graph:
    def __init__(self):
        self.headers=['Number','Remarks','Kind','Topic']
        self.rows=[['007','', 'report','old'],['007','','look','keep']]
        self.writes=[]
        self.deny=False
        self.interrupt=False

    @contextmanager
    def authorized_edit(self, target, pin):
        if self.deny or target != TARGET or len(pin) != 64:
            raise PermissionError()
        yield

    def write_policy(self, target):
        assert target == TARGET
        return {'columns':COLS, 'release_roles':[]}

    def get(self, path):
        if path.endswith('/headerRowRange'):
            return {'text':[self.headers], 'columnIndex':0, 'rowIndex':0}
        if path.endswith('/dataBodyRange'):
            return {'text':copy.deepcopy(self.rows),'columnIndex':0,'rowIndex':1}
        row=int(path.split("A")[-1].split(':')[0])-1
        return {'text':[self.rows[row-1][:]],'formulas':[['']*4], 'rowIndex':row,'columnIndex':0}

    def patch(self,path,payload):
        addr=path.split("'")[1]
        self.rows[int(addr[1:])-2][ord(addr[0])-65]=payload['values'][0][0]
        self.writes.append(addr)
        if self.interrupt:
            raise TimeoutError()


class BatchTests(unittest.TestCase):
    def test_parser_runtime_is_checked_before_private_or_remote_inputs(self):
        with patch.object(P.sys, 'version_info', (3, 14, 0)), patch.object(P.sys, 'argv', [
                'preflight', '--request', 'unread', '--model-parsers', '--env-file', 'private',
                '--model-git-remote', 'unread', '--model-git-branch', 'main']), \
                patch.object(P, 'load_json') as load, patch.object(P, '_credential_presence') as credentials, \
                patch.object(P, 'model_git_probe') as git, patch('builtins.print') as output:
            self.assertEqual(P.main(), 1)
            check = json.loads(output.call_args.args[0])
            self.assertFalse(check['parity_ready'] or check['write_authorized'])
            self.assertEqual(check['findings'], ['runtime_not_ready'])
            self.assertIn('3.12', check['message'])
            self.assertEqual(P.runtime_profile(False)['profile'], 'stdlib')
            load.assert_not_called()
            credentials.assert_not_called()
            git.assert_not_called()

    def test_parser_profile_needs_an_isolated_matching_environment(self):
        with patch.object(P.sys, 'version_info', (3, 12, 0)), patch.object(P.sys, 'prefix', 'synthetic-venv'), \
                patch.object(P, 'read_bytes', return_value=b'PyYAML==1.0 \nsqlglot==2.0 \n'), \
                patch.object(P.importlib.metadata, 'version', side_effect={'PyYAML':'1.0','sqlglot':'2.0'}.get), \
                patch.object(P.sys, 'flags') as flags:
            flags.isolated = 1
            self.assertEqual(P.parser_readiness()['status'], 'ready')
            flags.isolated = 0
            self.assertEqual(P.parser_readiness()['status'], 'runtime_not_ready')
            flags.isolated = 1
            with patch.object(P.importlib.metadata, 'version', return_value='other'):
                self.assertEqual(P.parser_readiness()['missing_or_different'], ['PyYAML', 'sqlglot'])

    def test_profile_name_guide_has_no_fallback_or_values(self):
        origin = 'https://source.example.invalid'
        args = P.argparse.Namespace(env_file=None, source_api_profile='looker=synthetic', omni_api_profile=None)
        for names in (['LEGACY_TOKEN'], ['LOOKER_CLIENT_ID'], ['LOOKER_CLIENT_SECRET','LOOKER_CLIENT_ID',
                                                                'LOOKER_ACCESS_TOKEN']):
            with self.assertRaises(P.ProfileFieldsError) as error:
                P._credential_presence(dict(credential_names=names, source_origin=origin,
                                            source=dict(origin=origin)), args)
            self.assertNotIn('LEGACY_TOKEN', str(error.exception))
            self.assertIn('LOOKER_ACCESS_TOKEN', str(error.exception))
            self.assertIn('LOOKER_CLIENT_ID', str(error.exception))
        with self.assertRaises(P.ProfileFieldsError) as error:
            P._credential_presence(dict(credential_names=['LOOKERSDK_CLIENT_ID', 'LOOKERSDK_CLIENT_SECRET'],
                                        source_origin=origin, source=dict(origin=origin)), args)
        self.assertIn('LOOKERSDK_CLIENT_ID may match LOOKER_CLIENT_ID', str(error.exception))

    def test_access_is_bound_to_both_populations_and_redacted(self):
        private=copy.deepcopy(CONFIG)
        data=P.assess(private,{})
        self.assertEqual(data['source_evidence']['artifact_sha256s'], ['1'*64])
        self.assertIn('source_capture_pin_missing',P.assess({**private,'source_capture_sha256':''},{},clone='/unused')['findings'])
        self.assertEqual(data['access_scopes'][0]['source_count'],2)
        self.assertEqual(data['access_scopes'][0]['source_members_sha256'],P.digest(['1','2']))
        self.assertNotIn('east',json.dumps(data))
        self.assertNotIn('source restriction',json.dumps(data))
        if sys.flags.isolated:
            self.assertTrue(data['parity_ready'])
        private['target']=copy.deepcopy(private['target'])
        private['target']['attributes']['region']['visible_members']=['1']
        status=P.assess(private,{})
        self.assertFalse(status['parity_ready'])
        self.assertIn('visible_populations_differ:region',status['findings'])
        private['access_mappings']=[]
        private['access_model']='confirmed_unrestricted'
        with self.assertRaises(ValueError):
            P.assess(private,{})

    def test_intersecting_grants_must_match_as_tuples(self):
        conf = copy.deepcopy(CONFIG)
        conf['target'] = copy.deepcopy(conf['target'])
        conf['access_mappings'].append(dict(key='department', source='dept', target='dept'))
        for role in ('source','target'):
            conf[role]['attributes']['dept'] = conf[role]['attributes']['region']
        self.assertIn('target_joint_population_unverified',P.assess(conf,{})['findings'])
        for role in ('source','target'):
            conf[role]['joint_scope'] = {'members':[['1','1'],['2','2']], 'keys':['department','region'],
                                         'complete':True,'predicate':'joint guard'}
        self.assertFalse(P.assess(conf,{})['findings'] if sys.flags.isolated else [])
        conf['source']['joint_scope']['members'] = conf['target']['joint_scope']['members'] = [['outside','1']]
        self.assertIn('source_joint_scope_exceeds_attribute_population',P.assess(conf,{})['findings'])
        conf['source']['joint_scope']['members'] = [['1','1'],['2','2']]
        conf['target']['joint_scope']['members'] = [['1','2'],['2','1']]
        self.assertIn('joint_visible_populations_differ',P.assess(conf,{})['findings'])

    def test_collection_and_credentials(self):
        class Host:
            def current_principal(self, role):
                return {'principal_ref':role + '-user','evidence_ref':'read-1'}
            def groups(self, ref):
                self_ref=ref
                return [self_ref]
            def effective_attribute(self, role, ref, field):
                assert ref == role+'-user'
                return OBS['attributes'][field]
        observed=P.collect(CONFIG,Host())
        self.assertEqual(observed['source']['groups'],['source-user'])
        raw=b'\xef\xbb\xbfSAFE="two words"\r\nOTHER=private\r\n'
        self.assertEqual(P.load_env(raw,['SAFE']),{'SAFE':'two words'})
        with self.assertRaises(ValueError):
            P.load_env(raw+b'SAFE=duplicate\n',['SAFE'])
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp).resolve()
            req=folder/'spec.json'
            write_utf8(req, json.dumps({**CONFIG,'credential_names':['LOCAL_EXAMPLE']}))
            env=folder/'private.env'
            env.write_bytes(b'\xef\xbb\xbfLOCAL_EXAMPLE=never_emit_this_value\r\n')
            p=subprocess.run([sys.executable,'-I','-S','-B',str(SCRIPT.with_name('migration_preflight.py')),
                              '--request',str(req),'--env-file',str(env)],capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertNotIn('never_emit_this_value',p.stdout+p.stderr)
            self.assertTrue(json.loads(p.stdout)['parity_ready'])

    def test_preflight_profiles_are_explicit_and_bound_to_each_observed_origin(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            if sys.platform == 'darwin':
                (folder / 'Library/Application Support').mkdir(mode=0o700, parents=True)
            env = {k: v for k, v in os.environ.items() if k.upper() in ('WINDIR', 'SYSTEMROOT', 'PATH')}
            env.update(HOME=str(folder), LOCALAPPDATA=str(folder), USERPROFILE=str(folder),
                       SIGMA_CLIENT_SECRET='ambient', OMNI_API_TOKEN='ambient')
            req = folder / 'request.json'
            selected = dict(CONFIG, credential_names=['SIGMA_CLIENT_ID', 'SIGMA_CLIENT_SECRET', 'OMNI_API_TOKEN'])
            for provider, role in [('sigma', 'source'), ('omni', 'target')]:
                origin = 'https://' + role + '.example.invalid'
                selected[role + '_origin'] = origin
                selected[role] = dict(CONFIG[role], origin=origin)
                subprocess.run([sys.executable, '-I', '-S', '-B', str(SCRIPT.with_name('api_setup.py')),
                                'prepare', '--environment', 'local', '--provider', provider, '--profile', 'shop', '--origin', origin],
                               capture_output=True, check=True, env=env)
            root = folder / 'Library/Application Support' if sys.platform == 'darwin' else folder
            root = root / '.omni-accelerator-credentials'
            command = [sys.executable, '-I', '-S', '-B', str(SCRIPT.with_name('migration_preflight.py')),
                       '--request', str(req), '--source-api-profile', 'sigma=shop', '--omni-api-profile', 'shop']

            def run(expected):
                write_utf8(req, json.dumps(selected))
                result = subprocess.run(command, env=env, capture_output=True)
                self.assertNotIn(b'private-example', result.stdout + result.stderr)
                self.assertEqual(result.returncode, expected, result.stderr)
                return result.stdout

            run(2)
            for path in root.glob('*-shop.env'):
                raw = path.read_bytes()
                for name in selected['credential_names']:
                    field = name.encode() + b'='
                    raw = raw.replace(field, field + b'private-example')
                path.write_bytes(raw)
            result = json.loads(run(0))
            self.assertFalse(result['missing_credentials'] or result['write_authorized'])
            selected['source_origin'] = 'https://another.example.invalid'
            run(2)
            selected['source']['origin'] = selected['source_origin']
            run(2)

    def test_scoped_looker_account_gets_only_configured_attributes(self):
        from unittest.mock import MagicMock
        host=MagicMock()
        host.authorize.return_value=True
        principal={'principal_ref':'reader', 'observed_user_id':'7','origin':'https://source.invalid'}
        replies=[(200,b'{"id":"7","group_ids":["3"]}'),
                 (200,b'[{"name":"region","user_attribute_id":"4","value":"N","value_is_hidden":false}]')]
        host.request.side_effect=replies
        self.assertEqual(P.looker_account(host,principal,{'region':'4'}),(['3'],{'region':'N'}))
        req=host.request.call_args.args
        self.assertEqual(req[:2],('source','GET'))
        self.assertIn('/users/7/attribute_values?',req[2])
        self.assertIn('user_attribute_ids=4',req[2])
        host.request.side_effect=[(200,b'{"id":"other","group_ids":[]}')]
        with self.assertRaisesRegex(ValueError,'authenticated_looker_account_changed'):
            P.looker_account(host,principal,{'region':'4'})
        host.authorize.return_value=False
        with self.assertRaisesRegex(ValueError,'qualified_account_read_required'):
            P.looker_account(host,principal,{'region':'4'})

    def test_signoff_import_and_scoping(self):
        data='Number,Kind,State,Class,Rank,Marker\r\n02,report,,A,2,Café\r\n02,look,yes,A,1,\r\n'
        conf=dict(columns=dict(asset_type='Kind',asset_id='Number',tier='Class',priority='Rank',migrated='State',marker='Marker'),
                  tiers=['A'],retire_markers=['Café'],live_topics=['activity'],
                  inventory=[dict(asset_type='report',asset_id='02',topics=['activity','requests'])])
        for encoding in ('utf-8-sig','utf-16','cp1252'):
            rows=T.scope(data.encode(encoding),conf)['assets']
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['asset_id'],'02')
            self.assertTrue(rows[0]['overlap_review'])
            self.assertEqual(rows[0]['uncovered_topics'],['requests'])
            self.assertEqual(rows[0]['disposition'],'review_retirement')
        with self.assertRaises(ValueError):
            T.positions(['Kind',' kind '],COLS)

    def test_graph_headers_and_rows_can_move_and_ids_repeat_by_kind(self):
        host=Graph()
        graph=T.GraphTable(host,TARGET)
        proposal=graph.prepare(REQUEST)
        host.rows.reverse()
        host.headers=['Kind','Number','Topic','Remarks']
        host.rows=[[r[2],r[0],r[3],r[1]] for r in host.rows]
        self.assertEqual(graph.apply(proposal)['status'],'verified')
        self.assertEqual(host.rows[0],['look','007','keep',''])
        self.assertEqual(host.rows[1],['report','007','activity','Reviewed'])
        self.assertEqual(graph.apply(proposal)['status'],'verified')
        self.assertEqual(len(host.writes),2)

    def test_unknown_write_reconciles_without_repeating_and_preimage_drift_stops(self):
        host=Graph()
        graph=T.GraphTable(host,TARGET)
        proposal=graph.prepare(REQUEST)
        host.interrupt=True
        self.assertEqual(graph.apply(proposal)['status'],'incomplete')
        host.interrupt=False
        self.assertEqual(graph.apply(proposal)['status'],'verified')
        self.assertEqual(len(host.writes),2)
        host.rows[0][1]='edited elsewhere'
        self.assertEqual(graph.apply(proposal)['status'],'incomplete')
        self.assertEqual(len(host.writes),2)
        host.deny=True
        with self.assertRaises(PermissionError):
            graph.apply(proposal)

    def test_reject_formulas_unknown_role_and_duplicates(self):
        graph=T.GraphTable(Graph(),TARGET)
        for val in ('=links(1)','  +CMD','@name'):
            with self.assertRaises(ValueError):
                graph.prepare({**REQUEST,'updates':[dict(asset_type='report',asset_id='007',fields={'notes':val})]})
        proposal=graph.prepare(REQUEST)
        proposal['changes'][1]['role']='url'
        with self.assertRaises(ValueError):
            graph.apply(proposal)
        self.assertEqual(graph.host.writes,[])
        with self.assertRaises(ValueError):
            T.table(['Kind','Number'],[['Report','1'],['report','1']],{'asset_type':'Kind','asset_id':'Number'})

    def test_release_tagging_recounts_coverage_and_requires_host_confirmation(self):
        host = Graph()
        graph = T.GraphTable(host, TARGET)
        target = dict(instance_url='https://example.invalid',model_id='m1',branch_id='b1')
        case = dict(case_id='q1', dashboard_id='d1',wave_id='w1', expected_sha256='a'*64,
                    query_sha256='b'*64,state_sha256='c'*64)
        portfolio = dict(wave_ids=['w1'],dashboard_ids=['d1'],cases=[case])
        wave = dict(schema_version=1,kind='omni_migration_wave',target=target,portfolio=portfolio,
                    wave_id='w1',action='merge')
        bind = dict(request_sha256=P.digest(wave),target=target,phase='merge')
        receipt = dict(schema_version=1,kind='omni_migration_wave_receipt',execution_mode='simulation',
                       request_sha256=P.digest(wave),steps=[],target=target,wave_id='w1',action='merge',
                       status='merged_verified',started_at='2025-01-01T00:00:00Z',finished_at='2025-01-01T01:00:00Z',
                       approvals=[dict(phase='merge',reference='fixture',binding_sha256=P.digest(bind))],
                       native_verified=False,external_authorization_conferred=False,
                       validation=dict(target={**target,'branch_id':None},status='passed',evidence_sha256='a'*64),
                       readback=dict(qualified=True,snapshot_sha256='b'*64),
                       regression=dict(portfolio_sha256=P.digest(portfolio),status='matched',
                                       cases=[dict(case_id='q1',dashboard_id='d1',wave_id='w1',attempts=1,
                                                   status='matched',evidence_sha256='d'*64)]))
        pins = dict(schema='tracker-wave-bindings.v1',target=TARGET,wave_sha256=P.digest(wave),
                    assets=[dict(asset_type='report',asset_id='007',dashboard_id='d1',case_ids=['q1'])])
        receipt['receipt_sha256']=P.digest(receipt)
        with self.assertRaisesRegex(ValueError,'verified_main_merge_required'):
            T.plan_after_merge(graph.snapshot(),REQUEST,wave,receipt,pins)
        # Exercise the trusted-host boundary with a synthetic fixture.
        del receipt['receipt_sha256']
        receipt['execution_mode']='qualified_host'
        receipt['receipt_sha256']=P.digest(receipt)
        proposal=T.plan_after_merge(graph.snapshot(),REQUEST,wave,receipt,pins)
        with self.assertRaisesRegex(ValueError,'operator_must_confirm'):
            graph.apply(proposal)
        self.assertEqual(host.writes,[])
        host.write_policy=lambda target: {'columns': COLS, 'release_roles':['topic']}
        generic=graph.prepare(REQUEST)
        with self.assertRaisesRegex(ValueError,'release_evidence_required'):
            graph.apply(generic)
        relabeled=copy.deepcopy(generic)
        relabeled['columns']['notes']='Topic'
        relabeled['changes']=[{**relabeled['changes'][1],'role':'notes'}]
        with self.assertRaisesRegex(ValueError,'operator_tracker_mapping'):
            graph.apply(relabeled)
        host.confirm_release=lambda target,pin,e: e['receipt_sha256']==receipt['receipt_sha256']
        self.assertEqual(graph.apply(proposal)['status'],'verified')
        pins['assets'][0]['asset_type']='look'
        with self.assertRaisesRegex(ValueError,'tracker_case_scope'):
            T.plan_after_merge(graph.snapshot(),REQUEST,wave,receipt,pins)

    def test_graph_transport_only_accepts_bound_routes_and_scoped_edit(self):
        from unittest.mock import MagicMock
        host = Graph()
        conn = MagicMock()
        reply = conn.getresponse.return_value
        reply.status = 200
        reply.read.return_value = b'{}'
        session = T.GraphSession('fixture-token','fixture-session',TARGET,host.authorized_edit,host.write_policy)
        session._connection = MagicMock(return_value=conn)
        sheet,table = T.graph_paths(TARGET)
        session.get(table+'/headerRowRange')
        session.get(sheet+"/range(address='A2:C2')")
        payload = {'values':[['reviewed']]}
        with self.assertRaises(ValueError):
            session.patch(sheet+"/range(address='B2')",payload)
        with session.authorized_edit(TARGET,'1'*64):
            session.patch(sheet+"/range(address='B2')",payload)
            with self.assertRaises(ValueError):
                session.patch(sheet+"/range(address='B2:C3')",payload)
        with self.assertRaises(ValueError):
            session.get('/v1.0/drives/other/items/file')
        self.assertEqual(conn.request.call_count,3)

    def test_model_git_absence_is_distinct_from_permission_failure(self):
        remote='https://git.example.invalid/organization/model'
        for rc,raw,expected in [(0,b'a'*40+b'\trefs/heads/trunk\n',True),(2,b'',False),(128,b'',None)]:
            result=subprocess.CompletedProcess([],rc,stdout=raw,stderr=b'')
            with patch.object(P.subprocess,'run',return_value=result):
                self.assertIs(P.model_git_probe(remote,'trunk')['base_branch_present'],expected)
        with self.assertRaises(ValueError):
            P.model_git_probe('https://secret@git.example.invalid/model','trunk')

    def test_clone_disables_every_remote(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(['git','init','--quiet',tmp],check=True)
            subprocess.run(['git','-C',tmp,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                            '-c','commit.gpgsign=false','-c','core.hooksPath=nul' if sys.platform=='win32' else 'core.hooksPath=/dev/null',
                            'commit','--allow-empty','--quiet','-m','fixture'],check=True)
            for remote in ('origin','mirror'):
                subprocess.run(['git','-C',tmp,'remote','add',remote,'https://example.invalid/repo'],check=True)
                with self.assertRaises(ValueError):
                    P.read_only_clone(tmp)
                subprocess.run(['git','-C',tmp,'remote','set-url','--push',remote,'disabled://push'],check=True)
            self.assertEqual(P.read_only_clone(tmp)['remote_count'],2)
            write_utf8(Path(tmp)/'changed.view.lkml', 'local-only')
            with self.assertRaisesRegex(ValueError,'differs_from_revision'):
                P.read_only_clone(tmp)


if __name__=='__main__':
    unittest.main()
