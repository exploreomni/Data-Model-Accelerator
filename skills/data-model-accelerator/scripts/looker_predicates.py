"""Conservative checks on independently pinned Omni plans. No SQL execution.

A supported data SELECT must have the reviewed predicate as an entire
conjunct of its own WHERE. Every nested SELECT and UNION arm is accounted
for. Hold constructs we cannot attribute unambiguously for separate review.
"""
import re

from omni_wave_receipt import digest, need


_TOKEN = re.compile(r"""(?:'(?:[^'\\]|'')*'|"(?:[^"\\]|"")*"|[a-zA-Z_]\w*|[0-9]+(?:\.[0-9]+)?|<>|!=|>=|<=|::|[.,()?:=<>+*/%-]|\s+)""", re.ASCII)
_END = {'ORDER','GROUP','LIMIT','HAVING','QUALIFY','OFFSET','FETCH','WINDOW'}
_SET = {'UNION','INTERSECT','EXCEPT','MINUS'}


def _tokens(sql):
    need(isinstance(sql, str) and 0 < len(sql) <= 512_000, 'predicate_sql_length')
    tokens = []
    pos = 0
    for match in _TOKEN.finditer(sql):
        need(match.start() == pos and not sql.startswith(('--','/*','*/'), pos), 'predicate_sql_unsupported')
        pos = match.end()
        token = match.group()
        if not token.isspace():
            tokens.append(token.upper() if token[0].isalpha() else token)
    need(pos == len(sql) and 0 < len(tokens) <= 50_000, 'predicate_sql_unsupported')
    return tokens


def _groups(tokens):
    outer = []
    stack = [outer]
    for token in tokens:
        if token == '(':
            need(len(stack) < 48, 'predicate_nesting')
            stack[-1].append([])
            stack.append(stack[-1][-1])
        elif token == ')':
            need(len(stack)>1, 'predicate_unbalanced')
            stack.pop()
        else:
            stack[-1].append(token)
    need(len(stack)==1, 'predicate_unbalanced')
    return outer


def _plain(tokens):
    while len(tokens)==1 and isinstance(tokens[0], list):
        tokens = tokens[0]
    return tokens


def _requires(where, predicate):
    """No positive result from a string, an OR alternative, a CASE or nested SQL."""
    where = _plain(where)
    if any(t in ('OR','XOR','NOT','BETWEEN','CASE','SELECT','WHEN','IFF','INTO') for t in where):
        return False
    start = 0
    for pos, token in enumerate(where):
        if token == 'AND':
            if _requires(where[start:pos], predicate):
                return True
            start = pos + 1
    if start:
        return _requires(where[start:], predicate)
    return where == predicate


def _selects(items):
    """Inspect each SELECT at its own depth, including derived tables and CTEs."""
    for pos, token in enumerate(items):
        if isinstance(token, list):
            yield from _selects(token)
        elif token == 'SELECT':
            end = pos + 1
            while end < len(items) and (isinstance(items[end], list) or items[end] not in _SET):
                need(items[end] != 'SELECT', 'predicate_sql_unsupported')
                end += 1
            yield items[pos+1:end]


def _reads(sql, expected):
    tokens = _tokens(sql)
    need(tokens[0] in ('SELECT','WITH') and not set(tokens).intersection(
        {'CONNECT','START','MATCH_RECOGNIZE','MODEL','LATERAL','INTO','VALUES','SAMPLE','PIVOT','UNPIVOT',
         'MINUS','INTERSECT','EXCEPT','TABLE','RECURSIVE'}), 'predicate_sql_unsupported')
    groups = _groups(tokens)
    selects = list(_selects(groups))
    need(type(expected) is list and 0 < len(selects) == len(expected) <= 256
         and len(selects) == tokens.count('SELECT'), 'predicate_read_coverage')
    observed = []
    for statement, clause in zip(selects, expected):
        need(statement.count('FROM') == 1 and statement.count('WHERE') <= 1, 'predicate_source')
        start = statement.index('FROM') + 1
        end = next((i for i in range(start,len(statement)) if isinstance(statement[i],str)
                    and statement[i] in _END), len(statement))
        where = statement.index('WHERE') if 'WHERE' in statement else end
        need(start < where <= end, 'predicate_clause')
        source = statement[start:where]
        # An exemption must be named in the reviewed manifest AND consume
        # only a derived SELECT, with no additional join, table or function.
        if clause is None:
            alias = source[1:]
            if alias and alias[0] == 'AS':
                alias = alias[1:]
            need(isinstance(source[0], list) and source[0][:1] == ['SELECT']
                 and (not alias or len(alias)==1 and isinstance(alias[0],str)
                      and re.fullmatch(r'[A-Z_]\w*|"[^"]+"', alias[0])),
                 'predicate_unproven_postprocess')
            observed.append(None)
            continue
        requires = _tokens(clause)
        need(not set(requires).intersection({'AND','OR','NOT','CASE','WHEN','SELECT','WHERE','FROM'})
             and ('=' in requires or 'IN' in requires) and where < end, 'predicate_required')
        predicate = _plain(_groups(requires))
        need(_requires(statement[where+1:end], predicate), 'predicate_missing')
        observed.append(digest(predicate))
    need(any(observed), 'predicate_no_data_read')
    return observed


def inspect_plan(value, expected):
    """Return ordered proof for every job. Raw SQL and pins stay in the private store."""
    statements = value['statements']
    need(type(expected) is list and 0 < len(expected) == len(statements), 'predicate_plan_coverage')
    return dict(reads=[_reads(s, rule) for s, rule in zip(statements, expected)],
                parameters_sha256=digest(value['parameters']))


def _without_scope(sql, clauses):
    """Recover the unfiltered control by removing exactly one reviewed conjunct per read."""
    groups = _groups(_tokens(sql))
    rules = iter(clauses)

    def strip(items):
        # Same traversal as _selects. The restricted plan has already passed
        # _reads, including clause count, balanced groups and derived exemptions.
        pos = 0
        while pos < len(items):
            token = items[pos]
            if isinstance(token, list):
                strip(token)
            elif token == 'SELECT':
                clause = next(rules)
                if clause is not None:
                    predicate = _plain(_groups(_tokens(clause)))
                    start = items.index('WHERE', pos)
                    end = next((i for i in range(start+1, len(items)) if isinstance(items[i], str)
                                and (items[i] in _END or items[i] in _SET)), len(items))
                    terms = [[]]
                    for part in _plain(items[start+1:end]):
                        if part == 'AND':
                            terms.append([])
                        else:
                            terms[-1].append(part)
                    remaining = [term for term in terms if _plain(term) != predicate]
                    need(len(remaining) == len(terms)-1 and all(remaining), 'restricted_control_ambiguous')
                    items[start:end] = [v for i, term in enumerate(remaining)
                                        for v in (['AND' if i else 'WHERE'] + term)]
            pos += 1

    strip(groups)
    return groups


def restricted_pair(pair, predicates):
    """An unrelated difference in SQL or parameters is not evidence of delegation."""
    restricted, control = pair['restricted'], pair['control']
    checked = inspect_plan(restricted, predicates)
    need(len(control['statements']) == len(predicates), 'restricted_control_coverage')
    for sql, clauses, baseline in zip(restricted['statements'], predicates, control['statements']):
        need(_without_scope(sql, clauses) == _groups(_tokens(baseline)), 'restricted_control_scope')
    return checked


def compare(probe, plans, context, authorize):
    checked = {side:inspect_plan(plans[side], probe[side]['predicates']) for side in ('main','branch')}
    delta = None
    if checked['main'] != checked['branch']:
        delta = dict(context_sha256=context['sha256'], probe_sha256=digest(probe), observations=checked)
        need(callable(authorize) and authorize(delta) == digest(delta), 'predicate_delta_approval_required')
    return dict(checked=checked, delta=delta, plans=plans)
