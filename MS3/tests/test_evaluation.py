"""Stage 10 check: the evaluation engine (offline; the model is a fake)."""
import pytest

from assistant import evaluation as ev

ROWS_ONE = [{'driver': 'Charles Leclerc', 'races': 22, 'points': 291.0, 'wins': 3, 'podiums': 11}]
ROWS_PODIUM = [{'race': 'German Grand Prix 2019', 'position': 1, 'driver': 'Max Verstappen', 'grid': 2, 'points': 26.0},
               {'race': 'German Grand Prix 2019', 'position': 2, 'driver': 'Sebastian Vettel', 'grid': 20, 'points': 18.0},
               {'race': 'German Grand Prix 2019', 'position': 3, 'driver': 'Daniil Kvyat', 'grid': 14, 'points': 15.0}]


@pytest.fixture
def items():
    all_items = ev.load_items()
    return [i for i in all_items if i['id'] in ('G01', 'G17', 'A01', 'O01')]


class FakeAnswer:
    def __init__(self, fail_first=0):
        self.calls, self.fail_first = 0, fail_first

    def __call__(self, question, intent, entities, retrieval, model, few_shot):
        self.calls += 1
        failed = self.calls <= self.fail_first
        return {'prompt': 'P', 'answer': 'A', 'error': 'API connection error' if failed else None,
                'latency_s': 0.1, 'input_tokens': 10, 'output_tokens': 5}


def test_test_set_meets_the_ms3_minimum():
    all_items = ev.load_items()
    kinds = [i['kind'] for i in all_items]
    assert len(all_items) >= 30
    assert {'ambiguous', 'follow_up', 'out_of_scope', 'empty'} <= set(kinds)
    graph = [i for i in all_items if i['kind'] == 'graph']
    assert len(graph) == 40 and all(sum(g['intent'] == i for g in graph) == 4 for i in {g['intent'] for g in graph})


def test_gold_facts_come_from_the_template_not_from_the_file():
    item = next(i for i in ev.load_items() if i['id'] == 'G01')
    assert 'rows' not in item and ev.gold_retrieval(item)['rows'][0]['podiums'] == 11


def test_run_is_resumable_and_never_repeats_a_successful_call(tmp_path, monkeypatch, items):
    monkeypatch.setattr(ev, 'EVAL_DIR', tmp_path)
    fake = FakeAnswer()
    first = ev.run_models('t', items, ['m1', 'm2'], ('zero',), answer=fake, wait=lambda s: None, log=lambda m: None)
    assert first == 4 and fake.calls == 4              # 2 answerable items x 2 models (A01, O01 never reach a model)
    second = ev.run_models('t', items, ['m1', 'm2'], ('zero',), answer=fake, wait=lambda s: None, log=lambda m: None)
    assert second == 0 and fake.calls == 4             # nothing asked again


def test_failed_calls_are_kept_and_retried_on_resume(tmp_path, monkeypatch, items):
    monkeypatch.setattr(ev, 'EVAL_DIR', tmp_path)
    fake = FakeAnswer(fail_first=1)
    ev.run_models('t', items, ['m1'], ('zero',), answer=fake, wait=lambda s: None, log=lambda m: None)
    assert len(ev.saved('t')) == 2 and len(ev.done_keys('t')) == 1    # the failure is recorded, not counted as done
    ev.run_models('t', items, ['m1'], ('zero',), answer=fake, wait=lambda s: None, log=lambda m: None)
    assert len(ev.done_keys('t')) == 2 and len(ev.saved('t')) == 3    # retried once, nothing overwritten


def test_calls_to_the_same_model_are_spaced(tmp_path, monkeypatch, items):
    monkeypatch.setattr(ev, 'EVAL_DIR', tmp_path)
    waits = []
    ev.run_models('t', items, ['m1'], ('zero', 'few'), answer=FakeAnswer(), wait=waits.append, log=lambda m: None)
    assert waits and all(0 < w <= ev.SECONDS_BETWEEN_CALLS for w in waits)


def test_attribution_catches_a_number_on_the_wrong_field():
    assert ev.misattributions('Charles Leclerc took 11 wins in 2022.', ROWS_ONE)        # 11 is the podium count
    assert not ev.misattributions('Charles Leclerc took 3 wins and 11 podiums.', ROWS_ONE)


def test_attribution_reads_won_n_races_as_wins():
    rows = [{'driver': 'Fernando Alonso', 'races': 37, 'wins': 14, 'podiums': 29}]
    assert not ev.misattributions('Fernando Alonso won 14 races between 2005 and 2006.', rows)
    assert ev.misattributions('Fernando Alonso won 37 races between 2005 and 2006.', rows)


@pytest.mark.parametrize('answer, value', [
    ('Thirteen teams competed in 1995.', 13), ('Seventy-four races have been held at Monza.', 74),
    ('Seventy‑four races were held there.', 74), ('The 2019 season started on 2019‑03‑17.', '2019-03-17'),
])
def test_values_written_in_words_or_with_unicode_dashes_count(answer, value):
    assert ev.states(answer, value)


def test_attribution_catches_a_number_on_the_wrong_driver():
    assert ev.misattributions('Max Verstappen started from grid 20 and won.', ROWS_PODIUM)
    assert not ev.misattributions('Max Verstappen won from grid 2; Sebastian Vettel was second from grid 20.', ROWS_PODIUM)


def test_judge_scores_correct_faithful_and_wrong_answers():
    item = next(i for i in ev.load_items() if i['id'] == 'G01')
    gold = ev.gold_retrieval(item)
    good = ev.judge('Charles Leclerc had 11 podiums in 2022.', item, gold, gold, {})
    assert good['correct'] and good['faithful'] and good['attribution_ok']
    invented = ev.judge('Charles Leclerc had 12 podiums in 2022.', item, gold, gold, {})
    assert not invented['correct'] and not invented['faithful']
