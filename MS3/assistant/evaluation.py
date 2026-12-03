"""Stage 10 evaluation: the QA test set run through the real pipeline and all compared models.

Reproducibility rules (agreed for stage 10):
- every raw model response is appended to a JSONL file in data/eval/raw/ as soon as it arrives
- a run can be stopped and restarted: answers already saved successfully are never asked again
- each run writes its own file; nothing is overwritten
- calls are spaced per model to stay under Groq's free-tier tokens-per-minute limit
"""
import json
import re
import time
from datetime import datetime

from assistant import grounding, llm
from assistant.config import MS3_DIR
from assistant.entities import norm
from assistant.pipeline import understand
from assistant.retrieval import retrieve
from assistant.session import Session

EVAL_DIR = MS3_DIR / 'data' / 'eval'
TESTSET = EVAL_DIR / 'qa_testset.json'
SECONDS_BETWEEN_CALLS = 9   # per model; Groq free tier: 8,000 tokens/min (6,000 for ALLaM), ~800 tokens a call


def load_items():
    return json.load(open(TESTSET, encoding='utf-8'))


# ---------- the system side: what the pipeline does with each item ----------

def gold_retrieval(item):
    """The correct template with the correct parameters, run now (MS3: gold facts at evaluation time)."""
    return retrieve(item['gold']['template'], item['gold']['params']) if 'gold' in item else None


def system_turn(item):
    """Replay the earlier turns of a conversation (no model calls), then understand the question."""
    session = Session()
    for earlier in item['before']:
        understand(session, earlier)
    return understand(session, item['question'])


def stage_check(item, turn):
    """Where does the pipeline go right or wrong for this item, before any model is asked?"""
    expected_kind = {'answer': 'ready', 'clarify': 'clarify', 'refusal': 'refusal', 'no_data': 'no_data'}[item['expect']]
    result = {'item': item['id'], 'kind': item['kind'], 'expected': expected_kind, 'got': turn['kind'],
              'behaviour_ok': turn['kind'] == expected_kind, 'stage': None}
    if 'gold' in item and turn.get('retrieval'):
        got = turn['retrieval']
        result['intent_ok'] = got['intent'] == item['intent']
        result['entities_ok'] = got['template'] == item['gold']['template'] and got['params'] == item['gold']['params']
        result['query_ok'] = got['rows'] == gold_retrieval(item)['rows']
    if not result['behaviour_ok'] or not result.get('intent_ok', True):
        result['stage'] = 'intent' if 'gold' in item and turn.get('retrieval') and not result['intent_ok'] else 'behaviour'
    elif not result.get('entities_ok', True):
        result['stage'] = 'entity'
    elif not result.get('query_ok', True):
        result['stage'] = 'query'
    return result


# ---------- the answer side: is the model's answer right? ----------

def key_values(item, rows):
    """[(key, value)] that the answer must state; 'col' = first row, '1:col' = second row."""
    values = []
    for key in item.get('keys', []):
        index, column = (int(key.split(':')[0]), key.split(':')[1]) if ':' in key else (0, key)
        if index < len(rows):
            values.append((key, rows[index][column]))
    return values


UNITS = {w: i for i, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve thirteen '
                                    'fourteen fifteen sixteen seventeen eighteen nineteen'.split())}
TENS = {w: 10 * i for i, w in enumerate('_ _ twenty thirty forty fifty sixty seventy eighty ninety'.split()) if w != '_'}


def number_words(text):
    """Numbers written as words, up to 99: 'Thirteen' -> 13, 'Seventy-four' -> 74.
    Used for correctness only (a stated value written in words still counts)."""
    found = set()
    words = norm(text).split()
    for i, word in enumerate(words):
        if word in TENS:
            following = words[i + 1] if i + 1 < len(words) else ''
            found.add(TENS[word] + UNITS.get(following, 0) if UNITS.get(following, 0) < 10 else TENS[word])
        elif word in UNITS:
            found.add(UNITS[word])
    return found


def states(answer, value):
    if isinstance(value, (int, float)):
        number = round(float(value), 3)
        return number in grounding.numbers_in(answer) or number in number_words(answer)
    return norm(value) in norm(answer)


# "11 wins", "291.0 points": a number followed by what it counts
FIELD_WORDS = {'win': 'wins', 'wins': 'wins', 'victories': 'wins', 'victory': 'wins', 'podium': 'podiums', 'podiums': 'podiums',
               'point': 'points', 'points': 'points', 'race': 'races', 'races': 'races', 'grands prix': 'races',
               'start': 'starts', 'starts': 'starts', 'pole': 'poles', 'poles': 'poles', 'pole positions': 'poles',
               'entries': 'entries'}
COUNTED = r'(\w+\s+)?(\d+(?:\.\d+)?)\s+(?:grand prix\s+|race\s+)?(' + '|'.join(sorted(FIELD_WORDS, key=len, reverse=True)) + r')\b'


def misattributions(answer, rows):
    """Right numbers in the wrong place. Two simple checks:
    1. a single-row result: "N wins" must use the wins value (not the podiums value, etc.)
    2. a several-row result: a sentence naming one driver/team must not carry another row's numbers
    """
    problems = []
    text = answer.split('\n\nNote:')[0]   # the added caveat note is not the model's text
    if len(rows) == 1:
        for before, number, word in re.findall(COUNTED, text, flags=re.I):
            column = FIELD_WORDS[word.lower()]
            if column in ('races', 'starts') and before.strip().lower() in ('won', 'win', 'wins', 'winning'):
                column = 'wins'   # "won 14 races" counts wins, not races
            if column in rows[0] and isinstance(rows[0][column], (int, float)) and float(number) != float(rows[0][column]):
                problems.append('"%s %s" but %s = %s' % (number, word, column, rows[0][column]))
    name_column = next((c for c in ('driver', 'constructor') if rows and c in rows[0]), None)
    if len(rows) > 1 and name_column:
        numbers = [{round(float(v), 3) for v in row.values() if isinstance(v, (int, float))} for row in rows]
        for sentence in re.split(r'(?<!\d)[.;\n]|[.;\n](?!\d)', text):
            named = [i for i, row in enumerate(rows) if norm(row[name_column]) in norm(sentence)]
            if len(named) != 1:
                continue
            own = numbers[named[0]]
            others = set().union(*[n for i, n in enumerate(numbers) if i != named[0]])
            for n in grounding.numbers_in(sentence) & (others - own):
                problems.append('%s next to %s, but it belongs to another row' % (n, rows[named[0]][name_column]))
    return problems


def judge(answer, item, seen, gold, entities):
    """correct: every key value of the GOLD rows is stated; faithful: nothing outside what the model SAW;
    attribution: no number put on the wrong field or the wrong row."""
    check = grounding.check(answer, item['question'], seen, None, entities)
    missing = [key for key, value in key_values(item, gold['rows']) if not states(answer, value)]
    wrong_place = misattributions(answer, gold['rows'])
    return {'correct': not missing, 'missing': missing, 'faithful': check['faithful'],
            'unsupported': check['unsupported_numbers'] + check['unsupported_names'],
            'attribution_ok': not wrong_place, 'misattributed': wrong_place}


# ---------- running the models, resumably ----------

def raw_path(run):
    return EVAL_DIR / 'raw' / ('llm_' + run + '.jsonl')


def saved(run):
    """Records already in the run file (successful or not)."""
    path = raw_path(run)
    if not path.exists():
        return []
    return [json.loads(line) for line in open(path, encoding='utf-8') if line.strip()]


def done_keys(run):
    return {(r['item'], r['model'], r['style']) for r in saved(run) if r['error'] is None}


def append(run, record):
    raw_path(run).parent.mkdir(parents=True, exist_ok=True)
    with open(raw_path(run), 'a', encoding='utf-8') as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + '\n')


def run_models(run, items, models, styles=('zero', 'few'), answer=llm.answer, wait=time.sleep, log=print):
    """Ask every model every 'answer' item in every style. Skips what is saved already.
    Returns the number of new successful answers."""
    done = done_keys(run)
    last_call = {}
    new = 0
    for item in items:
        if item['expect'] != 'answer':
            continue   # clarify / refusal / no_data never reach a model, by design
        turn = system_turn(item)
        if turn['kind'] != 'ready':
            continue   # the pipeline did not reach the model (counted in the stage check)
        for style in styles:
            for model in models:
                if (item['id'], model, style) in done:
                    continue
                gap = SECONDS_BETWEEN_CALLS - (time.time() - last_call.get(model, 0))
                if gap > 0:
                    wait(gap)
                last_call[model] = time.time()
                result = answer(item['question'], turn['intent'], turn['cache'], turn['retrieval'], model, style == 'few')
                append(run, {'run': run, 'item': item['id'], 'model': model, 'style': style,
                             'question': item['question'], 'intent': turn['intent'], 'entities': turn['cache'],
                             'template': turn['retrieval']['template'], 'params': turn['retrieval']['params'],
                             'rows': turn['retrieval']['rows'], 'prompt': result['prompt'], 'answer': result['answer'],
                             'error': result['error'], 'source': result.get('source'), 'retried': result.get('retried'),
                             'first_draft': result.get('first_draft'), 'latency_s': result['latency_s'],
                             'input_tokens': result['input_tokens'], 'output_tokens': result['output_tokens'],
                             'time': datetime.now().isoformat(timespec='seconds')})
                if result['error'] is None:
                    new += 1
                log('%s %s %-22s %s' % (item['id'], style, model, 'ok' if result['error'] is None else 'FAILED (will retry)'))
    return new


def score_run(run):
    """Every saved answer of a run with its scores (correct, faithful, attribution) and its bucket
    for the error analysis. Reads files only; never calls a model."""
    import pandas as pd
    from assistant.templates import TEMPLATES
    items = {i['id']: i for i in load_items()}
    stages = {i['id']: stage_check(i, system_turn(i))['stage'] for i in items.values()}
    rows = []
    for a in latest_answers(run):
        item = items[a['item']]
        seen = {'template': a['template'], 'params': a['params'], 'rows': a['rows'], 'scope': TEMPLATES[a['template']]['scope']}
        scores = judge(a['answer'], item, seen, gold_retrieval(item), a['entities'])
        if stages[a['item']]:
            bucket = stages[a['item']]
        elif not scores['faithful']:
            bucket = 'hallucination'
        elif not scores['correct'] or not scores['attribution_ok']:
            bucket = 'misread'
        else:
            bucket = 'ok'
        rows.append(dict(a, **scores, intent_gold=item['intent'], bucket=bucket,
                         style_name={'zero': 'zero-shot', 'few': 'few-shot'}[a['style']]))
    return pd.DataFrame(rows)


def latest_answers(run):
    """One record per (item, model, style): the last successful one."""
    latest = {}
    for record in saved(run):
        if record['error'] is None:
            latest[(record['item'], record['model'], record['style'])] = record
    return list(latest.values())
