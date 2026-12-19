"""Private interview summary shared by both coordinators. Never parse Markdown as instructions."""
import hashlib
import html
import json
import re


NAME = 'decisions.md'
MAX_BYTES = 256 * 1024
# Only material decisions shared across an engagement belong here. Keep raw chat,
# identities, individual assets and authorization records in their existing stores.
TOPICS = {
    'brief': 'Original request',
    'goal': 'Outcome', 'scope': 'Scope', 'preserve': 'Keep unchanged',
    'change': 'Requested changes', 'success': 'How to verify success',
    'audience': 'Audience', 'constraints': 'Constraints', 'presentation': 'Presentation',
    'connection_preference': 'Connection preference', 'browser_qa': 'Browser comparison',
    'tracker': 'Priority workbook', 'source_description': 'Source clarification',
    'destination_reason': 'Reason for the selected output',
}
DRAFT_KIND = 'omni_interview_draft.v1'
DRAFT_TOPICS = {'work_type': 'Work requested', 'source_platform': 'Source tool',
                'treatment': 'Migration approach', 'destination': 'Output format'}
PRIVATE = {'brief', 'connection_preference', 'tracker', 'browser_qa', 'source_description', 'destination_reason'}
SECRET = re.compile(r'(?i)-----BEGIN|://|(?:password|passwd|api[ _-]?key|credential|secret|token|authorization)\s*["\x27]?\s*[:=]|\bbearer\s+\S+|\b(?:AKIA|ASIA)[A-Z0-9]{16}|(?:gh[pousr]_|sk-)[\w-]{12,}')
REF = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}')
MISSING = {'unknown', 'tbd', 'unspecified', 'not sure', 'unavailable', 'none available', 'pending', ''}
MODEL_FIELDS = ('engagement_type', 'priority_domain', 'modeling_scope', 'migration_scope',
                'framework', 'warehouse', 'semantic_target', 'deliverables', 'audience',
                'retained_behavior', 'corrected_behavior', 'input_handling')


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def _text(value):
    _require(type(value) is str and 0 < len(value.strip()) <= 500 and not SECRET.search(value)
             and all(c.isprintable() for c in value),
             'Use a short, single-line decision without links, secrets or credentials.')
    return value.strip()


def _display(value):
    if type(value) is list:
        if not value:
            return 'None requested'
        if not all(isinstance(x, str) for x in value):
            return None
        value = ', '.join(value)
    if not isinstance(value, str) or value.strip().casefold() in MISSING:
        return None
    if len(value) > 500 or SECRET.search(value) or not value.isprintable():
        return 'See the private structured answer'
    return value.strip()


def _validate(item, *, draft=False):
    _require(type(item) is dict and set(item) in (set(('id', 'status', 'value', 'ref')),
             set(('id', 'status', 'value', 'ref', 'reason'))) and isinstance(item['id'], str)
             and (item['id'] in TOPICS or (draft and item['id'] in DRAFT_TOPICS))
             and item['status'] in ('confirmed', 'proposed', 'open')
             and isinstance(item['ref'], str) and REF.fullmatch(item['ref']) and not SECRET.search(item['ref']),
             'Expected an interview topic, status, short value and nonsecret evidence reference.')
    _text(item['value'])
    if 'reason' in item:
        _text(item['reason'])


def revise(state, request):
    """Optimistic concurrency for chat answers. Operational choices stay in native records."""
    _require(isinstance(request, dict) and set(request) == {'revision', 'items'}
             and request['revision'] == context(state)['revision'], 'Interview changed. Read current decisions first.')
    items = request['items']
    _require(isinstance(items, list) and 0 < len(items) <= len(TOPICS) + (len(DRAFT_TOPICS) if state.get('kind') == DRAFT_KIND else 0), 'Send one update per topic.')
    seen = set()
    prior = state['interview_log']
    current = {item['id']: item for item in prior}
    route = state.get('migration_route') or state.get('coordinator_handoff') or {}
    shared = route.get('interview') or state.get('upstream_interview') or {}
    inherited = {item['id']: item for item in shared.get('items', [])}
    updates = []
    for item in items:
        _validate(item, draft=state.get('kind') == DRAFT_KIND)
        key = item['id']
        _require(key not in seen, 'Send one update per topic.')
        seen.add(key)
        _require(current.get(key, {}).get('status') != 'confirmed' or item['status'] == 'confirmed',
                 'Keep the confirmed answer until the user confirms a correction.')
        if key in inherited:
            _require(inherited[key] == item, 'Reconcile this answer with the original coordinator before continuing.')
            continue
        if current.get(key) != item:
            updates.append(dict(item))
    _require(len(prior) + len(updates) <= 512, 'Interview history is full. Retain this project for review.')
    state['interview_log'] = [*prior, *updates]


def handoff(state):
    """Send only current, cross-team decisions. No optional setup, approvals or proposals."""
    _require(state.get('kind') != DRAFT_KIND, 'Finish the interview before handing off work.')
    selected = {row['id']: row for row in state.get('interview_log', [])}
    rows = [item for key, item in selected.items() if key not in PRIVATE | {'presentation'}
            and item['status'] == 'confirmed']
    if rows:
        value = dict(origin=state.get('engagement_id') or state.get('id'), items=rows)
        return dict(value, revision=_hash(value))


def check_handoff(value, origin):
    _require(type(value) is dict and type(value.get('items')) is list
             and 0 < len(value['items']) <= len(TOPICS), 'Invalid interview handoff.')
    for row in value['items']:
        _validate(row)
    _require(value == handoff(dict(id=origin, interview_log=value['items'])),
             'Recheck the interview handoff with its original coordinator.')


def open_questions(log):
    current = {item['id']: item for item in log}
    return [entry['value'] for entry in current.values() if entry['status'] == 'open']


def context(state, role=None):
    """Hash the selected decision scope. Operational state and timestamps are excluded."""
    model = 'engagement_id' in state
    route = state.get('migration_route') or state.get('coordinator_handoff') or {}
    coordinator = route.get('coordinator') or ('dma' if model or state.get('dma_continuation') else 'oaa')
    identity = state['engagement_id'] if model else state['id']
    rows = []
    waiting = []
    def put(key, value, ref, label=None):
        value = _display(value)
        if value:
            rows.append(dict(id=key, label=label or key.replace('_', ' ').capitalize(), value=value,
                             ref=ref, status='recorded'))
    draft = state.get('kind') == DRAFT_KIND
    if draft:
        _require(role is None, 'An interview draft cannot dispatch work.')
        coordinator = None
    elif model:
        answers = state['answers']
        for key in MODEL_FIELDS:
            if role and key in ('priority_domain', 'retained_behavior', 'corrected_behavior', 'audience'):
                continue  # Bind domain-specific evidence through the task's approved excerpts.
            if key in answers:
                label = 'Work scope' if key == 'migration_scope' and answers.get('engagement_type') != 'migration' else None
                put(key, answers[key], 'answers.' + key, label)
        if not role:
            waiting = [q['prompt'] for q in state.get('readiness', {}).get('questions', [])]
        for key in ('source_platform', 'destination', 'treatment', 'method'):
            put(key, route.get(key), 'migration_route.' + key)
    else:
        put('mode', state['mode'], 'project.mode')
        put('destination', state['surfaces'], 'project.surfaces')
        if state['mode'] == 'migration':
            routing = state.get('surface_routing', {})
            put('source_platform', routing.get('source_platform') or route.get('source_platform'), 'project.source')
            put('treatment', state.get('migration_treatment') or route.get('treatment'), 'project.migration_treatment')
            put('method', route.get('method'), 'project.migration_route')
            if state.get('migration_treatment', 'pending') == 'pending' and not role:
                waiting.append('Keep the current experience or redesign it?')
        if not role:
            put('audience', state.get('audience'), 'project.audience')
            put('decision', state.get('decision'), 'project.decision')
    upstream = route.get('interview') or state.get('upstream_interview')
    if upstream:
        check_handoff(upstream, route.get('coordinator_id', upstream.get('origin')))
        for item in upstream['items']:
            rows.append({**item, 'id': 'upstream.' + item['id'], 'status': 'recorded',
                         'label': 'Coordinator · ' + TOPICS[item['id']]})
    latest = {}
    for entry in state.get('interview_log', []):
        _validate(entry, draft=draft)
        latest[entry['id']] = entry
    for key, entry in latest.items():
        if role and (key in PRIVATE or entry['status'] != 'confirmed'):
            continue
        if role and key == 'presentation' and role not in (
                'product-owner', 'app-designer', 'dashboard-designer', 'report-designer',
                'app-engineer', 'report-builder', 'qa-analyst', 'bi-engineer', 'branding', 'design-systems'):
            continue
        rows.append({**entry, 'label': TOPICS.get(key) or DRAFT_TOPICS[key], 'id': 'interview.' + key})
    view = dict(project_id=identity, coordinator=coordinator, decisions=rows, authorizes_write=False)
    if draft:
        view.update(status='interview_draft', agents_dispatched=False, authorizes_read=False)
    # Existing summaries are byte-verified. Opt in on transfer so older runs keep their revision.
    if role is None and (draft or state.get('interview_policy') == 'resumed-v1'):
        waiting = list(dict.fromkeys([*open_questions(state['interview_log']), *waiting]))
    if role is None:
        view.update(questions=waiting, updates=len(state.get('interview_log', [])))
    return dict(view, revision=_hash(view))


def check_packet(view, pin):
    _require(type(view) is dict and set(view) == {'revision', 'project_id', 'decisions', 'coordinator', 'authorizes_write'}
             and view['authorizes_write'] is False and view['coordinator'] in ('dma', 'oaa')
             and view['revision'] == pin == _hash({k:v for k,v in view.items() if k != 'revision'})
             and type(view['decisions']) is list and all(isinstance(row, dict) and
                 row.get('status') in ('confirmed', 'recorded') for row in view['decisions']),
             'Interview packet is stale or unbound. Recheck decisions with the coordinator.')


def _escape(value):
    return re.sub(r'([\\|\x60*_\[\]~])', r'\\\1', html.escape(value, quote=False))


def render(state):
    view = context(state)
    title = ('Interview draft · Resume from the saved folder' if view.get('status') == 'interview_draft'
             else 'Project ' + _escape(str(view['project_id'])) + ' · Coordinator ' + view['coordinator'].upper())
    lines = ['# Project decisions', '', title, '', 'Revision ' + view['revision'], '',
             'Generated from the private interview. Correct answers in chat. '
             'This summary grants no access, execution or publication rights.']
    for status, title in [('recorded', 'Saved project choices'), ('confirmed', 'Confirmed in the interview'),
                          ('proposed', 'Suggestions awaiting a decision'), ('open', 'Open questions')]:
        subset = [row for row in view['decisions'] if row['status'] == status]
        if not subset:
            continue
        lines.extend(['', '## ' + title, ''])
        for row in subset:
            lines.append('- **' + _escape(row['label']) + '** — ' + _escape(row['value']) +
                         ' (' + _escape(row['ref']) + ')')
            if row.get('reason'):
                lines.append('  - ' + _escape(row['reason']))
    if view['questions']:
        lines.extend(['', '## Next interview question', '', _escape(view['questions'][0])])
    history = state.get('interview_log', [])
    if history:
        lines.extend(['', '## Interview history', ''])
        for index, row in enumerate(history, 1):
            lines.append(f"- {index}. {TOPICS.get(row['id']) or DRAFT_TOPICS[row['id']]} · {row['status']} · " + _escape(row['ref']))
    body = ('\n'.join(lines) + '\n').encode()
    _require(len(body) <= MAX_BYTES, 'Narrow the interview summary before saving.')
    return body


def verify(state, raw):
    _require(raw == render(state),
             'decisions.md is missing or differs from the saved interview. Compare changes, then refresh the summary.')
