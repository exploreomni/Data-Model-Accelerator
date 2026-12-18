"""Compare pinned Lightdash and normalized Omni snapshots. Proposal only, no target client."""
from collections import defaultdict
from copy import deepcopy
import importlib.util
from pathlib import Path
import re
import sys
from urllib.parse import quote

# The operator can load this file directly with isolated Python, without installing DMA.
_scripts = Path(__file__).resolve().parent
sys.path.insert(0, str(_scripts))
try:
    from source_adapters import lightdash as source
finally:
    sys.path.pop(0)
if Path(source.__file__).resolve() != _scripts / 'source_adapters/lightdash.py':
    raise ImportError('lightdash.adapter_checkout_mismatch')

_spec = importlib.util.spec_from_file_location('lightdash_evidence', _scripts / 'lightdash_evidence.py')
evidence = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(evidence)

digest = source.digest
text = source.text


def _pin(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None


def _require(condition, code):
    if not condition:
        raise ValueError('lightdash.' + code)


def _asset(row):
    _require(type(row) is dict and row.get('asset_type') in ('dashboard', 'chart')
             and text(row.get('asset_id')), 'invalid_asset')
    return row['asset_type'] + ':' + row['asset_id']


def _scope(inventory, wave, semantic, target):
    for value in (inventory, wave, semantic, target):
        _require(type(value) is dict, 'invalid_input')
        source.checked(value)
    _require(inventory.get('schema') == 'lightdash-inventory.v1' and inventory.get('platform') == 'lightdash'
             and wave.get('schema') == 'lightdash-wave.v1' and semantic.get('schema') == source.SCHEMA
             and target.get('schema') == 'omni-model-snapshot.v1', 'wrong_contract')
    _require(all(text(inventory.get(k)) and inventory[k] == semantic.get(k)
                 for k in ('instance', 'project_id', 'revision')), 'different_project_or_revision')
    _require(re.fullmatch('lightdash:[0-9a-f]{64}', inventory['instance']), 'invalid_instance')
    _require(_pin(inventory.get('source_sha256')) and inventory['source_sha256'] == wave.get('source_sha256')
             and all(wave.get(k + '_sha256') == digest(v) for k, v in
                     [('inventory', inventory), ('semantic', semantic), ('target', target)]), 'stale_snapshot')
    bindings = dict(mode='migration', method='accelerator', source_platform='lightdash',
                    instance=inventory['instance'], project_id=inventory['project_id'],
                    source_revision=inventory['revision'], model_id=target.get('model_id'))
    _require(all(k in wave and wave[k] == value for k, value in bindings.items())
             and wave.get('coordinator') in ('oaa', 'dma')
             and wave.get('destination') in ('app', 'dashboard', 'multiple')
             and text(wave.get('engagement_id')) and _pin(wave.get('receipt_sha256'))
             and wave.get('target_write_authority') is False
             and wave.get('migration_accepted') is False, 'invalid_context')
    _require(type(inventory.get('assets')) is list and type(wave.get('selected')) is list
             and wave['selected'], 'empty_selection')
    assets = {_asset(row): row for row in inventory['assets']}
    _require(len(assets) == len(inventory['assets']), 'duplicate_asset')
    selected = [_asset(row) for row in wave['selected']]
    _require(len(set(selected)) == len(selected) and set(selected) <= assets.keys()
             and all(type(row.get('priority')) is int and row['priority'] > 0
                     and row.get('confirmed', True) is True and row.get('decision', 'Migrate') == 'Migrate'
                     for row in wave['selected']),
             'invalid_selection')
    return assets, selected


def _field_ids(node):
    """Explicit filter and sort references. Never infer a dependency from display text."""
    if type(node) is dict:
        for key, value in node.items():
            if key == 'fieldId':
                yield node.get('tableName'), value
            elif type(value) in (dict, list):
                yield from _field_ids(value)
    elif type(node) is list:
        for item in node:
            yield from _field_ids(item)


def _qualified_tables(item, assets, explores, sql_charts):
    """Capture lists nested tableName values too. Resolve only an unambiguous chart scope."""
    charts = ([item] if item['asset_type'] == 'chart' else
              [assets.get(dep, {}) for dep in item.get('dependencies', []) if dep.startswith('chart:')])
    roots = set()
    for chart in charts:
        definition = chart.get('definition')
        if type(definition) is not dict:
            return {}
        if chart.get('source_type') == 'sqlCharts':
            binding = sql_charts.get(chart['asset_id'])
            name = binding.get('explore') if type(binding) is dict else None
        else:
            query = definition.get('metricQuery')
            if type(query) is not dict:
                return {}
            name = query.get('exploreName') or definition.get('tableName')
        if not text(name):
            return {}
        roots.add(name)
    if len(roots) != 1:
        return {}
    name = roots.pop()
    if len(explores.get(name, [])) != 1:
        return {}
    tables = explores[name][0].get('tables')
    if type(tables) is not dict:
        return {}
    nodes = charts if item['asset_type'] == 'chart' else charts + [item]
    return {table: name for node in nodes for table, _ in _field_ids(node.get('definition'))
            if text(table) and table != name and table in tables}


def _dependencies(assets, selected, blockers, sql_charts, explores):
    # Bind SQL charts to an independently reviewed Explore. SQL stays in capture.
    _require(type(sql_charts) is dict, 'invalid_sql_bindings')
    bound_sql = {}
    owners, references = defaultdict(set), defaultdict(set)
    for root in selected:
        pending, seen = [root], set()
        while pending:
            key = pending.pop()
            if key in seen:
                continue
            seen.add(key)
            item = assets.get(key)
            if not item or item.get('issues'):
                blockers.add('unresolved_asset:' + key)
            if not item:
                continue
            names, deps = item.get('tables', []), item.get('dependencies', [])
            _require(type(names) is list and type(deps) is list and all(map(text, names + deps)),
                     'invalid_dependencies')
            for dep in deps:
                if dep.startswith('chart:'):
                    pending.append(dep)
                elif dep.startswith('table:'):
                    names = names + [dep[6:]]
                else:
                    blockers.add('unsupported_dependency:' + key)
            qualifiers = _qualified_tables(item, assets, explores, sql_charts)
            scope = {qualifiers.get(name, name) for name in names}
            for name in scope:
                owners[name].add(root)
            definition = item.get('definition')
            if 'content_sha256' in item and digest(definition) != item['content_sha256']:
                blockers.add('definition_pin_mismatch:' + key)
            for table, ref in _field_ids(definition):
                if table is None and len(scope) == 1:
                    table = next(iter(scope))
                if text(ref) and text(table) and table in names:
                    references[qualifiers.get(table, table)].add(('field', ref, table))
                else:
                    blockers.add('unresolved_filter_or_sort:' + key)
            if item['asset_type'] != 'chart':
                continue
            if item.get('source_type') == 'sqlCharts':
                uid = item['asset_id']
                binding = sql_charts.get(uid)
                sql = definition.get('sql') if type(definition) is dict else None
                if (type(binding) is not dict or not text(binding.get('explore'))
                        or not isinstance(sql, str) or not sql.strip()
                        or binding.get('sql_sha256') != digest(sql)
                        or binding.get('content_sha256') != digest(definition)
                        or item.get('content_sha256') != digest(definition)
                        or not set(names) <= {binding['explore']}):
                    blockers.add('unresolved_sql_chart:' + key)
                    continue
                owners[binding['explore']].add(root)
                record = bound_sql.setdefault(uid, dict(assets=set(), native={
                    k: binding[k] for k in ('explore', 'sql_sha256', 'content_sha256')}))
                record['assets'].add(root)
                continue
            query = definition.get('metricQuery') if type(definition) is dict else None
            if type(query) is not dict or len(scope) != 1:
                blockers.add('unresolved_query:' + key)
                continue
            name = next(iter(scope))
            for declared in [definition.get('tableName'), query.get('exploreName')]:
                if declared is not None and declared != name:
                    blockers.add('query_scope_mismatch:' + key)
            for kind in ('dimension', 'metric'):
                fields = query.get(kind + 's', [])
                if type(fields) is not list or not all(map(text, fields)):
                    blockers.add('unsupported_query_field:' + key)
                else:
                    references[name].update((kind, ref, name) for ref in fields)
            if not (query.get('dimensions') or query.get('metrics')):
                blockers.add('unresolved_query:' + key)
        if not any(root in keys for keys in owners.values()):
            blockers.add('missing_model_dependency:' + root)
    return owners, references, bound_sql


def _warehouse(semantic, blockers):
    if 'dbt_files' not in semantic:
        return None
    files = semantic['dbt_files']
    _require(type(files) is dict, 'invalid_dbt_files')
    result = source.dbt_report(files)
    if semantic.get('dbt_project_revision') != semantic['revision']:
        blockers.add('dbt_revision_unverified')
    models = {}
    for row in result['objects']:
        if row['kind'] != 'dbt_model' or row['details'].get('disabled'):
            continue
        uid = row['native_id']
        if uid in models:
            blockers.add('dbt_duplicate_model')
        models[uid] = row
    for gap in result['gaps']:
        # The parser always disclaims runtime materialization. Keep that distinction
        # separate from validating supplied model IDs and physical relations.
        if gap['code'] != 'dbt.materialization_unverified':
            blockers.add(gap['code'])
    return models


def _target_index(target):
    indexed = defaultdict(list)
    for section in ('definitions', 'access'):
        rows = target.get(section, [])
        _require(type(rows) is list, 'invalid_target')
        for item in rows:
            _require(type(item) is dict, 'invalid_target')
            # A title, label, or identical-looking formula cannot establish identity.
            if text(item.get('source_id')):
                indexed[(section, item['source_id'])].append(item)
    return indexed


def _match(record, indexed, revision_ok, blockers, proposals, wave, target):
    kind, sid = record['kind'], record['source_id']
    section = 'access' if kind == 'access' else 'definitions'
    matches = indexed.get((section, sid), [])
    if not matches:
        if kind == 'sql_chart':
            blockers.add('governed_query_required:' + sid)
            return 'blocked'
        if kind != 'access':
            proposals.append(dict(source_id=sid, kind=kind, assets=record['assets'],
                                  action='propose_shared_' + {'table': 'view', 'join': 'relationship'}.get(kind, kind),
                                  definition_sha256=digest(record['definition'])))
        blockers.add(('access_unmapped:' if kind == 'access' else 'branch_required:') + sid)
        return 'blocked' if kind == 'access' else 'proposed'
    if len(matches) != 1:
        blockers.add('ambiguous_target:' + sid)
        return 'blocked'
    match = matches[0]
    if (not revision_ok or match.get('kind') != kind or not text(match.get('target_id'))
            or not _pin(match.get('evidence_sha256'))
            or digest(match.get('definition')) != digest(record['definition'])):
        blockers.add('unverified_or_different_target:' + sid)
        return 'blocked'
    if match.get('scope') == 'topic':
        if (kind not in ('metric', 'dimension') or not text(match.get('topic_id'))
                or match.get('exception') not in ('topic_join_path', 'business_context')
                or not text(match.get('explanation'))):
            blockers.add('unjustified_topic_exception:' + sid)
            return 'blocked'
        record.update(topic_id=match['topic_id'], exception=match['exception'], explanation=match['explanation'])
    elif match.get('scope') != 'shared':
        blockers.add('unverified_scope:' + sid)
        return 'blocked'
    if kind in ('access', 'sql_chart') and not evidence.comparison_level(match, wave, target):
        blockers.add(kind + '_evidence_required:' + sid)
        return 'blocked'
    if kind == 'join' and not _pin(match.get('fanout_sha256')):
        blockers.add('fanout_evidence_required:' + sid)
        return 'blocked'
    record.update(target_id=match['target_id'], evidence_sha256=match['evidence_sha256'])
    return 'reuse'


def plan(inventory, wave, semantic, target):
    """Return proposed work and evidence gaps for the confirmed Lightdash subset only.

    Snapshot hashes detect stale inputs. They cannot grant permissions, certify
    source completeness, or authenticate supplied validation evidence.
    """
    assets, selected = _scope(inventory, wave, semantic, target)
    # Retained evidence must never mutate if the caller later edits a snapshot.
    semantic = deepcopy(semantic)
    blockers, mappings, proposals = set(), [], []
    if inventory.get('coverage') != 'complete' or inventory.get('issues'):
        blockers.add('partial_inventory')
    revision_ok = text(target.get('model_id')) and text(target.get('revision')) and _pin(target.get('revision_sha256'))
    if not revision_ok:
        blockers.add('target_revision_unverified')
    access = semantic.get('access')
    if not evidence.source_known(access):
        blockers.add('source_access_unknown')
    if (not text(semantic.get('timezone')) or type(semantic.get('fiscal_start_month')) is not int
            or not 1 <= semantic['fiscal_start_month'] <= 12):
        blockers.add('calendar_unknown')
    models = _warehouse(semantic, blockers)
    indexed = _target_index(target)
    _require(type(semantic.get('explores')) is list, 'invalid_explores')
    explores = defaultdict(list)
    for explore in semantic['explores']:
        _require(type(explore) is dict and text(explore.get('name')), 'invalid_explore')
        explores[explore['name']].append(explore)

    owners, references, bound_sql = _dependencies(
        assets, selected, blockers, semantic.get('sql_charts', {}), explores)
    for name in sorted(owners):
        if len(explores[name]) != 1:
            blockers.add(('ambiguous_explore:' if explores[name] else 'missing_explore:') + name)
            continue
        explore = explores[name][0]
        try:
            entries, policies, issues = source.records(explore)
        except ValueError:
            blockers.add('invalid_explore:' + name)
            continue
        blockers.update(issue + ':' + name for issue in issues)
        paths = {e['source_id']: e['definition'] for e in entries if e['kind'] == 'join'}
        tables = {e['source_id']: e['definition'] for e in entries if e['kind'] == 'table'}
        context = dict(timezone=semantic.get('timezone'), fiscal_start_month=semantic.get('fiscal_start_month'),
                       baseTable=explore['baseTable'], caseSensitive=explore.get('caseSensitive'),
                       null_handling=semantic.get('null_handling'), join_path_sha256=digest(paths),
                       table_scope_sha256=digest(tables))
        aliases = defaultdict(list)
        for row in entries:
            if row['field']:
                for symbol in ('_', '.'):
                    ref = row['table'] + symbol + row['field']
                    aliases[row['kind'], ref].append(row['table'])
                    aliases['field', ref].append(row['table'])
        for kind, ref, qualifier in references[name]:
            matches = aliases[kind, ref]
            if len(matches) != 1 or qualifier not in (name, matches[0]):
                blockers.add('unresolved_' + kind + ':' + name + ':' + ref)
        entries.append(dict(source_id=quote(name, safe='') + '/access', kind='access',
                            definition=dict(project=access, row_and_field_rules=policies,
                                            join_conditions=paths, assets=sorted(owners[name]))))
        for uid, record in sorted(bound_sql.items()):
            if record['native']['explore'] == name:
                entries.append(dict(source_id='sql_chart/' + quote(uid, safe=''), kind='sql_chart',
                                    definition=record['native'], assets=sorted(record['assets'])))
        for entry in entries:
            item = dict(source_id=entry['source_id'], kind=entry['kind'], assets=entry.get('assets', sorted(owners[name])),
                        definition=dict(context=context, native=entry['definition']), origin='lightdash')
            if entry['kind'] == 'access':
                item['review_controls'] = dict(row_filters='topic_filters', user_attributes='access_filters_or_grants',
                                               join_conditions='relationship_on', content_permissions='document_access')
            if entry['kind'] == 'table' and models is not None:
                data = entry['definition']
                uid = data.get('dbtModelUniqueId')
                model = models.get(uid) if text(uid) else None
                if not model or model['details']['raw_metadata'].get('relation_name') != data.get('sqlTable'):
                    blockers.add('dbt_table_unresolved:' + item['source_id'])
                else:
                    item.update(origin='warehouse_dbt', dbt_id=uid, dbt_evidence=model['evidence'])
            item['status'] = _match(item, indexed, revision_ok, blockers, proposals, wave, target)
            mappings.append(item)
    return dict(schema='lightdash-model-plan.v1', source_sha256=wave['source_sha256'],
                semantic_sha256=wave['semantic_sha256'], target_sha256=wave['target_sha256'],
                inventory_sha256=wave['inventory_sha256'], wave_sha256=digest(wave),
                model_revision=target.get('revision') if revision_ok else None,
                blockers=sorted(blockers), mappings=mappings, proposals=proposals,
                summary=dict(selected=len(selected), mappings=len(mappings), proposals=len(proposals),
                             reused=sum(item['status'] == 'reuse' for item in mappings), blockers=len(blockers)),
                branch=dict(owner='dma', action='proposal_only',
                            validation=['branch_validation', 'grain_and_fanout', 'query_parity', 'role_checks'],
                            rollback='discard_unmerged_branch_or_restore_pinned_revision',
                            baseline_sha256=wave['target_sha256']),
                execution_performed=False, native_validation='not_run', target_write_authority=False,
                migration_accepted=False)
