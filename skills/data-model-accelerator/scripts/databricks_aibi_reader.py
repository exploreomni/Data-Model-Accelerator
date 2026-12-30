"""Read one confirmed AI/BI metadata snapshot through a trusted GET callback.

The host verifies identity, consent, origin and budget on every call. It bounds
and decodes each response, rejects redirects and duplicate JSON keys, encodes
query parameters separately and handles any required delay before a retry.
Only the host can authorize a fresh read. A listing covers active dashboards
visible to that principal. Published metadata cannot establish widget contents.
"""
from datetime import datetime
import importlib.util
import json
from pathlib import Path
import re


_spec = importlib.util.spec_from_file_location('databricks_aibi_migration',
                                              Path(__file__).with_name('databricks_aibi_migration.py'))
flow = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(flow)
_BASE = '/api/2.0/lakeview/dashboards'
_UUID = re.compile(r'(?:[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})', re.ASCII | re.IGNORECASE)
_SUMMARY = {'dashboard_id', 'display_name', 'create_time', 'warehouse_id', 'lifecycle_state'}
_DRAFT = _SUMMARY | {'etag', 'path', 'parent_path', 'update_time', 'serialized_dashboard'}
_PUBLISHED = {'display_name', 'warehouse_id', 'embed_credentials', 'revision_create_time'}
_PAGE_SIZE, _MAX_PAGES, _MAX_IDS = 100, 32, 500
_MAX_DRAFT = 8 * 1024 * 1024
_TRANSIENT = {429, 502, 503, 504}


class ReadHold(Exception):
    """Preserve a coordinator stop while redacting unexpected transport errors."""


def _need(condition, code):
    if not condition:
        raise ValueError('databricks_aibi.reader.' + code)


def _id(value):
    return type(value) is str and _UUID.fullmatch(value) is not None


def _timestamp(value):
    try:
        return flow._text(value) and 'T' in value and datetime.fromisoformat(
            value.removesuffix('Z') + ('+00:00' if value.endswith('Z') else '')).tzinfo is not None
    except (ValueError, OverflowError):
        return False


def _get(request, path, query, counts):
    for attempt in range(2):
        counts['requests'] += 1
        try:
            response = request(path, dict(query))
        except ReadHold:
            raise
        except Exception:
            raise ValueError('databricks_aibi.reader.read_unavailable') from None
        _need(type(response) is tuple and len(response) == 2 and type(response[0]) is int,
              'invalid_response')
        status, body = response
        if status in _TRANSIENT and not attempt:
            continue
        _need(status not in _TRANSIENT, 'retry_limit')
        _need(status not in (401, 403), 'access_denied')
        _need(status not in (404, 410), 'dashboard_unavailable')
        _need(status == 200 and type(body) is dict, 'invalid_response')
        return body


def _summary(row, fields):
    _need(type(row) is dict and row.keys() <= fields and _id(row.get('dashboard_id'))
          and row.get('lifecycle_state', 'ACTIVE') == 'ACTIVE'
          and all(flow._text(row[k]) for k in ('display_name', 'warehouse_id') if k in row)
          and all(_timestamp(row[k]) for k in ('create_time', 'update_time') if k in row),
          'invalid_dashboard')


def _listing(request, selected, counts):
    ids, seen, tokens = [], set(), set()
    query = {'page_size': _PAGE_SIZE}
    while True:
        _need(counts['pages'] < _MAX_PAGES, 'page_limit')
        page = _get(request, _BASE, query, counts)
        counts['pages'] += 1
        rows = page.get('dashboards')
        _need(page.keys() <= {'dashboards', 'next_page_token'} and type(rows) is list
              and len(rows) <= _PAGE_SIZE, 'incomplete_listing')
        _need(len(ids) + len(rows) <= _MAX_IDS, 'split_inventory')
        for row in rows:
            _summary(row, _SUMMARY)
            identity = row['dashboard_id']
            key = identity.lower().replace('-', '')
            _need(key not in seen, 'duplicate_dashboard')
            seen.add(key)
            ids.append(identity)
        token = page.get('next_page_token', '')
        if token == '':
            break
        _need(type(token) is str and 0 < len(token) <= 4096 and re.fullmatch(r'[A-Za-z0-9_+=./-]+', token),
              'invalid_page_token')
        _need(token not in tokens, 'repeated_page_token')
        tokens.add(token)
        query['page_token'] = token
    _need(selected in ids, 'dashboard_not_listed')
    counts.update(listed=len(ids), listing_sha256=flow.digest(sorted(ids)))


def _pairs(entries):
    obj = dict(entries)
    _need(len(obj) == len(entries), 'duplicate_field')
    return obj


def _draft(body, selected):
    _summary(body, _DRAFT)
    _need(body['dashboard_id'] == selected and flow._text(body.get('etag')), 'draft_identity_changed')
    text = body.get('serialized_dashboard')
    _need(type(text) is str and 0 < len(text) <= _MAX_DRAFT, 'invalid_definition')
    try:
        if len(flow._bytes(body)) > _MAX_DRAFT:
            raise ValueError()
        # Count structural delimiters before decoding the nested JSON string.
        depth = nodes = 0
        quoted = escaped = False
        for char in text:
            if escaped:
                escaped = False
            elif quoted and char == '\\':
                escaped = True
            elif char == '"':
                quoted = not quoted
            elif not quoted and char in '[{,':
                nodes += 1
                depth += char != ','
                _need(depth <= 48 and nodes <= 150_000, 'structure_limit')
            elif not quoted and char in ']}':
                depth -= 1
        definition = json.loads(text, object_pairs_hook=_pairs)
        _need(type(definition) is dict and type(definition.get('pages')) is list
              and definition.keys() <= {'pages', 'datasets', 'uiSettings', 'parameters', 'filters',
                                        'displayName', 'settings'}, 'invalid_definition')
        pin = flow.digest(definition)
    except (TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError('databricks_aibi.reader.invalid_definition') from None
    return body['etag'], pin, None


def _published(body):
    _need(body.keys() <= _PUBLISHED and _timestamp(body.get('revision_create_time'))
          and type(body.get('embed_credentials')) is bool
          and all(flow._text(body[k]) for k in ('display_name', 'warehouse_id') if k in body),
          'published_metadata_required')
    mode = 'publisher' if body['embed_credentials'] else 'viewer'
    return body['revision_create_time'], None, mode


def read(request, dashboard_id, version, *, batch=False):
    """Return private pins only. Stop on incomplete coverage or an unavailable selected version."""
    _need(callable(request) and _id(dashboard_id) and type(version) is str
          and version in ('draft', 'published') and type(batch) is bool, 'invalid_scope')
    counts = dict(pages=0, listed=0, listing_sha256=None, requests=0)
    if batch:
        _listing(request, dashboard_id, counts)
    path = _BASE + '/' + dashboard_id + ('/published' if version == 'published' else '')
    body = _get(request, path, {}, counts)
    revision, normalized, access = _published(body) if version == 'published' else _draft(body, dashboard_id)
    metadata = {k: v for k, v in body.items() if k != 'serialized_dashboard'}
    return dict(schema='databricks-aibi-read.v1', dashboard_id=dashboard_id, version=version,
                revision=revision, normalized_sha256=normalized, access_mode=access,
                metadata_sha256=flow.digest([dashboard_id, version, metadata]), coverage='complete', **counts)
