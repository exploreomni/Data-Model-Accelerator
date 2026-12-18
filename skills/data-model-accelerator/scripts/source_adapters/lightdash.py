"""Read-only extraction of Lightdash's compiled Explore records from supplied JSON."""
from hashlib import sha256
import json
import re
from urllib.parse import quote

from .base import Report, bounded, read_json
from . import dbt

ADAPTER_DEPENDENCIES = ('dbt',)
CAPABILITY = {
    'formats': ['lightdash-semantic.v1 JSON with compiled Explore records', 'compiled Explore JSON'],
    'interpretation': 'bounded_static_extraction',
    'acquisition': 'supplied_exports',
    'limitations': ['No source discovery, code execution, refresh or target writes.',
                    'Compiled metadata can be user-filtered. Join safety, access and parity require evidence.'],
}
SCHEMA = 'lightdash-semantic.v1'
_ACCESS = ('sqlWhere', 'uncompiledSqlWhere', 'requiredFilters', 'requiredAttributes', 'anyAttributes')
_SQL = ('sql', 'compiledSql', 'sqlTable', 'sqlOn', 'compiledSqlOn', 'sqlWhere', 'uncompiledSqlWhere')
_SENSITIVE = {'authorization', 'apikey', 'clientsecret', 'password', 'accesstoken',
              'refreshtoken', 'token', 'cookie', 'setcookie', 'privatekey',
              'credentials', 'lightdashapikey', 'omniapitoken', 'personalaccesstoken'}


def checked(value):
    """Reject credential-shaped metadata before it can enter an operator report."""
    stack = [bounded(value)]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if any(re.sub('[^a-z]', '', key.lower()) in _SENSITIVE for key in node):
                raise ValueError('lightdash.credential_material')
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return value


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                             ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def text(value):
    return type(value) is str and 0 < len(value) <= 512 and value == value.strip() and value.isprintable()


def _key(*parts):
    return '/'.join(quote(v, safe='') for v in parts)


def _definition(row, *exclude):
    return {k: v for k, v in row.items() if k not in ('label', 'description', 'aiHint', *exclude)}


def records(explore):
    """Normalize one Explore without guessing an alias, a grain or a join path."""
    if (not isinstance(explore, dict) or not text(explore.get('name'))
            or not text(explore.get('baseTable')) or not isinstance(explore.get('tables'), dict)
            or explore['baseTable'] not in explore['tables'] or not isinstance(explore.get('joinedTables'), list)):
        raise ValueError('invalid_explore')
    name, base, tables = explore['name'], explore['baseTable'], explore['tables']
    result, issues, access = [], [], {}
    if explore.get('errors') or explore.get('type', 'default') != 'default':
        issues.append('unsupported_explore')
    if 'unfilteredTables' in explore and digest(explore['unfilteredTables']) != digest(tables):
        issues.append('user_filtered_explore')

    def add(kind, table, field, data, locator):
        source = _key(name, kind, table, field) if field else _key(name, kind, table)
        result.append(dict(source_id=source, kind=kind, table=table, field=field,
                           definition=data, locator=locator))
        policy = {k: data[k] for k in _ACCESS if k in data}
        if policy:
            access[source] = policy
            for key, rule in policy.items():
                if key in ('requiredAttributes', 'anyAttributes'):
                    if not isinstance(rule, dict) or not all(text(v) or
                            (type(v) is list and v and all(map(text, v))) for v in rule.values()):
                        issues.append('invalid_attribute_rule')
                elif key == 'requiredFilters':
                    if type(rule) is not list or not all(type(v) is dict and v for v in rule):
                        issues.append('invalid_required_filter')
                elif not isinstance(rule, str) or not rule.strip():
                    issues.append('invalid_row_filter')

    for table, value in tables.items():
        if (not text(table) or not isinstance(value, dict) or value.get('name') != table
                or not isinstance(value.get('dimensions'), dict) or not isinstance(value.get('metrics'), dict)):
            raise ValueError('invalid_table')
        loc = '.tables[' + json.dumps(table) + ']'
        data = _definition(value, 'dimensions', 'metrics', 'lineageGraph')
        if not isinstance(value.get('sqlTable'), str) or not value['sqlTable'].strip():
            issues.append('missing_relation')
        pk = value.get('primaryKey')
        if not isinstance(pk, list) or not pk or not all(map(text, pk)) or len(set(pk)) != len(pk):
            issues.append('unknown_grain')
        if value.get('nestedFrom') or value.get('parameterReferences'):
            issues.append('dynamic_table')
        add('table', table, None, data, loc)
        for kind in ('dimension', 'metric'):
            for field, row in value[kind + 's'].items():
                if (not text(field) or not isinstance(row, dict) or row.get('name') != field
                        or row.get('table') != table):
                    raise ValueError('invalid_field_identity')
                if not text(row.get('type')) or not isinstance(row.get('sql'), str) or not row['sql'].strip():
                    issues.append('unresolved_field_definition')
                if row.get('parameterReferences'):
                    issues.append('dynamic_field')
                add(kind, table, field, _definition(row),
                    loc + '.' + kind + 's[' + json.dumps(field) + ']')
    joined = {base}
    for index, join in enumerate(explore['joinedTables']):
        if not isinstance(join, dict) or not text(join.get('table')) or join['table'] in joined:
            raise ValueError('invalid_join_identity')
        table = join['table']
        joined.add(table)
        if (not isinstance(join.get('sqlOn'), str) or not join['sqlOn'].strip()
                or join.get('relationship') not in ('one-to-one', 'many-to-one', 'one-to-many', 'many-to-many')):
            issues.append('unresolved_join')
        if join.get('parameterReferences'):
            issues.append('dynamic_join')
        add('join', table, None, dict(_definition(join), baseTable=base), '.joinedTables[%d]' % index)
    if joined != set(tables):
        issues.append('unresolved_join_path')
    return result, access, issues


def dbt_report(files):
    """Use the existing offline dbt parser. Never evaluate model code or template expressions."""
    return dbt.parse(files)


def parse(files):
    report = Report('lightdash', files)
    dbt_files = {p: raw for p, raw in files.items() if p.startswith('dbt/')}
    if dbt_files:
        upstream = dbt_report(dbt_files)
        owners = {}
        for row in upstream['source_files']:
            report.cover(row['path'], row['status'])
        for row in upstream['objects']:
            ev = row['evidence']
            owners[row['id']] = report.object(ev['path'], ev['locator'], row['kind'], row['name'], row['native_id'],
                                              upstream='dbt', upstream_id=row['id'])
        for row in upstream['dependencies']:
            ev = row['evidence']
            report.dependency(ev['path'], ev['locator'], owners[row['source_id']], row['target'], upstream='dbt')
        for row in upstream['expressions']:
            ev = row['evidence']
            report.expression(ev['path'], ev['locator'], row['language'], row['text'],
                              owners.get(row['object_id']), upstream='dbt')
        for row in upstream['gaps']:
            ev = row['evidence']
            report.gap(ev['path'], row['code'], row['message'], ev['locator'])
    seen = set()
    for path, raw in files.items():
        if path in dbt_files:
            continue
        if not path.lower().endswith('.json'):
            report.cover(path, 'unsupported')
            continue
        try:
            value = checked(read_json(raw))
            if not isinstance(value, dict):
                raise ValueError('invalid_snapshot')
            if value.get('schema') == SCHEMA:
                if not all(text(value.get(k)) for k in ('instance', 'project_id', 'revision')):
                    raise ValueError('source_identity_missing')
                if not isinstance(value.get('explores'), list) or not value['explores']:
                    raise ValueError('explores_missing')
                rows = [('$.explores[%d]' % i, item) for i, item in enumerate(value['explores'])]
                if not isinstance(value.get('access'), dict):
                    report.gap(path, 'lightdash.access_missing', 'Include project and content permissions.')
                else:
                    report.object(path, '$.access', 'lightdash_access', 'project_access', value['project_id'],
                                  rules=value['access'], instance=value['instance'], revision=value['revision'])
            else:
                rows = [('$.results', value['results'])] if 'results' in value else [('$', value)]
                report.gap(path, 'lightdash.revision_missing', 'Bind this Explore to its deployed project and revision.')
            for loc, explore in rows:
                entries, _, issues = records(explore)
                if explore['name'] in seen:
                    report.gap(path, 'lightdash.duplicate_explore', 'Disambiguate the Explore identity.', loc)
                seen.add(explore['name'])
                for issue in issues:
                    report.gap(path, 'lightdash.' + issue, 'Resolve this definition before reuse.', loc)
                for row in entries:
                    at, data = loc + row['locator'], row['definition']
                    oid = report.object(path, at, 'lightdash_' + row['kind'], row['field'] or row['table'],
                                        row['source_id'], definition=data, explore=explore['name'],
                                        instance=value.get('instance'), project_id=value.get('project_id'),
                                        revision=value.get('revision'))
                    for key in _SQL:
                        if isinstance(data.get(key), str):
                            report.expression(path, at + '.' + key, 'lightdash_sql', data[key], oid,
                                              interpretation='unexecuted_declaration')
                    if row['kind'] == 'join':
                        report.dependency(path, at, oid, _key(explore['name'], 'table', row['table']),
                                          relationship=data.get('relationship'))
                    if text(data.get('dbtModelUniqueId')):
                        report.dependency(path, at, oid, data['dbtModelUniqueId'], upstream='dbt')
            report.cover(path)
        except ValueError:
            report.gap(path, 'lightdash.invalid_snapshot', 'Check compiled Explore identities and JSON structure.')
            report.cover(path, 'partial')
    return report.finish()
