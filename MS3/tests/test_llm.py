"""Stage 7 check (offline): the LLM layer, with the API replaced by a fake.

Live calls to Groq are in test_llm_live.py.
"""
import json

import pytest

from assistant import caveats, grounding, llm, log
from assistant.retrieval import NO_DATA

LECLERC_2022 = {
    'template': 'driver_season_stats', 'intent': 'driver_season_stats', 'cypher': 'MATCH ...',
    'params': {'driver_id': 844, 'year_from': 2022, 'year_to': 2022},
    'scope': 'Grand Prix results only; sprint races are not in the graph.',
    'rows': [{'driver': 'Charles Leclerc', 'first_season': 2022, 'last_season': 2022, 'races': 22,
              'points': 291.0, 'wins': 3, 'podiums': 11}],
    'empty': False, 'message': None,
}
QATAR_PITS = {
    'template': 'race_fastest_pit_stops', 'intent': 'pit_stops', 'cypher': 'MATCH ...', 'params': {'race_id': 1115},
    'scope': 'Pit stop data exists from 2011.',
    'rows': [{'race': 'Qatar Grand Prix 2023', 'driver': 'Oscar Piastri', 'lap': 43, 'seconds': 27.489}],
    'empty': False, 'message': None,
}
EMPTY = dict(LECLERC_2022, rows=[], empty=True, message=NO_DATA)

QUESTION = 'How many podiums did Leclerc get in 2022?'
ENTITIES = {'driver': 'Charles Leclerc', 'seasons': '2022'}
MODELS = list(llm.MODELS)


class FakeAPI:
    """Stands in for call_model: remembers every prompt; some models can be made to fail."""
    def __init__(self, failing=(), reply='Charles Leclerc took 11 podiums in 2022, in Grand Prix results only.'):
        self.calls, self.failing, self.reply = [], set(failing), reply

    def __call__(self, model, system, user):
        self.calls.append((model, system, user))
        if model in self.failing:
            raise ConnectionError('simulated outage')
        return self.reply, 120, 25


# ---------- the models ----------

def test_three_families_and_several_sizes():
    assert len(llm.MODELS) >= 3
    assert len({m['family'] for m in llm.MODELS.values()}) >= 3
    assert len({m['size'] for m in llm.MODELS.values()}) >= 3


# ---------- the prompt ----------

def test_prompt_has_persona_context_and_task():
    system, user = llm.build_prompt(QUESTION, 'driver_season_stats', ENTITIES, LECLERC_2022)
    assert 'PitWall' in system
    for part in [QUESTION, 'Intent: driver_season_stats', 'Charles Leclerc', 'Scope:', 'podiums: 11', 'points: 291.0']:
        assert part in user
    assert 'ONLY the results' in user and 'exactly' in user and 'does not have that information' in user


def test_few_shot_adds_worked_examples_and_zero_shot_does_not():
    zero_system, zero_user = llm.build_prompt(QUESTION, 'driver_season_stats', ENTITIES, LECLERC_2022, few_shot=False)
    few_system, few_user = llm.build_prompt(QUESTION, 'driver_season_stats', ENTITIES, LECLERC_2022, few_shot=True)
    assert 'examples of good answers' not in zero_system
    assert 'examples of good answers' in few_system and few_system.startswith(zero_system)
    assert few_user == zero_user   # the real question and its rows are identical in both versions


# ---------- comparing models ----------

def test_compared_models_get_identical_prompts(monkeypatch):
    fake = FakeAPI()
    monkeypatch.setattr(llm, 'call_model', fake)
    results = llm.compare(QUESTION, 'driver_season_stats', ENTITIES, LECLERC_2022, MODELS)
    assert [c[0] for c in fake.calls] == MODELS
    assert len({(system, user) for _, system, user in fake.calls}) == 1   # one identical prompt for all
    assert len({r['prompt'] for r in results}) == 1


def test_one_failing_model_does_not_stop_the_others(monkeypatch):
    monkeypatch.setattr(llm, 'call_model', FakeAPI(failing={MODELS[0]}))
    first, second = llm.compare(QUESTION, 'driver_season_stats', ENTITIES, LECLERC_2022, MODELS[:2])
    assert first['error'] == 'API connection error' and first['source'] == 'fallback'
    assert second['error'] is None and second['source'] == 'model' and '11 podiums' in second['answer']


# ---------- failures, empty results ----------

def test_api_failure_shows_exactly_the_error_then_the_rows(monkeypatch):
    monkeypatch.setattr(llm, 'call_model', FakeAPI(failing=set(MODELS)))
    out = llm.answer(QUESTION, 'driver_season_stats', ENTITIES, LECLERC_2022, MODELS[0])
    assert out['error'] == 'API connection error'
    assert out['answer'].split('\n')[0] == 'API connection error'
    assert 'driver: Charles Leclerc' in out['answer'] and 'podiums: 11' in out['answer']
    assert 'simulated outage' not in out['answer']   # no technical details for the user


def test_a_missing_or_wrong_key_falls_back(monkeypatch):
    # a real call with a wrong key: Groq refuses it, the user sees the fallback
    monkeypatch.setattr(llm.config, 'GROQ_API_KEY', 'not-a-real-key')
    out = llm.answer(QUESTION, 'driver_season_stats', ENTITIES, LECLERC_2022, MODELS[0])
    assert out['error'] == 'API connection error' and 'podiums: 11' in out['answer']


def test_empty_results_never_reach_the_model(monkeypatch):
    def must_not_be_called(*args):
        raise AssertionError('the model was asked to answer without data')
    monkeypatch.setattr(llm, 'call_model', must_not_be_called)
    out = llm.answer(QUESTION, 'driver_season_stats', ENTITIES, EMPTY, MODELS[0])
    assert out['answer'] == NO_DATA and out['source'] == 'no data'


# ---------- caveats in the answer itself ----------

def test_pit_stop_answer_states_pit_lane_vs_stationary_time(monkeypatch):
    monkeypatch.setattr(llm, 'call_model', FakeAPI(reply='Oscar Piastri had the fastest stop, 27.489 seconds.'))
    out = llm.answer('Fastest pit stop at the 2023 Qatar GP?', 'pit_stops', {}, QATAR_PITS, MODELS[0])
    assert 'total time in the pit lane' in out['answer'] and 'stationary' in out['answer']


def test_pit_stop_caveat_is_also_in_the_fallback(monkeypatch):
    monkeypatch.setattr(llm, 'call_model', FakeAPI(failing=set(MODELS)))
    out = llm.answer('Fastest pit stop at the 2023 Qatar GP?', 'pit_stops', {}, QATAR_PITS, MODELS[0])
    assert out['answer'].startswith('API connection error') and 'stationary' in out['answer']


@pytest.mark.parametrize('template, params, expected', [
    ('driver_season_stats', {'year_from': 2022, 'year_to': 2022}, [caveats.SPRINT]),
    ('driver_season_stats', {'year_from': 2015, 'year_to': 2019}, []),             # no sprints yet
    ('constructor_season_stats', {'year_from': 1950, 'year_to': 2024}, [caveats.SPRINT, caveats.EARLY_SEASONS]),
    ('driver_qualifying', {'year_from': 1995, 'year_to': 1995}, [caveats.QUALIFYING]),
    ('driver_qualifying', {'year_from': 2020, 'year_to': 2020}, []),
    ('race_fastest_pit_stops', {'race_id': 1}, [caveats.PIT_LANE]),
    ('season_overview', {'year': 1955}, [caveats.EARLY_SEASONS]),
    ('head_to_head', {'year_from': 2019, 'year_to': 2022}, []),
])
def test_caveats_only_when_relevant(template, params, expected):
    assert caveats.caveats_for(template, params) == expected


def test_caveats_follow_the_seasons_the_rows_really_cover():
    # asked for "all seasons", but Michael Schumacher raced 1991-2012: no sprint note, no early-seasons note
    rows = [{'driver': 'Michael Schumacher', 'first_season': 1991, 'last_season': 2012}]
    assert caveats.caveats_for('driver_season_stats', {'year_from': 1950, 'year_to': 2024}, rows) == []
    rows = [{'driver': 'Max Verstappen', 'first_season': 2015, 'last_season': 2024}]
    assert caveats.caveats_for('driver_season_stats', {'year_from': 1950, 'year_to': 2024}, rows) == [caveats.SPRINT]


# ---------- the faithfulness guard (stage 10 improvement) ----------

class ScriptedAPI:
    """Returns the given replies in order and remembers the prompts it got."""
    def __init__(self, replies):
        self.replies, self.prompts = list(replies), []

    def __call__(self, model, system, user, max_tokens=400):
        self.prompts.append(user)
        return self.replies.pop(0), 100, 20


def test_unsupported_name_gets_one_retry_naming_it(monkeypatch):
    api = ScriptedAPI(['Charles Leclerc took 11 podiums for Sauber in 2022.', 'Charles Leclerc took 11 podiums in 2022.'])
    monkeypatch.setattr(llm, 'call_model', api)
    out = llm.answer(QUESTION, 'driver_season_stats', ENTITIES, LECLERC_2022, MODELS[0])
    assert out['retried'] and out['source'] == 'model' and 'Sauber' not in out['answer']
    assert 'NOT in the results: Sauber' in api.prompts[1]
    assert 'Sauber' in out['first_draft']


def test_still_unfaithful_after_the_retry_shows_the_plain_reading(monkeypatch):
    monkeypatch.setattr(llm, 'call_model', ScriptedAPI(['Leclerc took 12 podiums.', 'Leclerc took 13 podiums.']))
    out = llm.answer(QUESTION, 'driver_season_stats', ENTITIES, LECLERC_2022, MODELS[0])
    assert out['source'] == 'fallback (unsupported content)' and 'podiums: 11' in out['answer']
    assert out['error'] is None   # not an API failure, so no "API connection error"


def test_faithful_answer_is_not_retried(monkeypatch):
    api = ScriptedAPI(['Charles Leclerc took 11 podiums in 2022.'])
    monkeypatch.setattr(llm, 'call_model', api)
    out = llm.answer(QUESTION, 'driver_season_stats', ENTITIES, LECLERC_2022, MODELS[0])
    assert not out['retried'] and len(api.prompts) == 1


# ---------- the grounding checker ----------

def test_checker_accepts_a_faithful_correct_answer():
    out = grounding.check('Charles Leclerc took 11 podiums in the 2022 Formula 1 season.', QUESTION, LECLERC_2022, ['podiums'])
    assert out['faithful'] and out['correct']


def test_checker_flags_an_invented_number():
    out = grounding.check('Charles Leclerc took 12 podiums in 2022.', QUESTION, LECLERC_2022, ['podiums'])
    assert out['unsupported_numbers'] == [12.0] and not out['faithful'] and not out['correct']


def test_checker_flags_an_invented_name():
    out = grounding.check('Charles Leclerc took 11 podiums in 2022, two fewer than Max Verstappen.', QUESTION, LECLERC_2022)
    assert not out['faithful'] and out['unsupported_names']


def test_checker_ignores_list_numbers_and_repeated_names():
    answer = '1. Charles Leclerc took 11 podiums.\n2. Charles Leclerc started 22 races.'
    out = grounding.check(answer, QUESTION, LECLERC_2022, ['podiums'])
    assert out['faithful'] and out['correct']


def test_checker_flags_an_invented_team():
    out = grounding.check('Charles Leclerc took 11 podiums for Ferrari in 2022.', QUESTION, LECLERC_2022)
    assert not out['faithful']   # Ferrari is true in real life, but it is not in the retrieved rows


def test_checker_flags_a_rounded_number():
    out = grounding.check('Oscar Piastri had the fastest stop at 27.5 seconds.', 'Fastest stop?', QATAR_PITS, ['seconds'])
    assert 27.5 in out['unsupported_numbers'] and out['missing_key_values'] == ['seconds']


# ---------- logging ----------

def test_every_turn_is_logged_with_all_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, 'call_model', FakeAPI())
    result = llm.answer(QUESTION, 'driver_season_stats', ENTITIES, LECLERC_2022, MODELS[0])
    record = log.turn_record(QUESTION, 'driver_season_stats', ENTITIES, LECLERC_2022, result)
    log.log_turn(record, tmp_path / 'turns.jsonl')

    saved = json.loads((tmp_path / 'turns.jsonl').read_text(encoding='utf-8'))
    for field in log.FIELDS:
        assert field in saved
    assert saved['results'][0]['podiums'] == 11 and saved['input_tokens'] == 120 and saved['output_tokens'] == 25
    assert saved['latency_s'] is not None and 'PitWall' in saved['prompt']


def test_log_refuses_an_incomplete_record(tmp_path):
    with pytest.raises(ValueError, match='prompt'):
        log.log_turn({f: None for f in log.FIELDS if f != 'prompt'}, tmp_path / 'turns.jsonl')
