"""Drive two scoped Lightdash pilot readers supplied by a qualified desktop host.

No credentials, browser launch, arbitrary tool calls or durable state. Each side
observes a whole report state once. Only the host can authenticate observations.
"""
from contextlib import ExitStack, contextmanager
from copy import deepcopy
import hashlib
from pathlib import Path


READS = ('inspect_lightdash_desktop', 'authorize_lightdash_validation',
         'open_lightdash_session', 'read_lightdash_validation_receipt')
STEPS = {
    'rehearsal_available': 'Only a rehearsal is available here. Would you like to try it with sample data?',
    'receipt_pending': 'Resume the desktop checks in the signed-in workspace to verify the last result before repeating it.',
    'lightdash_sign_in': 'Sign in to the selected Lightdash project, then resume the comparison here.',
    'omni_sign_in': 'Sign in to the selected private Omni workspace, then resume the comparison here.',
    'accounts_required': 'Ask the model owner to connect the approved test accounts for all four access checks.',
    'snapshot_required': 'Choose the same data snapshot for both reports before comparing them.',
    'restore_required': 'Check the temporary report sessions with the workspace owner before trying again.',
    'coverage_required': 'Refresh the private verification records for this pilot before counting desktop checks.',
    'coverage_pending': 'Run the remaining checks on the listed desktops using the same reviewed reports and data.',
    'coverage_complete': 'All six desktop checks are recorded. Review the private evidence with the owner.',
}
BLOCKERS = {'lightdash_sign_in', 'omni_sign_in', 'accounts_required', 'snapshot_required',
            'private_target_required', 'control_required', 'authorization_required', 'restore_required'}


def scope(plan, grant, digest):
    """Common across desktops, distinct across decisions, changes and comparison versions."""
    scripts = ('lightdash_desktop', 'lightdash_validation', 'lightdash_results', 'lightdash_coverage')
    versions = {name: hashlib.sha256(Path(__file__).with_name(name + '.py').read_text(
        encoding='utf-8').encode()).hexdigest() for name in scripts}
    return digest(['lightdash-desktop.v1', versions, plan, grant['snapshot_sha256'], grant['targets']])


class IncompleteRestore(Exception):
    pass


class UnexpectedMarks(Exception):
    pass


def _require(ok):
    if not ok:
        raise ValueError('invalid desktop observation')


def _render(view, digest):
    if view == {'state': 'disabled'}:
        return view
    features = ('layout', 'labels', 'marks', 'formatting', 'interactions')
    _require(type(view) is dict and set(view) == {'state', 'clipped', 'unexpected_scroll', *features})
    if view['state'] in ('denied', 'empty') and view['marks']:
        raise UnexpectedMarks()
    normalized = view.copy()
    for name in features:
        # Semantic observations in display order, never precomputed hashes from a tile.
        values = view[name]
        _require(type(values) is list and all(type(v) is dict and v for v in values))
        _require(values or name == 'interactions' or view['state'] in ('empty', 'denied'))
        normalized[name] = digest(values)
    return normalized


def observations(request, response, digest):
    """Normalize a signed-in state read. Hosts can replay this on their retained evidence."""
    keys = {'document_id', 'revision', 'snapshot_sha256', 'subject_ref'}
    _require(type(response) is dict and set(response) == {'binding_sha256', 'placements', *keys}
             and response['binding_sha256'] == digest(request))
    placements = response['placements']
    _require(type(placements) is dict and placements.keys() == set(request['placements']))
    common = {name: response[name] for name in keys}
    result = {}
    for tile_id, item in placements.items():
        _require(type(item) is dict and set(item) == {'result', 'filters', 'render', 'evidence_sha256'})
        case = {key: request[key] for key in ('run_sha256', 'side', 'asset', 'role', 'state', 'control_id')}
        case['tile_id'] = tile_id
        result[tile_id] = dict(common, **item, binding_sha256=digest(case))
        result[tile_id]['render'] = _render(item['render'], digest)
    return result


def _restore(reader, binding, digest):
    request = {'session_sha256': digest(binding)}
    try:
        proof = reader.restore(deepcopy(request))
        if (type(proof) is dict and set(proof) == {'binding_sha256', 'restored'}
                and proof['binding_sha256'] == digest(request) and proof['restored'] is True):
            return
    except Exception:
        pass
    raise IncompleteRestore()


class _Pair:
    def __init__(self, host, stack, binding, placements, digest, check_current):
        self.host, self.stack, self.binding = host, stack, binding
        self.placements, self.digest = placements, digest
        self.check_current = check_current
        self.readers = {}
        self.pending = {}

    def read_lightdash_validation_case(self, request):
        side = request['side']
        if side not in self.readers:
            binding = dict(self.binding, side=side)
            reader = self.host.open_lightdash_session(deepcopy(binding))
            _require(all(reader is not other for other in self.readers.values()))
            self.stack.callback(_restore, reader, binding, self.digest)
            _require(all(callable(getattr(reader, name, None)) for name in ('read_state', 'restore')))
            self.readers[side] = reader
        # Consume every placement exactly once before moving a control again.
        if not self.pending.get(side):
            state = dict(self.binding, side=side, state=request['state'],
                         control_id=request['control_id'], placements=self.placements)
            self.check_current()
            response = deepcopy(self.readers[side].read_state(deepcopy(state)))
            self.check_current()
            self.pending[side] = observations(state, response, self.digest)
        return self.pending[side].pop(request['tile_id'])


@contextmanager
def sessions(host, scope_sha256, run, asset, role, placements, digest, check_current):
    binding = dict(scope_sha256=scope_sha256, run_sha256=run, asset=asset, role=role)
    # Never allow a provider's context manager to suppress a failed comparison.
    with ExitStack() as stack:
        pair = _Pair(host, stack, binding, placements, digest, check_current)
        yield pair
        _require(not any(pair.pending.values()))
