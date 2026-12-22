"""Synthetic responses for the scanner contract tests. No installer or byte access."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json


def pin(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()


class ReaderFixture:
    def __init__(self):
        self.requests = []
        self.decision = 'approved'
        self.advisories = 0
        self.purpose = None

    def reader_packages(self, need):
        self.requests.append(need)
        return [dict(name=name, version=version, source='https://example.invalid/' + name, sha256=pin(name))
                for name, version in need['versions'].items()]

    def dependency_need(self, scope):
        need = self.requests[-1]
        if pin(need) != scope['context_sha256']:
            return None
        return dict(purpose=self.purpose or need['purpose'], scope_sha256=pin(scope))

    def dependency_review(self, scope):
        now = datetime.now(timezone.utc)
        return dict(scope_sha256=pin(scope), reviewed_at=(now-timedelta(minutes=1)).isoformat(),
                    expires_at=(now+timedelta(minutes=1)).isoformat(), verdict='cleared',
                    open_advisories=self.advisories,
                    evidence={key: pin(key) for key in ('reuse', 'provenance', 'license', 'advisories',
                                                       'transitive', 'bundled', 'permissions')})

    def measured_dependencies(self, scope):
        return [pin(row['name'].casefold()) for row in scope['packages']]

    def authorize_dependency(self, binding):
        return dict(binding, reference='fixture', decision=self.decision,
                    expires_at=(datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat())
