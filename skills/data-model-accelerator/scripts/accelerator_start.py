"""Omni Accelerators entry. Discovery is read-only. Both primary skills ship this same protocol.

Resolve intent from the user's request in the host. Never infer authorization
from text, available tools, installed files or a previous sample.
"""
import argparse
import errno
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys


START_PROTOCOL = 'omni-start-v1'
CHOICES = {
    'tour': 'Show me around with sample data',
    'migration': 'Move my existing reports to Omni',
    'refactor': 'Improve existing data or reports',
    'net-new': 'Build something new in Omni',
    'unsure': "I'm not sure. Help me decide.",
}
INTENTS = (*CHOICES, 'welcome', 'pre-migration-refactor', 'resume', 'repair')
MIGRATIONS = ('migration', 'pre-migration-refactor')
NAMES = {'oaa': 'omni-artifact-accelerator', 'dma': 'data-model-accelerator'}
CHECKOUTS = {'oaa': 'Omni-Artifact-Accelerator', 'dma': 'Data-Model-Accelerator'}
REVIEWS = {
    'migration': {'dma': 'migration-routing.md', 'oaa': 'migration-routing.md'},
    'refactor': {'dma': 'requested-scope-and-consumers.md', 'oaa': 'refactor-impact.md'},
}


def dependency_step(scope, *, host=None):
    """Use the trusted local helper only for a specific dependency operation."""
    try:
        spec = importlib.util.spec_from_file_location('_start_review', Path(__file__).with_name('dependency_review.py'))
        policy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(policy)
    except (OSError, ImportError, SyntaxError):
        return dict(status='held', reason='dependency_policy_unavailable',
                    execution_authorized=False, installs_dependencies=False)
    return policy.preflight(scope, host)


def guided_text_input(source, *, purpose, task_id, evidence_dir, signed=False, delimiter=None):
    """Local file intake after user selection. Opening Start Omni never reads a supplied file."""
    spec = importlib.util.spec_from_file_location('_start_text', Path(__file__).with_name('text_recovery.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.GuidedTextInput(source, purpose=purpose, task_id=task_id, evidence_dir=evidence_dir,
                                  signed=signed, delimiter=delimiter)


def assessment(intent, coordinator, *, scope=None):
    """One owner for the run, two independent reviews of the selected scope."""
    if coordinator not in NAMES or intent not in (*MIGRATIONS, 'refactor'):
        raise ValueError('Select an existing migration or refactor coordinator.')
    if intent == 'migration':
        model = ('Compare the selected source logic, grain, joins, filters and access with existing '
                 'definitions. Reuse matches and return only evidenced gaps.')
        artifact = ('Trace the selected assets, controls and interactions to their model bindings. '
                    'Capture expected results and check behavior at the chosen destination.')
    else:
        model = ('Compare current and proposed definitions, keys, grain, joins and access. '
                 'Identify changed fields and preserve public contracts.')
        artifact = ('Map each affected field to dependent queries, workbooks, dashboards, reports and Apps. '
                    'Compare results, controls and access before and after, including unchanged totals at different grains.')
        if intent == 'pre-migration-refactor':
            model += ' Start with read-only comparison. Carry approved findings into the same migration.'
            artifact += ' Retain the original behavior as the baseline for migration.'
    return {'intent': intent, 'coordinator': coordinator, 'scope': scope,
            'actions': {'dma': model, 'oaa': artifact},
            'review_only': True, 'agents_dispatched': False, 'authorizes_write': False,
            'resolution': 'Keep unknown coverage open. Reconcile findings in the original project before proposing changes.'}


class SetupSelectionError(ValueError):
    """A recovery instruction with no untrusted file content or path values."""


def _checkout_workspace(here):
    """Recognize the two named checkouts without searching ancestors or listing a workspace."""
    checkout = here.parents[3]
    parent = checkout.parent
    current = next((key for key, name in CHECKOUTS.items() if checkout.name == name), None)
    if not current or here != checkout / 'skills' / NAMES[current] / 'scripts/accelerator_start.py':
        return None

    def local(path, kind):
        info = path.lstat()
        return (kind(info.st_mode)
                and not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                and (os.name != 'posix' or (info.st_uid == os.geteuid() and not info.st_mode & 0o022)))

    try:
        cwd = Path.cwd()
        if (cwd not in (parent, checkout, here.parents[1]) or parent == parent.parent
                or parent.anchor.startswith(('\\\\', '//')) or '..' in here.parts
                or parent == Path.home() or not local(parent, stat.S_ISDIR)):
            return None
        if cwd == parent:
            return parent  # The user opened the workspace itself.
        # From inside one checkout, require both real repository layouts. A
        # similarly named skill installation is not a reason to probe siblings.
        other = 'dma' if current == 'oaa' else 'oaa'
        for key in (current, other):
            root = parent / CHECKOUTS[key]
            if (not local(root, stat.S_ISDIR) or not local(root / 'AGENTS.md', stat.S_ISREG)
                    or not local(root / 'skills', stat.S_ISDIR)
                    or not local(root / 'skills' / NAMES[key], stat.S_ISDIR)):
                return None
        return parent
    except (OSError, RuntimeError):
        # Permissions, an unavailable home or a missing peer must not prevent standalone use.
        return None


def _verifier():
    spec = importlib.util.spec_from_file_location('_start_setup', Path(__file__).absolute().with_name('accelerator_setup.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def preflight_windows_checkout(parent):
    """A trusted entry may check a proposed pair before either copy is downloaded."""
    if sys.platform != 'win32':
        raise SetupSelectionError('Use the original setup check for this task.')
    return _review_folder(parent, 'checkouts', {key: {'root': None} for key in NAMES})


def review_windows_folder(entry, parent, *, purpose='checkouts'):
    """Review an existing parent. This cannot move a project or authorize writes."""
    setup = entry.get('setup', {})
    if (purpose not in ('checkouts', 'workspace', 'temporary') or sys.platform != 'win32'
            or not (entry.get('reason') in ('windows_path_too_long', 'app_storage_unverified')
                    or setup.get('windows_path_advice'))
            or any(k not in setup for k in NAMES)):
        raise SetupSelectionError('Use the original setup check for this task.')
    return _review_folder(parent, purpose, setup)


def _review_folder(parent, purpose, setup):
    result = dict(authorizes_write=False, authorizes_read=False, created_project=False)
    try:
        module = _verifier()
        folder = Path(parent)
        if not folder.is_absolute() or folder == folder.parent:
            raise ValueError('select a local parent')
        module._work_parent(folder, setup)
        # Reuse the local storage guard for mixed NTFS aliases, declared sync
        # roots and project folders. No profile is selected or read.
        expanded = module._api_helper()._safe_location(folder)
        if expanded != folder:
            module._work_parent(expanded, setup)
        for path in {folder, expanded}:
            if purpose == 'checkouts':
                if any(module._stat(p / marker) is not None for p in (path, *path.parents)
                       for marker in ('interview.json', 'project.json', 'state.json')):
                    raise ValueError('Keep clean copies outside saved work.')
                plan = {k: path / name / 'skills' for k, name in CHECKOUTS.items()}
            else:
                plan = {'temporary' if purpose == 'temporary' else 'work_parent': path}
            if module.windows_path_advice(**plan):
                return dict(result, next_action='recover', message='Please choose a shorter private local folder.')
        if purpose == 'workspace' and setup.get('new_artifact') and not module.artifact_parent_matches(folder, setup):
            return dict(result, next_action='recover', reason='artifact_parent_required',
                        message=module.ARTIFACT_PARENT_HELP)
        if purpose != 'checkouts':
            return dict(result, next_action='recheck_location',
                        message='This folder has space for the expected path lengths. I can recheck '
                                'the affected step here. Your saved work will stay in place.')
        if any(module._stat(folder / name) is not None for name in CHECKOUTS.values()):
            raise ValueError('existing copies')
    except (OSError, ValueError, ImportError, SyntaxError) as exc:
        if str(exc) == 'app_storage_unverified':
            return dict(result, next_action='recover', reason='app_storage_unverified', message=module.APP_STORAGE_HELP)
        return dict(result, next_action='recover',
                    message='Choose another private local folder outside synced storage and existing checkouts.')
    return dict(result, next_action='confirm_clean_copy',
                message='Both reviewed copies fit within the expected path lengths. May I prepare them here and recheck '
                        'your setup? Your original files and saved work will stay in place.')


def _setup(options, workspace, inspect_root, work_parent, need, observed, route, manifest,
           source_route, omni_route, operation_route, interview, required, new_artifact=False, model_parsers=False,
           build=False, draft=False, clarify_save=False, app_publish=False, app_build=False):
    # Load only the first-party verifier next to this entry, never a script
    # discovered in a companion, reference, customer project or current directory.
    here = Path(__file__).absolute()
    if workspace is None and inspect_root is None and options.get('companion_root') is None:
        workspace = _checkout_workspace(here)
    if inspect_root is not None:
        # Inspect an old or untrusted installation strictly as data. It can
        # predate this entry entirely. Do not route work from this mode.
        if workspace is not None:
            raise SetupSelectionError('Use --inspect-root without --workspace for installation checks.')
        if options.get('reference_root') is None:
            options['reference_root'] = here.parents[2]
    elif workspace is not None:
        # Only inspect the two conventional names under a host-selected workspace.
        # Never walk upward from an install, scan a home folder or import its peer.
        if options.get('companion_root') is not None:
            raise SetupSelectionError('Choose a workspace or a companion skills directory.')
        # Expand only the checkout's own parent. Never normalize a supplied
        # path through a link or discard intermediate components such as link/..
        if Path(workspace) == Path('..') and Path.cwd() == here.parents[3]:
            workspace = here.parents[3].parent
        parent = Path(workspace).absolute()
        current = next((key for key, folder in CHECKOUTS.items()
                        if parent / folder / 'skills' == here.parents[2]), None)
        if current is None:
            raise SetupSelectionError('For a renamed checkout use --companion-root with its peer skills directory.')
        other = 'dma' if current == 'oaa' else 'oaa'
        options['companion_root'] = parent / CHECKOUTS[other] / 'skills'
    module = _verifier()
    aibi = False
    if interview is not None:
        if not hasattr(module, 'aibi_request'):
            raise SetupSelectionError('Select matching copies of both accelerators. Keep the original project intact.')
        source, connections, guided, environment, intent = interview
        aibi = module.aibi_request(source, connections, guided, intent)
        if aibi and model_parsers:
            raise SetupSelectionError('Keep this assessment offline. Review optional parser requirements separately.')
        if aibi:
            options['aibi'] = True
    result = module.inspect_setup(inspect_root if inspect_root is not None else here.parents[2],
                                  compare_stages=inspect_root is not None, **options)
    parent = work_parent if work_parent is not None else workspace
    if sys.platform == 'win32':
        roots = {key: result[key]['root'] for key in required}
        incomplete = []
        if inspect_root is None:
            if new_artifact:
                result['new_artifact'] = True
            # A failed checkout can be missing its entire skills directory.
            # Estimate only its name. Do not inspect an undiscovered sibling.
            for key in required:
                if result[key]['status'] not in ('missing', 'incomplete'):
                    continue
                incomplete.append(key)
                if not roots[key] and NAMES[key] != here.parents[1].name:
                    if options.get('companion_root') is not None:
                        roots[key] = Path(options['companion_root']).absolute()
                    elif here.parents[3].name in CHECKOUTS.values():
                        roots[key] = here.parents[4] / CHECKOUTS[key] / 'skills'
        advice = module.windows_path_advice(
            **roots, unverified=incomplete,
            work_parent=Path(parent).absolute() if parent is not None else None,
            temporary=module._temporary_hint() if inspect_root is None else None)
        if advice:
            result['windows_path_advice'] = advice
            affected = [key for key in incomplete if key in advice['excess_units']]
            if affected:
                advice.update(blocking=True, incomplete=affected,
                              recovery='I couldn’t find a complete copy of ' + CHECKOUTS[affected[0]] +
                              '. This folder may be too deep for that version. Can I check a shorter private '
                              'folder first? Your existing files and saved work will stay in place.')
    if manifest is not None:
        result['release'] = module.check_manifest(result, manifest, include_digests=build)
    # Use the verifier already in memory. Never reload a script to construct
    # a retry after finding a changed checkout.
    if build:
        overrides = module.operation_routes(route, source_route, omni_route, operation_route)
        result['build_routes'] = {key: overrides.get(key, route) for key in need if key in BUILD_READS}
    guidance = None
    # Only hold the requested workflows. A length forecast never overrides an
    # integrity failure or disqualifies a readable long-path installation.
    if inspect_root is None and any(result[k]['status'] == 'drift' or
                                    result[k].get('reason') == 'windows_path_too_long' for k in required):
        return result, None
    if result.get('windows_path_advice', {}).get('blocking'):
        return result, None
    if aibi and result['pair'] == 'unavailable':
        result['aibi_missing'] = True
        return result, None
    if model_parsers:
        # Inspect the selected runtime before the connection interview. Never
        # load the candidate or a companion's migration module.
        try:
            if not any(NAMES[k] == here.parents[1].name and result[k]['status'] == 'ready' for k in NAMES):
                raise ImportError('incomplete local installation')
            check = importlib.util.spec_from_file_location('_start_parser_check', here.with_name('migration_preflight.py'))
            preflight = importlib.util.module_from_spec(check)
            check.loader.exec_module(preflight)
            result['parser_check'] = preflight.parser_readiness()
        except (OSError, ImportError, AttributeError, SyntaxError) as exc:
            if module.windows_path_error(exc):
                raise
            result['parser_check'] = dict(status='runtime_not_ready', install_authorized=False,
                message='I need the complete reviewed migration tools to check Python 3.12. Keep your current copy.')
        if result['parser_check']['status'] != 'ready':
            return result, None
    if inspect_root is None:
        if not build:
            overrides = module.operation_routes(route, source_route, omni_route, operation_route)
        if interview is not None and result['pair'] != 'entry_mismatch':
            # Verifier hashes are data. Never import a peer's setup code.
            hashes = [result[k]['profile_hashes'] for k in NAMES if result[k]['status'] == 'ready']
            if any(not all(row) or row != hashes[0] for row in hashes):
                result['profile_mismatch'] = True
                return result, None
            guidance, observed = module.migration_interview(source, connections, need, observed, route, overrides,
                                                           guided=guided, environment=environment, intent=intent)
            # Keep platform safeguards for every proposed read, even on a first
            # prompt where the host has yet to request an explicit operation.
            accounts = [key for key, step in guidance.get('operations', {}).items() if 'account' in step]
            need = tuple(dict.fromkeys([*need, *accounts]))
        result['task'] = module.check_task(result, parent, need, observed, route,
                                           overrides=overrides, new_artifact=new_artifact, draft=draft,
                                           clarify_save=clarify_save, app_publish=app_publish,
                                           offer_methods=not (guidance and guidance.get('operations')))
        if (result['task']['platform'] == 'win32' and clarify_save
                and (app_build or app_publish or list(need) == ['app-write'])):
            result['app_delivery'] = _app_delivery(route, overrides, observed)
    return result, guidance


def _tour_card(path):
    """One fictional scene and its possible replies. Never accept a source or project here."""
    finish = {'own': 'Try my own report', 'restart': 'Try another example', 'stop': 'Finish'}
    if not path:
        return ('start',
                'Let’s try a fictional report, **Weekly Sales**. $900 in sales minus $100 in refunds '
                'gives us **$800 in net sales**. No sign-in needed.\n\nWhat would you like to try?',
                {'migration': 'Move this report to Omni', 'refactor': 'Make two reports agree',
                 'build': 'Answer a new question'})
    if path[0] == 'refactor':
        if len(path) == 1:
            return ('definitions',
                    'Both original reports show $800 in net sales. In a draft, Store Summary drops '
                    'the $100 refund and shows $900. Weekly Sales still shows $800. How would you fix it?',
                    {'reuse': 'Share one net sales calculation', 'copies': 'Fix just the Store Summary copy'})
        lead = ('One shared definition subtracts refunds for both reports.' if path[-1] == 'reuse' else
                'Restoring the refund fixes this copy. Separate formulas can drift again.')
        return ('review',
                lead + ' The Data Model Accelerator checks the definition and access rules before reuse. '
                'The Artifact Accelerator compares both reports with their originals.\n\n'
                '| Report | Original | Corrected draft |\n|---|---:|---:|\n'
                '| Weekly Sales | $800 | $800 |\n| Store Summary | $800 | $800 |\n\n'
                'Both still show $520 for West and $800 after reset. What would you like to do next?',
                dict(finish, own='Review my own reports'))
    if path[0] == 'build':
        if len(path) == 1:
            return ('question', 'Start with a question. What should the sales team see first?',
                    {'total': 'How much did we sell after refunds?', 'regions': 'Which region sold more?'})
        example = ('**Net sales · $800**\n\nA single number answers the question at a glance.'
                   if path[-1] == 'total' else
                   '**Net sales by region**\n\n'
                   '```text\n'
                   'West $520  █████████████\n'
                   'East $280  ███████\n'
                   '```\n\n'
                   'West led by **$240**. Net sales totaled **$800**.')
        return ('review', example + ' For a new build, start with the question and the people who '
                'need the answer. What would you like to do next?', dict(finish, own='Start my own build'))

    if len(path) == 1:
        return ('audience',
                'The Data Model Accelerator looks for a matching net sales calculation and checks who can see it. '
                'The Artifact Accelerator uses it to recreate the report and check its region filter.\n\n'
                'What does your team need to do?',
                {'edit': 'Edit the analysis', 'share': 'Monitor the same numbers together',
                 'guide': 'Follow a guided investigation'})
    destination = {
        'edit': '**Omni workbook** so analysts can change fields and explore the numbers.',
        'share': '**Omni dashboard** so everyone can follow the same measures and filter by region.',
        'guide': '**Omni App** to guide someone from a regional change to its causes.',
    }[path[1]]
    if len(path) == 2:
        return ('destination',
                'For this example I’d use an ' + destination + '\n\nThe optional Excel tracker helps '
                'prioritize reports. It’s separate from the analysis in Omni. Want to try it?',
                {'tracker': 'Preview the tracker here', 'check': 'Skip to checking Weekly Sales'})
    if path[-1] == 'tracker':
        return ('priority',
                'Here’s the **Assets** sheet. I fill in the ID and title. Your team fills '
                'the yellow columns and can add notes. Alex and Sam are fictional owners.\n\n'
                '| Source ID | Report | 🟨 Owner | 🟨 Decision | 🟨 Priority |\n|---|---|---|---|---|\n'
                '| 001 | Weekly Sales | Alex | Needs review | — |\n'
                '| 002 | Store Summary | Sam | Needs review | — |\n\n'
                'Which report should we put first? We’ll defer the other one.',
                {'weekly': 'Weekly Sales', 'store': 'Store Summary'})
    if path[-1] in ('check', 'weekly', 'store'):
        report = 'Store Summary' if path[-1] == 'store' else 'Weekly Sales'
        scope = ('We’ll check Weekly Sales directly.' if path[-1] == 'check' else
                 f'**{report}** is marked Migrate, Tier 1, order 1. The other report is deferred. '
                 'In a real migration you confirm the list first. The agents track issues, fixes and links.')
        return ('compare', scope + '\n\n**Check** · ' + report +
                '\n\n| Region filter | Original | Omni draft |\n|---|---:|---:|\n'
                '| All | $800 | $800 |\n| West | $520 | $800 |\n| Reset | $800 | $800 |\n\n'
                'What would you check first?',
                {'filter': 'The region filter', 'math': 'The net sales formula', 'help': 'Show me the issue'})
    lead = {'filter': 'You caught it.', 'math': 'The formula gives the right total across all regions.',
            'help': 'Look at the West row.'}[path[-1]]
    note = ('\n\n**Tracker update** · West filter fixed and retested. Ready for owner review.'
            if 'tracker' in path else '')
    return ('review',
            lead + ' In this example the draft ignores the region filter, so West includes East’s $280. '
            'Connecting the filter to the chart fixes it.\n\n'
            '**Retest** · Both reports show $800 at first, $520 for West and $800 after reset. '
            'A totals-only check would have missed this.' + note + '\n\nWhat would you like to do next?', finish)


def _guided_tour(answers):
    """Replay only the short list of choices in this chat. Never advance a real workflow."""
    if not isinstance(answers, (list, tuple)) or len(answers) > 16:
        raise SetupSelectionError('Restart the sample or use the last step’s choices.')
    path = []
    step, message, choices = _tour_card(path)
    result = dict(protocol=START_PROTOCOL, intent='tour', next_action='sample', sample_only=True,
                  paired_assessment=False, agents_dispatched=False, authorizes_read=False,
                  authorizes_write=False, created_project=False, starts_work=False)
    for index, answer in enumerate(answers):
        if not isinstance(answer, str):
            raise SetupSelectionError('Choose one of the sample options.')
        # Numbers refer only to the choices on this screen, never the welcome menu.
        if answer in ('1', '2', '3') and int(answer) <= len(choices):
            answer = list(choices)[int(answer) - 1]
        if answer in ('own', 'stop'):
            if index != len(answers) - 1:
                raise SetupSelectionError('The sample ended. Start again or describe your own goal.')
            if answer == 'stop':
                return dict(result, next_action='end_tour', tour_step='end', choices={},
                            message='Sample tour finished. No project was created. Say “Start Omni” any time.')
            # Resolve the real request independently in the host. Even a completed
            # sample supplies no intent, source, selection or authority.
            return dict(result, next_action='handoff', tour_step='end', choices={}, handoff={},
                        message='What would you like to do with your report?')
        if answer == 'restart':
            path.clear()
        elif answer == 'back':
            path = path[:-1]
        elif answer in choices:
            path.append(answer)
        else:
            raise SetupSelectionError('Use a choice from the current sample step, go back or restart.')
        step, message, choices = _tour_card(path)
    own = {'build': 'Use my own question', 'refactor': 'Review my own reports'}.get(
        path[0] if path else None, 'Use my own report')
    return dict(result, tour_step=step, tour_choices=path, message='**Sample**\n\n' + message, choices=choices,
                navigation={'back': 'Back', 'restart': 'Start over', 'stop': 'Stop', 'own': own})


BUILD_READS = ('omni-read', 'omni-query', 'query', 'source-read', 'source-definition', 'source-sql', 'source-lineage')


def build_checkpoint(entry, document):
    """In the trusted host, retain one private interview across a setup interruption."""
    if (entry.get('intent') != 'net-new' or entry.get('next_action') != 'recover'
            or 'build_retry' not in entry or entry.get('authorizes_read') is not False
            or entry.get('authorizes_write') is not False):
        raise SetupSelectionError('Keep the original interrupted build in this chat.')
    setup = entry['setup']
    for key in NAMES:
        row = setup[key]
        if (row.get('root') and Path(row['root']) == Path(__file__).absolute().parents[2]
                and (row['status'] != 'ready' or key in setup.get('release', {}).get('mismatch', [])
                     or key == 'oaa' and entry.get('build_handoff', {}).get('package_match') is False)):
            raise SetupSelectionError('Keep the answers in chat until the reviewed copy is available.')
    return dict(retry=entry['build_retry'], items=_drafts().build_items(document))


def _drafts():
    spec = importlib.util.spec_from_file_location('_saved_interview', Path(__file__).with_name('interview_draft.py'))
    drafts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(drafts)
    return drafts


_DRAFT_NEEDS = {'app-write': 'app', 'dashboard-write': 'dashboard'}
_DRAFT_HELP = {
    'profile': 'Check the private Omni user connection in setup, then resume this draft. Keep credentials out of chat.',
    'verification': 'I couldn’t verify this action with Windows Hello. Keep working locally or retry on your signed-in desktop.',
    'unavailable': 'I can’t save a draft from this connection yet. Your work stays here. '
                   'We can check another approved connection or continue locally.',
    'permission': 'I couldn’t confirm edit access for this document. Check the selected account with its owner.',
    'conflict': 'There’s already a draft or the selected version changed. Review it with the owner before continuing.',
    'changed': 'The saved work or destination changed. Review the current version before continuing.',
    'review': 'This project needs a verified design choice. Keep the current version and review that choice with your lead.',
    'recovered': 'The earlier draft was verified. Review it before making any further edits.',
    'unknown': 'A previous attempt needs verification. Check its saved result before trying another change.',
    'offline': 'Continue locally with the same work. Check access when you want to save a draft in Omni.',
    'choose': 'Which connection should I check for this draft?',
}


def _app_delivery(route, overrides, observed):
    """Describe two independent Windows options. Never select a connection or add a task."""
    def capability(key):
        policy = overrides.get(key, route)
        if policy == 'offline':
            status = 'offline'
        elif policy == 'auto':
            status = 'choose_connection'
        elif policy + ':' + key in observed and (policy == 'api' or 'runner:' + key in observed):
            status = 'requires_verification'
        else:
            status = 'unavailable'
        return dict(route=policy, status=status)

    return dict(draft=capability('app-write'), publish=capability('publish'),
                message='Save a draft and publish it in separate steps. I can check each one using your '
                        'Omni API connection and Windows Hello. You can also publish manually in Omni.',
                choices=['Check draft access', 'Check App publishing', 'Publish manually in Omni', 'Keep working locally'],
                authorizes_read=False, authorizes_write=False)


def _app_publish_entry(result):
    """Only an explicit existing App draft can use built-in publishing."""
    setup = result.get('setup', {})
    task = setup.get('task', {})
    result.update(authorizes_read=False, authorizes_write=False)
    if task.get('platform') != 'win32' or result['next_action'] not in ('existing_workflow', 'resume_existing'):
        return result
    hold = next((h for h in task['holds'] if h['step'] != 'publish'), None)
    if hold:
        return dict(result, next_action='recover', message=hold['recovery'])
    here = Path(__file__).parents[1].name
    if (setup['oaa']['status'] != 'ready' or setup['pair'] == 'entry_mismatch'
            or (here != NAMES['oaa'] and setup['pair'] != 'compatible_entry')):
        return dict(result, next_action='recover', message='Reopen this work with the matching reviewed Artifact Accelerator.')
    operation = task['operations']['publish']
    option = result['app_delivery']['publish']
    if task['first_hold'] or option['status'] != 'requires_verification':
        reason = {'offline': 'You chose to work offline.',
                  'unavailable': 'I couldn’t confirm App publishing for the selected connection.',
                  'choose_connection': 'Choose a connection for App publishing.'}.get(
                      option['status'], 'Recheck the selected connection.')
        return dict(result, next_action='recover_app_publish',
                    message=reason + ' Your work stays in place. You can check App publishing separately '
                                     'using your Omni API connection and Windows Hello.',
                    choices=['Use my Omni API connection', 'Review connection choices', 'Check draft access',
                             'Publish manually in Omni', 'Keep working locally'])
    if here != NAMES['oaa']:
        return dict(result, next_action='artifact_accelerator',
                    message='Continue the App publishing check in the matching Artifact Accelerator. '
                            'Keep the same project, draft and selected connection.')
    if operation.get('local_app_publish') is not True:
        return result  # Keep existing runner-backed connections on their original path.
    return dict(result, next_action='check_app_publish_access',
                publish_step=dict(surface='app', action='publish', route='api', available=True,
                                  delivery='artifact_accelerator'),
                message='May I check publishing access and the reviewed App draft on main? '
                        'Publishing requires a separate confirmation.')


def _draft_entry(result):
    """Local discovery only. A route and an observed runner are never proof of access."""
    setup = result.get('setup', {})
    task = setup.get('task', {})
    if (task.get('platform') != 'win32' or result.get('next_action') not in ('existing_workflow', 'resume_existing')
            or result.get('intent') not in ('net-new', 'repair', 'resume') or result.get('coordinator') == 'dma'):
        return result
    keys = [key for key in task['operations'] if key in _DRAFT_NEEDS]
    if not keys:
        return result
    result.update(authorizes_read=False, authorizes_write=False)
    if any(k not in _DRAFT_NEEDS for k in task['operations']) or len(keys) != 1:
        return dict(result, next_action='recover', message='Check one selected draft separately. Keep the other steps pending.')
    key, = keys
    hold = next((h for h in task['holds'] if h['step'] != key), None)
    if hold:
        return dict(result, next_action='recover', message=hold['recovery'])
    if (setup['oaa']['status'] != 'ready' or setup.get('pair') == 'entry_mismatch'
            or (Path(__file__).parents[1].name == NAMES['dma'] and setup['pair'] != 'compatible_entry')):
        return dict(result, next_action='recover', message='Reopen this work with the matching reviewed Artifact Accelerator.')
    operation = task['operations'][key]
    route = operation['draft_route']
    if operation['status'] == 'choose_save':
        return dict(result, next_action='choose_save', message='Save a draft or publish?',
                    choices=operation['choices'], surface=_DRAFT_NEEDS[key], selected_route=route)
    reason = ('offline' if route == 'offline' else 'choose' if route == 'auto' else
              'unavailable' if task['first_hold'] or not (operation.get('runner_observed') or operation.get('local_draft')) else None)
    result.update(draft_step=dict(surface=_DRAFT_NEEDS[key], route=route, available=reason is None),
                  next_action='recover_draft' if reason else 'check_draft_access',
                  message=_DRAFT_HELP[reason] if reason else
                  'May I check your edit access and the draft status in Omni? This won’t change anything.')
    if operation.get('local_draft'):
        result['draft_step']['delivery'] = 'artifact_accelerator'
    if reason:
        result['choices'] = (['Omni MCP', 'Omni CLI', 'Use my Omni API connection', 'Keep working locally'] if reason == 'choose'
                             else ['Check again', 'Use my Omni API connection', 'Review connection choices', 'Show me how to edit in Omni',
                                   'Keep working locally', 'Save and pause'])
    return result


def draft_access_step(entry, session, *, action, resume_sha256=None):
    """An explicit consented read through the trusted session. No mutation or fallback."""
    from hashlib import sha256
    from secrets import token_hex

    def hold(reason):
        return dict(status='pending', reason=reason, message=_DRAFT_HELP[reason],
                    choices=['Check again', 'Review connection choices', 'Show me how to edit in Omni',
                             'Keep working locally', 'Save and pause'],
                    authorizes_write=False, authorizes_read=False)

    try:
        step = entry['draft_step']
        if step.get('action', action) != action:
            return hold('changed')
        setup = entry['setup']
        request = dict(surface=step['surface'], route=step['route'], action=action, host=setup['host'],
                       release_sha256=setup['oaa']['identity_sha256'], resume_sha256=resume_sha256,
                       nonce=token_hex(32))
        local = step.get('delivery') == 'artifact_accelerator' and step['route'] == 'api'
        evidence = dict(local_draft=True) if local else dict(runner_observed=True)
        if (entry['next_action'] != 'check_draft_access' or entry['authorizes_write'] is not False
                or step['available'] is not True or step['surface'] not in ('app', 'dashboard')
                or step['route'] not in ('mcp', 'cli', 'api') or action not in ('create', 'update')
                or entry.get('authorizes_read') is not False or setup['oaa']['status'] != 'ready'
                or setup['task']['platform'] != 'win32' or setup['task']['first_hold']
                or setup['task']['operations'] != {step['surface'] + '-write': dict(
                    route=step['route'], status='requires_verification', draft_route=step['route'], **evidence)}
                or not re.fullmatch('[a-f0-9]{64}', request['release_sha256'])
                or resume_sha256 is not None and not re.fullmatch('[a-f0-9]{64}', resume_sha256)):
            return hold('unavailable')
        binding = sha256(json.dumps(request, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        reply = session.check_draft_access(dict(request))
        if type(reply) is not dict or reply.get('binding_sha256') != binding:
            return hold('unavailable')
        if reply.get('status') in ('review', 'verification', 'profile'):
            return hold(reply['status'])
        pin = reply.get('resume_sha256')
        if not isinstance(pin, str) or not re.fullmatch('[a-f0-9]{64}', pin):
            return hold('unavailable')
        if resume_sha256 and resume_sha256 != pin:
            return hold('changed')
        if reply.get('status') != 'checked':
            reason = reply.get('status')
            if reason in ('unknown', 'recovered', 'conflict'):
                return dict(hold(reason), resume_sha256=pin,
                            choices=['Review the draft', 'Keep working locally', 'Save and pause'])
            return dict(hold(reason if reason in ('permission', 'review', 'changed') else 'unavailable'),
                        resume_sha256=pin)
        return dict(status='review_draft', resume_sha256=pin, authorizes_write=False, authorizes_read=False,
                    message='Edit access checked. Review the exact draft change before approving it.')
    except (Exception, KeyboardInterrupt):
        return hold('unavailable')


def draft_checkpoint(entry, document):
    """Keep only private net-new interview answers in the original chat, never credentials or decisions to write."""
    step = entry.get('draft_step', {})
    if (entry.get('intent') != 'net-new' or entry.get('next_action') not in ('check_draft_access', 'recover_draft')
            or entry.get('authorizes_write') is not False or entry.get('authorizes_read') is not False
            or step.get('surface') not in ('app', 'dashboard') or step.get('action') not in ('create', 'update')):
        raise SetupSelectionError('Keep the original saved project and use its own resume action.')
    setup = entry['setup']
    return dict(host=setup['host'], release=setup['oaa']['identity_sha256'], surface=step['surface'],
                action=step['action'], route=step['route'], items=_drafts().build_items(document))


def resume_draft(entry, checkpoint):
    """Restore the same interview after fresh local discovery. Always pause before checking access."""
    if type(checkpoint) is not dict or 'items' not in checkpoint:
        raise SetupSelectionError('Recheck the original saved work and destination. Keep your answers in place.')
    current = draft_checkpoint(entry, dict(items=checkpoint['items']))
    saved_route = checkpoint.get('route')
    if dict(checkpoint, route=current['route']) != current:
        raise SetupSelectionError('Recheck the original saved work and destination. Keep your answers in place.')
    resumed = dict(entry, build_context=dict(items=current['items']), authorizes_read=False, authorizes_write=False)
    if saved_route not in ('auto', current['route']):
        return dict(resumed, next_action='recover_draft', draft_step=dict(entry['draft_step'], available=False),
                    message='The draft connection changed. Which connection should I check for this draft?',
                    choices=['Review connection choices', 'Keep working locally', 'Save and pause'])
    return resumed


_BUILD_SURFACES = {
    'app': 'app_authoring',
    'dashboard': 'dashboard_authoring',
    'report': 'report_preparation',
}


def _build_handoff(entry, surfaces, expected):
    """Reuse setup's measured package identity. A match never grants access."""
    setup = entry.get('setup', {})
    if not setup:
        return  # The existing setup recovery takes precedence.
    package = setup['oaa']
    actual = package.get('identity_sha256')
    task = setup.get('task', {})
    compatible = (package['status'] == 'ready' and
                  (Path(__file__).parents[1].name == NAMES['oaa'] or setup['pair'] == 'compatible_entry'))
    mismatch = expected is not None and expected != actual
    if entry['next_action'] != 'recover' and (mismatch or not compatible):
        entry.update(next_action='recover', pending_setup=['oaa'],
                     message='Reopen the matching Artifact Accelerator and its guide. '
                             'Keep the brief and paused step. Confirm any update separately.')
    elif entry['next_action'] != 'recover' and 'render' in task.get('operations', {}) and task.get('first_hold'):
        entry.update(next_action='recover', message=task['first_hold']['recovery'])
    entry['authorizes_read'] = False
    entry['build_handoff'] = dict(
        schema='omni-build-entry.v1', owner='oaa', host=setup['host'],
        version=package.get('version'), revision=package.get('revision'),
        package_sha256=actual, package_match=None if expected is None else not mismatch,
        surfaces={key: _BUILD_SURFACES[key] for key in surfaces},
        operations={key: dict(route=value['route'], status=value['status'])
                    for key, value in task.get('operations', {}).items()},
        host_activation=setup['host_activation'], authorizes_read=False, authorizes_write=False)


def start(intent='welcome', *, continue_build=None, draft=None, app_publish=False, build_surfaces=(),
          build_package_sha256=None, **options):
    """Check just the requested operation before starting connected work."""
    if type(app_publish) is not bool or app_publish and (
            intent not in ('net-new', 'repair', 'resume') or options.get('focus') == 'models'
            or draft is not None or build_surfaces or build_package_sha256 is not None or continue_build is not None
            or options.get('resume_request') is not None or options.get('connections') is not None
            or any(options.get(k) for k in ('save_only', 'check_branch', 'review_branches', 'model_parsers',
                                           'source', 'source_route', 'report_needed', 'refactor_next'))
            or options.get('need') and list(options['need']) != ['publish']):
        raise SetupSelectionError('Check publishing one existing App draft separately.')
    if app_publish:
        return _app_publish_entry(_start_work(
            intent, **dict(options, focus=None if intent == 'resume' else 'artifacts', need=['publish'], app_publish=True)))
    if build_surfaces or build_package_sha256 is not None:
        if (intent != 'net-new' or options.get('focus') == 'models' or options.get('save_only')
                or options.get('host', 'unknown') not in ('codex', 'claude_code', 'cursor', 'unknown')
                or draft is not None or type(build_surfaces) not in (tuple, list)
                or any(type(k) is not str or k not in _BUILD_SURFACES for k in build_surfaces)
                or build_package_sha256 is not None and (type(build_package_sha256) is not str
                    or not re.fullmatch('[0-9a-f]{64}', build_package_sha256))):
            raise SetupSelectionError('Check the selected new artifact separately from other work.')
        surfaces = tuple(sorted(set(build_surfaces)))
        if any(k not in (*BUILD_READS, 'render') for k in options.get('need', ())):
            raise SetupSelectionError('Check delivery separately for each output. Reports use their own preparation workflow.')
        options.update(focus='artifacts', build_surfaces=surfaces, build_package_sha256=build_package_sha256)
    if draft is None:
        result = _query_entry(_start_work(intent, continue_build=continue_build, **options))
        if 'build_handoff' in result:
            task = result['setup'].get('task', {})
            hold = task.get('first_hold') or {}
            if 'app_delivery' in result:
                result['build_handoff']['app_delivery'] = result['app_delivery']
            result['build_handoff'].update(next_action=result['next_action'], message=result['message'],
                hold='setup' if result.get('pending_setup') else hold.get('step'))
            if 'choices' in result:
                result['build_handoff']['choices'] = list(result['choices'])
        return result
    if (draft not in ('create-app', 'update-app', 'create-dashboard', 'update-dashboard')
            or intent not in ('net-new', 'repair', 'resume') or options.get('focus') == 'models'
            or continue_build is not None or any(options.get(k) for k in
                ('save_only', 'resume_request', 'check_branch', 'review_branches', 'model_parsers'))):
        raise SetupSelectionError('Check one draft in its existing project separately.')
    action, surface = draft.split('-')
    # A host may carry the original write need through the user's draft choice.
    if options.get('need') and list(options['need']) != [surface + '-write']:
        raise SetupSelectionError('Check only the selected draft in its existing project.')
    result = _start_work(intent, **dict(options, focus=None if intent == 'resume' else 'artifacts',
                                        need=[surface + '-write'], draft=True))
    if 'draft_step' in result:
        result['draft_step']['action'] = action
    return result


def _query_entry(entry):
    """Separate ordinary connector reads from development-branch validation."""
    task = entry.get('setup', {}).get('task', {})
    operations = task.get('operations', {})
    if (task.get('platform') == 'win32' and entry.get('intent') == 'net-new'
            and entry.get('next_action') == 'recover' and 'build_retry' in entry
            and entry.get('coordinator') != 'dma' and set(operations) == {'query'}
            and (task.get('first_hold') or {}).get('step') == 'query'
            and operations['query']['status'] == 'runner_required' and task['route'] != 'offline'
            and operations['query']['route'] in ('mcp', 'api', 'cli')):
        # Old callers may have supplied an ambiguous query. Never relabel a
        # pending branch check or carry its access into a different operation.
        entry['build_retry']['scope']['clarify_query'] = True
        return dict(entry, message='Do you want to read published data or check a model change?',
                    choices=['Read published data', 'Check a model change', 'Keep working locally'])
    if (set(operations) != {'omni-query'} or entry.get('next_action') not in
            ('verify_build_access', 'existing_workflow')):
        return entry
    step = operations['omni-query']
    entry.update(authorizes_read=False, authorizes_write=False)
    if task['first_hold']:
        return dict(entry, next_action='recover', message=task['first_hold']['recovery'],
                    choices=step.get('choices', []) if task['first_hold']['step'] == 'omni-query' else [])
    return dict(entry, next_action='verify_connector_query',
                message='Confirm the selected account and read scope for this question on the published model.')


def connector_query_step(entry, connector, scope):
    """One bounded semantic read through an existing trusted connector.

    Like the other read adapters, the connector owns live identity, scope,
    consent and result data. No provider, approvals or SQL come from stdin.
    """
    from copy import deepcopy
    from hashlib import sha256
    from secrets import token_hex

    pending = dict(status='pending', authorizes_read=False, authorizes_write=False,
                   message='Check the selected account and query permissions, or keep working locally.')
    try:
        setup = entry['setup']
        task = setup['task']
        step = task['operations']['omni-query']
        route = step['route']
        if (entry['next_action'] != 'verify_connector_query' or entry.get('authorizes_read') is not False
                or entry.get('authorizes_write') is not False or task['holds'] or task['first_hold']
                or set(task['operations']) != {'omni-query'} or step['status'] != 'requires_verification'
                or route not in ('mcp', 'cli', 'api') or setup['host'] not in ('codex', 'claude_code', 'cursor')
                or task['platform'] == 'win32' and route == 'cli' and step.get('runner_observed') is not True):
            return pending
        identifiers = ('organization', 'account', 'model', 'topic')
        if (type(scope) is not dict or set(scope) != {*identifiers, 'fields', 'limit'}
                or type(scope['limit']) is not int or not 1 <= scope['limit'] <= 1000
                or type(scope['fields']) is not list or not 1 <= len(scope['fields']) <= 100
                or any(type(v) is not str or not re.fullmatch(r'[\w.-]{1,160}', v)
                       for v in [*(scope[k] for k in identifiers), *scope['fields']])):
            return pending
        request = dict(operation='omni-query', route=route, host=setup['host'], read_only=True,
                       published_only=True, scope=deepcopy(scope), nonce=token_hex(32))
        binding = sha256(json.dumps(request, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        if connector.authorize_read(deepcopy(request)) is not True:
            return pending
        receipt = connector.read_query(request)
        if (type(receipt) is dict and receipt.get('request_sha256') == binding
                and receipt.get('complete') is True and receipt.get('published_only') is True
                and type(receipt.get('row_count')) is int and 0 <= receipt['row_count'] <= scope['limit']):
            return dict(status='read_complete', authorizes_read=False, authorizes_write=False,
                        row_count=receipt['row_count'])
    except Exception:
        pass  # Private connector errors must not reach chat or trigger another read.
    return pending


def _start_work(intent='welcome', *, continue_build=None, build_surfaces=(), build_package_sha256=None, **options):
    """Continue an interrupted build only in the original host's explicit net-new flow."""
    if intent != 'net-new' or options.get('save_only'):
        if continue_build is not None:
            raise SetupSelectionError('Continue a new build separately from other work.')
        return _draft_entry(_start(intent, **options))

    # The host retains the private answers in chat. Carry only the operation and
    # release constraints through setup. Never inherit observations or access.
    needs = list(dict.fromkeys(options.get('need', ())))
    options['need'] = needs
    discovery = any(key in BUILD_READS for key in needs)
    if continue_build is not None and (type(continue_build) is not dict
            or set(continue_build) != {'retry', 'items'} or type(continue_build['retry']) is not dict
            or any(key not in BUILD_READS for key in needs)):
        raise SetupSelectionError('Use the original build conversation and its pending read only.')
    result = _draft_entry(_start(intent, app_build='app' in build_surfaces, **options))
    setup = result.get('setup', {})
    routes = setup.pop('build_routes', {})
    if build_surfaces or build_package_sha256 is not None:
        _build_handoff(result, build_surfaces, build_package_sha256)
    if not discovery and continue_build is None and result['next_action'] != 'recover':
        return result
    result['authorizes_read'] = False
    if not setup:
        # Even the verifier may be unreachable. Keep planning in chat.
        return result
    task = setup.get('task', {})
    focus = options.get('focus')
    owner = {'models': 'dma', 'artifacts': 'oaa'}.get(focus)
    local = next((k for k in NAMES if NAMES[k] == Path(__file__).parents[1].name), None)
    required = {local, owner} - {None}
    if options.get('release_manifest') is not None:
        required.update(NAMES)
    if result['next_action'] != 'recover':
        if (not local or any(setup[k]['status'] != 'ready' for k in required)
                or len(required) > 1 and setup['pair'] != 'compatible_entry'):
            result.update(next_action='recover', message='Check the reviewed copies for this build first.')
        elif task['first_hold']:
            hold = task['first_hold']
            result.update(next_action='recover', message=hold['recovery'])
            # Never replace a workspace, release or runner hold with setup.
            step = task['operations'].get(hold['step'], {})
            if 'choices' in step and all(key in BUILD_READS for key in needs):
                result['choices'] = step['choices']
        elif all(key in BUILD_READS for key in needs):
            for step in task['operations'].values():
                if 'choices' in step:
                    result['choices'] = step['choices']
                    break

    if any(key not in BUILD_READS for key in needs):
        # Existing build and publication workflows own their own recovery.
        return result
    if result['next_action'] != 'recover' and continue_build is None:
        return dict(result, next_action='verify_build_access',
                    message=('Which Omni connection should I verify for this read?'
                             if 'choices' in result else
                             'Verify the selected account and access for the requested read first.'))
    scope = dict(host=setup['host'], focus=focus, needs=needs, routes=routes, managed='release' in setup)
    if build_surfaces or build_package_sha256 is not None:
        scope.update(surfaces=list(build_surfaces), build_package_sha256=build_package_sha256)
    retry = _build_retry(result, scope, required, continue_build)
    if result['next_action'] == 'recover':
        return dict(result, build_retry=retry, message=result['message'] +
                    ' I’ll keep this build in our chat and pause live checks until setup is verified.')
    answers = _drafts().build_items(dict(items=continue_build['items']))
    return dict(result, next_action='verify_build_access' if discovery else 'continue_build',
                build_context=dict(items=answers, pending=needs),
                message=('Continue the same build. Verify access before the pending lookup.' if discovery else
                         'Continue the same build with the first unanswered question.'))


def _build_retry(result, scope, required, continue_build):
    # A new choice can narrow an undecided Omni read to one method.
    # It cannot change a selected route, grant access or authorize a write.
    setup = result['setup']
    release = setup.get('release', {})
    pins = {}
    for key in sorted(required):
        row = setup.get(key, {})
        expected = release.get('digests', {}).get(key) or row.get('reference_sha256')
        pins[key] = dict(revision=release.get('revisions', {}).get(key) or row.get('revision'),
                         digest=expected or (row.get('identity_sha256') if row.get('status') == 'ready' else None),
                         verify=row.get('status') != 'ready' or row.get('comparison') == 'match')
        # Never pin a locally changed copy as the expected version on recovery.
        if key == 'oaa' and not expected and scope.get('build_package_sha256'):
            previous_digest = scope['build_package_sha256']
            if previous_digest != row.get('identity_sha256'):
                pins[key] = dict(revision=None, digest=previous_digest, verify=True)
    if continue_build is not None:
        previous = continue_build['retry']
        saved = previous.get('scope')
        if type(saved) is dict and type(saved.get('routes')) is dict:
            saved = dict(saved)
            routes = dict(saved['routes'])
            win = setup.get('task', {}).get('platform') == 'win32'
            if (win and saved.get('clarify_query') is True and saved.get('focus') != 'models'
                    and saved.get('needs') == ['query'] and set(routes) == {'query'}):
                # Only an ambiguous net-new question can become a published read.
                # A fresh capability check and operation-specific consent still apply.
                saved.pop('clarify_query')
                if scope['needs'] == ['omni-query'] and scope['routes'].get('omni-query') in ('mcp', 'cli', 'api'):
                    saved['needs'] = ['omni-query']
                    routes = {'omni-query': routes['query']}
            for key in ('omni-read', 'omni-query', 'query'):
                selection = scope['routes'].get(key)
                allow_api = key == 'omni-query' or (win and key == 'omni-read')
                if routes.get(key) == 'auto' and (selection in ('mcp', 'cli') or allow_api and selection == 'api'):
                    routes[key] = selection
            saved = dict(saved, routes=routes)
        if (set(previous) != {'scope', 'pins'} or saved != scope
                or type(previous['pins']) is not dict or set(previous['pins']) != required):
            raise SetupSelectionError('Recheck the original build scope, host and connection choice.')
        for key, pin in previous['pins'].items():
            if (type(pin) is not dict or set(pin) != {'revision', 'digest', 'verify'}
                    or type(pin['verify']) is not bool
                    or pin['revision'] is not None and not re.fullmatch('[a-f0-9]{40}|[a-f0-9]{64}', str(pin['revision']))
                    or pin['digest'] is not None and not re.fullmatch('[a-f0-9]{64}', str(pin['digest']))):
                raise SetupSelectionError('Use the original build setup check.')
            row = setup.get(key, {})
            separate_match = row.get('comparison') == 'match' and row.get('reference_root') != row.get('root')
            verified = release.get('status') == 'match' or separate_match
            matches = ((not pin['revision'] or pin['revision'] == pins[key]['revision'])
                       and (not pin['digest'] or pin['digest'] == row.get('identity_sha256')))
            if not matches or pin['verify'] and not verified:
                if result['next_action'] != 'recover':
                    result.update(next_action='recover', message='Check the clean copy against the original reviewed release.')
            # A successful copy check can precede a connection hold. Retain
            # that verified identity even when another prerequisite is pending.
            if not (verified and matches):
                pins[key] = dict(pin, verify=pin['verify'] or row.get('status') != 'ready')
    return dict(scope=scope, pins=pins)


def _start(intent='welcome', *, focus=None, workspace=None, inspect_root=None,
          work_parent=None, need=(), observed=(), route='auto', release_manifest=None, project_manifest=None,
          saved_work=False, source=None, source_route=None, omni_route=None, operation_route=(),
          connections=None, environment='auto', tour_choices=(), refactor_next=None,
          report_needed=False, save_only=False, resume_request=None, check_branch=False,
          review_branches=False, model_parsers=False, draft=False, app_publish=False, app_build=False, **options):
    """Return the next host instruction without opening a project or contacting a service."""
    if intent not in INTENTS or focus not in (None, 'models', 'artifacts'):
        raise ValueError('Unknown work choice.')
    if focus and intent in ('resume', 'welcome', 'tour', 'unsure'):
        raise SetupSelectionError('Use the saved scope on resume. Select a focus only for a work request.')
    if inspect_root is not None and (intent != 'welcome' or focus):
        raise SetupSelectionError('Use --inspect-root by itself to check an installation before starting work.')
    if review_branches and check_branch:
        raise SetupSelectionError('Review migration branches separately from comparing one branch.')
    if check_branch or review_branches:
        if (intent != 'resume' or resume_request is not None or connections is not None or source
                or need or observed or route != 'auto' or source_route or omni_route or operation_route
                or save_only or refactor_next or report_needed):
            raise SetupSelectionError('Check a saved branch separately. Keep its existing route and account.')
    if resume_request is not None:
        if (intent != 'resume' or work_parent is None or not Path(work_parent).is_absolute()
                or connections is not None or source is not None or need or observed
                or route not in ('auto', 'offline') or source_route or omni_route or operation_route):
            raise SetupSelectionError('Use the saved name and its approved local work parent without connections.')
        route = 'offline'
    if save_only:
        if intent in ('welcome', 'tour', 'resume', 'repair') or focus or report_needed or refactor_next:
            raise SetupSelectionError('Use save-only for a new real interview without selecting a workflow.')
        if (connections is not None or need or observed or route not in ('auto', 'offline')
                or source_route or omni_route or operation_route):
            raise SetupSelectionError('Keep a saved interview offline, without connections or operations.')
        route = 'offline'
    if intent == 'tour':
        return _guided_tour(tour_choices)
    if tour_choices:
        raise SetupSelectionError('Keep sample choices in the tour. Start real work separately.')
    if intent == 'unsure' and not save_only:
        return {'protocol': START_PROTOCOL, 'intent': intent, 'next_action': 'clarify_goal',
                'paired_assessment': False, 'agents_dispatched': False, 'authorizes_read': False,
                'authorizes_write': False, 'created_project': False,
                'message': 'What would you like to be easier for your team? You can answer in your own words.',
                'choices': {'migration': 'Bring a report from another tool into Omni',
                            'refactor': 'Improve existing data or reports',
                            'net-new': 'Answer a new question with our data',
                            'tour': 'Just exploring. Show me an example.'}}
    # An inherited parser option must never turn a sample or a question into setup.
    if model_parsers and (intent not in (*MIGRATIONS, 'resume') or save_only or resume_request is not None
                          or check_branch or review_branches):
        raise SetupSelectionError('Check parsers separately for a migration that needs the model parser profile.')
    if project_manifest is not None and intent != 'resume':
        raise SetupSelectionError('Use the saved pair only to resume its project.')
    # Rollback affects new starts only. Never redirect an old journal to the new default.
    manifest = project_manifest if intent == 'resume' else release_manifest
    if intent == 'resume' and release_manifest is not None and project_manifest is None:
        raise SetupSelectionError('Resume with the original project pair. Keep the current default for new starts.')
    guided = intent == 'migration' and focus != 'models'
    if report_needed:
        if not guided or source is not None:
            raise SetupSelectionError('Use report-needed only for one unnamed report with no source yet.')
        connections = {'selection': 'single'}
    interview = (source, connections, guided, environment, intent) if intent in MIGRATIONS and not save_only else None
    new_artifact = not save_only and (intent in ('net-new', 'migration') and focus != 'models'
                                      or intent in ('refactor', 'pre-migration-refactor') and focus == 'artifacts')
    paired = not save_only and intent in (*MIGRATIONS, 'refactor')
    selected = {'models': 'dma', 'artifacts': 'oaa'}.get(focus)
    required = [k for k in NAMES if (paired or intent == 'resume' or inspect_root is not None
                or k == selected or NAMES[k] == Path(__file__).parents[1].name)]
    try:
        setup, guidance = _setup(options, workspace, inspect_root, work_parent, need, observed, route,
                                 manifest=manifest, source_route=source_route, omni_route=omni_route,
                                 operation_route=operation_route, interview=interview, required=required,
                                 new_artifact=new_artifact, model_parsers=model_parsers, draft=draft,
                                 app_publish=app_publish, app_build=app_build,
                                 clarify_save=intent in ('net-new', 'repair', 'resume') and focus != 'models',
                                 build=intent == 'net-new' and not save_only)
    except OSError as exc:
        # The path to the verifier or release manifest itself may be unavailable.
        code = getattr(exc, 'winerror', None)
        if sys.platform != 'win32' or not (code == 206 or code is None and exc.errno == errno.ENAMETOOLONG):
            raise
        return dict(protocol=START_PROTOCOL, intent=intent, next_action='recover', reason='windows_path_too_long',
                    agents_dispatched=False, created_project=False, authorizes_read=False, authorizes_write=False,
                    pending_setup=['verified-entry'],
                    message='Windows could not open a setup file this far inside the folder. I need to reopen '
                            'the same reviewed version from a shorter private local folder and recheck setup. '
                            'Your original files and saved work stay in place.')
    ready = [key for key in NAMES if setup[key]['status'] == 'ready']
    result = {'protocol': START_PROTOCOL, 'intent': intent, 'setup': setup,
              'ready_skills': ready if inspect_root is None else [], 'paired_assessment': paired, 'authorizes_write': False,
              'agents_dispatched': False, 'created_project': False}
    affected = [k for k in required if setup[k]['status'] == 'drift']
    if inspect_root is None and affected:
        return dict(result, next_action='recover', pending_setup=affected, authorizes_read=False,
                    message=setup[affected[0]]['recovery'])
    blocked = [k for k in required if setup[k].get('reason') == 'windows_path_too_long']
    path_hold = next((h for h in setup.get('task', {}).get('holds', ())
                      if h.get('reason') == 'windows_path_too_long'), None)
    if blocked or path_hold:
        return dict(result, next_action='recover', reason='windows_path_too_long', authorizes_read=False,
                    pending_setup=blocked or ['workspace'],
                    message=setup[blocked[0]]['recovery'] if blocked else path_hold['recovery'],
                    choices=['Check a shorter private folder', 'Pause and keep my work in place'])
    if manifest is not None and (setup['release']['status'] != 'match' or setup['pair'] != 'compatible_entry'):
        return dict(result, next_action='recover', pending_setup=setup['release']['mismatch'] or list(NAMES),
                    message='Use the original reviewed pair for this project. Preserve local edits and saved decisions.')
    advice = setup.get('windows_path_advice', {})
    if advice.get('blocking'):
        return dict(result, next_action='recover', reason='incomplete_windows_checkout', authorizes_read=False,
                    pending_setup=advice['incomplete'], message=advice['recovery'],
                    choices=['Check a shorter private folder', 'Pause and keep my work in place'])
    storage = next((h for h in setup.get('task', {}).get('holds', ())
                    if h.get('reason') == 'app_storage_unverified'), None)
    if storage and intent != 'welcome':
        return dict(result, next_action='recover', reason=storage['reason'], authorizes_read=False,
                    pending_setup=['workspace'], message=storage['recovery'],
                    choices=['Check a private local folder', 'Pause and keep my work in place'])
    if model_parsers and setup['parser_check']['status'] != 'ready':
        return dict(result, next_action='recover', authorizes_read=False,
                    message=setup['parser_check']['message'], pending_setup=['model-parsers'])
    if inspect_root is not None:
        # Inspection is never a dispatch path, even for a byte-identical copy.
        return dict(result, next_action='review_installation', authorizes_read=False,
                    message='Use the verified checkout for new work and the original project versions for '
                            'saved work. Keep unverified installed skills out of this session.')
    if save_only:
        hold = setup['task']['first_hold']
        if Path(__file__).parents[1].name not in (NAMES[key] for key in ready):
            return dict(result, next_action='recover', message='Select a complete copy to save this interview.')
        goal = 'Leave the project type open.' if intent == 'unsure' else 'Keep the user’s stated goal.'
        return dict(result, next_action='recover' if hold else 'save_interview', authorizes_read=False,
                    message=hold['recovery'] if hold else (
                        f'Save the interview locally. {goal} '
                        'Record confirmed answers and leave undecided choices open.'))
    if intent == 'welcome':
        choices = dict(CHOICES)
        if saved_work is True:
            choices['resume'] = 'Resume saved work'
        return dict(result, next_action='choose', choices=choices,
                    message='Welcome to Omni Accelerators! What would you like to do?')
    if check_branch or review_branches:
        result['authorizes_read'] = False
        hold = setup['task']['first_hold']
        profiles = [setup[key].get('profile_hashes') for key in NAMES]
        if (setup['pair'] != 'compatible_entry' or not profiles[0] or not all(profiles[0])
                or profiles[0] != profiles[1] or hold):
            return dict(result, next_action='recover', message=hold['recovery'] if hold else
                        'Use the matching reviewed accelerator pair for this saved project.')
        if review_branches:
            return dict(result, next_action='review_migration_branches',
                        message='Which saved migration should I use for a read-only branch review?')
        return dict(result, next_action='check_saved_branch',
                    message='Which saved migration and existing branch should I check against main?')
    if 'app_delivery' in setup:
        result.update(app_delivery=setup.pop('app_delivery'), authorizes_read=False)
    if intent == 'resume':
        if resume_request is not None:
            result['authorizes_read'] = False
            task = setup['task']
            if Path(__file__).parents[1].name not in (NAMES[key] for key in ready):
                return dict(result, next_action='recover', message='Select a complete copy to check saved work.')
            if task['first_hold']:
                return dict(result, next_action='recover', message=task['first_hold']['recovery'])
            # Only the current package reads local records. The active project's
            # own verified reader is responsible for any further inspection.
            drafts = _drafts()
            # Keep setup diagnostics and package inventories out of the recap.
            result['setup'] = {k: setup[k] for k in ('host', 'pair', 'task', 'dependency_policy')}
            lookup = drafts.find(task['work_parent'], resume_request)
            if lookup['next_action'] == 'choose_interview':
                # Return candidate names without disclosing their shared private path.
                result['setup']['task'] = dict(task, work_parent=None)
            return dict(result, **lookup)
        return dict(result, next_action='resume_existing',
                    message='Which saved interview or project would you like to resume? Its name is enough in this workspace.')
    if setup.get('profile_mismatch'):
        return dict(result, next_action='recover', pending_setup=list(NAMES),
                    message='These copies have missing or different connection guides. Open the matching '
                            'accelerator folders together. I’ll keep your saved work and can plan offline.')
    if paired and (setup['pair'] == 'entry_mismatch' or setup.get('aibi_missing')):
        return dict(result, next_action='recover', pending_setup=list(NAMES),
                    message='Select matching copies of both accelerators. Keep local edits and the original project intact.')

    def copy_help(key):
        if setup[key]['status'] in ('missing', 'incomplete'):
            return (f'I need a complete copy of {CHECKOUTS[key]}. Open the folder containing both '
                    'accelerators side by side, or tell me where to find your copy.')
        return f'I could not verify {CHECKOUTS[key]}. ' + setup[key]['recovery']

    if not paired:
        owner = {'models': 'dma', 'artifacts': 'oaa'}.get(focus)
        if owner and owner not in ready:
            return dict(result, next_action='recover', coordinator=owner, message=copy_help(owner))
        hold = setup['task']['first_hold']
        if new_artifact and hold and hold['step'] == 'workspace' and work_parent is not None:
            return dict(result, next_action='recover', coordinator=owner, message=hold['recovery'])
        return dict(result, next_action='existing_workflow',
                    coordinator=owner, message='Keep the existing build or focused repair workflow. Use the stated goal.')
    # Established workflows still route new work by the requested outcome.
    # Existing projects, explicit owner decisions and continuations use their native resume path.
    owner = {'models': 'dma', 'artifacts': 'oaa'}.get(focus, 'oaa' if intent == 'migration' else 'dma')
    if guidance and guidance.get('offline_only'):
        # This assessment stays with its initiating host, even if the other entry resumes it.
        starter = next((key for key in NAMES if NAMES[key] == Path(__file__).parents[1].name), None)
        if not starter:
            raise SetupSelectionError('Use the verified accelerator entry for this assessment.')
        if focus and guidance.get('coordinator', owner) != owner:
            raise SetupSelectionError('Keep the original coordinator and reconcile the requested scope first.')
        owner = guidance.get('coordinator', owner if focus else starter)
    review = assessment(intent, owner, scope=focus)
    unavailable = [key for key in review['actions'] if key not in ready]
    review['instructions'] = {
        key: str(Path(setup[key]['root']) / NAMES[key] / 'references' /
                 REVIEWS['refactor' if intent == 'pre-migration-refactor' else intent][key])
        for key in ready
    }
    review['pending_evidence'] = list(review['actions'])
    if guidance and guidance.get('offline_only'):
        review['authorizes_read'] = False
        review['actions'] = {
            'oaa': 'Wait for confirmed scope and a supplied draft. Inventory its pages and dependencies offline.',
            'dma': 'Wait for the confirmed selection. Assess only its supplied model and access evidence offline.'}
        guide = guidance.get('pilot', {}).get('guide', 'references/source-catalog.md')
        review['instructions'] = {k: str(Path(setup[k]['root']) / NAMES[k] / guide) for k in ready}
    if focus == 'models':
        review['actions']['oaa'] += ' Review existing consumers only. Do not start artifact production.'
    elif focus == 'artifacts':
        review['actions']['dma'] += ' Check reuse only. Return any gap to the artifact owner.'
    next_action = 'recover' if owner not in ready else 'partial_assessment' if unavailable else 'assess_together'
    prompts = {None: 'What would you like to improve in your existing data or reports?',
               'preserve': 'What needs to stay the same?',
               'audience': 'Who relies on this today?',
               'review': 'I’ll use your answers to outline the changes and what we should check.'}
    message = prompts[refactor_next if intent == 'refactor' else None]
    if next_action == 'recover':
        message = (('I can keep planning here. ' + message + ' For the full review, ' + copy_help(owner))
                   if intent == 'refactor' else copy_help(owner))
    elif guidance is not None:
        result['interview'] = guidance
        if guidance.get('offline_only'):
            result['authorizes_read'] = False
        message = guidance['message']
        # Optional prompts do not replace the required workflow step or a setup recovery.
        config = guidance.get('configuration', {})
        if config and not setup['task']['first_hold']:
            if 'offer' in config:
                message = config['offer']['message']
            elif 'template_next' in config:
                message = config['template_next']
            elif 'template_note' in config:
                message += ' ' + config['template_note']
        if intent == 'pre-migration-refactor':
            review['follow_up'] = 'Carry approved findings into migration in this project with the same coordinator.'
    if next_action == 'partial_assessment':
        message = (message + ' I can start with the available files. ' + copy_help(unavailable[0])
                   if intent == 'refactor' else
                   copy_help(unavailable[0]) + ' I can start with the available files. ' + message)
    return dict(result, coordinator=owner, joint_assessment=review, next_action=next_action,
                pending_setup=unavailable, message=message)


_BRANCH_OPERATIONS = {'check_saved_branch': 'branch comparison', 'review_migration_branches': 'branch review'}
_BRANCH_ISSUES = {
    'service_unavailable': 'The branch review service is unavailable.',
    'session_expired': 'Your sign-in expired.',
    'connection_unverified': 'I could not confirm a new connection for the saved project.',
    'review_unverified': 'I could not confirm the outcome. Keep cleanup on hold for private review.',
}
_CONNECT = 'Use an approved connection'
_HANDOFF = 'Prepare a lead handoff'
_PAUSE = 'Save and pause'


def _branch_reply(action, message, **fields):
    return dict(next_action=action, message=message, authorizes_write=False, authorizes_read=False,
                release_approved=False, **fields)


def _branch_pending(operation, reason):
    recovery = {}
    if reason in ('service_unavailable', 'session_expired'):
        recovery[_CONNECT] = 'Sign in through the approved service for the same saved project and account.'
    recovery[_HANDOFF] = 'Prepare a private note for the migration lead here in chat.'
    recovery[_PAUSE] = 'Keep your saved decisions and pause here.'
    return _branch_reply('review_pending', f'{_BRANCH_ISSUES[reason]} The {operation} is pending. '
                         'How would you like to continue?', operation=operation, reason=reason,
                         choices=list(recovery), recovery=recovery)


def branch_recovery_step(entry, pending, choice, *, reconnect=None):
    """Use the host's private, saved-scope session factory only on an explicit connection choice."""
    route = entry.get('next_action') if type(entry) is dict else None
    operation = _BRANCH_OPERATIONS.get(route) if type(route) is str else None
    reason = pending.get('reason') if type(pending) is dict else None
    if (not operation or entry.get('intent') != 'resume' or type(reason) is not str or reason not in _BRANCH_ISSUES
            or pending != _branch_pending(operation, reason) or type(choice) is not str
            or choice not in pending['choices'] or (choice != _CONNECT and reconnect is not None)):
        raise SetupSelectionError('Choose an available option for this pending branch request.')
    if choice == _PAUSE:
        return _branch_reply('paused', 'Paused. Your saved migration and its decisions are unchanged.')
    if choice == _HANDOFF:
        return _branch_reply('show_branch_handoff', 'Here is a private draft for the migration lead. Nothing was sent.',
                             draft=f'Please check the saved project, approved connection and read access for the '
                                   f'pending {operation} in the private review service. Keep any cleanup on hold '
                                   'until previous attempts are reconciled.', sent=False)
    # The trusted host must rebind and retain the fresh session privately. Never
    # forward an old action, account, reference or grant, or call step() here.
    try:
        fresh = reconnect(route) if callable(reconnect) else None
        if callable(getattr(fresh, 'step', None)):
            return _branch_reply('confirm_branch_scope', 'Confirm the same saved project, account and scope '
                                 'in the approved service before requesting a fresh read-only check. '
                                 'No operation was retried. Keep uncertain cleanup on hold.')
    except Exception:
        pass  # Host errors and session details stay private.
    return _branch_pending(operation, 'connection_unverified')


def _branch_step(session, action, operation, **options):
    reason = 'service_unavailable'
    try:
        step = getattr(session, 'step', None)
        if callable(step):
            result = step(action, **options)
            reason = 'review_unverified'
            if type(result) is dict and type(result.get('next_action')) is str:
                if (result['next_action'] == 'review_pending'
                        and result.get('reason') in ('service_unavailable', 'session_expired')):
                    reason = result['reason']
                elif all(result.get(key) is False for key in ('authorizes_read', 'authorizes_write', 'release_approved')):
                    # A scope hold or a completed comparison is not a sign-in problem.
                    return result
    except Exception:
        reason = 'review_unverified'
    if action == 'stop':
        return _branch_reply('paused', 'Paused. Your saved migration and its decisions are unchanged.')
    return _branch_pending(operation, reason)


def branch_check_step(entry, session, action='check'):
    """Chat host only. The launcher never loads a peer, profile, grant or project from CLI input."""
    if (entry.get('intent') != 'resume' or entry.get('next_action') != 'check_saved_branch'
            or action not in ('check', 'open_profile', 'saved', 'not_visible', 'different_file', 'review', 'stop')):
        raise SetupSelectionError('Resume the saved project and request a branch comparison first.')
    return _branch_step(session, action, 'branch comparison')


def branch_review_step(entry, session, action='audit', *, reference=None):
    """Prepare a review or a lead decision. Cleanup is never dispatched from chat."""
    if (entry.get('intent') != 'resume' or entry.get('next_action') != 'review_migration_branches'
            or action not in ('audit', 'review', 'hold', 'request_cleanup', 'reconcile', 'stop')
            or (action in ('hold', 'request_cleanup', 'reconcile')) != (reference is not None)):
        raise SetupSelectionError('Resume the saved project and request a separate branch review.')
    return _branch_step(session, action, 'branch review', reference=reference)


def smoke_profile_step(profile_step, *, action='check', approve=None):
    """Maintainer request only. The host binds the reviewed DMA runner, selectors and wheelhouse."""
    if (action not in ('check', 'decline', 'review')
            or (not callable(approve) if action == 'review' else approve is not None)):
        raise SetupSelectionError('Review the selected smoke dependencies through the approved host.')
    if action == 'decline' or profile_step is None:
        return dict(status='PENDING', next_action='keep_pending', authorizes_write=False,
                    message='The optional checks are still pending. I left your setup unchanged.')
    return profile_step(approve=approve)


def private_profile_step(result, connections, action, *, account=None, profile=None, origin=None,
                         environment='auto', credential_names=None):
    """Host-only action after an explicit chat choice. Never read values from chat.

    The caller keeps the same private connection inventory across coordinators.
    Saving adds only an unverified public binding for this one operation.
    """
    guide = result.get('interview', {})
    op = guide.get('operation')
    side = 'omni' if op == 'omni-read' else 'source'
    inventory = connections.get(side, {})
    if (result.get('intent') not in MIGRATIONS or result.get('next_action') == 'recover'
            or guide.get('step') != 'prepare_api'
            or action not in ('open', 'saved', 'fields', 'not_visible', 'different_file')
            or (action != 'fields' and credential_names is not None)
            or op not in inventory.get('api_available', ()) or op in inventory.get('declined_api', ())
            or inventory.get('selected', {}).get(op) is not None
            or any(item['id'] == account for item in inventory['accounts'])):
        raise SetupSelectionError('Check the missing operation and selected account first.')
    provider = 'omni' if side == 'omni' else guide['source']
    # Loading is restricted to our own reviewed checkout. The interview
    # cannot open a file, launch a process or confer a credential grant.
    spec = importlib.util.spec_from_file_location('_setup', Path(__file__).with_name('accelerator_setup.py'))
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    api = setup._api_helper()
    if provider not in api.KEYS or op not in (*setup.SOURCE_READS, 'omni-read'):
        raise SetupSelectionError('No private profile is available for this connection.')
    # Never upgrade an earlier restricted finding on retry.
    previous = guide['execution']['environment']
    mode = environment if previous == 'local' else previous
    if action == 'fields':
        fields = api.profile_field_guide(provider, credential_names=credential_names, compare=True)
        return dict(status='field_names_only', next_action='prepare_api', field_guide=fields,
                    message=fields['message'], choices=guide['choices'], credentials_checked=False,
                    access_verified=False, query_authorized=False, write_authorized=False)
    if action in ('not_visible', 'different_file'):
        return api.editor_recovery(different_file=action == 'different_file', environment=mode)
    if not all(type(value) is str and value for value in (account, profile, origin)):
        raise SetupSelectionError('Confirm the account and private profile first.')
    entry = dict(id=account, platform=provider, label=profile, operations=[op], route='api',
                 api_profile=api.public_profile_reference(provider, profile, origin))
    setup._side(dict(inventory, accounts=[*inventory['accounts'], entry]), side, guide['source'])
    answer = api.setup_action('prepare' if action == 'open' else 'check', provider, profile, origin,
                              environment=mode, open_local=action == 'open')
    if answer.get('credentials_checked') is True:
        inventory['accounts'].append(entry)
        inventory.setdefault('selected', {})[op] = account
        inventory.get('consent', {}).pop(op, None)
        # A failed probe on the original connector says nothing about this one.
        connections.get('report', {}).get('checks', {}).pop(op, None)
    return answer


def profile_arguments(result, destinations):
    """Build only public flags for approved adapters from a fresh host interview.

    destinations maps the requested read operations to their independently
    established API origins. Never consume a handoff supplied by a project file.
    Live authorization remains with each adapter.
    """
    interview = result.get('interview', {})
    if (result.get('intent') not in MIGRATIONS or not destinations
            or result.get('next_action') == 'recover'):
        raise SetupSelectionError('Check the selected connections for this migration first.')
    flags = {}
    for operation, origin in destinations.items():
        row = interview.get('operations', {}).get(operation, {})
        if (row.get('status') not in ('verify_identity', 'reported_match')
                or result['setup']['task']['operations'].get(operation, {}).get('status') != 'requires_verification'):
            raise SetupSelectionError('Confirm the selected account for this read first.')
        ref = row.get('api_profile')
        if ref is None:
            continue  # Existing MCP / managed credential, no local override.
        omni = operation == 'omni-read'
        if (row['route'] != 'api' or ref['origin'] != origin
                or ref['provider'] != ('omni' if omni else interview['source'])):
            raise SetupSelectionError('The selected account has changed. Check it again.')
        flag = '--omni-api-profile' if omni else '--source-api-profile'
        value = ref['profile'] if omni else ref['provider'] + '=' + ref['profile']
        if flags.setdefault(flag, value) != value:
            raise SetupSelectionError('Use separate connections for these reads.')
    return [item for pair in flags.items() for item in pair]


def diagnostic(result):
    """Allowlisted support export. Exclude paths, business context, values and arbitrary exception text."""
    setup = result.get('setup', {})
    task = setup.get('task', {})
    hold = task.get('first_hold') or {}
    if result.get('reason') == 'windows_path_too_long':
        hold = dict(step='windows_path_too_long',
                    recovery='Check a shorter private local folder and retry with the same reviewed versions.')
    if result.get('reason') in ('incomplete_windows_checkout', 'app_storage_unverified'):
        hold = dict(step=result['reason'], recovery=result['message'])
    if result.get('pending_setup') == ['model-parsers']:
        hold = dict(step='model-parsers', recovery=setup['parser_check']['message'])
    report = dict(schema='omni-setup-diagnostic.v1', next_action=result['next_action'],
                host=setup.get('host'), python=task.get('python'), platform=task.get('platform'),
                pair=setup.get('pair'), release=setup.get('release', {}).get('status'),
                packages={key: {field: setup[key][field] for field in ('status', 'identity_sha256','revision')}
                          for key in NAMES if key in setup},
                operations=task.get('operations', {}), first_hold=hold.get('step'),
                recovery=hold.get('recovery') or ('Restore the original reviewed copies before retrying.'
                                                 if result['next_action'] == 'recover' else None),
                authorizes_write=False)
    if 'windows_path_advice' in setup:
        report['windows_path_risks'] = [area for area in (*NAMES, 'workspace', 'temporary')
                                        if area in setup['windows_path_advice']['excess_units']]
    return report


def local_draft_step(entry, request):
    """Run a single explicit draft request only in this verified artifact checkout."""
    return next(_local_draft_steps(entry, request))


def _local_draft_steps(entry, request, stream=None):
    """Keep any scoped read decision inside a single foreground artifact process."""
    step = entry.get('draft_step', {})
    if (entry.get('next_action') != 'check_draft_access' or step.get('delivery') != 'artifact_accelerator'
            or step.get('route') != 'api' or sys.platform != 'win32'):
        yield dict(status='pending', authorizes_write=False, message=_DRAFT_HELP['unavailable'])
        return
    if Path(__file__).parents[1].name != NAMES['oaa']:
        yield dict(status='pending', authorizes_write=False, next_action='artifact_accelerator',
                   message='Continue this draft in the matching Artifact Accelerator with the same project and choices.')
        return
    try:
        file = Path(__file__).resolve().parents[2] / 'omni-bi-engineer/scripts/windows_draft_host.py'
        spec = importlib.util.spec_from_file_location('_start_local_draft', file)
        host = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(host)
        if stream is None:
            yield host.local_step(entry, request)
        else:
            yield from host.local_session(entry, stream)
    except (Exception, KeyboardInterrupt):
        yield dict(status='pending', authorizes_write=False, message=_DRAFT_HELP['unknown'])


def _local_publish_steps(entry, request, stream=None):
    """Use only the local verified Artifact Accelerator for a single App publish request."""
    setup = entry.get('setup', {})
    task = setup.get('task', {})
    if (sys.platform != 'win32' or Path(__file__).parents[1].name != NAMES['oaa']
            or entry.get('next_action') != 'check_app_publish_access'
            or entry.get('authorizes_read') is not False or entry.get('authorizes_write') is not False
            or setup.get('oaa', {}).get('status') != 'ready' or setup.get('pair') == 'entry_mismatch'
            or task.get('platform') != 'win32' or task.get('holds') != [] or task.get('first_hold')
            or task.get('operations') != {'publish': dict(route='api', status='requires_verification',
                                                          local_app_publish=True)}
            or entry.get('publish_step') != dict(surface='app', action='publish', route='api', available=True,
                                                  delivery='artifact_accelerator')):
        yield dict(status='pending', authorizes_read=False, authorizes_write=False,
                   message='Recheck App publishing in the matching Artifact Accelerator. Keep the existing draft.')
        return
    try:
        file = Path(__file__).resolve().parents[2] / 'omni-app-engineer/scripts/windows_app_publish.py'
        spec = importlib.util.spec_from_file_location('_start_local_publish', file)
        host = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(host)
        if stream is None:
            yield host.local_step(entry, request)
        else:
            yield from host.local_session(entry, stream)
    except (Exception, KeyboardInterrupt):
        yield dict(status='pending', authorizes_read=False, authorizes_write=False,
                   message='I couldn’t verify the publishing result. Check the saved outcome before trying again.')


def _private_request(limit, build=False):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise SetupSelectionError('Supply each request field once.')
        return dict(pairs)

    raw = sys.stdin.buffer.read(limit + 1)
    if len(raw) > limit:
        raise SetupSelectionError('Shorten the build context.' if build else 'Use a shorter request.')
    request = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique)
    if type(request) is not dict:
        raise SetupSelectionError('Supply one request.')
    return request


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--intent', choices=INTENTS, default='welcome')
    parser.add_argument('--tour-choice', dest='tour_choices', action='append', default=[],
                        help='Replay a sample choice by key or number. Repeat in order for --intent tour only.')
    parser.add_argument('--resume-stdin', action='store_true',
                        help='Look up a saved name in the explicitly selected work parent. Read one JSON object.')
    parser.add_argument('--continue-build-stdin', action='store_true',
                        help='Recheck an interrupted net-new step using its private chat context.')
    parser.add_argument('--check-branch', action='store_true',
                        help='Prepare a saved branch comparison in chat. Requires --intent resume.')
    parser.add_argument('--review-branches', action='store_true',
                        help='Review migration branches on a saved project. Requires --intent resume.')
    parser.add_argument('--saved-work', action='store_true', help='Show Resume only for known prior work')
    parser.add_argument('--source', '--source-platform', help='Already named source platform. Never supply a URL or credential.')
    parser.add_argument('--environment', choices=('auto', 'local', 'cloud', 'restricted', 'unknown'),
                        default='auto', help='Where the tools execute, independent of the chat client')
    parser.add_argument('--connections-stdin', action='store_true',
                        help='Read nonsecret connector labels and observations as JSON from the host')
    parser.add_argument('--focus', choices=('models', 'artifacts'), help='Explicit limited scope only')
    parser.add_argument('--build-surface', dest='build_surfaces', action='append', choices=tuple(_BUILD_SURFACES),
                        default=[], help='Only confirmed new outputs. Repeat for combined work.')
    parser.add_argument('--build-package-sha256', help='Expected Artifact Accelerator bundle from the trusted handoff.')
    parser.add_argument('--refactor-next', choices=('preserve', 'audience', 'review'),
                        help='First unresolved refactor question after the user has stated the goal.')
    parser.add_argument('--report-needed', action='store_true',
                        help='A single report migration is requested but neither name nor source is known.')
    parser.add_argument('--host', choices=('claude_code', 'codex', 'cursor', 'unknown'), default='unknown')
    parser.add_argument('--workspace', type=Path, help='Approved parent of the two conventionally named checkouts')
    parser.add_argument('--work-parent', type=Path, help='Existing approved project parent outside the selected checkouts')
    parser.add_argument('--model-parsers', action='store_true',
                        help='Check the optional migration parser environment before connections.')
    parser.add_argument('--save-only', action='store_true', help='Check only the local folder for a requested interview draft')
    parser.add_argument('--route', default='auto', choices=('auto', 'mcp', 'cli', 'api', 'offline'))
    for side in ('source', 'omni'):
        parser.add_argument('--' + side + '-route', choices=('auto', 'mcp', 'cli', 'api', 'offline'))
    parser.add_argument('--operation-route', action='append', default=[], help='Override one OPERATION=ROUTE')
    parser.add_argument('--app-publish', action='store_true',
                        help='Check publishing separately for a reviewed draft of an existing App on main.')
    parser.add_argument('--publish-request-stdin', action='store_true',
                        help='One Windows App publishing step. Requires separate interactive verification.')
    parser.add_argument('--publish-session-stdin', action='store_true',
                        help='One interactive Windows App publish task. Send one private JSON line per turn.')
    parser.add_argument('--draft-request-stdin', action='store_true',
                        help='One selected Windows draft step. Requires separate interactive verification.')
    parser.add_argument('--draft-session-stdin', action='store_true',
                        help='One interactive Windows draft task. Send one private JSON line per turn.')
    parser.add_argument('--draft', choices=('create-app', 'update-app', 'create-dashboard', 'update-dashboard'),
                        help='Check setup for one draft in an existing Omni document without reading or writing it.')
    parser.add_argument('--need', action='append', default=[], help='One requested operation per flag, in order')
    parser.add_argument('--observed', action='append', default=[], help='One host-observed route:operation. Advisory only.')
    parser.add_argument('--inspect-root', type=Path, help='Inspect an existing skills directory as data only')
    for option in ('companion-root', 'reference-root', 'companion-reference-root'):
        parser.add_argument('--' + option, type=Path, help='Approved skills directory for read-only inspection')
    try:
        parser.add_argument('--release-manifest', type=Path, help='Host-selected reviewed pair for a new start')
        parser.add_argument('--project-manifest', type=Path, help='Original reviewed pair on resume')
        parser.add_argument('--diagnostic', action='store_true', help='Print only redacted setup state')
        args = vars(parser.parse_args(argv))
        redacted = args.pop('diagnostic')
        stdin = args.pop('connections_stdin')
        resume = args.pop('resume_stdin')
        build = args.pop('continue_build_stdin')
        local = args.pop('draft_request_stdin')
        session = args.pop('draft_session_stdin')
        publish = args.pop('publish_request_stdin')
        publish_session = args.pop('publish_session_stdin')
        if ((publish or publish_session) and (not args['app_publish'] or args['route'] != 'api'
                                              or (publish and publish_session))
                or args['app_publish'] and (local or session or args['draft'] or stdin or resume or build
                                             or (publish or publish_session) and redacted)):
            raise SetupSelectionError('Check one App publication separately with the selected API connection.')
        if (local or session) and (not args['draft'] or args['route'] != 'api' or stdin or redacted
                                   or resume or build or (local and session)):
            raise SetupSelectionError('Use one draft with the selected API connection and no other request.')
        if resume or build:
            if stdin or redacted or resume and build:
                raise SetupSelectionError('Keep private interview answers separate from setup exports and connections.')
            if build and args['intent'] != 'net-new':
                raise SetupSelectionError('Continue the original new build only.')
            if resume and args['intent'] != 'resume':
                raise SetupSelectionError('Use named resume on its own without connections or diagnostics.')
            args['continue_build' if build else 'resume_request'] = _private_request(65536 if build else 4096, build)
        if stdin and args['save_only']:
            raise SetupSelectionError('Keep a saved interview offline, without connection details.')
        if stdin and not args['tour_choices'] and args['intent'] in MIGRATIONS and args['source']:
            raw = sys.stdin.buffer.read(65537)
            if len(raw) > 65536:
                raise SetupSelectionError('Use a smaller nonsecret account summary.')
            args['connections'] = json.loads(raw.decode('utf-8-sig'))
        result = start(**args)
        if (publish or publish_session) and result.get('next_action') == 'check_app_publish_access':
            request = _private_request(65536) if publish else None
            for reply in _local_publish_steps(result, request, sys.stdin.buffer if publish_session else None):
                print(json.dumps(reply, allow_nan=False), flush=True)
            return 0
        if session and result.get('next_action') == 'check_draft_access':
            for reply in _local_draft_steps(result, None, sys.stdin.buffer):
                print(json.dumps(reply, allow_nan=False), flush=True)
            return 0
        if local and result.get('next_action') == 'check_draft_access':
            step = result['draft_step']
            consume = (sys.platform == 'win32' and Path(__file__).parents[1].name == NAMES['oaa']
                       and step.get('delivery') == 'artifact_accelerator' and step['route'] == 'api')
            result = local_draft_step(result, _private_request(65536) if consume else None)
        if redacted:
            result = diagnostic(result)
    except (OSError, ValueError, ImportError, SyntaxError, RecursionError) as error:
        print(json.dumps({'protocol': START_PROTOCOL, 'next_action': 'recover', 'authorizes_write': False,
                          'message': str(error) if isinstance(error, SetupSelectionError) else
                          'Check the selected copy, readable setup files and supported Python. Keep saved work intact.'}))
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
