"""Check that an answer is grounded in the retrieved rows.

faithful: every number and every driver/team/circuit name in the answer is in the context
correct:  the key values of the result (e.g. the podium count asked about) appear in the answer

Names are found with the same extractor the assistant uses for questions.
"""
import json
import re

from assistant.caveats import caveats_for
from assistant.entities import extract, lookups, norm

# numbers that are part of a name, not a figure: "Formula 1", "F1", "Q3"
NOT_FIGURES = r'formula[\s ]*1|formula[\s ]*one|\bf1\b|\bq[123]\b'


def numbers_in(text):
    text = re.sub(NOT_FIGURES, ' ', str(text), flags=re.I)
    text = re.sub(r'(?m)^\s*\d+[.)]\s', ' ', text)   # list numbering "1. " is not a figure
    text = re.sub(r'(?<=\d),(?=\d{3})', '', text)   # 1,234 -> 1234
    return {round(float(n), 3) for n in re.findall(r'\d+(?:\.\d+)?', text)}


def context_parts(question, retrieval, entities):
    """Everything the model was allowed to use, as separate pieces of text.

    Separate pieces matter for names: the extractor keeps one team per text, so a
    podium with three teams must be read row by row.
    """
    notes = caveats_for(retrieval['template'], retrieval['params'], retrieval['rows'])
    parts = [question, retrieval['scope'], json.dumps(entities or {}, ensure_ascii=False)] + notes
    for row in retrieval['rows']:
        parts += [str(value) for value in row.values()]
    return parts


def name_groups(text):
    """Each name in the text as a set of possible ids: 'Hamilton' -> {Lewis, Duncan}."""
    found = extract(text)
    groups = [{('driver', i) for i in ids} for ids in found.get('drivers', [])]
    groups += [{('driver', i) for i in b['driver']} | {('team', i) for i in b['team']} for b in found.get('both', [])]
    for kind in ('team', 'circuit'):
        if kind in found:
            groups.append({(kind, i) for i in found[kind]})
    return groups


def names_in(text):
    """Every driver/team/circuit id the text could mean. A Grand Prix name also counts
    as its circuit, so "Qatar Grand Prix" in the rows supports "Qatar" in the answer."""
    ids = set().union(*name_groups(text)) if name_groups(text) else set()
    race_name = extract(text).get('race_name')
    if race_name:
        ids |= {('circuit', r['circuit_id']) for r in lookups()['races'] if r['name'] == race_name}
    return ids


def check(answer, question, retrieval, key_columns=None, entities=None):
    parts = context_parts(question, retrieval, entities)
    context_numbers = set().union(*[numbers_in(p) for p in parts])
    extra_numbers = numbers_in(answer) - context_numbers

    # a name is supported if one of its possible ids is named somewhere in the context
    context_names = set().union(*[names_in(p) for p in parts])
    extra_names = [sorted(group) for group in name_groups(answer) if not group & context_names]

    missing = []
    for column in key_columns or []:
        value = retrieval['rows'][0][column] if retrieval['rows'] else None
        if isinstance(value, (int, float)) and round(float(value), 3) not in numbers_in(answer):
            missing.append(column)
        elif isinstance(value, str) and norm(value) not in norm(answer):   # norm: same accents, no punctuation
            missing.append(column)

    return {'unsupported_numbers': sorted(extra_numbers), 'unsupported_names': extra_names, 'missing_key_values': missing,
            'faithful': not extra_numbers and not extra_names, 'correct': not missing}
