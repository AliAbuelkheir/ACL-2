"""Stage 7 check (live): real Groq calls on real graph rows.

Needs MS3/.env with a working GROQ_API_KEY and the Aura graph. Kept small (a few calls)
to stay well inside the free-tier limits; the full comparison is in the notebooks.
"""
import pytest

from assistant import caveats, grounding, llm
from assistant.retrieval import retrieve

LECLERC = ('How many podiums did Leclerc get in 2022?', 'driver_season_stats',
           {'driver_id': 844, 'year_from': 2022, 'year_to': 2022}, {'driver': 'Charles Leclerc', 'seasons': '2022'}, ['podiums'])
QATAR = ('What was the fastest pit stop at the 2023 Qatar Grand Prix?', 'race_fastest_pit_stops',
         {'race_id': 1115}, {'race': 'Qatar Grand Prix', 'seasons': '2023'}, ['driver', 'seconds'])


@pytest.mark.parametrize('case', [LECLERC, QATAR], ids=['stats', 'pit_stops'])
@pytest.mark.parametrize('few_shot', [False, True], ids=['zero_shot', 'few_shot'])
def test_default_models_give_grounded_correct_answers(case, few_shot):
    question, template, params, entities, keys = case
    retrieval = retrieve(template, params)
    results = llm.compare(question, retrieval['intent'], entities, retrieval, llm.DEFAULT_MODELS, few_shot)

    assert len({r['prompt'] for r in results}) == 1   # identical input for both models
    for r in results:
        assert r['source'] == 'model', r['model'] + ' did not answer'
        check = grounding.check(r['answer'], question, retrieval, keys, entities)
        assert check['faithful'], (r['model'], check)
        assert check['correct'], (r['model'], check)
        assert r['latency_s'] > 0 and r['input_tokens'] > 0 and r['output_tokens'] > 0


def test_pit_stop_answer_from_a_real_model_carries_the_caveat():
    question, template, params, entities, _ = QATAR
    retrieval = retrieve(template, params)
    out = llm.answer(question, retrieval['intent'], entities, retrieval, llm.DEFAULT_MODELS[0])
    assert caveats.PIT_LANE in out['answer']


@pytest.mark.parametrize('model', list(llm.MODELS))
def test_every_compared_model_is_reachable(model):
    question, template, params, entities, _ = LECLERC
    retrieval = retrieve(template, params)
    out = llm.answer(question, retrieval['intent'], entities, retrieval, model)
    assert out['source'] == 'model' and out['output_tokens'] > 0
