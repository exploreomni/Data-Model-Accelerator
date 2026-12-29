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
    'dashboard_delivery': 'Dashboard delivery',
}
DASHBOARD_CHANNELS = {
    'interactive': 'On screen', 'png': 'PNG download', 'pdf': 'PDF download',
    'scheduled_png': 'Scheduled PNG', 'scheduled_pdf': 'Scheduled PDF',
}
DASHBOARD_ROLES = {'dashboard-designer', 'bi-engineer', 'qa-analyst', 'product-owner', 'artifact-translator'}
DRAFT_KIND = 'omni_interview_draft.v1'
DRAFT_TOPICS = {'work_type': 'Work requested', 'source_platform': 'Source tool',
                'treatment': 'Migration approach', 'destination': 'Output format'}
SETUP = ('connection_preference', 'tracker', 'browser_qa')
PRIVATE = {'brief', *SETUP, 'source_description', 'destination_reason'}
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


def _dashboard_scope(state, current):
    if state.get('kind') == DRAFT_KIND:
        selected = {key: row['value'] for key, row in current.items() if row['status'] == 'confirmed'}
        return selected.get('work_type') == 'migration' and selected.get('destination') in ('dashboard', 'both')
    if 'engagement_id' in state:
        route = state.get('migration_route') or {}
        return (state.get('answers', {}).get('engagement_type') == 'migration'
                and route.get('coordinator') == 'dma' and route.get('destination') == 'dashboard')
    return state.get('mode') == 'migration' and 'dashboard' in (state.get('surfaces') or [])


def _channels(value):
    parts = [part.strip() for part in value.split(',')]
    _require(len(set(parts)) == len(parts) and all(part in DASHBOARD_CHANNELS for part in parts),
             'Select each required dashboard delivery format once.')
    return sorted(parts)


def _answer(row):
    if row['id'].split('.')[-1] == 'dashboard_delivery' and row['status'] in ('confirmed', 'recorded'):
        return ', '.join(DASHBOARD_CHANNELS[code] for code in _channels(row['value']))
    return row['value']


def dashboard_delivery(state):
    """Return None for no decision, [] for a pending choice, or the confirmed channels."""
    current = {row['id']: row for row in state.get('interview_log', [])}
    if not _dashboard_scope(state, current):
        return None
    route = state.get('migration_route') or state.get('coordinator_handoff') or {}
    shared = route.get('interview') or state.get('upstream_interview')
    if shared:
        check_handoff(shared, route.get('coordinator_id', shared.get('origin')))
        current.update({row['id']: row for row in shared['items']})
    entry = current.get('dashboard_delivery')
    if not entry or entry['status'] == 'superseded':
        return None
    _validate(entry)
    return _channels(entry['value']) if entry['status'] == 'confirmed' else []


def _validate(item, *, draft=False, history=False):
    # Retired answers are generated here and retained through transfer. A
    # caller may never supply a retirement as a chat answer or handoff item.
    _require(type(item) is dict and set(item) in (set(('id', 'status', 'value', 'ref')),
             set(('id', 'status', 'value', 'ref', 'reason'))) and isinstance(item['id'], str)
             and (item['id'] in TOPICS or (draft and item['id'] in DRAFT_TOPICS))
             and (item['status'] in ('confirmed', 'proposed', 'open')
                  or (history and item['status'] == 'superseded' and item['id'] in (PRIVATE - {'brief'}) | {'dashboard_delivery'}
                      and item['value'] == 'Previous context only'))
             and isinstance(item['ref'], str) and REF.fullmatch(item['ref']) and not SECRET.search(item['ref']),
             'Expected an interview topic, status, short value and nonsecret evidence reference.')
    _text(item['value'])
    if item['id'] == 'dashboard_delivery' and item['status'] == 'confirmed':
        _channels(item['value'])
    if 'reason' in item:
        _text(item['reason'])


def _platform(value, platform_id):
    # Use the same public aliases as the starter. Two unlisted names need a
    # literal comparison since the router deliberately maps both to "other".
    key = platform_id(value) if platform_id else 'other'
    return key if key != 'other' else ' '.join(value.casefold().split())


def _retire_context(current, incoming, account_changed, platform_id):
    """Append history-only entries for dependent notes. Never alter past answers."""
    retiring = {}
    source = incoming.get('source_platform')
    before = current.get('source_platform', {})
    if source and (source['status'] == 'confirmed' or before.get('status') == 'confirmed'):
        if (source['status'] != before.get('status') or
                _platform(source['value'], platform_id) != _platform(before['value'], platform_id)):
            retiring['source_description'] = source['ref']
            # Resolving an open source for the first time is not switching accounts.
            if before.get('status') == 'confirmed':
                retiring.update(dict.fromkeys(SETUP, source['ref']))
                retiring['dashboard_delivery'] = source['ref']
    if account_changed:
        note = incoming.get('source_description')
        _require(note and note['status'] == 'confirmed' and note != current.get('source_description'),
                 'Provide a new nonsecret source note for the account change.')
        retiring.update(dict.fromkeys(SETUP, note['ref']))
        retiring['dashboard_delivery'] = note['ref']
    work = incoming.get('work_type')
    if work and (work['status'] != 'confirmed' or work['value'] != 'migration'):
        retiring['dashboard_delivery'] = work['ref']
    destination = incoming.get('destination')
    if destination and current.get('destination', {}).get('status') == 'confirmed':
        if destination['status'] != 'confirmed' or destination['value'] != current['destination']['value']:
            retiring['destination_reason'] = destination['ref']
            retiring['dashboard_delivery'] = destination['ref']
    result = []
    for key, ref in retiring.items():
        if key in incoming:
            _require(incoming[key] != current.get(key), 'Reconfirm setup choices for the new context.')
        elif key in current and current[key]['status'] != 'superseded':
            result.append(dict(id=key, status='superseded', value='Previous context only', ref=ref))
    return result


def revise(state, request, *, platform_id=None):
    """Optimistic concurrency for chat answers. Operational choices stay in native records."""
    draft = state.get('kind') == DRAFT_KIND
    prior = state['interview_log']
    optional = {'reopen', 'account_changed'} if draft and prior and not state.get('continuation') else set()
    _require(isinstance(request, dict) and set(request) - optional == {'revision', 'items'}
             and request['revision'] == context(state)['revision'], 'Interview changed. Read current decisions first.')
    items = request['items']
    _require(isinstance(items, list) and 0 < len(items) <= len(TOPICS) + (len(DRAFT_TOPICS) if draft else 0),
             'Send one update per topic.')
    reopen = request.get('reopen', [])
    _require(type(reopen) is list and ('reopen' not in request or reopen)
             and all(isinstance(key, str) and key != 'brief' for key in reopen)
             and len(set(reopen)) == len(reopen), 'Name the confirmed choices to reopen once each.')
    _require('account_changed' not in request or request['account_changed'] is True,
             'Flag only an explicit account change.')
    current = {item['id']: item for item in prior}
    route = state.get('migration_route') or state.get('coordinator_handoff') or {}
    shared = route.get('interview') or state.get('upstream_interview') or {}
    inherited = {item['id']: item for item in shared.get('items', [])}
    incoming = {}
    updates = []
    for item in items:
        _validate(item, draft=draft)
        key = item['id']
        _require(key not in incoming, 'Send one update per topic.')
        incoming[key] = item
        confirmed = current.get(key, {}).get('status') == 'confirmed'
        if key in reopen:
            _require(confirmed and item['status'] == 'open',
                     'Reopen a confirmed choice with the remaining question.')
        else:
            _require(not confirmed or item['status'] == 'confirmed',
                     'Keep the confirmed answer until the user confirms a correction.')
        if key in inherited:
            _require(inherited[key] == item, 'Reconcile this answer with the original coordinator before continuing.')
            continue
        if current.get(key) != item:
            if draft and key in current:
                _require(not any(row['id'] == key and row['ref'] == item['ref'] for row in prior),
                         'Use a new turn reference for a corrected answer.')
            updates.append(dict(item))
    _require(set(reopen) <= incoming.keys(), 'Include a question for every reopened choice.')
    if 'dashboard_delivery' in incoming:
        _require(_dashboard_scope(state, {**current, **incoming}),
                 'Confirm a migration dashboard before recording its delivery formats.')
    if draft and prior:
        updates.extend(_retire_context(current, incoming, request.get('account_changed'), platform_id))
    _require(len(prior) + len(updates) <= 512, 'Interview history is full. Retain this project for review.')
    state['interview_log'] = [*prior, *updates]


def handoff(state):
    """Send only current, cross-team decisions. No optional setup, approvals or proposals."""
    _require(state.get('kind') != DRAFT_KIND, 'Finish the interview before handing off work.')
    selected = {row['id']: row for row in state.get('interview_log', [])}
    # Only the model coordinator passes delivery to OAA. Changing destinations
    # through a successor must never carry the old dashboard requirement.
    if 'engagement_id' not in state or not _dashboard_scope(state, selected):
        selected.pop('dashboard_delivery', None)
    return _shared(state.get('engagement_id') or state.get('id'), selected)


def _shared(origin, selected):
    rows = [item for key, item in selected.items() if key not in PRIVATE | {'presentation'}
            and item['status'] == 'confirmed']
    if rows:
        value = dict(origin=origin, items=rows)
        return dict(value, revision=_hash(value))


def check_handoff(value, origin):
    _require(type(value) is dict and type(value.get('items')) is list
             and 0 < len(value['items']) <= len(TOPICS), 'Invalid interview handoff.')
    for row in value['items']:
        _validate(row)
    _require(value == _shared(origin, {item['id']: item for item in value['items']}),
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
    latest = {}
    for entry in state.get('interview_log', []):
        _validate(entry, draft=draft, history=True)
        latest[entry['id']] = entry
    show_delivery = _dashboard_scope(state, latest) and (role is None or role in DASHBOARD_ROLES)
    upstream = route.get('interview') or state.get('upstream_interview')
    if upstream:
        check_handoff(upstream, route.get('coordinator_id', upstream.get('origin')))
        for item in upstream['items']:
            if item['id'] == 'dashboard_delivery' and not show_delivery:
                continue
            rows.append({**item, 'id': 'upstream.' + item['id'], 'status': 'recorded',
                         'label': 'Coordinator · ' + TOPICS[item['id']]})
    for key, entry in latest.items():
        if entry['status'] == 'superseded':
            continue
        if key == 'dashboard_delivery' and not show_delivery:
            continue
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


def recap(view):
    """Current public facts for a short chat reply, outside the verified revision."""
    _require('questions' in view and view['revision'] == _hash({k: v for k, v in view.items() if k != 'revision'}),
             'Read the current full interview before resuming.')
    choices = {}
    private = set()
    questions = []
    for row in view['decisions']:
        key = row['id'].split('.')[-1]
        if key in (*SETUP, 'source_description', 'destination_reason', 'method'):
            # Source clarification may itself be the next question.
            if row['status'] == 'open' and key != 'source_description':
                private.add(row['value'])
                continue
            if row['status'] != 'open':
                continue
        if row['status'] == 'open':
            questions.append(row['value'])
        elif row['status'] in ('confirmed', 'recorded'):
            choices[key] = dict(label=row['label'], value=_answer(row))
    # The original request may repeat any number of superseded answers.
    # Use it only for a first, otherwise empty brief. A withdrawal must not
    # bring back old wording when there are no other confirmed answers.
    brief = choices.pop('brief', None)
    if (brief and not choices and view.get('status') == 'interview_draft'
            and view['updates'] == len(view['decisions'])):
        choices['brief'] = brief
    # Keep all current facts available to the host. Limit the chat response,
    # never the evidence used to answer a question about a specific field.
    priority = ('goal', 'source_platform', 'preserve', 'constraints', 'audience', 'scope',
                'treatment', 'destination')
    confirmed = []
    for key in dict.fromkeys((*priority, *choices)):
        if key in choices and all(c['value'] != choices[key]['value'] for c in confirmed):
            confirmed.append(choices[key])
    next_question = next((q for q in [*questions, *view['questions']] if q not in private), None)
    return dict(confirmed=confirmed, next_question=next_question)


def check_packet(view, pin):
    _require(type(view) is dict and set(view) == {'revision', 'project_id', 'decisions', 'coordinator', 'authorizes_write'}
             and view['authorizes_write'] is False and view['coordinator'] in ('dma', 'oaa')
             and view['revision'] == pin == _hash({k:v for k,v in view.items() if k != 'revision'})
             and type(view['decisions']) is list and all(isinstance(row, dict) and
                 row.get('status') in ('confirmed', 'recorded') for row in view['decisions']),
             'Interview packet is stale or unbound. Recheck decisions with the coordinator.')


def _escape(value):
    return re.sub(r'([\\|\x60*_\[\]~])', r'\\\1', html.escape(value, quote=False))


def render(state, *, legacy=False):
    """Render the summary. Legacy output is used only for exact verification."""
    view = context(state)
    title = ('Interview draft · Resume from the saved folder' if view.get('status') == 'interview_draft'
             else 'Project ' + _escape(str(view['project_id'])) + ' · Coordinator ' + view['coordinator'].upper())
    lines = ['# Project decisions', '', title, '', 'Revision ' + view['revision'], '',
             'Generated from the private interview. Correct answers in chat. '
             'This summary grants no access, execution or publication rights.']
    for status, title in [('recorded', 'Saved project choices'), ('confirmed', 'Confirmed in the interview'),
                          ('proposed', 'Suggestions awaiting a decision'), ('open', 'Open questions')]:
        subset = [row for row in view['decisions'] if row['status'] == status
                  and (legacy or row['id'] != 'interview.brief')]
        if not subset:
            continue
        lines.extend(['', '## ' + title, ''])
        for row in subset:
            lines.append('- **' + _escape(row['label']) + '** — ' + _escape(_answer(row)) +
                         ' (' + _escape(row['ref']) + ')')
            if row.get('reason'):
                lines.append('  - ' + _escape(row['reason']))
    if view['questions']:
        lines.extend(['', '## Next interview question', '', _escape(view['questions'][0])])
    history = state.get('interview_log', [])
    if history:
        lines.extend(['', '## Interview history', ''])
        if not legacy:
            # Keep the original words available for context without treating
            # them as current choices or changing the underlying revision.
            for row in view['decisions']:
                if row['id'] == 'interview.brief':
                    lines.extend(['**Original request** — ' + _escape(row['value']), ''])
                    if row.get('reason'):
                        lines.extend([_escape(row['reason']), ''])
        for index, row in enumerate(history, 1):
            lines.append(f"- {index}. {TOPICS.get(row['id']) or DRAFT_TOPICS[row['id']]} · {row['status']} · " + _escape(row['ref']))
    body = ('\n'.join(lines) + '\n').encode()
    _require(len(body) <= MAX_BYTES, 'Narrow the interview summary before saving.')
    return body


def verify(state, raw):
    # Existing projects keep their exact saved bytes until a normal update.
    # Only accept generated versions. Never parse an edited summary as input.
    for legacy in (False, True):
        expected = render(state, legacy=legacy)
        if raw == expected:
            return
        if state.get('kind') == DRAFT_KIND and raw == expected.replace(
                b'Resume from the saved folder', b'No project started', 1):
            return
    raise ValueError('decisions.md is missing or differs from the saved interview. Compare changes, then refresh the summary.')
