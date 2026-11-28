"""One line of JSON per answered turn, in MS3/logs/turns.jsonl (ignored by git)."""
import json
from datetime import datetime

from assistant.config import MS3_DIR

LOG_FILE = MS3_DIR / 'logs' / 'turns.jsonl'

# everything MS3 asks us to log for every turn
FIELDS = ['message', 'intent', 'entities', 'template', 'cypher', 'params', 'results', 'prompt', 'answer', 'model',
          'latency_s', 'input_tokens', 'output_tokens']


def log_turn(record, log_file=LOG_FILE):
    missing = [f for f in FIELDS if f not in record]
    if missing:
        raise ValueError('log record is missing: ' + ', '.join(missing))
    log_file.parent.mkdir(exist_ok=True)
    line = dict(record, time=datetime.now().isoformat(timespec='seconds'))
    with open(log_file, 'a', encoding='utf-8') as f:
        f.write(json.dumps(line, ensure_ascii=False, default=str) + '\n')


def turn_record(message, intent, entities, retrieval, result):
    """Build the log record from the retrieval and one model's answer."""
    return {'message': message, 'intent': intent, 'entities': entities,
            'template': retrieval['template'], 'cypher': retrieval['cypher'], 'params': retrieval['params'],
            'results': retrieval['rows'], 'prompt': result['prompt'], 'answer': result['answer'],
            'model': result['model'], 'latency_s': result['latency_s'],
            'input_tokens': result['input_tokens'], 'output_tokens': result['output_tokens'],
            'error': result['error'], 'few_shot': result['few_shot']}
