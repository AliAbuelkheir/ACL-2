"""Stage 8 check: the plain-language explanation of a prediction.

Offline tests replace the API with a fake; the live test asks the default model
to explain every prediction case and checks the result automatically.
"""
import inspect
import json

import pytest

from assistant import explain, grounding, llm, predictor
from assistant.entities import name

CASES = {
    'Verstappen, Bahrain 2023': (830, 1098, ''),
    'Leclerc, Bahrain 2022': (844, 1074, ''),
    'Sargeant, Bahrain 2023': (858, 1098, ''),
    'Norris, Miami 2024': (846, 1126, ''),
    'Hamilton, British GP 2024': (1, 1132, ''),
    'Russell, Hungarian GP 2022': (847, 1086, ''),
    'Norris, Miami 2025 (not in the graph)': (846, None, 'Predict Norris at the 2025 Miami Grand Prix starting third'),
}


def setup(case):
    driver_id, race_id, message = CASES[case]
    values, _, team = predictor.prefill(driver_id, race_id, message)
    info = predictor.race_info(race_id, 'Miami Grand Prix', None, 2025)
    info['driver'] = name('driver', driver_id)
    prediction = predictor.predict(values)
    contributions, base = predictor.shap_contributions(values)
    facts = predictor.supporting_facts(driver_id, team, info['circuit_id'], info['date'])
    return info, prediction, contributions, base, facts


class FakeAPI:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, model, system, user, max_tokens=400):
        self.calls.append(user)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply, 500, 120


# ---------- the prompt ----------

def test_prompt_has_the_required_parts_and_units():
    info, prediction, contributions, base, facts = setup('Norris, Miami 2024')
    _, user = explain.build_prompt(info, prediction, contributions, base, facts)
    assert 'Predicted podium probability: 34.1%' in user and 'threshold 0.2677 = 26.8%' in user
    assert 'pushed the prediction UP' in user and 'pushed the prediction DOWN' in user
    assert 'global SHAP importance' in user and 'Driver age' in user
    assert 'log-odds' in user and 'NOT in percentage points' in user
    assert 'Lando Norris at Miami International Autodrome, in races before this one: 2 starts' in user


def test_prompt_never_contains_the_actual_result():
    # Norris won Miami 2024; the prompt must not know that
    info, prediction, contributions, base, facts = setup('Norris, Miami 2024')
    _, user = explain.build_prompt(info, prediction, contributions, base, facts)
    for leak in ['Finished', 'finish_order', 'actual', 'P1', 'won the race']:
        assert leak not in user
    assert 'actual' not in inspect.signature(explain.build_prompt).parameters


# ---------- fallback and causal wording ----------

def test_api_failure_shows_the_error_and_a_plain_explanation(monkeypatch):
    monkeypatch.setattr(llm, 'call_model', FakeAPI([ConnectionError('down')]))
    out = explain.explain(*setup('Sargeant, Bahrain 2023'), model=llm.DEFAULT_MODELS[0])
    assert out['error'] == 'API connection error' and out['answer' if 'answer' in out else 'explanation'].startswith('API connection error')
    assert 'log-odds' in out['explanation'] and 'Predicted podium probability: 1.1%' in out['explanation']
    assert explain.causal_phrases(out['explanation']) == []


def test_causal_wording_gets_one_retry(monkeypatch):
    fake = FakeAPI(['He is fast because he starts first.', 'The model gives weight to the Starting grid position.'])
    monkeypatch.setattr(llm, 'call_model', fake)
    out = explain.explain(*setup('Verstappen, Bahrain 2023'), model=llm.DEFAULT_MODELS[0])
    assert out['retried'] and out['source'] == 'model' and 'because' not in out['explanation']
    assert 'causal words' in fake.calls[1]


def test_causal_wording_twice_falls_back_to_the_plain_text(monkeypatch):
    monkeypatch.setattr(llm, 'call_model', FakeAPI(['Pole causes podiums.', 'It is because of pole.']))
    out = explain.explain(*setup('Verstappen, Bahrain 2023'), model=llm.DEFAULT_MODELS[0])
    assert out['source'] == 'fallback (causal wording)' and explain.causal_phrases(out['explanation']) == []


# ---------- invented numbers, names and features (audit fix) ----------

def saved_explanations():
    records = [json.loads(line) for line in open('data/eval/raw/explain_run1.jsonl', encoding='utf-8')]
    return [r for r in records if r['error'] is None]


def test_invented_number_gets_one_retry_that_names_it(monkeypatch):
    fake = FakeAPI(['The model gives weight to the Starting grid position, worth 77 places.',
                    'The model gives weight to the Starting grid position.'])
    monkeypatch.setattr(llm, 'call_model', fake)
    out = explain.explain(*setup('Verstappen, Bahrain 2023'), model='allam-2-7b')
    assert out['retried'] and out['source'] == 'model' and '77' not in out['explanation']
    assert 'NOT in the information above: 77' in fake.calls[1]


def test_invented_content_twice_falls_back_to_the_verified_numbers(monkeypatch):
    monkeypatch.setattr(llm, 'call_model', FakeAPI(['He finished 17th in the previous race.',
                                                    'Like Fernando Alonso, he starts at the front.']))
    out = explain.explain(*setup('Verstappen, Bahrain 2023'), model='allam-2-7b')
    _, user = explain.build_prompt(*setup('Verstappen, Bahrain 2023'))
    assert out['source'] == 'fallback (unsupported content)'
    assert explain.unsupported_content(out['explanation'], user) == []   # the fallback itself is grounded


def test_allams_real_invented_numbers_are_caught():
    # notebook 07: ALLaM-2-7B invented numbers in 5 of its 7 explanations; the guard must catch the same 5
    allam = [r for r in saved_explanations() if r['model'] == 'allam-2-7b']
    caught = [r for r in allam if explain.unsupported_content(r['first_draft'], r['prompt'].split('\n\n', 1)[1])]
    assert len(allam) == 7 and len(caught) == 5


def test_no_false_alarms_on_the_larger_models_saved_explanations():
    # includes "Lewis" and "George" alone, which are also surnames of other drivers
    others = [r for r in saved_explanations() if r['model'] != 'allam-2-7b']
    assert len(others) == 21
    for r in others:
        assert explain.unsupported_content(r['explanation'], r['prompt'].split('\n\n', 1)[1]) == [], r['case']


@pytest.mark.parametrize('text, found', [
    ('Grid position causes a podium', True), ('He made the podium because of grid 1', True),
    ('Pole leads to podiums', True), ('The model gives weight to grid position', False),
    ('This pushes the prediction up', False),
])
def test_causal_checker(text, found):
    assert bool(explain.causal_phrases(text)) == found


# ---------- live: every case explained by the default model ----------

@pytest.mark.parametrize('case', CASES)
def test_live_explanation_is_grounded_and_not_causal(case):
    info, prediction, contributions, base, facts = setup(case)
    out = explain.explain(info, prediction, contributions, base, facts, llm.DEFAULT_MODELS[0])
    text = out['explanation']
    assert out['source'] == 'model', out['source']
    assert explain.causal_phrases(text) == []
    assert 'percentage point' not in text.lower()
    assert explain.fidelity(text, contributions)['faithful']
    assert grounding.numbers_in(text) <= grounding.numbers_in(out['prompt'])   # no invented numbers
    assert explain.features_named(text)                                       # it does name features
