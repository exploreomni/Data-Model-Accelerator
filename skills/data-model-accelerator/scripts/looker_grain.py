"""Compile bounded grain probes. A caller-owned, independently authorized port may run them."""
import csv
import hashlib
import io
import json
import re
from urllib.parse import quote

from migration_preflight import digest, require

KIND = 'looker_grain_evidence'
NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,126}\Z')
SHA = re.compile(r'[a-f0-9]{64}\Z')


def names(value, *, max_count):
    require(isinstance(value, list) and 1 <= len(value) <= max_count and
            all(isinstance(s, str) and NAME.fullmatch(s) for s in value), 'invalid_sql_identifier')
    return value


def prepare(spec, preflight):
    """Only non-null/duplicate checks or an explicit cross-product count, under bounded identifiers."""
    require(preflight.get('schema') == 'migration-preflight.v1' and preflight.get('parity_ready') is True
            and not preflight.get('findings') and preflight.get('principals', {}).get('source', {}).get('principal_ref'),
            'current_source_identity_and_scope_required')
    return _plan(spec, digest(preflight), preflight['principals']['source']['principal_ref'])


def _plan(spec, preflight_sha256, principal_ref):
    require(SHA.fullmatch(str(preflight_sha256)) and isinstance(principal_ref,str)
            and principal_ref.strip() and len(principal_ref) <= 1024, 'invalid_grain_scope')
    require(set(spec) == {'model','relation','kind','keys','cross_relation','design_sha256','expected'}
            and isinstance(spec['model'], str) and NAME.fullmatch(spec['model'])
            and SHA.fullmatch(str(spec['design_sha256'])), 'invalid_grain_request')
    # Use only reviewed unquoted identifiers; preserve source case and dialect folding.
    relation = '.'.join(names(spec['relation'], max_count=3))
    expected = spec['expected']
    if spec['kind'] == 'unique_key':
        keys = names(spec['keys'], max_count=16)
        require(len(set(keys)) == len(keys) and spec['cross_relation'] is None, 'invalid_key_probe')
        joined = ', '.join(keys)
        nulls = ' OR '.join(k + ' IS NULL' for k in keys)
        sql = ('SELECT COALESCE(SUM(n),0) AS row_count, COALESCE(SUM(CASE WHEN n > 1 THEN n - 1 ELSE 0 END),0) '
               'AS duplicate_rows, COALESCE(SUM(CASE WHEN ' + nulls + ' THEN n ELSE 0 END),0) AS null_rows '
               'FROM (SELECT ' + joined + ', COUNT(*) AS n FROM ' + relation + ' GROUP BY ' + joined + ') dma_groups')
        require(all(k.casefold() != 'n' for k in keys), 'reserved_group_alias')
        metrics = ['row_count','duplicate_rows','null_rows']
    elif spec['kind'] == 'join_fanout':
        keys = spec['keys']
        require(isinstance(keys,dict) and set(keys) == {'left','right'}, 'join_keys_required')
        left_keys, right_keys = names(keys['left'],max_count=16),names(keys['right'],max_count=16)
        require(len(left_keys) == len(right_keys), 'join_key_arity')
        right = '.'.join(names(spec['cross_relation'], max_count=3))
        on = ' AND '.join('l.'+a+' = r.'+b for a,b in zip(left_keys,right_keys))
        sql = ('SELECT a.n AS left_rows, b.n AS joined_rows, b.n-a.n AS extra_rows FROM '
               '(SELECT COUNT(*) AS n FROM '+relation+') a CROSS JOIN (SELECT COUNT(*) AS n FROM '
               +relation+' l LEFT JOIN '+right+' r ON '+on+') b')
        metrics = ['left_rows','joined_rows','extra_rows']
    else:
        require(spec['kind'] == 'cross_join' and spec['keys'] == [], 'unsupported_grain_probe')
        right = '.'.join(names(spec['cross_relation'], max_count=3))
        # Compute the exact unconditional join cardinality from counts. Avoid materializing N*M rows.
        sql = ('SELECT a.n AS left_rows, b.n AS right_rows, a.n*b.n AS cross_rows FROM '
               '(SELECT COUNT(*) AS n FROM ' + relation + ') a CROSS JOIN (SELECT COUNT(*) AS n FROM ' + right + ') b')
        metrics = ['left_rows','right_rows','cross_rows']
    require(isinstance(expected, dict) and expected and set(expected) <= set(metrics)
            and all(type(v) is int and v >= 0 for v in expected.values()), 'explicit_expected_counts_required')
    return {'schema':'looker-grain-plan.v1','spec':dict(spec),'preflight_sha256':preflight_sha256,
            'principal_ref':principal_ref, 'model':spec['model'],
            'metrics':metrics,'sql':sql,'sql_sha256':hashlib.sha256(sql.encode()).hexdigest()}


def _counts(raw, metrics):
    require(len(raw) <= 8192, 'oversized_grain_capture')
    rows = list(csv.reader(io.StringIO(raw.decode('utf-8-sig'))))
    require(len(rows) == 2 and [x.lower() for x in rows[0]] == metrics
            and len(rows[1]) == len(metrics) and all(re.fullmatch(r'\d{1,32}', x, re.ASCII) for x in rows[1]),
            'unexpected_grain_result')
    return dict(zip(metrics, map(int, rows[1])))


def run(spec, preflight, host):
    plan = prepare(spec, preflight)
    auth = {'operation':'looker_grain_select','model':plan['model'],'sql_sha256':plan['sql_sha256'],
            'preflight_sha256':plan['preflight_sha256'],'observed_user_id':plan['principal_ref'],
            'design_sha256':spec['design_sha256'],'relations':[spec['relation']] + ([spec['cross_relation']] if spec['cross_relation'] else []),
            'requires':'source_connection_enforces_reviewed_scope_on_these_relations'}
    require(host.authorize(dict(auth)) is True, 'qualified_read_only_source_runner_required')
    status, raw = host.request('source','POST','/api/4.0/sql_queries',
                               {'model_name':plan['model'],'sql':plan['sql']})
    require(status in (200,201) and type(raw) is bytes and len(raw) <= 1024*1024, 'grain_create_failed')
    slug = json.loads(raw).get('slug')
    require(isinstance(slug,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,256}',slug), 'grain_slug_required')
    status, raw = host.request('source','POST','/api/4.0/sql_queries/' + quote(slug, safe='') + '/run/csv',None)
    require(status == 200 and type(raw) is bytes and len(raw) <= 8192, 'grain_run_failed')
    counts = _counts(raw, plan['metrics'])
    result_hash = hashlib.sha256(raw).hexdigest()
    observation = host.observe('source', dict(auth), {'sha256':result_hash, 'bytes':len(raw)})
    require(isinstance(observation, dict) and observation.get('principal_ref') == auth['observed_user_id']
            and observation.get('result_sha256') == result_hash and observation.get('evidence_ref')
            and observation.get('preflight_sha256') == plan['preflight_sha256']
            and observation.get('sql_sha256') == plan['sql_sha256'],
            'independent_grain_observation_required')
    require(observation.get('evidence_mode') in ('synthetic_fixture','live_tenant','manual_transfer'),
            'grain_evidence_mode_required')
    return {'kind':KIND,'schema_version':1,'spec':spec,'preflight_sha256':plan['preflight_sha256'],
            'principal_ref':plan['principal_ref'],'plan_sha256':digest(plan),
            'sql_sha256':plan['sql_sha256'],'evidence_mode':observation.get('evidence_mode'),
            'observation':observation,'result_csv':raw.decode('utf-8'),'result_sha256':result_hash,'counts':counts,
            'matches_expectation':all(counts[k] == v for k,v in spec['expected'].items())}


def inspect(packet, design_sha256):
    require(packet.get('kind') == KIND and packet.get('schema_version') == 1, 'grain_receipt_required')
    plan = _plan(packet['spec'],packet['preflight_sha256'],packet['principal_ref'])
    require(plan['spec']['design_sha256'] == design_sha256 and digest(plan) == packet['plan_sha256']
            and plan['sql_sha256'] == packet['sql_sha256'], 'stale_grain_receipt')
    require(isinstance(packet['result_csv'], str) and len(packet['result_csv']) <= 8192, 'oversized_grain_capture')
    raw = packet['result_csv'].encode('utf-8')
    require(hashlib.sha256(raw).hexdigest() == packet['result_sha256'] and
            packet['observation'].get('result_sha256') == packet['result_sha256']
            and packet['observation'].get('principal_ref') == plan['principal_ref']
            and packet['observation'].get('preflight_sha256') == plan['preflight_sha256']
            and packet['observation'].get('sql_sha256') == plan['sql_sha256']
            and packet['observation'].get('evidence_ref') and packet['evidence_mode'] in
            ('synthetic_fixture','live_tenant','manual_transfer') and
            packet['evidence_mode'] == packet['observation'].get('evidence_mode'), 'invalid_grain_observation')
    counts = _counts(raw, plan['metrics'])
    matched = all(counts[k] == v for k,v in plan['spec']['expected'].items())
    require(digest(packet['counts']) == digest(counts) and packet['matches_expectation'] is matched,
            'grain_metric_or_expectation_mismatch')
    return {'design_sha256':design_sha256,'plan_sha256':digest(plan),'matches_expectation':matched,
            'source_scope':plan['preflight_sha256'],'evidence_mode':packet['evidence_mode'],
            'qualification':'Recorded source observation for this grain only. No target parity or release approval.'}
