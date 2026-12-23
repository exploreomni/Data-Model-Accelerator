"""Shared migration preflight. Trusted connectors supply private observations; stdout is a summary."""
import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from urllib.parse import quote, urlencode, urlsplit

LIMIT = 16 * 1024 * 1024


def require(ok, code):
    if not ok:
        raise ValueError(code)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                     allow_nan=False, separators=(',', ':')).encode()).hexdigest()


def read_bytes(path, limit=LIMIT):
    path = Path(path).absolute()
    require('..' not in path.parts, 'relative_parent_forbidden')
    if os.name == 'nt':
        spec = importlib.util.spec_from_file_location('migration_windows_files',
                                                      Path(__file__).with_name('windows_files.py'))
        backend = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(backend)
        return backend.read_path(path, limit)
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        with os.fdopen(os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), 'rb') as stream:
            before = os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size <= limit,
                    'bounded_regular_file_required')
            raw = stream.read(limit + 1)
            after = os.fstat(stream.fileno())
            require(len(raw) == before.st_size == after.st_size and before.st_ctime_ns == after.st_ctime_ns,
                    'file_changed_during_read')
            return raw
    finally:
        os.close(fd)


def load_json(path):
    def pairs(items):
        obj = {}
        for key, value in items:
            require(key not in obj, 'duplicate_json_key')
            obj[key] = value
        return obj
    def invalid(_):
        raise ValueError('invalid_json_number')
    try:
        text = read_bytes(path).decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ValueError('I couldn’t read the selected JSON as UTF-8. Please choose a fresh UTF-8 export.') from None
    return json.loads(text, object_pairs_hook=pairs, parse_constant=invalid)


def credential_names(names):
    require(isinstance(names, list) and len(names) <= 128
            and all(isinstance(k, str) and re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,127}', k) for k in names)
            and len(set(names)) == len(names), 'invalid_credential_names')
    return names


def load_env(raw, names):
    """Return allowlisted values to the caller in memory. No shell, interpolation, or env mutation."""
    result = {}
    credential_names(names)
    try:
        lines = raw.decode('utf-8-sig').splitlines()
    except UnicodeDecodeError:
        raise ValueError('Please save the private file as UTF-8 in the local editor. Keep keys out of chat.') from None
    for line in lines:
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        match = re.fullmatch(r'(?:export[ \t]+)?([A-Za-z_][A-Za-z_0-9]*)[ \t]*=(.*)', line)
        require(match, 'invalid_env_assignment')
        name, value = match.groups()
        if name not in names:
            continue
        value = value.strip()
        if value.startswith(("'", '"')):
            require(len(value) >= 2 and value[-1] == value[0], 'invalid_env_quoting')
            value = value[1:-1]
        require(name not in result and '\0' not in value, 'invalid_or_duplicate_env_assignment')
        result[name] = value
    return result


def read_only_clone(path):
    """Inspect every effective fetch/push remote locally. Never fetch, switch or change configuration."""
    root = Path(path).resolve(strict=True)
    def git(*args):
        p = subprocess.run(['git', '-C', str(root), *args],
                           capture_output=True, timeout=10, check=False)
        require(p.returncode == 0, 'clone_remotes_unavailable')
        return p.stdout.decode('utf-8').splitlines()
    top = git('rev-parse', '--show-toplevel')
    require(len(top) == 1 and Path(top[0]).resolve(strict=True) == root, 'source_clone_root_required')
    revision = git('rev-parse', '--verify', 'HEAD')
    require(len(revision) == 1 and re.fullmatch(r'(?:[a-f0-9]{40}|[a-f0-9]{64})', revision[0]), 'source_revision_required')
    clean = subprocess.run(['git', '--no-optional-locks', '-c', 'core.fsmonitor=false', '-C', str(root),
                            'status', '--porcelain=v1', '--untracked-files=all', '--ignore-submodules=none'],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15, check=False)
    require(clean.returncode==0 and not clean.stdout, 'source_checkout_differs_from_revision')
    remotes = git('remote')
    require(remotes and len(remotes) <= 100, 'clone_remotes_missing')
    for remote in remotes:
        require(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}', remote), 'invalid_remote_name')
        fetch = git('remote','get-url', '--all', remote)
        push = git('remote','get-url', '--push', '--all', remote)
        require(fetch and push and all(url == 'disabled://push' for url in push), 'disable_all_source_push_urls')
    return {'status': 'push_urls_disabled', 'remote_count': len(remotes), 'revision': revision[0]}


def runtime_profile(full):
    result = {'isolated': bool(sys.flags.isolated), 'version': list(sys.version_info[:3]),
              'profile': 'model-parsers' if full else 'stdlib', 'missing_or_different': []}
    if full:
        # Read distribution metadata only. The release manifest is derived from the existing model lock.
        require(sys.version_info[:2] == (3, 12) and sys.prefix != sys.base_prefix,
                'use_isolated_python312_virtual_environment')
        lock = Path(__file__).with_name('requirements-migration-parsers.txt')
        pins = re.findall(r'^([a-zA-Z0-9_-]+)==([^ \\\r\n]+)', read_bytes(lock).decode(), re.M)
        require(len(pins) == 2 and {name.casefold() for name, _ in pins} == {'pyyaml', 'sqlglot'},
                'invalid_parser_profile')
        for name, version in pins:
            try:
                present = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                present = None
            if present != version:
                result['missing_or_different'].append(name)
    return result


def parser_readiness():
    """Metadata only. No import of a parser, credential read, install or remote probe."""
    try:
        profile = runtime_profile(True)
    except (ValueError, OSError, TypeError):
        profile = None
    ready = bool(profile and profile['isolated'] and not profile['missing_or_different'])
    return dict(status='ready' if ready else 'runtime_not_ready', profile='model-parsers',
                python_required='3.12', missing_or_different=profile['missing_or_different'] if profile else [],
                install_authorized=False, message=(
                    'The parser environment is available. Check approval before use.' if ready else
                    'Reading this model needs an approved, isolated Python 3.12 environment with the reviewed '
                    'PyYAML and SQLGlot versions. I can check an existing environment or help set one up '
                    'with your approval. You can also continue planning without parsing the model.'))


def unique_strings(value, code, allow_empty=False):
    require(isinstance(value, list) and len(value) <= 100000 and (value or allow_empty)
            and all(isinstance(item, str) and item.strip() and len(item) <= 1024 for item in value)
            and len(set(value)) == len(value), code)
    return sorted(value)


def assess(spec, credentials, *, clone=None, full=False):
    require(spec.get('schema') == 'migration-preflight-request.v1', 'unsupported_preflight_request')
    mappings = spec['access_mappings']
    require(isinstance(mappings, list) and len(mappings) <= 128, 'invalid_access_mappings')
    keys = unique_strings([m['key'] for m in mappings], 'duplicate_access_mapping', allow_empty=True)
    require('__joint__' not in keys, 'reserved_scope_key')
    if not keys:
        require(spec.get('access_model') == 'confirmed_unrestricted' and all(
            spec.get(role, {}).get('unrestricted_evidence_ref') for role in ('source', 'target')),
            'explicit_unrestricted_evidence_required')
    needs = credential_names(spec.get('credential_names', []))
    result = {'schema': 'migration-preflight.v1', 'runtime': runtime_profile(full),
              'principals': {}, 'access_scopes': [], 'findings': [], 'warnings': [],
              'missing_credentials': [n for n in needs if not credentials.get(n)],
              'source_clone': {'status': 'not_supplied'}, 'write_authorized': False,
              'access_model': 'mapped' if keys else 'confirmed_unrestricted',
              'evidence_sha256': digest(spec)}
    if not result['runtime']['isolated'] or result['runtime']['missing_or_different']:
        result['findings'].append('runtime_not_ready')
    if result['missing_credentials']:
        result['findings'].append('required_credentials_missing')
    source_mode = spec.get('source_mode', 'read_only_clone')
    require(source_mode in ('read_only_clone','retained_capture'), 'unsupported_source_mode')
    approved_captures = unique_strings(spec.get('source_artifact_sha256s', []), 'invalid_artifact_pin_set', allow_empty=True)
    require(all(re.fullmatch(r'[a-f0-9]{64}', pin) for pin in approved_captures), 'invalid_source_artifact_sha256')
    source_evidence = {'mode':source_mode, 'artifact_sha256s':approved_captures}
    for role in ('source','target'):
        name = role + '_origin'
        if name in spec:
            origin = spec[name]
            parsed = urlsplit(origin)
            require(parsed.scheme == 'https' and parsed.hostname and not parsed.path and not parsed.query
                    and not parsed.fragment and not parsed.username and not parsed.password,
                    'exact_https_origin_required')
            if spec.get(role, {}).get('origin') != origin:
                result['findings'].append(role + '_origin_observation_differs')
            source_evidence[name] = origin
    if 'target_model_id' in spec:
        model = spec['target_model_id']
        require(isinstance(model, str) and model.strip(), 'invalid_model_id')
        if spec.get('target', {}).get('model_id') != model:
            result['findings'].append('target_model_observation_differs')
        source_evidence['target_model_id'] = model
    result['source_evidence'] = source_evidence
    if source_mode == 'read_only_clone' and clone:
        try:
            result['source_clone'] = read_only_clone(clone)
            source_evidence['revision'] = result['source_clone']['revision']
        except (ValueError, OSError, subprocess.SubprocessError):
            result['findings'].append('source_clone_unverified_or_push_enabled')
    elif source_mode == 'read_only_clone':
        result['findings'].append('source_clone_required')
    else:
        if not re.fullmatch(r'[0-9a-f]{64}', str(spec.get('source_capture_sha256', ''))):
            result['findings'].append('source_capture_pin_missing')
        else:
            source_evidence['capture_sha256'] = spec['source_capture_sha256']
            if 'source_artifact_sha256s' not in spec:
                source_evidence['artifact_sha256s'] = [spec['source_capture_sha256']]
        result['warnings'].append('capture_only_check_inherited_rules_against_source_evidence')
    for role in ('source','target'):
        identity = spec.get(role, {})
        if not all(isinstance(identity.get(k), str) and identity[k].strip() for k in ('principal_ref','evidence_ref')):
            result['findings'].append(role + '_identity_not_observed')
            continue
        result['principals'][role] = {'principal_ref': identity['principal_ref'], 'evidence_ref': identity['evidence_ref']}
        if not keys:
            result['principals'][role]['unrestricted_evidence_ref'] = identity['unrestricted_evidence_ref']
        if role == 'source':
            if not isinstance(identity.get('groups'), list):
                result['findings'].append('group_membership_not_observed')
            else:
                groups = unique_strings(identity['groups'], 'invalid_group_ids', allow_empty=True)
                result['principals'][role].update(group_count=len(groups), group_set_sha256=digest(groups))
    marginals = {'source':{}, 'target':{}}
    for mapping in mappings:
        row = {'key': mapping['key']}
        for role in ('source', 'target'):
            field = mapping[role]
            item = spec.get(role, {}).get('attributes', {}).get(field, {})
            members = item.get('visible_members')
            if (not item.get('predicate') or not isinstance(item['predicate'], str)
                    or item.get('value') in (None,'',[]) or item.get('complete') is not True
                    or not isinstance(members, list)):
                result['findings'].append(role + '_attribute_or_visible_population_unverified:' + mapping['key'])
                continue
            items = unique_strings(members, 'invalid_visible_member_ids', allow_empty=True)
            marginals[role][mapping['key']] = set(items)
            if not items and mapping.get('allow_empty') is not True:
                result['findings'].append(role + '_unexpected_empty_scope:' + mapping['key'])
            row.update({role + '_members_sha256': digest(items), role + '_count': len(items),
                        role + '_attribute_sha256': digest(item['value']),
                        role + '_predicate_sha256': digest(item['predicate'])})
        if row.get('source_members_sha256') != row.get('target_members_sha256'):
            result['findings'].append('visible_populations_differ:' + mapping['key'])
        result['access_scopes'].append(row)
    if len(keys) > 1:
        # Equal per-attribute sets can still describe different allowed combinations.
        row = {'key': '__joint__'}
        for role in ('source', 'target'):
            observation = spec.get(role, {}).get('joint_scope', {})
            tuples = observation.get('members')
            valid = (observation.get('complete') is True and observation.get('keys') == keys
                     and isinstance(observation.get('predicate'), str) and observation['predicate'].strip()
                     and isinstance(tuples, list) and len(tuples) <= 100000 and all(
                         isinstance(t, list) and len(t) == len(keys) and all(isinstance(v, str) and v for v in t)
                         for t in tuples))
            if not valid:
                result['findings'].append(role + '_joint_population_unverified')
                continue
            entries = sorted(tuple(t) for t in tuples)
            require(len(set(entries)) == len(entries), 'duplicate_visible_tuple')
            if any(value not in marginals[role].get(key, ()) for entry in entries for key, value in zip(keys, entry)):
                result['findings'].append(role + '_joint_scope_exceeds_attribute_population')
            row.update({role + '_members_sha256': digest(entries), role + '_count': len(entries),
                        role + '_predicate_sha256': digest(observation['predicate'])})
            if not entries and not all(m.get('allow_empty') is True for m in mappings):
                result['findings'].append(role + '_empty_joint_population')
        if row.get('source_members_sha256') != row.get('target_members_sha256'):
            result['findings'].append('joint_visible_populations_differ')
        result['access_scopes'].append(row)
    if spec.get('model_git',{}).get('base_branch_present') is False:
        result['warnings'].append('model_git_base_missing_admin_initialize_and_verify_model_readback')
    if 'model_git' in spec and spec['model_git'].get('base_branch_present') is None:
        result['warnings'].append('model_git_base_unverified_check_read_access')
    if 'contribution' in spec:
        c = spec['contribution']
        if not (c.get('active_account') and c.get('expected_repository') and
                c.get('observed_repository') == c['expected_repository'] and
                c.get('viewer_permission') in ('WRITE','MAINTAIN','ADMIN')):
            result['warnings'].append('check_active_contributor_identity_and_repository_permission')
    result['parity_ready'] = not result['findings']
    return result


def looker_account(host, principal, attribute_ids):
    """Collect the authenticated account and only the requested effective attributes with fixed GET routes."""
    require(isinstance(attribute_ids, dict) and len(attribute_ids) <= 128 and
            all(isinstance(v,str) and re.fullmatch(r'[0-9]{1,24}',v) for v in attribute_ids.values())
            and len(set(attribute_ids.values())) == len(attribute_ids), 'invalid_looker_attribute_ids')
    uid = principal.get('observed_user_id')
    require(isinstance(uid,str) and re.fullmatch(r'[0-9]{1,24}',uid), 'observed_looker_account_id_required')
    binding = {'operation':'read_effective_looker_attributes','principal_ref':principal['principal_ref'],
               'origin':principal['origin'],'user_id':uid,'attribute_ids':sorted(attribute_ids.values())}
    require(host.authorize(binding) is True, 'qualified_account_read_required')
    def get(path):
        status, raw = host.request('source','GET','/api/4.0' + path,None)
        require(status == 200 and isinstance(raw,bytes) and len(raw)<=1024*1024, 'looker_identity_read_unavailable')
        return json.loads(raw)
    user=get('/user?fields=id,group_ids')
    require(isinstance(user,dict) and user.get('id') == uid, 'authenticated_looker_account_changed')
    groups=unique_strings(user.get('group_ids'), 'group_membership_not_observed', allow_empty=True)
    if not attribute_ids:
        return groups, {}
    query = urlencode({'fields':'name,user_attribute_id,value,value_is_hidden','user_attribute_ids':','.join(
        sorted(attribute_ids.values())), 'include_unset':'true', 'all_values':'false'})
    rows=get('/users/' + quote(uid,safe='') + '/attribute_values?' + query)
    require(isinstance(rows,list) and len(rows)<=len(attribute_ids), 'invalid_effective_attribute_response')
    values={}
    for row in rows:
        name=row['name']
        require(name in attribute_ids and row['user_attribute_id']==attribute_ids[name] and name not in values,
                'wrong_or_duplicate_effective_attribute')
        values[name]=row.get('value') if row.get('value_is_hidden') is False else None
    return groups,values


def collect(spec, host):
    """Read through a qualified operator connection. Host scopes and secrets stay outside the request."""
    result = dict(spec)
    for role in ('source', 'target'):
        principal = host.current_principal(role)
        require(isinstance(principal, dict) and principal.get('principal_ref') and principal.get('evidence_ref'),
                'principal_observation_required')
        identity = {k: principal[k] for k in ('principal_ref', 'evidence_ref', 'unrestricted_evidence_ref', 'origin', 'model_id') if k in principal}
        account_values = None
        if role == 'source' and 'looker_attribute_ids' in spec:
            ids = spec['looker_attribute_ids']
            require(set(ids) == {m['source'] for m in spec['access_mappings']}, 'looker_attribute_scope_differs')
            identity['groups'],account_values = looker_account(host, principal, ids)
        elif role == 'source':
            identity['groups'] = host.groups(principal['principal_ref'])
        identity['attributes'] = {}
        for mapping in spec['access_mappings']:
            field = mapping[role]
            observed = dict(host.effective_attribute(role, principal['principal_ref'], field))
            if account_values is not None:
                require('value' not in observed or observed['value'] == account_values.get(field),
                        'effective_attribute_observations_differ')
                observed['value'] = account_values.get(field)
            identity['attributes'][field] = observed
        if len(spec['access_mappings']) > 1:
            identity['joint_scope'] = host.joint_scope(role, principal['principal_ref'], sorted(
                spec['access_mappings'], key=lambda m: m['key']))
        result[role] = identity
    return result


def model_git_probe(remote, branch):
    """Read only a configured model repository branch; an inaccessible repo remains unknown."""
    parsed = urlsplit(remote)
    require(parsed.scheme == 'https' and parsed.hostname and parsed.path.strip('/')
            and not any((parsed.username, parsed.password, parsed.query, parsed.fragment))
            and not any(ord(c) < 33 for c in remote), 'clean_https_model_remote_required')
    require(isinstance(branch, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./-]{0,254}', branch)
            and '..' not in branch and not branch.endswith(('/', '.lock')), 'invalid_git_branch')
    ref = 'refs/heads/' + branch
    proc = subprocess.run(['git', '-c','protocol.allow=never', '-c','protocol.https.allow=always',
                           '-c','http.followRedirects=false','ls-remote','--exit-code','--heads',remote,ref],
                          capture_output=True, timeout=15, env={**os.environ, 'GIT_TERMINAL_PROMPT':'0'})
    if proc.returncode == 2 and not proc.stdout.strip():
        return {'base_branch_present':False}
    if proc.returncode == 0 and re.fullmatch(rb'(?:[0-9a-f]{40}|[0-9a-f]{64})\t' + re.escape(ref.encode()) + rb'\s*',
                                             proc.stdout):
        return {'base_branch_present':True}
    return {'base_branch_present':None}


def contribution_check(repository):
    require(isinstance(repository, str) and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository)
            and not repository.startswith('-'), 'invalid_repository')
    def gh(*args):
        response = subprocess.run(['gh', *args], capture_output=True, timeout=15, check=False)
        require(response.returncode == 0, 'contributor_check_unavailable')
        return response.stdout.decode().strip()
    identity = gh('api','user','--jq','.login')
    observed = json.loads(gh('repo','view',repository,'--json','nameWithOwner,viewerPermission'))
    return {'active_account': identity, 'expected_repository': repository.casefold(),
            'observed_repository': observed['nameWithOwner'].casefold(), 'viewer_permission': observed['viewerPermission']}


class ProfileFieldsError(ValueError):
    """Only a fixed public guide may be displayed for an invalid name selection."""


def _credential_presence(spec, args):
    """Check locally selected profiles without copying values into the assessment."""
    names = credential_names(spec.get('credential_names', []))
    present = {name: bool(os.environ.get(name)) for name in names}
    selections = []
    if args.source_api_profile is not None:
        provider, separator, label = args.source_api_profile.partition('=')
        require(separator and provider != 'omni', 'invalid_source_profile')
        selections.append(('source', provider, label))
    if args.omni_api_profile is not None:
        selections.append(('target', 'omni', args.omni_api_profile))
    if args.env_file:
        require(not selections, 'choose_env_or_profiles')
        values = load_env(read_bytes(args.env_file, 1024 * 1024), names)
        present.update({key: bool(value) for key, value in values.items()})
    if selections:
        path = Path(__file__).resolve().with_name('api_setup.py')
        module = importlib.util.spec_from_file_location('preflight_api_setup', path)
        helper = importlib.util.module_from_spec(module)
        module.loader.exec_module(helper)
        for role, provider, label in selections:
            origin = spec.get(role + '_origin')
            needed = set(names).intersection(helper.KEYS.get(provider, ()))
            if provider in helper.KEYS and (not needed or
                    (provider == 'looker' and not helper._valid(provider, needed))):
                raise ProfileFieldsError(helper.profile_field_guide(provider, credential_names=names)['message'])
            require(needed and origin and spec[role].get('origin') == origin, 'unbound_profile')
            # Replace even missing optional keys. Never combine credentials for
            # one account with values inherited from another host session.
            available = set(helper.credentials(provider, label, origin))
            if provider == 'looker' and needed != available:
                raise ProfileFieldsError(helper.profile_field_guide(provider, credential_names=names)['message'])
            present.update({name: name in available for name in needed})
    return present


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', required=True)
    parser.add_argument('--env-file')
    parser.add_argument('--source-api-profile', help='Explicit provider=profile for the observed source origin')
    parser.add_argument('--omni-api-profile', help='Explicit profile for the observed Omni target origin')
    parser.add_argument('--clone')
    parser.add_argument('--model-parsers', action='store_true')
    parser.add_argument('--model-git-remote', help='Optional approved HTTPS model Git remote to inspect read-only')
    parser.add_argument('--model-git-branch', help='Configured model repository base branch')
    parser.add_argument('--contribution-repository', help='Optional read-only check with the existing GitHub CLI')
    args = parser.parse_args()
    if args.model_parsers:
        check = parser_readiness()
        if check['status'] != 'ready':
            print(json.dumps(dict(schema='migration-preflight.v1', runtime=check, parity_ready=False,
                                  findings=['runtime_not_ready'], write_authorized=False, message=check['message'])))
            return 1
    try:
        spec = load_json(args.request)
        credentials = _credential_presence(spec, args)
        if args.model_git_remote or args.model_git_branch:
            require(args.model_git_remote and args.model_git_branch, 'model_remote_and_branch_required')
            spec['model_git'] = model_git_probe(args.model_git_remote, args.model_git_branch)
        if args.contribution_repository:
            spec['contribution'] = contribution_check(args.contribution_repository)
        result = assess(spec, credentials, clone=args.clone, full=args.model_parsers)
    except ProfileFieldsError as error:
        parser.exit(2, 'The request and private profile use different field names. ' + str(error) + '\n')
    except (ValueError, KeyError, TypeError, AttributeError, OSError, subprocess.SubprocessError):
        parser.exit(2, 'Migration preflight could not verify the supplied inputs. Check the request schema and local paths.\n')
    print(json.dumps(result, indent=2))
    return 0 if result['parity_ready'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
