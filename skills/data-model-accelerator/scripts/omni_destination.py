"""Capture the editable and effective layers of an existing Omni destination."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from omni_contract import _bounded, canonical_hash
from omni_inventory import _files

KIND = 'omni_destination_inventory'
REQUIRED_SCOPE = {'connection_id', 'model_id', 'branch_id', 'environment'}
OPTIONAL_SCOPE = {'principal_id', 'environment_connection_id', 'default_schema', 'instance_url', 'parent_model_id'}


def require(condition, code):
    if not condition:
        raise ValueError('destination.' + code)


def _scope(scope):
    require(isinstance(scope, dict) and REQUIRED_SCOPE <= set(scope) <= REQUIRED_SCOPE | OPTIONAL_SCOPE, 'scope')
    for key, value in scope.items():
        if key == 'branch_id' and value is None:
            continue
        require(type(value) is str and 0 < len(value.strip()) <= 256, 'scope_value')
    require(scope['branch_id'] != scope['model_id'], 'branch_identity')
    if scope.get('branch_id') and 'parent_model_id' in scope:
        require(scope['parent_model_id'] == scope['model_id'], 'parent_mismatch')


def _layer(target, item, layer):
    require(type(item) is dict and set(item) == {'target', 'mode', 'fully_resolved', 'source', 'revision',
            'coverage', 'response'}, 'receipt_shape')
    require(item['target'] == target, 'scope_mismatch')
    require(type(item['fully_resolved']) is bool, 'resolution')
    require(item['coverage'] in ('complete', 'partial', 'denied', 'unavailable'), 'coverage')
    require(item['coverage'] == 'complete', layer + '_' + item['coverage'])
    expected_mode = 'extension' if layer == 'authored' else 'combined'
    require(item['mode'] == expected_mode and item['fully_resolved'] == (layer == 'effective'), layer + '_mode')
    sources = {'model_extension', 'scoped_authored_export', 'reconciled_branch_extensions'} if layer == 'authored' else {'model_combined', 'scoped_effective_export'}
    require(item['source'] in sources, layer + '_source')
    if target['branch_id'] and layer == 'authored':
        # A shared model's extension cannot attest to the editable state of a branch.
        require(item['source'] in ('scoped_authored_export', 'reconciled_branch_extensions'), 'branch_authored_export_required')
    require(type(item['revision']) is str and 0 < len(item['revision'].strip()) <= 256, 'capture_revision')
    response = item['response']
    require(type(response) is dict and 'files' in response and
            set(response) <= {'files', 'viewNames', 'checksums', 'version'}, 'response')
    files = _files(response['files'])
    require(all(type(value) is str for value in response['files'].values()), 'yaml_text')
    checksums = response.get('checksums', {})
    require(type(checksums) is dict and set(checksums) <= set(files) and
            all(type(v) is str and 0 < len(v) <= 512 for v in checksums.values()), 'checksums')
    from omni_identity import normalized_view_names
    names = normalized_view_names(response['files'], response.get('viewNames', {}))
    return response['files'], names, checksums, {p: hashlib.sha256(b).hexdigest() for p, b in files.items()}


def review_destination(packet):
    """Rebuild all facts from the two original captures. Digest is a pin, not authority."""
    require(type(packet) is dict and set(packet) == {'schema_version', 'kind', 'target', 'authored', 'effective', 'sha256'}
            and type(packet['schema_version']) is int and packet['schema_version'] == 1 and packet['kind'] == KIND, 'schema')
    _bounded(packet)
    require(packet['sha256'] == canonical_hash({k: v for k, v in packet.items() if k != 'sha256'}), 'pin_mismatch')
    target = packet['target']
    _scope(target)
    authored, authored_ids, checksums, authored_hashes = _layer(target, packet['authored'], 'authored')
    effective, effective_ids, effective_checksums, effective_hashes = _layer(target, packet['effective'], 'effective')
    require(packet['authored']['revision'] == packet['effective']['revision'], 'revision_mismatch')
    require(set(authored) <= set(effective), 'effective_missing_authored_paths')
    names, origins, findings = resolve_identities(target, effective, authored_ids, effective_ids)
    return {'target': copy.deepcopy(target), 'authored': dict(authored), 'effective': dict(effective),
            'view_names': names, 'identity_origins': origins, 'identity_findings': findings, 'checksums': dict(checksums), 'effective_checksums': dict(effective_checksums),
            'authored_sha256': authored_hashes, 'effective_sha256': effective_hashes,
            'default_schema': target.get('default_schema'), 'sha256': packet['sha256']}


def resolve_identities(target, effective, authored_ids, effective_ids):
    names = dict(effective_ids)
    for path, native_id in authored_ids.items():
        require(path not in names or names[path] == native_id, 'view_identity_conflict')
        names[path] = native_id
    from omni_identity import native_identity, identity_diagnostics
    from omni_contract import _load, yaml
    origins = {path: 'native_mapping' for path in names}
    findings = []
    seen = set()
    for path in effective:
        schema, catalog = None, None
        # A model-relative folder alone cannot establish a warehouse relation.
        if '/' in path and '.view' in path and yaml is not None:
            model_file = _load(effective[path])
            if isinstance(model_file, dict):
                schema, catalog = model_file.get('schema'), model_file.get('catalog')
        identity = native_identity(path, names, target.get('default_schema'),
                                   physical_schema=schema, physical_catalog=catalog)
        findings.extend({'path': path, 'code': code} for code in identity_diagnostics(
            path, names, target.get('default_schema'), physical_schema=schema, physical_catalog=catalog))
        if identity and identity[0] in ('view', 'query_view') and path not in names:
            names[path] = identity[1]
            origins[path] = 'schema_convention' if '/' in path else 'root_path'
        if identity:
            kind, native_id = identity
            key = ('view' if kind == 'query_view' else kind, native_id)
            require(key not in seen, 'duplicate_native_identity')
            seen.add(key)
    return names, origins, findings


def capture(target, authored, effective):
    _scope(target)
    packet = {'schema_version': 1, 'kind': KIND, 'target': target, 'authored': authored, 'effective': effective}
    return {**packet, 'sha256': canonical_hash(packet)}


def summary(packet):
    value = review_destination(packet)
    return {'sha256': value['sha256'], 'target_sha256': canonical_hash(value['target']),
            'authored_files': len(value['authored']), 'effective_files': len(value['effective']),
            'identity_findings': value['identity_findings'], 'verified_live': False}


def from_engagement(run_dir, expected_sha256):
    from guided_workflow import status_engagement
    return from_state(status_engagement(run_dir, refresh=True), expected_sha256)


def from_state(state, expected_sha256):
    from guided_workflow import _nonsecret_json
    require(isinstance(expected_sha256, str) and len(expected_sha256) == 64, 'spec_pin_required')
    current = [row for row in state['evidence'] if row['status'] == 'current' and row['kind'] == KIND
               and row.get('destination_summary', {}).get('sha256') == expected_sha256]
    require(bool(current), 'current_receipt_required')
    receipt = current[-1]['receipt']
    packet, file_hash = _nonsecret_json(Path(receipt['path']))
    require(receipt['sha256'] == file_hash and summary(packet)['sha256'] == expected_sha256, 'receipt_changed')
    return packet


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('capture')
    for field in ('target', 'authored', 'effective', 'output'):
        create.add_argument('--' + field, type=Path, required=True)
    inspect = commands.add_parser('inspect')
    inspect.add_argument('--packet', type=Path, required=True)
    args = parser.parse_args(argv)
    from guided_workflow import _nonsecret_json
    from source_adapters.filesystem import new_json_output
    try:
        if args.command == 'capture':
            packet = capture(*(_nonsecret_json(getattr(args, key))[0] for key in ('target', 'authored', 'effective')))
            result = summary(packet)
            with new_json_output(args.output) as write:
                write(packet)
        else:
            result = summary(_nonsecret_json(args.packet)[0])
        print(json.dumps({'status': 'reviewable', **result}))
        return 0
    except (ValueError, OSError, TypeError, KeyError) as exc:
        code = str(exc)
        print(json.dumps({'status': 'provisional', 'code': code if code.startswith(('destination.', 'identity.', 'inventory.')) and len(code) < 120 else 'destination.invalid_input'}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
