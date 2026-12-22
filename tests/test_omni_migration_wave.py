"""Synthetic, isolated wave qualification. Every native observation comes from a controlled host."""
from copy import deepcopy
import json
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import tempfile
from threading import Lock
import unittest
from unittest.mock import patch

_text = run_path(str(Path(__file__).with_name('text_fixtures.py')))
read_utf8, write_utf8 = _text['read_utf8'], _text['write_utf8']

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts'
sys.path.insert(0,str(SCRIPTS))
import omni_migration_wave as W


def example(action='build'):
    target = {'instance_url':'https://example.omni.test','model_id':'model','branch_id':'dev'}
    authored = {'base.view':'{"dimensions":{"id":{}}}','relationships':'[{"from":"a","to":"b"}]'}
    baseline = {**target,'branch_id':None,'revision':4,'authored':authored,'resolved':dict(authored),'schema':{}}
    changes = {'events.topic':'{"base_view":"base"}','base.view':'{"dimensions":{"id":{},"new":{}}}'}
    cases = [{'case_id':name,'wave_id':wave,'dashboard_id':doc,'query_sha256':W.digest(name),
              'state_sha256':W.digest('state'),'expected_sha256':W.digest('rows-'+name)}
             for name,wave,doc in [('one','previous','first'),('two','current','second')]]
    return {'schema_version':1,'kind':'omni_migration_wave','action':action,'wave_id':'current','target':target,
            'baseline':baseline,'changes':changes,'resolved_changes':dict(changes),'new_files':['events.topic'],
            'portfolio':{'wave_ids':['previous','current'],'dashboard_ids':['first','second'],'cases':cases}}


class Host:
    mode = 'simulation'

    def __init__(self,plan):
        self.plan = plan
        self.main = deepcopy(plan['baseline'])
        self.branch = {**deepcopy(self.main),'branch_id':plan['target']['branch_id']}
        self.intents = {}
        self.calls = []
        self.allowed = {'build','merge','maintenance','rollback','cleanup'}
        self.branches = {'dev':{'id':'dev','merged':True,'owner_wave_id':'current',
                         'creation_evidence_sha256':W.digest(1),'merge_evidence_sha256':W.digest(2)},
                         'other':{'id':'other','merged':False,'owner_wave_id':'previous'}}
        self.git_error = False
        self.invalid_after = False
        self.compare_counts = {}
        self.lock = Lock()
        self.extra_wave = False
        self.fail_first = False
        self.force_limit = False

    def authorize(self,phase,binding):
        if phase not in self.allowed:
            raise ValueError('wave.denied')
        return {'phase':phase,'binding_sha256':W.digest(binding),'reference':'approval/'+phase}

    def has_intent(self,token):
        return token in self.intents

    def read_snapshot(self,target,branch):
        return deepcopy(self.main if branch is None else self.branch)

    def perform_once(self,token,cmd):
        if token in self.intents:
            raise ValueError('wave.prior_intent')
        self.intents[token] = cmd
        op = cmd['operation']
        self.calls.append(cmd)
        if self.fail_first:
            raise OSError('unconfirmed')
        if op == 'delete_merged_branch':
            del self.branches[cmd['branch_id']]
        elif op == 'merge_branch':
            self.main = {**deepcopy(self.branch),'branch_id':None,'revision':self.main['revision']+1}
        else:
            dest = self.branch if op == 'branch_write' else self.main
            self.compare_digest(cmd,dest)
            dest['authored'][cmd['file']] = cmd['yaml']
            dest['resolved'][cmd['file']] = cmd['yaml']
            dest['revision'] += 1
        if self.git_error:
            raise OSError('error after write')

    @staticmethod
    def compare_digest(cmd,dest):
        if cmd['expected_snapshot_sha256'] != W.digest(dest):
            raise ValueError('wave.stale')

    def validate_model(self,target,branch):
        fail = self.invalid_after and self.main['authored'] == self.plan['changes']
        return {'target':{**target,'branch_id':branch},'status':'failed' if fail else 'passed','evidence_sha256':W.digest(fail)}

    def portfolio_inventory(self,target):
        p = deepcopy(self.plan['portfolio'])
        if self.extra_wave:
            p['dashboard_ids'].append('uncaptured')
        return {'target':{**target,'branch_id':None},'complete':True,'evidence_sha256':W.digest(p),'portfolio':p}

    def compare_main(self,target,case,model_revision):
        with self.lock:
            n = self.compare_counts.get(case['case_id'],0)
            self.compare_counts[case['case_id']] = n+1
        return {'target':target,'model_revision':model_revision,'case_sha256':W.digest(case),'actual_sha256':case['expected_sha256'],
                'evidence_sha256':W.digest('observation'),'http_status':429 if self.force_limit or n==0 else 200,
                'retry_after_seconds':0}

    def maintenance_dependencies(self,target,removals):
        return {'main_sha256':W.digest(self.main),'complete':True,'evidence_sha256':W.digest('dependencies'),
                'removals_sha256':W.digest(removals),'edges_sha256':W.digest(self.plan['use_before_definition'])}

    def branch_inventory(self,target):
        return {'target':{**target,'branch_id':None},'complete':True,'evidence_sha256':W.digest(self.branches),
                'branches':list(deepcopy(self.branches).values())}


class WaveTests(unittest.TestCase):
    def test_branch_only_additions_and_prior_wave_merge_under_uncertain_response(self):
        p = example()
        h = Host(p)
        h.git_error = True
        built = W.execute(p,h)
        self.assertEqual(built['status'],'branch_verified',built)
        self.assertEqual([(c['operation'],c['branch_id']) for c in h.calls],[('branch_write','dev')]*2)
        self.assertEqual(h.main,p['baseline'])
        self.assertEqual(W.execute(p,h)['status'],'branch_verified')
        self.assertEqual(len(h.calls),2)
        merge = {**p,'action':'merge'}
        value = W.execute(merge,h,sleep=lambda t:None)
        self.assertEqual(value['status'],'merged_verified',value)
        self.assertEqual(h.compare_counts,{'one':2,'two':2})
        self.assertEqual(W.verify_receipt(value,merge)['execution_mode'],'simulation')
        self.assertEqual(W.execute(merge,h)['status'],'merged_verified')
        self.assertEqual(len(h.calls),3)

    def test_drift_collision_unowned_addition_loss_and_new_file_misclassification(self):
        p = example()
        h = Host(p)
        h.branch['authored'].update({'events.topic':p['changes']['events.topic']})
        h.branch['resolved'].update({'events.topic':p['changes']['events.topic']})
        self.assertEqual(W.execute(p,h)['finding'],'wave.new_file_already_on_branch')
        h = Host(p)
        h.main['revision'] += 1
        for action in ('build','merge'):
            self.assertEqual(W.execute({**p,'action':action},h)['finding'],'wave.main_changed_since_baseline')
        self.assertFalse(h.calls)
        for raw in ['{"dimensions":{}}','{"dimensions":{"id":true}}']:
            with self.assertRaisesRegex(ValueError,'existing_content_removed'):
                W.prepare({**p,'changes':{**p['changes'],'base.view':raw}})
        with self.assertRaisesRegex(ValueError,'new_file_collision'):
            W.prepare({**p,'new_files':[]})

    def test_order_is_ignored_only_for_root_relationships(self):
        rows = [{'a':1},{'b':2}]
        self.assertTrue(W.additions(rows,[rows[1],rows[0],{}],'relationships'))
        self.assertFalse(W.additions(rows,list(reversed(rows)),'ordinary.view'))
        self.assertFalse(W.additions([{'a':True}],[{'a':1}],'relationships'))
        self.assertFalse(W.additions({'key':[1,2]},{'key':[2,1]},'relationships'))
        with self.assertRaisesRegex(ValueError,'duplicate_key'):
            W.parse_document('{"a":true,"a":1}')
        with self.assertRaisesRegex(ValueError,'approved_yaml_parser'):
            W.parse_document('a: true')

    def test_readback_strict_type_and_confirmed_normalizations(self):
        p = example()
        p['baseline']['schema']['base.view'] = '{"dimensions":{"id":{"type":"string"}}}'
        p['changes']['base.view'] = '{"dimensions":{"id":{"type":"string","ignored":false},"new":{}}}'
        p['resolved_changes'] = dict(p['changes'])
        W.prepare(p)
        observed = deepcopy(p['baseline'])
        observed['authored'].update(p['changes'])
        observed['resolved'].update(p['resolved_changes'])
        observed['authored']['base.view'] = '{"dimensions":{"id":{},"new":{}}}'
        diff = W.diff_readback(p,observed)
        self.assertTrue(diff['qualified'])
        self.assertEqual(diff['differences'][0]['codes'],['ignored_false_omitted','inherited_value'])
        observed['resolved']['base.view'] = '{"dimensions":{"id":{"type":"string","ignored":0},"new":{}}}'
        self.assertFalse(W.diff_readback(p,observed)['qualified'])
        observed['resolved'].update(p['resolved_changes'])
        observed['schema']['extra'] = '{}'
        self.assertFalse(W.diff_readback(p,observed)['qualified'])

    def test_unconfirmed_build_no_repeat_and_non_scoped_merge(self):
        p = example()
        h = Host(p)
        h.fail_first = True
        self.assertEqual(W.execute(p,h)['finding'],'wave.write_outcome_unconfirmed')
        self.assertEqual(W.execute(p,h)['status'],'blocked')
        self.assertEqual(len(h.calls),1)
        h = Host(p)
        h.extra_wave=True
        self.assertEqual(W.execute({**p,'action':'merge'},h)['status'],'blocked')
        self.assertFalse(h.calls)

    def test_regression_cap_provenance_and_modified_receipt(self):
        p = example('regress')
        h = Host(p)
        h.force_limit = True
        receipt = W.execute(p,h,sleep=lambda _:None)
        self.assertEqual(receipt['status'],'regression_pending')
        self.assertEqual(h.compare_counts,{'one':3,'two':3})
        receipt['regression']['summary']={'matched':100}
        receipt['receipt_sha256']=W.digest({k:v for k,v in receipt.items() if k != 'receipt_sha256'})
        checked=W.verify_receipt(receipt,p)
        self.assertEqual(checked['observed_status'],'regression_pending')
        self.assertEqual(checked['case_denominator'],2)
        self.assertEqual(checked['case_status_counts']['rate_limited'],2)
        self.assertEqual(checked['case_status_counts']['matched'],0)
        changed=deepcopy(receipt)
        changed['status']='regression_verified'
        changed['receipt_sha256']=W.digest({k:v for k,v in changed.items() if k != 'receipt_sha256'})
        with self.assertRaisesRegex(ValueError,'receipt_regression'):
            W.verify_receipt(changed,p)
        with self.assertRaisesRegex(ValueError,'receipt_binding'):
            W.verify_receipt(receipt,{**p,'wave_id':'previous'})

    def test_portfolio_caps_actual_executor_and_rejects_old_main_revision(self):
        p=example('regress')
        case=p['portfolio']['cases'][1]
        p['portfolio']['cases'].extend({**case,'case_id':'extra-'+str(i)} for i in range(6))
        h=Host(p)
        compare=h.compare_main
        def stale(target,case,revision):
            return {**compare(target,case,revision),'model_revision':'older'}
        h.compare_main=stale
        with patch.object(W,'ThreadPoolExecutor',wraps=W.ThreadPoolExecutor) as pool:
            result=W.execute(p,h,sleep=lambda _:None)
        pool.assert_called_once_with(max_workers=4)
        self.assertEqual(result['status'],'regression_pending',result)
        self.assertEqual(W.verify_receipt(result,p)['case_status_counts']['unverified'],8)
        for branch in ('main','published',''):
            with self.assertRaisesRegex(ValueError,'wave.target'):
                W.prepare({**p,'target':{**p['target'],'branch_id':branch}})

    def test_maintenance_removes_uses_first_and_restores_exact_sources_in_reverse(self):
        p=example('maintenance')
        files={'z.topic':'{"use":"a.key","other":true}','a.view':'{"key":42,"other":true}'}
        p['baseline'].update(authored=dict(files),resolved=dict(files))
        p.update(changes={k:'{"other":true}' for k in files},resolved_changes={k:'{"other":true}' for k in files},
                 new_files=[],removals=[{'id':'use','file':'z.topic','key_path':['use']},
                                        {'id':'definition','file':'a.view','key_path':['key']}],
                 use_before_definition=[['use','definition']])
        self.assertEqual(W.prepare(p)['ordered_files'],['z.topic','a.view'])
        h=Host(p)
        h.allowed.remove('rollback')
        self.assertEqual(W.execute(p,h)['status'],'blocked')
        self.assertFalse(h.calls)
        h.allowed.add('rollback')
        h.invalid_after=True
        value = W.execute(p,h)
        self.assertEqual(value['status'],'rolled_back',value)
        self.assertEqual(h.main['authored'],files)
        self.assertEqual([c['file'] for c in h.calls],['z.topic','a.view','a.view','z.topic'])
        self.assertEqual(W.verify_receipt(value,p)['observed_status'],'rolled_back')
        with self.assertRaisesRegex(ValueError,'maintenance_unselected_change'):
            W.prepare({**p,'changes':{**p['changes'],'z.topic':'{}'}})

    def test_cleanup_is_one_owned_merged_branch_only(self):
        p=example('cleanup')
        h=Host(p)
        h.allowed.remove('cleanup')
        self.assertEqual(W.execute(p,h)['cleanup_offer'],'dev')
        self.assertFalse(h.calls)
        h.allowed.add('cleanup')
        h.branches['dev']['merged']=False
        self.assertEqual(W.execute(p,h)['status'],'blocked')
        h.branches['dev']['merged']=True
        r=W.execute(p,h)
        self.assertEqual(r['status'],'cleanup_verified',r)
        self.assertEqual(r['unowned_branches'],['other'])
        self.assertEqual(list(h.branches),['other'])

    def test_offline_native_cli(self):
        p=example()
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve()
            candidate=root/'candidate'
            candidate.mkdir()
            request=candidate/'request.json'
            write_utf8(request, json.dumps(p))
            out=root/'receipt.json'
            cmd=[sys.executable,'-I','-S','-B',str(SCRIPTS/'omni_native.py'),'wave-plan','--candidate-root',str(candidate),
                 '--request',str(request),'--output',str(out)]
            result=subprocess.run(cmd,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,(result.stdout,result.stderr))
            self.assertFalse(json.loads(read_utf8(out))['authorization_granted'])
            h=Host(p)
            receipt=W.execute(p,h)
            write_utf8(request, json.dumps({'plan':p,'receipt':receipt}))
            cmd[5]='wave-assess'
            cmd[-1]=str(root/'checked.json')
            result=subprocess.run(cmd,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,(result.stdout,result.stderr))
            self.assertEqual(json.loads(read_utf8(Path(cmd[-1])))['observed_status'],'branch_verified')


if __name__ == '__main__':
    unittest.main()
