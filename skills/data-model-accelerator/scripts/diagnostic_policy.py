"""Source-independent instructions and capability ceiling for bounded DMA tasks.

The trusted host enforces file boundaries and network isolation. These declarations
can refuse an overbroad request, never grant access or qualify a diagnostic worker.
"""

# Keep the portable wording identical to OAA for hosts receiving just one packet.
DEBUG_RULE = (
    "Never run diagnostics on third-party pages or load scripts from a CDN to debug. "
    "Use synthetic data only in an approved, isolated offline runner with outbound traffic blocked. "
    "Require explicit approval for exact version and integrity pins before loading dependencies. "
    "If unavailable, stop that test and report it unverified. Preserve authorized native Omni App resources and governed QA."
)
DEPENDENCY_RULE = 'For all migrations, refactors and new builds, vet direct, transitive and bundled dependencies before adding, changing or loading them. Check reuse, provenance, license, advisories and exact version and SHA-256 pins. Require scoped human approval. Hold the affected step if evidence is missing.'
SPECIALIST_RULE = (
    "Start with static inspection. This assignment permits only reading assigned evidence and "
    "writing assigned outputs. No shell, browser, script injection, network, dependency loading "
    "or diagnostic execution. Any executable reproduction requires a separate worker. " + DEBUG_RULE + " " + DEPENDENCY_RULE
)
TASK_PREFIX = '# Bounded specialist task\n\n' + SPECIALIST_RULE + '\n\n'
LOCAL_TOOLS = ('file_read', 'assigned_file_write')


def bounded_scope(tools):
    """An omitted declaration grants no tools. Reject aliases and malformed scopes."""
    return (type(tools) in (list, tuple) and len(tools) <= len(LOCAL_TOOLS)
            and all(type(tool) is str and tool in LOCAL_TOOLS for tool in tools)
            and len(set(tools)) == len(tools))


def diagnostic_policy():
    return {'rule': DEBUG_RULE, 'execution_authorized': False, 'browser_script_injection_allowed': False,
            'host_isolation_verified': False}


def specialist_policy():
    return {**diagnostic_policy(), 'rule': SPECIALIST_RULE, 'tool_ceiling': list(LOCAL_TOOLS)}
