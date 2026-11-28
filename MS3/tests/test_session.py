"""Stage 5 check: the session cache, follow-ups and clarifying questions.

The intent is given by hand here (stage 6 builds the classifier). intent=None means
"a follow-up that names no new intent", which is what the classifier will return then.
"""
from assistant.retrieval import retrieve
from assistant.session import Session

HAMILTON, LECLERC, NORRIS, RICCIARDO, SAINZ, PROST = 1, 844, 846, 817, 832, 117
MAX_VERSTAPPEN, MICHAEL_SCHUMACHER = 830, 30
MCLAREN, WILLIAMS = 1, 3
SILVERSTONE = 9
GERMAN_2019, ITALIAN_2019, ITALIAN_2021, QATAR_2023, MIAMI_2024 = 1020, 1023, 1065, 1115, 1126   # raceIds from MS2/races.csv


# ---------- the MS3 follow-up examples ----------

def test_ms3_follow_up_chain_for_a_driver():
    s = Session()
    out = s.turn('driver_season_stats', 'How many podiums did Leclerc get in 2022?')
    assert out['params'] == {'driver_id': LECLERC, 'year_from': 2022, 'year_to': 2022}

    # "And in 2020?" keeps the driver and replaces the season
    out = s.turn(None, 'And in 2020?')
    assert out['template'] == 'driver_season_stats'
    assert out['params'] == {'driver_id': LECLERC, 'year_from': 2020, 'year_to': 2020}

    # "What about Norris?" keeps the season and replaces the driver
    out = s.turn(None, 'What about Norris?')
    assert out['params'] == {'driver_id': NORRIS, 'year_from': 2020, 'year_to': 2020}

    # "2021?" reuses the cached driver
    out = s.turn(None, '2021?')
    assert out['params'] == {'driver_id': NORRIS, 'year_from': 2021, 'year_to': 2021}

    # "How many points did he score in 2019?" names the intent again but reuses the cached driver
    out = s.turn('driver_season_stats', 'How many points did he score in 2019?')
    assert out['params'] == {'driver_id': NORRIS, 'year_from': 2019, 'year_to': 2019}


def test_follow_up_answer_comes_from_the_graph():
    s = Session()
    s.turn('driver_season_stats', 'How many podiums did Leclerc get in 2022?')
    out = s.turn(None, 'What about Norris?')
    row = retrieve(out['template'], out['params'])['rows'][0]
    assert row['driver'] == 'Lando Norris' and row['first_season'] == 2022


def test_and_in_2020_keeps_the_team():
    s = Session()
    s.turn('constructor_reliability', 'How reliable was Williams between 2014 and 2021?')
    out = s.turn(None, 'And in 2020?')
    assert out['params'] == {'constructor_id': WILLIAMS, 'year_from': 2020, 'year_to': 2020}


def test_out_of_scope_does_not_clear_the_cache():
    s = Session()
    s.turn('driver_season_stats', 'How many podiums did Leclerc get in 2022?')
    before = (s.intent, s.template, dict(s.cache))

    assert s.turn('out_of_scope', 'Who is the best footballer in the world?') == {'status': 'out_of_scope'}
    assert (s.intent, s.template, s.cache) == before

    out = s.turn(None, 'And in 2021?')   # the follow-up still works afterwards
    assert out['params'] == {'driver_id': LECLERC, 'year_from': 2021, 'year_to': 2021}


def test_cache_view_shows_names_for_the_sidebar():
    s = Session()
    s.turn('driver_season_stats', 'How many podiums did Leclerc get in 2022?')
    s.turn(None, 'And in 2020?')
    assert s.cache_view() == {'intent': 'driver_season_stats', 'template': 'driver_season_stats',
                              'driver': 'Charles Leclerc', 'seasons': '2020'}


# ---------- follow-ups reuse the cache, new complete questions do not ----------

def test_new_question_does_not_inherit_an_old_season():
    s = Session()
    s.turn('driver_season_stats', 'How many podiums did Leclerc get in 2022?')
    out = s.turn('driver_season_stats', 'How many wins does Norris have?')
    assert out['params'] == {'driver_id': NORRIS, 'year_from': 1950, 'year_to': 2024}   # not 2022
    assert out['defaults'] == ['year_from', 'year_to']                                  # and it says so


def test_new_question_missing_an_entity_asks_instead_of_inheriting():
    s = Session()
    s.turn('driver_season_stats', 'How many podiums did Leclerc get in 2022?')
    out = s.turn('driver_season_stats', 'How many podiums were scored in 2021?')
    assert out['status'] == 'clarify' and out['question'] == 'Which driver do you mean?'   # Leclerc is not reused


def test_new_question_about_another_intent_starts_clean():
    s = Session()
    s.turn('constructor_reliability', 'How reliable was Williams between 2014 and 2021?')
    out = s.turn('race_result', 'Who won the German Grand Prix?')
    assert out['question'] == 'Which season do you mean?'   # the old 2014-2021 range is not used
    assert 'team' not in s.cache


def test_pronouns_in_a_new_question_point_back_to_the_cache():
    s = Session()
    s.turn('driver_season_stats', 'How many podiums did Leclerc get in 2022?')
    out = s.turn('driver_circuit_record', 'What was his record at Monza?')   # "his" -> Leclerc
    assert out['params']['driver_id'] == LECLERC and out['params']['circuit_id'] == 14
    assert out['defaults'] == ['year_from', 'year_to']   # "his" does not bring the season along

    out = s.turn('driver_season_stats', 'How many points did Norris score that season?')
    assert out['question'] == 'Which season do you mean?'   # no season is cached any more, so ask

    s.turn('driver_season_stats', 'How many podiums did Leclerc get in 2022?')
    out = s.turn('driver_season_stats', 'How many points did Norris score that season?')
    assert out['params'] == {'driver_id': NORRIS, 'year_from': 2022, 'year_to': 2022}


def test_elliptical_follow_ups_still_reuse_everything():
    s = Session()
    s.turn('driver_circuit_record', 'How many wins did Lewis Hamilton have at Silverstone before 2020?')
    out = s.turn(None, 'What about Monza?')
    assert out['params'] == {'driver_id': HAMILTON, 'circuit_id': 14, 'year_from': 1950, 'year_to': 2019}


# ---------- ambiguous names: ask, never guess ----------

def test_ambiguous_hamilton_is_asked_then_answered():
    s = Session()
    out = s.turn('driver_circuit_record', 'How many wins did Hamilton have at Silverstone before 2020?')
    assert out['status'] == 'clarify'
    assert 'Lewis Hamilton' in out['question'] and 'Duncan Hamilton' in out['question']
    assert 'driver' not in s.cache   # nothing guessed

    out = s.turn(None, 'Lewis')
    assert out['status'] == 'ready'
    assert out['params'] == {'driver_id': HAMILTON, 'circuit_id': SILVERSTONE, 'year_from': 1950, 'year_to': 2019}
    assert retrieve(out['template'], out['params'])['rows'][0]['wins'] == 6


def test_ambiguous_schumacher_answered_by_number():
    s = Session()
    out = s.turn('driver_season_stats', 'How many wins does Schumacher have?')
    assert out['status'] == 'clarify' and out['question'].count(' or ') == 2   # three Schumachers
    s.turn(None, 'Michael')
    assert s.cache['driver'] == MICHAEL_SCHUMACHER


def test_the_season_settles_a_shared_surname_without_asking():
    # only Max (not Jos) Verstappen raced in 2021
    out = Session().turn('driver_season_stats', 'How many podiums did Verstappen get in 2021?')
    assert out['status'] == 'ready' and out['params']['driver_id'] == MAX_VERSTAPPEN


def test_circuit_with_two_races_in_one_season_is_asked():
    s = Session()
    out = s.turn('race_result', 'Who won at Silverstone in 2020?')
    assert out['status'] == 'clarify' and 'British Grand Prix 2020' in out['question'] and '70th Anniversary' in out['question']
    out = s.turn(None, '70th anniversary')
    row = retrieve(out['template'], out['params'])['rows'][0]
    assert row['race'] == '70th Anniversary Grand Prix 2020'


# ---------- missing entities ----------

def test_missing_driver_is_asked_and_the_next_message_fills_it():
    s = Session()
    out = s.turn('driver_season_stats', 'How many podiums were there in 2022?')
    assert out == {'status': 'clarify', 'intent': 'driver_season_stats', 'question': 'Which driver do you mean?'}
    out = s.turn(None, 'Leclerc')
    assert out['params'] == {'driver_id': LECLERC, 'year_from': 2022, 'year_to': 2022}


def test_missing_race_and_missing_season_are_asked():
    s = Session()
    assert 'Which race' in s.turn('race_result', 'Who won the race?')['question']
    assert s.turn(None, 'the German Grand Prix')['question'] == 'Which season do you mean?'
    out = s.turn(None, '2019')
    assert out['params'] == {'race_id': GERMAN_2019}


def test_season_overview_needs_one_season():
    s = Session()
    assert s.turn('season_overview', 'How many drivers raced?')['question'] == 'Which season do you mean?'
    assert s.turn(None, '2008')['params'] == {'year': 2008}


def test_no_years_means_the_whole_history_and_says_so():
    out = Session().turn('driver_season_stats', 'How many podiums does Leclerc have?')
    assert out['params'] == {'driver_id': LECLERC, 'year_from': 1950, 'year_to': 2024}
    assert out['defaults'] == ['year_from', 'year_to']


# ---------- multi-entity questions ----------

def test_head_to_head_team_and_driver_swap():
    s = Session()
    out = s.turn('head_to_head', 'Who finished ahead more often, Norris or Ricciardo at McLaren?')
    # McLaren is also a driver surname (Bruce McLaren); both driver slots are full, so it is the team
    assert out['params'] == {'driver_id': NORRIS, 'driver2_id': RICCIARDO, 'constructor_id': MCLAREN,
                             'year_from': 1950, 'year_to': 2024}

    # "What about Sainz?" replaces only the second driver and keeps the team
    out = s.turn(None, 'What about Sainz?')
    assert (out['params']['driver_id'], out['params']['driver2_id'], out['params']['constructor_id']) == (NORRIS, SAINZ, MCLAREN)


def test_fresh_head_to_head_does_not_inherit_an_old_team():
    s = Session()
    s.turn('constructor_reliability', 'How reliable was Williams between 2014 and 2021?')
    out = s.turn('head_to_head', 'Who finished ahead more often, Lewis Hamilton or Nico Rosberg?')
    assert out['params']['constructor_id'] is None


def test_aston_in_a_team_question_is_the_team():
    out = Session().turn('constructor_season_stats', 'How many points did Aston score in 2023?')
    assert out['params']['constructor_id'] == 117   # Aston Martin, not the 1950s driver Bill Aston


def test_team_or_driver_name_follows_the_question():
    assert Session().turn('driver_season_stats', 'How many wins did Prost have?')['params']['driver_id'] == PROST
    assert Session().turn('constructor_reliability', 'How reliable was Williams in 2015?')['params']['constructor_id'] == WILLIAMS


# ---------- the right template inside an intent ----------

def test_qualifying_picks_grid_gains_or_poles():
    out = Session().turn('qualifying', 'Which driver gained the most places from the grid at Monza in 2021?')
    assert out['template'] == 'race_grid_gains' and out['params'] == {'race_id': ITALIAN_2021}
    out = Session().turn('qualifying', 'How many poles did Lewis Hamilton get in 2020?')
    assert out['template'] == 'driver_qualifying'


def test_pit_stop_follow_up_keeps_the_template_and_handles_a_missing_race():
    s = Session()
    out = s.turn('pit_stops', 'What was the fastest pit stop at the 2023 Qatar Grand Prix?')
    assert out['template'] == 'race_fastest_pit_stops' and out['params'] == {'race_id': QATAR_2023}

    out = s.turn(None, 'And in 2022?')   # there was no Qatar Grand Prix in 2022
    assert out['template'] == 'race_fastest_pit_stops' and out['params'] == {'race_id': None}
    assert retrieve(out['template'], out['params'])['empty']   # -> "no data", nothing invented

    out = s.turn(None, 'How many stops on average?')
    assert out['template'] == 'race_pit_stop_summary'


def test_new_circuit_replaces_the_cached_race():
    s = Session()
    s.turn('race_result', 'Who won the 2019 German Grand Prix?')
    out = s.turn(None, 'What about Monza?')
    assert out['params'] == {'race_id': ITALIAN_2019}


# ---------- prediction intent ----------

def test_prediction_hands_driver_and_race_to_the_prediction_view():
    out = Session().turn('podium_prediction', 'Predict Norris at the 2024 Miami Grand Prix')
    assert out['status'] == 'prediction'
    assert (out['driver_id'], out['race_id'], out['year']) == (NORRIS, MIAMI_2024, 2024)


def test_prediction_for_a_race_not_in_the_graph_keeps_the_details():
    out = Session().turn('podium_prediction', 'Predict Norris at the 2025 Miami Grand Prix')
    assert out['status'] == 'prediction' and out['race_id'] is None
    assert (out['race_name'], out['year']) == ('Miami Grand Prix', 2025)
