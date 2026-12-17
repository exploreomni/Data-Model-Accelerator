"""Read-only Omni Accelerators entry. Both primary skills ship this same protocol.

Resolve intent from the user's request in the host. Never infer authorization
from text, available tools, installed files or a previous sample.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys


START_PROTOCOL = 'omni-start-v1'
CHOICES = {
    'tour': 'Show me around with sample data',
    'migration': 'Move my existing reports to Omni',
    'pre-migration-refactor': 'Clean up my data and reports before moving them',
    'net-new': 'Build something new in Omni',
    'unsure': "I'm not sure. Help me decide.",
}
INTENTS = (*CHOICES, 'welcome', 'refactor', 'resume', 'repair')
MIGRATIONS = ('migration', 'pre-migration-refactor')
NAMES = {'oaa': 'omni-artifact-accelerator', 'dma': 'data-model-accelerator'}
CHECKOUTS = {'oaa': 'Omni-Artifact-Accelerator', 'dma': 'Data-Model-Accelerator'}
REVIEWS = {
    'migration': {'dma': 'migration-routing.md', 'oaa': 'migration-routing.md'},
    'refactor': {'dma': 'requested-scope-and-consumers.md', 'oaa': 'refactor-impact.md'},
}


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


def _setup(options, workspace, inspect_root, work_parent, need, observed, route, manifest,
           source_route, omni_route, operation_route, interview):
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
        parent = Path(workspace).absolute()
        current = next((key for key, folder in CHECKOUTS.items()
                        if parent / folder / 'skills' == here.parents[2]), None)
        if current is None:
            raise SetupSelectionError('For a renamed checkout use --companion-root with its peer skills directory.')
        other = 'dma' if current == 'oaa' else 'oaa'
        options['companion_root'] = parent / CHECKOUTS[other] / 'skills'
    spec = importlib.util.spec_from_file_location('_start_setup', here.with_name('accelerator_setup.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.inspect_setup(inspect_root if inspect_root is not None else here.parents[2], **options)
    if manifest is not None:
        result['release'] = module.check_manifest(result, manifest)
    guidance = None
    if inspect_root is None:
        overrides = module.operation_routes(route, source_route, omni_route, operation_route)
        if interview is not None and result['pair'] != 'entry_mismatch':
            source, connections, guided, environment = interview
            guidance, observed = module.migration_interview(source, connections, need, observed, route, overrides,
                                                           guided=guided, environment=environment)
            # Keep platform safeguards for every proposed read, even on a first
            # prompt where the host has yet to request an explicit operation.
            accounts = [key for key, step in guidance.get('operations', {}).items() if 'account' in step]
            need = tuple(dict.fromkeys([*need, *accounts]))
        result['task'] = module.check_task(result, work_parent if work_parent is not None else workspace,
                                           need, observed, route, overrides=overrides)
    return result, guidance


def start(intent='welcome', *, focus=None, workspace=None, inspect_root=None,
          work_parent=None, need=(), observed=(), route='auto', release_manifest=None, project_manifest=None,
          saved_work=False, source=None, source_route=None, omni_route=None, operation_route=(),
          connections=None, environment='auto', **options):
    """Return the next host instruction without opening a project or contacting a service."""
    if intent not in INTENTS or focus not in (None, 'models', 'artifacts'):
        raise ValueError('Unknown work choice.')
    if focus and intent in ('resume', 'welcome', 'tour', 'unsure'):
        raise SetupSelectionError('Use the saved scope on resume. Select a focus only for a work request.')
    if inspect_root is not None and (intent != 'welcome' or focus):
        raise SetupSelectionError('Use --inspect-root by itself to check an installation before starting work.')
    if intent == 'unsure':
        return {'protocol': START_PROTOCOL, 'intent': intent, 'next_action': 'clarify_goal',
                'paired_assessment': False, 'agents_dispatched': False, 'authorizes_read': False,
                'authorizes_write': False, 'created_project': False,
                'message': 'What would you like to be easier for your team? You can answer in your own words.',
                'choices': {'migration': 'Bring a report from another tool into Omni',
                            'pre-migration-refactor': 'Get our numbers to agree before a move',
                            'net-new': 'Answer a new question with our data',
                            'tour': 'Just exploring. Show me an example.'}}
    if intent == 'tour':
        return {'protocol': START_PROTOCOL, 'intent': intent, 'next_action': 'sample', 'sample_only': True,
                'paired_assessment': False, 'agents_dispatched': False, 'authorizes_write': False,
                'created_project': False,
                'message': 'Try a sample migration or refactor. Which would you like to see?',
                'choices': {'migration': 'Move a sales analysis', 'refactor': 'Simplify two sales calculations'}}
    if project_manifest is not None and intent != 'resume':
        raise SetupSelectionError('Use the saved pair only to resume its project.')
    # Rollback affects new starts only. Never redirect an old journal to the new default.
    manifest = project_manifest if intent == 'resume' else release_manifest
    if intent == 'resume' and release_manifest is not None and project_manifest is None:
        raise SetupSelectionError('Resume with the original project pair. Keep the current default for new starts.')
    guided = intent == 'migration' and focus != 'models'
    interview = (source, connections, guided, environment) if intent in MIGRATIONS else None
    setup, guidance = _setup(options, workspace, inspect_root, work_parent, need, observed, route,
                             manifest=manifest, source_route=source_route, omni_route=omni_route,
                             operation_route=operation_route, interview=interview)
    ready = [key for key in NAMES if setup[key]['status'] == 'ready']
    paired = intent in (*MIGRATIONS, 'refactor')
    result = {'protocol': START_PROTOCOL, 'intent': intent, 'setup': setup,
              'ready_skills': ready, 'paired_assessment': paired, 'authorizes_write': False,
              'agents_dispatched': False, 'created_project': False}
    if manifest is not None and (setup['release']['status'] != 'match' or setup['pair'] != 'compatible_entry'):
        return dict(result, next_action='recover', pending_setup=setup['release']['mismatch'] or list(NAMES),
                    message='Use the original reviewed pair for this project. Preserve local edits and saved decisions.')
    if inspect_root is not None:
        return dict(result, next_action='review_installation',
                    message='Review missing or changed files. Select a trusted copy before starting work.')
    if intent == 'welcome':
        choices = dict(CHOICES)
        if saved_work is True:
            choices['resume'] = 'Resume saved work'
        return dict(result, next_action='choose', choices=choices,
                    message='Welcome to Omni Accelerators! I can help you move reports, simplify calculations '
                            'or build something new. What would you like to do?')
    if intent == 'resume':
        return dict(result, next_action='resume_existing',
                    message='Use the named project and its original version. Ask for its location only if missing.')
    if paired and setup['pair'] == 'entry_mismatch':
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
        return dict(result, next_action='existing_workflow',
                    coordinator=owner, message='Keep the existing build or focused repair workflow. Use the stated goal.')
    # The entry location never selects the owner. These are new runs only.
    # Existing projects, explicit owner decisions and continuations use their native resume path.
    owner = {'models': 'dma', 'artifacts': 'oaa'}.get(focus, 'oaa' if intent == 'migration' else 'dma')
    review = assessment(intent, owner, scope=focus)
    unavailable = [key for key in review['actions'] if key not in ready]
    review['instructions'] = {
        key: str(Path(setup[key]['root']) / NAMES[key] / 'references' /
                 REVIEWS['refactor' if intent == 'pre-migration-refactor' else intent][key])
        for key in ready
    }
    review['pending_evidence'] = list(review['actions'])
    if focus == 'models':
        review['actions']['oaa'] += ' Review existing consumers only. Do not start artifact production.'
    elif focus == 'artifacts':
        review['actions']['dma'] += ' Check reuse only. Return any gap to the artifact owner.'
    next_action = 'recover' if owner not in ready else 'partial_assessment' if unavailable else 'assess_together'
    message = 'What should we simplify, and which results or behaviors need to stay the same?'
    if next_action == 'recover':
        message = copy_help(owner)
    elif guidance is not None:
        result['interview'] = guidance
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
        message = copy_help(unavailable[0]) + ' I can start with the available files. ' + message
    return dict(result, coordinator=owner, joint_assessment=review, next_action=next_action,
                pending_setup=unavailable, message=message)


def diagnostic(result):
    """Allowlisted support export. Exclude paths, business context, values and arbitrary exception text."""
    setup = result.get('setup', {})
    task = setup.get('task', {})
    hold = task.get('first_hold') or {}
    return dict(schema='omni-setup-diagnostic.v1', next_action=result['next_action'],
                host=setup.get('host'), python=task.get('python'), platform=task.get('platform'),
                pair=setup.get('pair'), release=setup.get('release', {}).get('status'),
                packages={key: {field: setup[key][field] for field in ('status', 'identity_sha256','revision')}
                          for key in NAMES if key in setup},
                operations=task.get('operations', {}), first_hold=hold.get('step'),
                recovery=hold.get('recovery') or ('Restore the original reviewed copies before retrying.'
                                                 if result['next_action'] == 'recover' else None),
                authorizes_write=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--intent', choices=INTENTS, default='welcome')
    parser.add_argument('--saved-work', action='store_true', help='Show Resume only for known prior work')
    parser.add_argument('--source', '--source-platform', help='Already named source platform. Never supply a URL or credential.')
    parser.add_argument('--environment', choices=('auto', 'local', 'cloud', 'restricted', 'unknown'),
                        default='auto', help='Where the tools execute, independent of the chat client')
    parser.add_argument('--connections-stdin', action='store_true',
                        help='Read nonsecret connector labels and observations as JSON from the host')
    parser.add_argument('--focus', choices=('models', 'artifacts'), help='Explicit limited scope only')
    parser.add_argument('--host', choices=('claude_code', 'codex', 'cursor', 'unknown'), default='unknown')
    parser.add_argument('--workspace', type=Path, help='Approved parent of the two conventionally named checkouts')
    parser.add_argument('--work-parent', type=Path, help='Existing approved project parent outside the selected checkouts')
    parser.add_argument('--route', default='auto', choices=('auto', 'mcp', 'cli', 'api', 'offline'))
    for side in ('source', 'omni'):
        parser.add_argument('--' + side + '-route', choices=('auto', 'mcp', 'cli', 'api', 'offline'))
    parser.add_argument('--operation-route', action='append', default=[], help='Override one OPERATION=ROUTE')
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
        if args.pop('connections_stdin') and args['intent'] in MIGRATIONS and args['source']:
            raw = sys.stdin.buffer.read(65537)
            if len(raw) > 65536:
                raise SetupSelectionError('Use a smaller nonsecret account summary.')
            args['connections'] = json.loads(raw.decode('utf-8-sig'))
        result = start(**args)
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
