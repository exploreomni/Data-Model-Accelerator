"""Read-only synthetic Looker wave inventory, sampling and freshness checks."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from time import monotonic
import unittest
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_looker_wave_host as H
import test_looker_regression as F
from looker_wave_index import LookerWaveIndex
from omni_wave_receipt import checked_looker_report, digest, looker_selection


def portfolio(n):
    plan, data = H.setup({'sql':'id + 0'})
    cases = plan['portfolio']['cases']
    for i in range(2, n):
        key = 'doc'+str(i)
        case = dict(cases[-1], dashboard_id=key, case_id=key)
        cases.append(case)
        plan['portfolio']['dashboard_ids'].append(key)
        data['requests'][key] = dict(deepcopy(data['requests']['two']), case_sha256=digest(case))
        data['prior'][key] = digest(key)
    plan['looker_regression'] = F.scope(plan['portfolio'])
    for c in cases[2:]:
        plan['looker_regression']['bindings'][c['case_id']].update(topics=['other'], views=['other'], fields=['other.id'])
    data.update(portfolio=deepcopy(plan['portfolio']), bindings=deepcopy(plan['looker_regression']['bindings']))
    return plan, data


class Manifest(H.Operator):
    def __init__(self, plan):
        super().__init__(plan)
        self.wave_index = LookerWaveIndex()
        self.docs = [dict(document_id='omni-'+doc, dashboard_id=doc, updatedAt='2026-01-01T00:00:00Z',
                          workbook_revision=1, version_sha256=digest(doc)) for doc in plan['portfolio']['dashboard_ids']]
        self.subject = 'viewer'
        self.reads = []
        self.pages = 0
        self.count = len(self.docs)
        self.edit = lambda page: None
        self.bindings = {}
        for c in plan['portfolio']['cases']:
            key = c['case_id']
            self.bindings.setdefault(c['dashboard_id'], {})[key] = deepcopy(plan['looker_regression']['bindings'][key])

    def manifest_page(self, target, wave, pin, cursor):
        self.pages += 1
        start = int(cursor or 0)
        end = start + 50
        page = dict(target=target, wave_id=wave, inputs_sha256=pin, identity_sha256=digest(self.subject),
                    population_sha256=digest('migration'), snapshot_sha256=digest(self.docs), cursor=cursor,
                    next_cursor=str(end) if end < len(self.docs) else None, revision=4, total=self.count,
                    documents=deepcopy(self.docs[start:end]), complete=end >= len(self.docs))
        self.edit(page)
        return page

    def document_bindings(self, target, doc):
        self.reads.append(doc['dashboard_id'])
        return dict(target=target, document=doc, bindings=deepcopy(self.bindings[doc['dashboard_id']]),
                    workbook_names=[], evidence_sha256=digest(doc))


class Index(unittest.TestCase):
    def test_scoped_folder_reads_real_client_routes_and_refuses_partial_metadata(self):
        p,data = portfolio(3)
        op = Manifest(p)
        mapping = {doc['document_id']:dict(dashboard_id=doc['dashboard_id'],
                   workbook_revision=doc['workbook_revision'], version_sha256=doc['version_sha256'])
                   for doc in op.docs}
        op.manifest_scope = lambda target,wave,pin: dict(target=target, wave_id=wave, inputs_sha256=pin,
            revision=4,folder_id='folder',mapping=mapping,identity_sha256=digest('scope'),
            population_sha256=digest('roster'))
        transport = op.transport
        pages = []
        folder = 'folder'
        def send(req, timeout):
            url = urlsplit(req.full_url)
            if url.path != '/api/v1/documents':
                return transport(req,timeout)
            self.assertEqual(req.get_method(),'GET')
            self.assertFalse(req.has_header('Authorization'))
            params = parse_qs(url.query)
            self.assertEqual(params['folderId'],['folder'])
            self.assertEqual(params['pageSize'],['100'])
            first = 'cursor' not in params
            if not first:
                self.assertEqual(params['cursor'],['x/+=='])
            pages.append(first)
            result = dict(pageInfo=dict(hasNextPage=first,nextCursor='x/+==' if first else None,totalRecords=3),
                          records=[dict(identifier=doc['document_id'],connectionId='conn',folder=dict(id=folder),
                                        deleted=False,hasDashboard=True,updatedAt=doc['updatedAt'],name='PRIVATE')
                                   for doc in (op.docs[:2] if first else op.docs[2:])])
            return 200,'application/json',json.dumps(result).encode()
        op.transport = send
        r = H.run(p,data,op)
        self.assertEqual(r['status'],'regression_verified',r.get('finding'))
        self.assertEqual(pages,[True,False]*2)
        self.assertNotIn('PRIVATE',json.dumps(r))
        self.assertEqual(len(op.reads),3)
        op.reads.clear()
        mapping['omni-first']['workbook_revision'] += 1
        self.assertEqual(H.run(p,data,op)['status'],'regression_verified')
        self.assertEqual(op.reads,['first'])
        folder = 'wrong'
        self.assertEqual(H.run(p,data,op)['status'],'blocked')
        before = len(pages)
        op.grant = lambda operation, b: {} if operation=='list_wave_documents' else H.Operator.grant(operation,b)
        self.assertEqual(H.run(p,data,op)['status'],'blocked')
        self.assertEqual(len(pages),before)

    def test_warm_wave_reuses_283_document_bindings_and_recomputes_candidates(self):
        p, data = portfolio(283)
        op = Manifest(p)
        del op.wave_index  # No caller-provided cache on the first assessment.
        for n, sql in enumerate(('id + 0','id + 1')):
            p['changes'] = p['resolved_changes'] = {'base.view':json.dumps({'dimensions':{'id':{'sql':sql}}})}
            start = monotonic()
            report = H.run(p, data, op)
            elapsed = monotonic() - start
            self.assertEqual(report['status'], 'regression_verified', report.get('finding'))
            self.assertEqual(list(report['regression']['candidates']), ['one'])
            stats = [s['index'] for s in report['steps'] if s['event']=='portfolio_bound']
            self.assertEqual([row['list_pages'] for row in stats],[6,6])
            self.assertEqual([row['document_reads'] for row in stats],[283 if not n else 0,0])
            self.assertEqual([row['index_hits'] for row in stats],[0 if not n else 283,283])
            self.assertEqual(len(op.reads),283)
            self.assertLess(elapsed,30)
            print('warm' if n else 'cold', 'synthetic 283', round(elapsed,3), 'seconds', stats)
        self.assertNotIn('principal_ref', repr(vars(op.wave_index)))
        self.assertNotIn('SELECT', repr(vars(op.wave_index)))
        # A new model dependency must change the selection without touching the bindings.
        p['changes'] = p['resolved_changes'] = {'sales.topic':'{"base_view":"base","joins":{},"default_filters":{}}'}
        self.assertEqual(list(H.run(p,data,op)['regression']['candidates']),['one'])
        p['changes'] = p['resolved_changes'] = {'base.view':'{"dimensions":{"id":{},"unused":{"hidden":true}}}'}
        self.assertEqual(H.run(p,data,op)['regression']['candidates'], {})
        self.assertEqual(len(op.reads),283)

    def test_equal_timestamps_revisions_permissions_and_removal(self):
        p,data = portfolio(3)
        op = Manifest(p)
        def run():
            return H.run(p,data,op)['status']
        self.assertEqual(run(),'regression_verified')
        op.reads.clear()
        op.docs[0]['workbook_revision'] += 1
        op.docs[1]['version_sha256'] = digest('other')
        self.assertEqual(run(),'regression_verified')
        self.assertEqual(op.reads,['first','second'])
        op.docs[1]['updatedAt'] = '2026-02-01T00:00:00Z'
        op.reads.clear()
        self.assertEqual(run(),'regression_verified')
        self.assertEqual(op.reads,['second'])
        op.subject = 'changed'
        op.reads.clear()
        self.assertEqual(run(),'regression_verified')
        self.assertEqual(len(op.reads),3)
        op.docs.pop()
        op.count -= 1
        self.assertEqual(run(),'blocked')
        self.assertFalse(op.wave_index._entries)

    def test_reject_partial_duplicate_inconsistent_and_changed_after_planning(self):
        p,data = portfolio(51)
        for mutate in (dict(complete=True),dict(next_cursor=None),dict(total=52),dict(snapshot_sha256=digest('other')),
                       dict(documents=[]),dict(next_cursor='50')):
            op = Manifest(p)
            op.edit = lambda page: page.update(mutate) if page['cursor'] is None else None
            if mutate == {'next_cursor':'50'}:
                op.edit = lambda page: page.update(next_cursor='50',complete=False)
            self.assertEqual(H.run(p,data,op)['status'],'blocked',mutate)
            self.assertFalse(op.queries)
        op = Manifest(p)
        op.docs[-1] = dict(op.docs[0])
        self.assertEqual(H.run(p,data,op)['status'],'blocked')
        op = Manifest(p)
        op.bindings['first']['one']['fields'] = ['wrong.field']
        self.assertEqual(H.run(p,data,op)['status'],'blocked')
        op = Manifest(p)
        def drift(page):
            if op.queries and not page['cursor']:
                page['documents'][0]['workbook_revision'] += 1
        op.edit = drift
        self.assertEqual(H.run(p,data,op)['finding'],'wave.looker_inventory_changed')

    def test_failed_refresh_revokes_previous_generation_until_verified(self):
        plan, data = portfolio(3)
        op = Manifest(plan)
        impact = dict(global_impact=False, additions_only=False, fields=[], topics=[],
                      views=['base'], relationships=[], routes=[])
        self.assertEqual(H.run(plan, data, op)['status'], 'regression_verified')
        generation = op.wave_index._generation
        self.assertEqual(op.wave_index.lookup(generation, impact), {'one'})
        op.reads.clear()
        op.edit = lambda page: page.update(complete=False)
        self.assertEqual(H.run(plan, data, op)['status'], 'blocked')
        with self.assertRaisesRegex(ValueError, 'manifest_generation_changed'):
            op.wave_index.lookup(generation, impact)
        op.edit = lambda page: None
        self.assertEqual(H.run(plan, data, op)['status'], 'regression_verified')
        self.assertEqual(op.wave_index.lookup(op.wave_index._generation, impact), {'one'})
        self.assertEqual(op.reads, [])

    def test_cache_cannot_authorize_a_false_exclusion_or_expand_a_label(self):
        p,data = portfolio(3)
        op = Manifest(p)
        self.assertEqual(H.run(p,data,op)['status'],'regression_verified')
        op.wave_index._reverse.clear()
        self.assertEqual(H.run(p,data,op)['finding'],'wave.looker_index_disagreement')
        p,data = H.setup({'label':'label'})
        op = Manifest(p)
        self.assertEqual(H.run(p,data,op)['status'],'regression_verified')
        self.assertEqual((op.reads,op.queries),([],[]))
        self.assertEqual(op.pages,2)


class Sampling(unittest.TestCase):
    def test_joined_view_alias_inheritance_and_zero_eligible(self):
        p = F.example(8)
        views = {'account.view':{'name':'acct','dimensions':{'id':{}}},
                 'child.view':{'extends':'acct'}, 'derived.topic':{'base_view':'child','joins':{}},
                 'joined.topic':{'base_view':'root','joins':{'via':{'acct':{}}}},
                 'extended.topic':{'extends':'joined','base_view':'root','joins':{}},
                 'implicit.topic':{'base_view':'via'},
                 'untouched.topic':{'base_view':'root','joins':{}},
                 'relationships':[{'from':'via','to':'acct'}]}
        for layer in ('authored','resolved'):
            p['baseline'][layer].update({k:json.dumps(v) for k,v in views.items()})
        views['account.view']['dimensions']['new'] = {'hidden':True}
        p.update(new_files=[],changes={'account.view':json.dumps(views['account.view'])})
        p['resolved_changes'] = p['changes'].copy()
        b = p['looker_regression']['bindings']
        for i, key in enumerate(b):
            b[key]['topics'] = ['joined' if i < 6 else 'derived']
        b['prior1']['tile_id'] = b['one']['tile_id']
        b['prior0']['topics'].append('derived')
        impact = F.W.prepare(p)['looker_selection']['impact']
        self.assertEqual(impact['sample_topics'], ['derived','extended','implicit','joined'])
        selected = looker_selection(p,impact)
        self.assertEqual(selected['topic_samples']['joined'],dict(eligible=5,sampled=3,reason='sampled'))
        self.assertEqual(selected['topic_samples']['derived']['sampled'],3)
        self.assertEqual(selected['topic_samples']['implicit']['reason'],'no_existing_tiles')
        self.assertTrue({'one','prior1'} <= set(selected['samples']))
        self.assertEqual(len(selected['samples']),6)
        p['portfolio']['cases'].reverse()
        self.assertEqual(selected,looker_selection(p,impact))
        p['looker_regression']['sample_size'] = 0
        selected = looker_selection(p,impact)
        self.assertFalse(selected['samples'])
        self.assertEqual(selected['topic_samples']['joined']['reason'],'disabled')

    def test_view_addition_replays_without_new_tiles_and_changed_sample_holds(self):
        p,data = H.setup({})
        p['changes'] = p['resolved_changes'] = {'base.view':'{"dimensions":{"id":{},"new":{"hidden":true}}}'}
        op = H.Operator(p)
        r = H.run(p,data,op)['regression']
        self.assertEqual((r['samples'],r['plan_calls'],r['data_calls']),(['one'],2,0))
        r['topic_samples']['sales']['sampled'] = 0
        with self.assertRaisesRegex(ValueError,'looker_selection_changed'):
            checked_looker_report(r,p)
        op.branch_sql = 'SELECT different FROM base'
        r = H.run(p,data,op)
        self.assertEqual(r['status'],'blocked')
        self.assertEqual(r['regression']['data_calls'],0)
        for query in op.queries:
            self.assertTrue(query[1]['planOnly'])
        # A legacy receipt remains replayable with its own sampling rule.
        old = dict(r['regression']['impact'])
        old.pop('sample_topics')
        self.assertEqual(looker_selection(p,old)['samples'],[])
