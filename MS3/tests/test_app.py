"""Stage 9 check: the real Streamlit app (app.py), driven like a user with Streamlit's AppTest.

The language model is replaced by a fake (so the tests are fast, repeatable and can
simulate an outage); the graph, the classifier, the session and the predictor are real.
"""
import json
from pathlib import Path

import pytest
from neo4j.exceptions import ServiceUnavailable
from streamlit.testing.v1 import AppTest

from assistant import config, graph, llm, log

APP = str(Path(__file__).resolve().parents[1] / 'app.py')
SUBMIT = 'FormSubmitter:prediction_form-Predict podium chance'


# number-free names for the fake answers: the faithfulness guard would rightly flag '120' or '3.8'
ALIAS = {'openai/gpt-oss-120b': 'model A', 'qwen/qwen3.8-27b': 'model B', 'openai/gpt-oss-20b': 'model C', 'allam-2-7b': 'model D'}


class FakeLLM:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, model, system, user, max_tokens=400):
        self.calls.append((model, system, user))
        if self.fail:
            raise ConnectionError('simulated outage')
        return 'FAKE ANSWER by ' + ALIAS[model], 100, 20


@pytest.fixture
def fake(monkeypatch):
    f = FakeLLM()
    monkeypatch.setattr(llm, 'call_model', f)
    return f


def open_app():
    return AppTest.from_file(APP, default_timeout=180).run()


def ask(at, message):
    at.chat_input[0].set_value(message).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def last_turn(at):
    return at.session_state['history'][-1]


def sidebar_text(at):
    return ' '.join(m.value for m in at.sidebar.markdown)


def images(at):
    # charts (st.pyplot) show up as Image elements
    return sum(type(e).__name__ == 'Image' for e in at.main)


def number_input(at, label):
    return next(n for n in at.number_input if n.label == label)


# ---------- the app opens, both views are reachable ----------

def test_app_opens_on_the_chat_view(fake):
    at = open_app()
    assert not at.exception
    assert any('Chat assistant' in m.value for m in at.markdown)
    assert at.chat_input and at.radio[0].value == 'Chat assistant'


def test_switching_to_the_prediction_view(fake):
    at = open_app()
    at.radio[0].set_value('Podium prediction').run()
    assert not at.exception
    assert len(at.number_input) == 23   # all 23 features are editable
    assert any('Podium prediction' in m.value for m in at.markdown)


# ---------- the complete question-answering pipeline ----------

def test_question_is_answered_by_both_models_from_the_same_rows(fake):
    at = ask(open_app(), 'How many podiums did Leclerc get in 2022?')
    turn = last_turn(at)
    assert turn['kind'] == 'answer'
    assert [a['model'] for a in turn['answers']] == llm.DEFAULT_MODELS
    assert len({a['prompt'] for a in turn['answers']}) == 1                 # identical prompt and rows
    assert {m for m, _, _ in fake.calls} == set(llm.DEFAULT_MODELS)
    shown = ' '.join(m.value for m in at.markdown)
    for model in llm.DEFAULT_MODELS:
        assert '**' + model + '**' in shown and 'FAKE ANSWER by ' + ALIAS[model] in shown   # model ids on the panels


def test_retrieval_trace_shows_intent_entities_query_parameters_and_rows(fake):
    at = ask(open_app(), 'How many podiums did Leclerc get in 2022?')
    assert [e.label for e in at.expander] == ['🔍 How this answer was found (retrieval trace)']
    assert any('Driver results' in m.value for m in at.markdown)            # intent, in plain words
    assert any('Charles Leclerc' in m.value and 'pw-badge' in m.value for m in at.markdown)   # entities
    codes = [c.value for c in at.code]
    assert any('MATCH (d:Driver {driverId: $driver_id})' in c for c in codes)                  # Cypher
    assert any('"driver_id": 844' in c and '"year_from": 2022' in c for c in codes)            # parameters
    assert at.dataframe and at.dataframe[0].value['podiums'][0] == 11                          # raw rows


def test_graph_shaped_result_has_drawing_nodes_edges_and_statements(fake):
    at = ask(open_app(), 'Who won the 2019 German Grand Prix?')
    assert images(at) == 1                                        # the subgraph drawing
    tables = [d.value for d in at.dataframe]
    assert any(list(t.columns) == ['node', 'label'] for t in tables)
    assert any(list(t.columns) == ['from', 'relationship', 'to'] for t in tables)
    statements = next(c.value for c in at.code if 'BY_DRIVER' in c.value and '(Driver:' in c.value)
    assert '(Result: Result 24406)-[:BY_DRIVER]->(Driver: Max Verstappen)' in statements


def test_aggregate_result_explains_why_there_is_no_subgraph(fake):
    at = ask(open_app(), 'How many podiums did Leclerc get in 2022?')
    assert images(at) == 0
    assert any('no single subgraph to draw' in c.value for c in at.caption)


# ---------- multi-turn follow-ups, clarification, out of scope ----------

def test_follow_up_reuses_the_cached_driver_and_shows_the_cache(fake):
    at = ask(open_app(), 'How many podiums did Leclerc get in 2022?')
    at = ask(at, 'And in 2020?')
    assert last_turn(at)['retrieval']['params'] == {'driver_id': 844, 'year_from': 2020, 'year_to': 2020}
    assert 'Charles Leclerc' in sidebar_text(at) and '2020' in sidebar_text(at)
    at = ask(at, 'What about Norris?')
    assert last_turn(at)['retrieval']['params']['driver_id'] == 846
    assert 'Lando Norris' in sidebar_text(at)


def test_ambiguous_name_is_asked_and_answered_with_a_button(fake):
    at = ask(open_app(), 'How many wins does Schumacher have?')
    turn = last_turn(at)
    assert turn['kind'] == 'clarify' and len(turn['options']) == 3 and not fake.calls   # nothing guessed
    at.button(key='option-Michael Schumacher (1991-2012)').click().run()
    at.run()   # the button stores the choice; the next run sends it
    assert last_turn(at)['kind'] == 'answer'
    assert last_turn(at)['retrieval']['params']['driver_id'] == 30


def test_follow_up_can_change_the_statistic_and_the_entity(fake):
    at = ask(open_app(), 'How many podiums did Leclerc get in 2022?')
    at = ask(at, 'and his poles?')
    assert last_turn(at)['retrieval']['template'] == 'driver_qualifying'
    at = ask(at, 'What about Ferrari?')   # team poles: no template, so it is explained, not answered
    assert last_turn(at)['kind'] == 'limitation'
    at = ask(open_app(), 'How many podiums did Leclerc get in 2022?')
    at = ask(at, 'What about Ferrari?')
    assert last_turn(at)['retrieval']['params'] == {'constructor_id': 6, 'year_from': 2022, 'year_to': 2022}
    assert 'Ferrari' in sidebar_text(at)


@pytest.mark.parametrize('reply, driver_id', [('Michael', 30), ('ralf', 23)])
def test_typed_answer_to_a_clarifying_question_continues_the_question(fake, reply, driver_id):
    # audit defect: a typed "Michael" was refused as out of scope (the classifier ran before the
    # pending question was read); the buttons worked only because they send the full name
    at = ask(open_app(), 'How many wins did Schumacher have at Monza?')
    assert last_turn(at)['kind'] == 'clarify'
    at = ask(at, reply)
    assert last_turn(at)['kind'] == 'answer'
    assert last_turn(at)['retrieval']['template'] == 'driver_circuit_record'
    assert last_turn(at)['retrieval']['params']['driver_id'] == driver_id


def test_a_new_question_instead_of_the_clarification_answer_is_still_handled(fake):
    at = ask(open_app(), 'How many wins did Schumacher have at Monza?')
    at = ask(at, 'Who is the best footballer in the world?')
    assert last_turn(at)['kind'] == 'refusal'
    at = ask(at, 'How many podiums did Leclerc get in 2022?')
    assert last_turn(at)['kind'] == 'answer' and last_turn(at)['retrieval']['params']['driver_id'] == 844


def test_out_of_scope_is_refused_without_trace_and_keeps_the_cache(fake):
    at = ask(open_app(), 'How many podiums did Leclerc get in 2022?')
    before = sidebar_text(at)
    calls = len(fake.calls)
    at = ask(at, 'Who is the best footballer in the world?')
    assert last_turn(at)['kind'] == 'refusal' and "I don't have the knowledge" in last_turn(at)['text']
    assert len(at.expander) == 1 and len(fake.calls) == calls    # no new trace, no model call
    assert sidebar_text(at) == before                            # cache unchanged


# ---------- empty results and API failures ----------

def test_empty_result_says_no_data_and_never_asks_a_model(fake):
    at = ask(open_app(), 'What was the fastest pit stop at the 1990 Monaco Grand Prix?')
    assert last_turn(at)['kind'] == 'no_data' and not fake.calls
    assert any('no data for that question' in i.value and 'not a connection problem' in i.value for i in at.info)


def test_api_failure_shows_the_error_and_the_facts_in_both_panels(monkeypatch):
    monkeypatch.setattr(llm, 'call_model', FakeLLM(fail=True))
    at = ask(open_app(), 'How many podiums did Leclerc get in 2022?')
    assert [e.value for e in at.error] == ['API connection error', 'API connection error']
    readings = [m.value for m in at.markdown if 'podiums: 11' in m.value]
    assert len(readings) == 2 and 'simulated outage' not in ' '.join(m.value for m in at.markdown)


def test_unsupported_part_is_explained_and_a_second_question_is_flagged(fake):
    at = ask(open_app(), 'How many races did Vettel win at Ferrari?')
    assert last_turn(at)['kind'] == 'limitation' and not fake.calls      # no model asked, no wrong figures
    assert any('not limited to one team (Ferrari)' in m.value for m in at.markdown)
    at = ask(at, 'Who won the 2019 German GP and what was the fastest pit stop?')
    assert last_turn(at)['kind'] == 'answer'
    assert any('please ask this part separately' in i.value for i in at.info)
    # the models only get the part that was looked up, so they cannot claim the pit stops are missing
    assert fake.calls and all('pit stop' not in user for _, _, user in fake.calls)


def graph_down(*args, **kwargs):
    raise ServiceUnavailable('simulated outage: cannot resolve the Aura address')


def all_text(at):
    return ' '.join(e.value for e in list(at.markdown) + list(at.error) + list(at.info))


def test_graph_outage_in_the_chat_shows_a_friendly_message_and_a_retry_works(fake, monkeypatch):
    # audit defect: a paused Aura instance showed a raw Python traceback
    real_run = graph.run
    at = open_app()
    monkeypatch.setattr(graph, 'run', graph_down)
    at = ask(at, 'How many podiums did Leclerc get in 2022?')
    assert last_turn(at)['kind'] == 'db_error' and not fake.calls
    assert any('knowledge graph' in e.value and 'try again' in e.value for e in at.error)
    assert 'simulated outage' not in all_text(at) and 'Traceback' not in all_text(at)
    monkeypatch.setattr(graph, 'run', real_run)   # the database is back
    at = ask(at, 'How many podiums did Leclerc get in 2022?')
    assert last_turn(at)['kind'] == 'answer'


def test_graph_outage_in_the_prediction_shows_a_friendly_message_and_a_retry_works(fake, monkeypatch):
    real_run = graph.run
    at = ask(open_app(), 'Predict Norris at the 2024 Miami Grand Prix')
    monkeypatch.setattr(graph, 'run', graph_down)
    at.button(key=SUBMIT).click().run()
    assert not at.exception
    assert any('knowledge graph' in e.value for e in at.error)
    assert not [m for m in at.markdown if '<div class="pw-big">' in m.value]
    monkeypatch.setattr(graph, 'run', real_run)
    at.button(key=SUBMIT).click().run()
    assert any('34.1%' in m.value for m in at.markdown if '<div class="pw-big">' in m.value)
    monkeypatch.setattr(graph, 'run', graph_down)   # a later redraw needs no graph: the result stays on screen
    at.run()
    assert not at.exception and any('34.1%' in m.value for m in at.markdown)


def logged():
    return [json.loads(line) for line in open(log.LOG_FILE, encoding='utf-8')]


def test_every_kind_of_turn_is_logged_without_secrets(fake, monkeypatch):
    # MS3 3.b: "Log every turn"; before, only answered turns were written
    at = open_app()
    for message in ['How many podiums did Leclerc get in 2022?',                       # answer (one line per model)
                    'Who is the best footballer in the world?',                        # refusal
                    'How many wins does Schumacher have?',                             # clarification
                    'How many races did Vettel win at Ferrari?',                       # limitation
                    'What was the fastest pit stop at the 1990 Monaco Grand Prix?',    # no data
                    'Predict Norris at the 2024 Miami Grand Prix']:                    # prediction hand-over
        at = ask(at, message)
    at.radio[0].set_value('Chat assistant').run()
    monkeypatch.setattr(graph, 'run', graph_down)
    at = ask(at, 'How many points did Ferrari score in 2023?')                         # database error

    records = logged()
    kinds = [r['kind'] for r in records]
    assert kinds == ['answer', 'answer', 'refusal', 'clarify', 'limitation', 'no_data', 'prediction', 'db_error']
    assert all(field in r for r in records for field in log.FIELDS)
    no_data = records[5]
    assert no_data['template'] == 'race_fastest_pit_stops' and no_data['results'] == [] and no_data['cypher']
    assert records[2]['model'] is None and "I don't have the knowledge" in records[2]['answer']
    text = open(log.LOG_FILE, encoding='utf-8').read()
    for secret in [config.NEO4J_PASSWORD, config.GROQ_API_KEY]:
        assert secret and secret not in text
    assert 'simulated outage' not in text   # no driver error details


def test_choosing_other_models_changes_the_panels(fake):
    at = open_app()
    at.selectbox(key='model_a').set_value('allam-2-7b').run()
    at = ask(at, 'How many podiums did Leclerc get in 2022?')
    assert [a['model'] for a in last_turn(at)['answers']] == ['allam-2-7b', llm.DEFAULT_MODELS[1]]


def test_model_choices_survive_switching_views(fake):
    at = open_app()
    at.selectbox(key='model_a').set_value('allam-2-7b').run()
    at.selectbox(key='model_b').set_value('openai/gpt-oss-20b').run()
    at.radio[0].set_value('Podium prediction').run()
    at.selectbox(key='explain_model').set_value('qwen/qwen3.8-27b').run()
    at.radio[0].set_value('Chat assistant').run()
    assert (at.selectbox(key='model_a').value, at.selectbox(key='model_b').value) == ('allam-2-7b', 'openai/gpt-oss-20b')
    at = ask(at, 'How many podiums did Leclerc get in 2022?')
    assert [a['model'] for a in last_turn(at)['answers']] == ['allam-2-7b', 'openai/gpt-oss-20b']
    at.radio[0].set_value('Podium prediction').run()
    assert at.selectbox(key='explain_model').value == 'qwen/qwen3.8-27b'


# ---------- chat -> prediction, editing, invalid values ----------

def test_prediction_request_opens_the_prefilled_prediction_view(fake):
    at = ask(open_app(), 'Predict Norris at the 2024 Miami Grand Prix')
    assert at.session_state['view'] == 'Podium prediction'
    assert any('Filled in from your chat message' in s.value for s in at.success)
    assert number_input(at, 'Starting grid position').value == 5          # Norris's real pre-race grid
    assert sum('MS1 data' in c.value for c in at.caption) == 23            # every field marked with its source


def test_valid_prediction_shows_probability_class_actual_result_and_explanation(fake):
    at = ask(open_app(), 'Predict Norris at the 2024 Miami Grand Prix')
    at.button(key=SUBMIT).click().run()
    assert not at.exception
    big = [m.value for m in at.markdown if '<div class="pw-big">' in m.value]
    assert any('34.1%' in v for v in big) and any('Podium' in v for v in big) and any('P1' in v for v in big)
    assert images(at) == 2                                        # SHAP and LIME charts
    assert any('FAKE ANSWER by' in m.value for m in at.markdown)           # the explanation
    assert 'Actual result' in ' '.join(m.value for m in at.markdown)


def test_invalid_value_is_refused_then_corrected(fake):
    at = ask(open_app(), 'Predict Norris at the 2024 Miami Grand Prix')
    number_input(at, 'Starting grid position').set_value(50)
    at.button(key=SUBMIT).click().run()
    assert any('Starting grid position: 50 is outside the valid range 1 to 34' in e.value for e in at.error)
    assert not [m for m in at.markdown if '<div class="pw-big">' in m.value]             # no probability shown
    assert at.tabs[0].label.startswith('⚠ ')                               # the tab with the problem is marked

    number_input(at, 'Starting grid position').set_value(3)
    at.button(key=SUBMIT).click().run()
    assert not at.error and any('<div class="pw-big">' in m.value for m in at.markdown)
    assert at.session_state['prediction_context']['sources']['grid_position'] == 'user'
    assert any('You entered' in c.value for c in at.caption)


def test_manual_entry_starts_from_defaults_and_warns(fake):
    at = open_app()
    at.radio[0].set_value('Podium prediction').run()
    assert sum('Default: typical value' in c.value for c in at.caption) == 23
    assert any('23 of the 23 inputs are typical values' in w.value for w in at.warning)


def test_prediction_explanation_falls_back_when_the_api_fails(monkeypatch):
    monkeypatch.setattr(llm, 'call_model', FakeLLM(fail=True))
    at = ask(open_app(), 'Predict Norris at the 2024 Miami Grand Prix')
    at.button(key=SUBMIT).click().run()
    assert any(e.value == 'API connection error' for e in at.error)
    assert any('log-odds' in m.value and 'Predicted podium probability: 34.1%' in m.value for m in at.markdown)


# ---------- separate users ----------

def test_two_browser_sessions_do_not_share_their_cache(fake):
    alice = ask(open_app(), 'How many podiums did Leclerc get in 2022?')
    bob = open_app()
    assert 'Charles Leclerc' in sidebar_text(alice)
    assert 'Charles Leclerc' not in sidebar_text(bob) and bob.session_state['history'] == []
    bob = ask(bob, 'How many wins does Lewis Hamilton have?')
    assert 'Lewis Hamilton' not in sidebar_text(alice.run())
    assert alice.session_state['session'] is not bob.session_state['session']
