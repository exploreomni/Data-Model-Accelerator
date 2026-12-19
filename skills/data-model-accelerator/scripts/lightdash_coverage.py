"""Count native Lightdash comparisons supplied by the authenticated host, without granting authority."""
import re


_DESKTOPS = tuple((platform, host) for platform in ('darwin', 'win32')
                  for host in ('claude_code', 'codex', 'cursor'))
_PINS = ('run_sha256', 'evidence_sha256', 'receipt_sha256')
_KEYS = {'scope_sha256', 'cases', 'mode', 'platform', 'desktop_host', *_PINS, 'completed_at', 'expires_at'}


def _pin(value):
    return type(value) is str and re.fullmatch('[a-f0-9]{64}', value) is not None


def evaluate(records, scope_sha256, cases, now):
    """Require one current, unambiguous native comparison per credited desktop."""
    if (type(records) is not list or not _pin(scope_sha256) or type(cases) is not int or cases <= 0
            or type(now) is not int or now < 0):
        raise ValueError
    completed = set()
    seen = {scope_sha256}
    for record in records:
        if (type(record) is not dict or record.keys() != _KEYS or record['scope_sha256'] != scope_sha256
                or type(record['cases']) is not int or record['cases'] != cases
                or record['mode'] not in ('native', 'rehearsal')
                or type(record['completed_at']) is not int or type(record['expires_at']) is not int
                or not 0 <= record['completed_at'] <= now < record['expires_at']):
            raise ValueError
        desktop = record['platform'], record['desktop_host']
        if desktop not in _DESKTOPS:
            raise ValueError
        # Rehearsal evidence cannot also appear under a different label or platform.
        for key in _PINS:
            pin = record[key]
            if not _pin(pin) or pin in seen:
                raise ValueError
            seen.add(pin)
        if record['mode'] == 'native':
            if desktop in completed:
                raise ValueError
            completed.add(desktop)

    result = {'completed': [], 'remaining': []}
    for platform, host in _DESKTOPS:
        group = 'completed' if (platform, host) in completed else 'remaining'
        result[group].append(dict(platform=platform, desktop_host=host))
    return result
