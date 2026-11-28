"""Explain the podium-prediction cases with every compared model (MS3 section 6: "at least 5
driver-and-race explanation cases, including one predicted podium and one predicted non-podium").

Resumable like run_llm_eval.py: data/eval/raw/explain_<run>.jsonl, successful answers are never asked again.
Run from the MS3 folder:  .venv\\Scripts\\python.exe scripts\\run_explanation_eval.py run1
"""
import json
import sys
import time
import warnings
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
warnings.filterwarnings('ignore')

from assistant import evaluation as ev, explain, llm, predictor  # noqa: E402
from assistant.entities import name  # noqa: E402

# the same seven cases as notebooks/03_prediction_cases.ipynb (6 from the MS1 data, 1 race not in the graph)
CASES = {
    'Verstappen, Bahrain 2023': (830, 1098, ''),
    'Leclerc, Bahrain 2022': (844, 1074, ''),
    'Sargeant, Bahrain 2023': (858, 1098, ''),
    'Norris, Miami 2024': (846, 1126, ''),
    'Hamilton, British GP 2024': (1, 1132, ''),
    'Russell, Hungarian GP 2022': (847, 1086, ''),
    'Norris, Miami 2025 (not in the graph)': (846, None, 'Predict Norris at the 2025 Miami Grand Prix starting third'),
}


def case_inputs(case):
    driver_id, race_id, message = CASES[case]
    values, sources, team = predictor.prefill(driver_id, race_id, message)
    info = predictor.race_info(race_id, 'Miami Grand Prix', None, 2025)
    info['driver'] = name('driver', driver_id)
    prediction = predictor.predict(values)
    contributions, base = predictor.shap_contributions(values)
    facts = predictor.supporting_facts(driver_id, team, info['circuit_id'], info['date'])
    return info, values, sources, prediction, contributions, base, facts


def main(run):
    path = ev.EVAL_DIR / 'raw' / ('explain_' + run + '.jsonl')
    path.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if path.exists():
        done = {(r['case'], r['model']) for r in map(json.loads, open(path, encoding='utf-8')) if r['error'] is None}
    last_call = {}
    for attempt in range(1, 4):
        for case in CASES:
            info, values, sources, prediction, contributions, base, facts = case_inputs(case)
            for model in llm.MODELS:
                if (case, model) in done:
                    continue
                gap = ev.SECONDS_BETWEEN_CALLS * 2 - (time.time() - last_call.get(model, 0))   # explanations are longer
                if gap > 0:
                    time.sleep(gap)
                last_call[model] = time.time()
                out = explain.explain(info, prediction, contributions, base, facts, model)
                record = {'run': run, 'case': case, 'model': model, 'probability': prediction['probability'],
                          'podium': prediction['podium'], 'prompt': out['prompt'], 'first_draft': out.get('first_draft'),
                          'explanation': out['explanation'], 'source': out['source'], 'retried': out['retried'],
                          'error': out['error'], 'latency_s': out['latency_s'], 'input_tokens': out['input_tokens'],
                          'output_tokens': out['output_tokens'], 'time': datetime.now().isoformat(timespec='seconds')}
                with open(path, 'a', encoding='utf-8') as f:
                    f.write(json.dumps(record, ensure_ascii=False, default=str) + '\n')
                if out['error'] is None:
                    done.add((case, model))
                print(case, model, out['source'])
        if len(done) == len(CASES) * len(llm.MODELS):
            break
    print('finished', len(done), 'of', len(CASES) * len(llm.MODELS))


if __name__ == '__main__':
    main(sys.argv[1])
