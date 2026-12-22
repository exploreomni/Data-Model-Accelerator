"""Private, in-memory Looker dashboard dependency index for one trusted wave.

The operator obtains a complete, versioned manifest independently of the wave
request. The index stores only references and fingerprints. It never retains
queries, source results, role values or a reusable authorization grant.
"""
from collections import defaultdict
from copy import deepcopy
from datetime import datetime
import re
from time import monotonic

from omni_wave_receipt import MAX_CASES, digest, hashed, ident, names, need


class FolderManifest:
    """Page a dedicated migration folder using a fresh independent mapping.

    The document list cannot attest workbook revisions or prior source parity.
    Resolve those in the current operator session before paging the folder.
    """
    def __init__(self, client, operator, target, wave, pin):
        self.client = client
        self.document_bindings = operator.document_bindings
        self.scope = s = deepcopy(operator.manifest_scope(dict(target), wave, pin))
        need(s['target'] == target and s['wave_id'] == wave and s['inputs_sha256'] == pin
             and ident(s['folder_id']) and type(s['mapping']) is dict and 0 < len(s['mapping']) <= MAX_CASES,
             'manifest_mapping')

    def manifest_page(self, target, wave, pin, cursor):
        s = self.scope
        page = self.client.document_page(target, s['folder_id'], cursor)
        need(page['total'] == len(s['mapping']), 'manifest_population_changed')
        docs = []
        for record in page['documents']:
            item = s['mapping'].get(record['document_id'])
            need(item and hashed(item['version_sha256']), 'manifest_unbound_document')
            if 'updatedAt' in item:
                need(record['updatedAt'] == item['updatedAt'], 'manifest_document_changed')
            docs.append(dict(document_id=record['document_id'], dashboard_id=item['dashboard_id'],
                             updatedAt=record['updatedAt'], workbook_revision=item['workbook_revision'],
                             version_sha256=digest([s['folder_id'],item['version_sha256'],record['metadata_sha256']])))
        return dict(target=target, wave_id=wave, inputs_sha256=pin, revision=s['revision'],
                    identity_sha256=s['identity_sha256'], population_sha256=s['population_sha256'],
                    snapshot_sha256=digest(s), cursor=cursor, next_cursor=page['next_cursor'],
                    documents=docs, total=page['total'], complete=page['next_cursor'] is None)


class LookerWaveIndex:
    """Use sequentially within an operator session. No global or disk cache."""

    def __init__(self):
        self._scope = None
        self._entries = {}
        self._reverse = {}
        self._generation = None

    @staticmethod
    def _manifest(source, target, wave_id, inputs_sha256):
        documents, cursors, sources = {}, set(), set()
        page_id = None
        fixed = None
        while True:
            need(len(cursors) < MAX_CASES and page_id not in cursors, 'manifest_pagination')
            cursors.add(page_id)
            page = source.manifest_page(deepcopy(target), wave_id, inputs_sha256, page_id)
            need(type(page) is dict and page['target'] == target and page['wave_id'] == wave_id
                 and page['cursor'] == page_id and page['inputs_sha256'] == inputs_sha256
                 and all(hashed(page[k]) for k in ('snapshot_sha256','identity_sha256','population_sha256'))
                 and type(page['revision']) is int and page['revision'] >= 0
                 and type(page['total']) is int and 0 < page['total'] <= MAX_CASES
                 and type(page['documents']) is list and 0 < len(page['documents']) <= page['total'],
                 'manifest_unverified')
            stamp = {k:page[k] for k in ('revision','total','snapshot_sha256','identity_sha256','population_sha256')}
            need(fixed is None or fixed == stamp, 'manifest_changed')
            fixed = stamp
            for row in page['documents']:
                need(type(row) is dict and set(row) == {'document_id','dashboard_id','updatedAt',
                     'workbook_revision','version_sha256'} and ident(row['dashboard_id'])
                     and ident(row['document_id']) and hashed(row['version_sha256'])
                     and type(row['workbook_revision']) is int and row['workbook_revision'] >= 0
                     and type(row['updatedAt']) is str and len(row['updatedAt']) <= 48
                     and datetime.fromisoformat(row['updatedAt'].replace('Z','+00:00')).tzinfo is not None,
                     'manifest_document_version')
                need(row['document_id'] not in documents and row['dashboard_id'] not in sources,
                     'manifest_duplicate_document')
                sources.add(row['dashboard_id'])
                documents[row['document_id']] = dict(row)
            page_id = page['next_cursor']
            need(len(documents) <= fixed['total'] and page['complete'] is (page_id is None),
                 'manifest_incomplete')
            if page_id is None:
                need(len(documents) == fixed['total'], 'manifest_incomplete')
                return fixed, documents, len(cursors)
            need(isinstance(page_id, str) and 0 < len(page_id) <= 4096, 'manifest_pagination')

    @staticmethod
    def _reverse_map(entries):
        reverse = defaultdict(set)
        for entry in entries.values():
            for key, deps in entry['bindings'].items():
                views = set(deps['views'])
                for field in deps['fields']:
                    field = field.split('[', 1)[0]
                    if not re.fullmatch(r'\w+\.\w+', field, re.ASCII):
                        reverse[None].add(key)
                    views.add(field.partition('.')[0])
                    reverse['field', field].add(key)
                for view in views:
                    reverse['view', view].add(key)
                for topic in deps['topics']:
                    reverse['topic', topic].add(key)
                if not deps['complete'] or not views or not deps['topics']:
                    reverse[None].add(key)
        return dict(reverse)

    def refresh(self, source, plan, inputs_sha256, *, metadata_only, mode):
        # A failed refresh must invalidate the old lookup immediately. Reuse
        # unchanged bindings only after the new manifest has been verified.
        self._generation = None
        start = monotonic()
        target = plan['target']
        wave_id = plan['wave_id']
        fixed, docs, pages = self._manifest(source, target, wave_id, inputs_sha256)
        scope = digest([mode, target, wave_id, fixed['identity_sha256'], fixed['population_sha256']])
        cases = defaultdict(dict)
        for c in plan['portfolio']['cases']:
            key = c['case_id']
            cases[c['dashboard_id']][key] = plan['looker_regression']['bindings'][key]
        previous = self._entries if scope == self._scope else {}
        if scope != self._scope or previous.keys() - docs.keys():
            # Revoke old lookups even when a changed population blocks the run.
            self._entries, self._reverse, self._generation = {}, {}, None
        need(set(cases) == {row['dashboard_id'] for row in docs.values()}, 'manifest_population_changed')
        generation = digest([scope, docs, inputs_sha256])
        hits = reads = 0
        entries = {}
        if not metadata_only:
            for doc_id, row in docs.items():
                dashboard = row['dashboard_id']
                key = digest([scope, row, cases[dashboard]])
                entry = previous.get(doc_id)
                if entry and entry['key'] == key:
                    hits += 1
                else:
                    value = source.document_bindings(dict(target), dict(row))
                    reads += 1
                    need(value['target'] == target and value['document'] == row
                         and digest(value['bindings']) == digest(cases[dashboard])
                         and names(value['workbook_names']) and hashed(value['evidence_sha256']),
                         'manifest_binding_drift')
                    entry = dict(key=key, bindings=deepcopy(cases[dashboard]),
                                 names=sorted(value['workbook_names']), evidence_sha256=value['evidence_sha256'])
                entries[doc_id] = entry
        counters = dict(list_pages=pages, document_reads=reads, index_hits=hits,
                        refreshed_entries=reads)
        evidence = digest([fixed, generation, {doc:entry['evidence_sha256'] for doc,entry in entries.items()}])
        witness = dict(target={**target, 'branch_id':None}, revision=fixed['revision'],
                       inputs_sha256=inputs_sha256, generation_sha256=generation,
                       evidence_sha256=evidence, document_reads=reads, index=counters)
        if not metadata_only:
            witness['workbooks'] = {docs[d]['dashboard_id']:list(e['names']) for d,e in entries.items()}
            if reads or entries.keys() != self._entries.keys():
                self._reverse = self._reverse_map(entries)
        counters['elapsed_ms'] = int((monotonic()-start)*1000)
        if not metadata_only:
            self._entries, self._scope, self._generation = entries, scope, generation
        return witness

    def lookup(self, generation, impact):
        """A conservative prefilter. Re-evaluate current reachability for every model change."""
        need(generation and self._generation == generation, 'manifest_generation_changed')
        if impact['global_impact'] or impact['additions_only']:
            return None
        hits = set(self._reverse.get(None, ()))
        for kind in ('view','field','topic'):
            for key in impact[kind+'s']:
                hits.update(self._reverse.get((kind,key), ()))
        for left, right in impact['relationships']:
            hits.update(self._reverse.get(('view',left), set()) & self._reverse.get(('view',right), set()))
        for topic, view in impact['routes']:
            hits.update(self._reverse.get(('topic',topic), set()) & self._reverse.get(('view',view), set()))
        return hits
