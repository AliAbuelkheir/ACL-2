"""One line of JSON per turn, in MS3/logs/turns.jsonl (ignored by git).

Every turn is logged: answers (one line per model), and also the turns no model answered
(refusal, clarification, limitation, no data, prediction hand-over, database error); their
model fields are None. Only the user's message and what the assistant did are written:
never credentials, keys or error details from the database or API drivers.
"""
import json
from datetime import datetime

from assistant.config import MS3_DIR

LOG_FILE = MS3_DIR / 'logs' / 'turns.jsonl'

# everything MS3 asks us to log for every turn, plus the kind of turn
FIELDS = ['kind', 'message', 'intent', 'entities', 'template', 'cypher', 'params', 'results', 'prompt', 'answer',
          'model', 'latency_s', 'input_tokens', 'output_tokens']


def log_turn(record, log_file=None):
    log_file = log_file or LOG_FILE   # read when called, so the tests can point it to a temporary file
    missing = [f for f in FIELDS if f not in record]
    if missing:
        raise ValueError('log record is missing: ' + ', '.join(missing))
    log_file.parent.mkdir(exist_ok=True)
    line = dict(record, time=datetime.now().isoformat(timespec='seconds'))
    with open(log_file, 'a', encoding='utf-8') as f:
        f.write(json.dumps(line, ensure_ascii=False, default=str) + '\n')


def turn_record(message, intent, entities, retrieval, result):
    """Build the log record from the retrieval and one model's answer."""
    return {'kind': 'answer', 'message': message, 'intent': intent, 'entities': entities,
            'template': retrieval['template'], 'cypher': retrieval['cypher'], 'params': retrieval['params'],
            'results': retrieval['rows'], 'prompt': result['prompt'], 'answer': result['answer'],
            'model': result['model'], 'latency_s': result['latency_s'],
            'input_tokens': result['input_tokens'], 'output_tokens': result['output_tokens'],
            'error': result['error'], 'few_shot': result['few_shot']}


def other_turn_record(message, turn):
    """A turn no model answered. 'answer' is the text the user saw; a 'no_data' turn keeps its query."""
    retrieval = turn.get('retrieval') or {}
    return {'kind': turn['kind'], 'message': message, 'intent': turn.get('intent') or turn.get('label'),
            'entities': turn.get('cache'), 'template': retrieval.get('template'), 'cypher': retrieval.get('cypher'),
            'params': retrieval.get('params'), 'results': retrieval.get('rows'), 'prompt': None,
            'answer': turn.get('text'), 'model': None, 'latency_s': None, 'input_tokens': None, 'output_tokens': None}
