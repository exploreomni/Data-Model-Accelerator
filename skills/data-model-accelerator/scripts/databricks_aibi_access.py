"""Scoped AI/BI reader capabilities. All sessions and grants belong to the trusted host."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import secrets
import time


_spec = importlib.util.spec_from_file_location('databricks_aibi_migration',
                                              Path(__file__).with_name('databricks_aibi_migration.py'))
pilot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pilot)
reader = pilot._local('databricks_aibi_reader')
digest, pin, text = pilot.digest, pilot._pin, pilot._text
ROUTES = {'metadata': ('mcp', 'cli', 'api'), 'results': ('mcp', 'cli', 'api', 'browser'),
          'browser': ('browser',), 'files': ('mcp', 'cli', 'api', 'browser')}
STEPS = {
    'source_available': 'Confirm the source workspace and the read method for this dashboard.',
    'source_checked': 'Review the selected draft inventory before confirming the migration scope.',
    'published_evidence_required': 'Keep the published selection and supply independent content evidence for this publication.',
    'reader_required': 'Use an approved reader for this operation or keep the supplied export for offline review.',
    'permission_required': 'Confirm the account and requested read in the signed-in workspace.',
    'source_changed': 'Review the changed dashboard version before continuing with this project.',
    'coverage_required': 'Check the selected dashboard and complete listing with the workspace owner.',
    'budget_reached': 'Keep the current assessment and review the time or query budget before continuing.',
    'evidence_required': 'Check the signed-in reader and refresh the missing evidence for this project.',
    'cancelled': 'The check stopped. Resume this project when you are ready.',
}


class Hold(reader.ReadHold):
    """Only a fixed reason code can appear in the chat response."""


def require(ok, code='evidence_required'):
    if not ok:
        raise Hold(code)


def reply(status, steps=STEPS, **summary):
    if status not in steps:
        status = 'evidence_required'
    return dict(status=status, next_step=steps[status], production_ready=False, target_write_authority=False,
                migration_accepted=False, authorizes_read=False, authorizes_write=False, **summary)


def invoke(method, payload):
    """Bind every response to the exact private request. Never echo raw host errors."""
    require(callable(method), 'reader_required')
    request = dict(payload, nonce=secrets.token_hex(32))
    binding = digest(request)
    answer = method(deepcopy(request))
    require(type(answer) is dict and answer.get('binding_sha256') == binding)
    return deepcopy({k: v for k, v in answer.items() if k != 'binding_sha256'})


def capabilities(host, scope, operations):
    """Inspect installed readers locally, without sign-in, discovery traffic or automatic fallback."""
    result = invoke(getattr(host, 'inspect_databricks_aibi_access', None),
                    dict(scope=scope, operations=operations, read_only=True))
    require(result.keys() == {'mode', 'readers'} and result['mode'] in ('rehearsal', 'connected')
            and type(result['readers']) is dict and result['readers'].keys() == operations.keys(), 'reader_required')
    for side, requested in operations.items():
        readers = result['readers'][side]
        require(type(readers) is dict and readers.keys() == set(requested), 'reader_required')
        for op, options in readers.items():
            require(type(options) is dict and options and options.keys() <= set(ROUTES[op])
                    and all(pin(p) for p in options.values()), 'reader_required')
    return result


def choices(info):
    return {side: {op: sorted(options) for op, options in entries.items()}
            for side, entries in info['readers'].items()}


class Reads:
    """Independent approvals per side and operation. No host method is selected by the source."""
    def __init__(self, host, scope, info, seconds, expires):
        self.host = host
        self.mode = info['mode']
        self.scope = digest([scope, info])
        self.deadline = time.monotonic() + seconds
        self.expires = expires
        self.grants = {}
        self.run = secrets.token_hex(32)
        approvals = set()
        for side, entries in info['readers'].items():
            for op, options in entries.items():
                self.time_left()
                request = dict(scope_sha256=self.scope, scope=scope, side=side, operation=op,
                               options=options, mode=self.mode, read_only=True, run_sha256=self.run)
                grant = invoke(getattr(host, 'authorize_databricks_aibi', None), request)
                require(grant.keys() == {'route', 'approval_sha256', 'expires_at', 'approved', 'revoked'}
                        and grant['approved'] is True and grant['revoked'] is False and grant['route'] in options
                        and pin(grant['approval_sha256']) and grant['approval_sha256'] not in approvals
                        and type(grant['expires_at']) is int, 'permission_required')
                approvals.add(grant['approval_sha256'])
                self.expires = min(self.expires, grant['expires_at'])
                self.grants[side, op] = dict(operation=op, route=grant['route'], reader_sha256=options[grant['route']],
                                             approval_sha256=grant['approval_sha256'])
        self.time_left()

    def time_left(self):
        require(time.time() < self.expires, 'permission_required')
        left = int(1000 * (self.deadline - time.monotonic()))
        require(left > 0, 'budget_reached')
        return left

    def check(self, side, *operations):
        grants = [self.grants[side, op] for op in operations]
        request = dict(scope_sha256=self.scope, run_sha256=self.run, side=side, grants=grants,
                       mode=self.mode, read_only=True, timeout_ms=self.time_left())
        current = invoke(getattr(self.host, 'verify_databricks_aibi_access', None), request)
        require(current.keys() == {'current', 'revoked'} and current['current'] is True
                and current['revoked'] is False, 'permission_required')
        request['timeout_ms'] = self.time_left()
        return request

    def call(self, callback, side, operations, **params):
        request = self.check(side, *operations)
        response = invoke(callback, dict(request, **params))
        self.time_left()
        return response

    def source(self, dashboard_id, version, batch):
        def fetch(path, query):
            response = self.call(self.host.read_databricks_aibi_metadata, 'source', ['metadata'],
                                 method='GET', path=path, query=query)
            require(response.keys() == {'status', 'body'})
            return response['status'], response['body']

        try:
            return reader.read(fetch, dashboard_id, version, batch=batch)
        except ValueError as error:
            if str(error) == 'databricks_aibi.reader.access_denied':
                raise Hold('permission_required') from None
            raise Hold('coverage_required') from None


def _selected(instance, dashboard_id):
    return text(instance) and not any(c in instance for c in '/\\@') and reader._id(dashboard_id)


def source_scope(interview, *, coordinator, engagement_id, instance, dashboard_id, confirmation_ref):
    """Separate opt-in to inspect the selected metadata. Never synthesize an account or permission."""
    pilot._need(type(interview) is dict and type(interview.get('pilot')) is dict, 'confirm_source')
    pilot_info = interview['pilot']
    pilot._need(interview.get('source') == pilot_info.get('source') == 'databricks_aibi'
                and interview.get('step') in ('capture_inventory', 'offline_inventory', 'published_evidence_required')
                and interview.get('coordinator', coordinator) == coordinator and coordinator in ('oaa', 'dma')
                and pilot_info.get('method') == 'accelerator' and pilot_info.get('treatment') == 'preserve'
                and pilot_info.get('read_only') is True and pilot_info.get('target_write_authority') is False
                and pilot_info.get('selection') in ('batch', 'selected')
                and pilot_info.get('source_version') in ('draft', 'published')
                and text(engagement_id) and text(confirmation_ref) and _selected(instance, dashboard_id),
                'confirm_source')
    return dict(schema='databricks-aibi-inspection.v1', source_platform='databricks_aibi', mode='migration',
                method='accelerator', treatment='preserve', coordinator=coordinator, engagement_id=engagement_id,
                instance=instance, dashboard_id=dashboard_id, selection=pilot_info['selection'],
                version=pilot_info['source_version'], confirmation_sha256=digest(confirmation_ref))


def _inspect(host, scope, run):
    try:
        info = capabilities(host, scope, {'source': ['metadata']})
        if not run:
            return reply('source_available', mode=info['mode'], choices=choices(info), supplied_export=True)
        reads = Reads(host, scope, info, 120, int(time.time()) + 120)
        record = reads.source(scope['dashboard_id'], scope['version'], scope['selection'] == 'batch')
        fresh = reads.source(scope['dashboard_id'], scope['version'], False)
        require(all(record[k] == fresh[k] for k in ('revision', 'normalized_sha256', 'metadata_sha256')),
                'source_changed')
        reads.check('source', 'metadata')
        status = 'published_evidence_required' if scope['version'] == 'published' else 'source_checked'
        return reply(status, mode=reads.mode, coverage=record['coverage'], pages=record['pages'],
                     listed=record['listed'], metadata_sha256=record['metadata_sha256'],
                     inspection_sha256=digest([scope, reads.mode, record]))
    except Hold as error:
        return reply(str(error))
    except KeyboardInterrupt:
        return reply('cancelled')
    except Exception:
        return reply('evidence_required')


def actions(context, host):
    if (type(context) is not dict or context.keys() != {
            'schema', 'source_platform', 'mode', 'method', 'treatment', 'coordinator', 'engagement_id',
            'instance', 'dashboard_id', 'selection', 'version', 'confirmation_sha256'}
            or context['schema'] != 'databricks-aibi-inspection.v1' or context['source_platform'] != 'databricks_aibi'
            or context['mode'] != 'migration' or context['method'] != 'accelerator' or context['treatment'] != 'preserve'
            or context['coordinator'] not in ('oaa', 'dma') or context['selection'] not in ('selected', 'batch')
            or context['version'] not in ('draft', 'published') or not pin(context['confirmation_sha256'])
            or not text(context['engagement_id']) or not _selected(context['instance'], context['dashboard_id'])):
        return {}
    active = deepcopy(context)
    return {'databricks_aibi_source_status': lambda: _inspect(host, active, False),
            'databricks_aibi_read_source': lambda: _inspect(host, active, True)}
