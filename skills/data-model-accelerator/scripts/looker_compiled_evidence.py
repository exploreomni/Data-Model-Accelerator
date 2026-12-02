"""Verify a private compile-only packet and retain a bounded, non-executing receipt."""
import hashlib
import json
import re
from collections import Counter

from ae_common import require
from source_adapters.base import MAX_FILE_BYTES, MAX_FILES, MAX_TOTAL_BYTES, bounded
from source_adapters.filesystem import read_assigned


KIND = 'looker_compiled_sql_evidence'
SHA = re.compile(r'[0-9a-f]{64}')
OBSERVATIONS = {'physical_table', 'join', 'measure', 'parameter_effect', 'access_context', 'revision_gap'}
MODES = ('synthetic_fixture', 'live_tenant', 'manual_transfer')
QUALIFICATION = ('Supporting evidence for the recorded query states and capture identity only. '
                 'Untested Liquid branches, source definitions, effective access and numerical parity '
                 'require separate evidence.')


def _text(value, limit=512):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def _digest(value):
    return isinstance(value, str) and SHA.fullmatch(value)


def _case_id(scope, source_query_digest, query_fingerprint, sql_digest, context):
    material = [*scope, source_query_digest, query_fingerprint, sql_digest, context]
    raw = json.dumps(material, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                     allow_nan=False).encode('utf-8')
    return 'case-' + hashlib.sha256(raw).hexdigest()[:32]


def _source(case):
    require(_text(case.get('source_query_id')) and _digest(case.get('source_query_sha256'))
            and _digest(case.get('query_fingerprint')), 'Pin the original and compiled-input query specifications')
    origin = case.get('origin')
    require(isinstance(origin, dict), 'Expected provenance for the compiled query')
    if origin.get('kind') == 'looker_compiler_response':
        require(_digest(origin.get('capture_hash')) and all(_text(origin.get(k)) for k in
                ('binding_id', 'observed_dashboard_id', 'observed_element_id')),
                'Record the capture digest and observed source binding')
    else:
        require(origin.get('kind') == 'reviewed_archive_sql' and _digest(origin.get('receipt_sha256'))
                and _digest(origin.get('archive_manifest_sha256')) and _text(origin.get('receipt_reference'), 4096),
                'Record the reviewed archive manifest and receipt')


def _scope(row, *, observed):
    require(isinstance(row, dict) and _text(row.get('dashboard_id')) and _text(row.get('state_id')),
            'Expected a dashboard and query state in compiled SQL coverage')
    element = row.get('element_id')
    require('element_id' in row and (_text(element) or (element is None and not observed)),
            'Observed SQL requires a source element')
    return row['dashboard_id'], element, row['state_id']


def inspect_packet(path, packet):
    bounded(packet)
    require(isinstance(packet, dict) and type(packet.get('schema_version')) is int
            and packet['schema_version'] == 1 and packet.get('kind') == KIND,
            'Expected a version 1 Looker compiled SQL evidence packet')
    cases, coverage = packet.get('cases'), packet.get('coverage')
    require(isinstance(cases, list) and isinstance(coverage, list) and coverage,
            'Expected a capture case list and a nonempty coverage ledger')
    covered, observed, counts = set(), {}, Counter()
    definition_gaps = Counter()
    for row in coverage:
        require(isinstance(row, dict) and row.get('status') in ('observed', 'unresolved', 'outside_scope'),
                'Unknown compiled SQL coverage status')
        status = row['status']
        scope = _scope(row, observed=status == 'observed')
        require(scope not in covered, 'Duplicate compiled SQL coverage identity')
        covered.add(scope)
        counts[status] += 1
        gaps = row.get('definition_gaps', [])
        require(isinstance(gaps, list), 'Expected definition gaps for the source state')
        for gap in gaps:
            require(isinstance(gap, dict) and gap.get('kind') in ('materialized_table_only', 'unseen_branch', 'source_file_required')
                    and gap.get('element_id') == scope[1] and gap.get('state_id') == scope[2]
                    and _text(gap.get('required_source'), 4096) and _text(gap.get('reference'), 4096),
                    'Invalid state-specific definition gap')
            definition_gaps[gap['kind']] += 1
        if status == 'observed':
            require(_text(row.get('case_id')), 'An observed state must identify its compiled SQL case')
            observed[scope] = row['case_id']
        else:
            require('case_id' not in row, 'Unobserved states cannot reference a captured case')
            require(_text(row.get('reason'), 4096), 'Record the reason for an uncovered query state')

    identities, captured, pins = set(), {}, {}
    modes = Counter()
    aggregate_bytes = 0
    for case in cases:
        scope = _scope(case, observed=True)
        identifier = case.get('case_id')
        require(_text(identifier) and identifier not in identities and scope not in captured,
                'Compiled SQL case identities and captured states must be distinct')
        captured[scope] = identifier
        identities.add(identifier)
        _source(case)
        require(all(key in case and (case[key] is None or _text(case[key])) for key in ('model', 'explore')),
                'Preserve the source model and Explore or mark them unknown')
        context = case.get('context')
        require(isinstance(context, dict) and all(key in context and
                (context[key] is None or _text(context[key], 4096)) for key in
                ('principal', 'timezone', 'source_instance', 'source_revision')),
                'Preserve capture identity, timezone, instance and revision or mark them unknown')
        require(context.get('evidence_mode') in MODES, 'Preserve the original evidence mode for each capture')
        require(isinstance(context.get('requested_state'), dict) and
                context['requested_state'].get('timezone') == context['timezone'],
                'Record the requested query state and its timezone')
        modes[context['evidence_mode']] += 1
        notes = case.get('observations', [])
        require(isinstance(notes, list) and all(isinstance(note, dict) and
                isinstance(note.get('kind'), str) and note['kind'] in OBSERVATIONS and
                _text(note.get('description'), 4096) for note in notes),
                'Unsupported case-scoped interpretation')
        file = case.get('sql_file')
        require(isinstance(file, dict) and _digest(file.get('sha256'))
                and type(file.get('bytes')) is int and 0 < file['bytes'] <= MAX_FILE_BYTES,
                'Invalid compiled SQL byte pin')
        digest, size = file['sha256'], file['bytes']
        require(identifier == _case_id(scope, case['source_query_sha256'], case['query_fingerprint'], digest, context),
                'Case identity differs from its source query, compiled query, scope or capture context')
        require(file.get('path') == 'sql/' + digest + '.sql', 'Use the packet-relative, content-addressed SQL file')
        if digest in pins:
            require(pins[digest] == size, 'Conflicting pins for the same compiled SQL file')
        else:
            aggregate_bytes += size
            require(len(pins) < MAX_FILES and aggregate_bytes <= MAX_TOTAL_BYTES, 'Compiled SQL packet exceeds file limits')
            pins[digest] = size
    require(captured == observed, 'Observed coverage must match the captured case identities exactly')
    from guided_workflow import _secrets
    for digest, size in pins.items():
        raw = read_assigned(path.parent, 'sql/' + digest + '.sql')
        require(len(raw) == size and hashlib.sha256(raw).hexdigest() == digest,
                'Compiled SQL file changed or its byte pin is incorrect')
        text = raw.decode('utf-8')
        require(text.strip() and '\x00' not in text, 'Compiled SQL requires a nonempty UTF-8 text file')
        _secrets(text)
    return {'observed': counts['observed'], 'unresolved': counts['unresolved'],
            'outside_scope': counts['outside_scope'], 'sql_files': len(pins), 'case_modes': dict(modes),
            'definition_gaps': dict(definition_gaps),
            'qualification': QUALIFICATION}


def context(state):
    """Only expose distinct verified receipt digests/counts; paths and observations stay private."""
    packets = {row['receipt']['sha256']: row['compiled_sql_summary'] for row in state.get('evidence', [])
               if row.get('kind') == KIND and row.get('status') == 'current' and 'compiled_sql_summary' in row}
    if not packets:
        return {}
    return {KIND: [{'packet_sha256': pin, **packets[pin]} for pin in sorted(packets)]}
