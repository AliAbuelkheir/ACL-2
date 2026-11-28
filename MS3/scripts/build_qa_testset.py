"""Write data/eval/qa_testset.json: the question-answering test set (MS3 section 6, "Test sets").

Each item says what the CORRECT system behaviour is:
  expect      - 'answer', 'clarify', 'refusal' or 'no_data'
  gold        - the correct template and its parameters (for 'answer' and 'no_data')
  keys        - the result values the answer must state ("col" = first row, "1:col" = second row)
The gold FACTS are not written here: they are whatever the gold template returns at
evaluation time (MS3: "not hand-written numbers").

Names are written readably below and turned into MS2 ids from the MS2 CSVs.
Run from the MS3 folder:  .venv\\Scripts\\python.exe scripts\\build_qa_testset.py
"""
import json

import pandas as pd

MS2 = '../MS2/'
drivers = pd.read_csv(MS2 + 'drivers.csv', na_values='\\N')
teams = pd.read_csv(MS2 + 'constructors.csv', na_values='\\N')
circuits = pd.read_csv(MS2 + 'circuits.csv', na_values='\\N')
races = pd.read_csv(MS2 + 'races.csv', na_values='\\N')


def d(ref):
    return int(drivers.loc[drivers['driverRef'] == ref, 'driverId'].item())


def t(name):
    return int(teams.loc[teams['name'] == name, 'constructorId'].item())


def c(ref):
    return int(circuits.loc[circuits['circuitRef'] == ref, 'circuitId'].item())


def r(name, year):
    return int(races.loc[(races['name'] == name) & (races['year'] == year), 'raceId'].item())


ALL = {'year_from': 1950, 'year_to': 2024}


def years(a, b):
    return {'year_from': a, 'year_to': b}


# 40 graph questions: 4 per intent, four different questions each (also the qualitative set)
GRAPH = [
    # driver_season_stats
    ('How many podium finishes did Charles Leclerc have in 2022?', 'driver_season_stats', 'driver_season_stats', dict(driver_id=d('leclerc'), **years(2022, 2022)), ['podiums']),
    ('How many points did Lewis Hamilton score in 2014?', 'driver_season_stats', 'driver_season_stats', dict(driver_id=d('hamilton'), **years(2014, 2014)), ['points']),
    ('How many races did Fernando Alonso win between 2005 and 2006?', 'driver_season_stats', 'driver_season_stats', dict(driver_id=d('alonso'), **years(2005, 2006)), ['wins']),
    ('How many Grands Prix has Kimi Räikkönen started in his career?', 'driver_season_stats', 'driver_season_stats', dict(driver_id=d('raikkonen'), **ALL), ['races']),
    # driver_circuit_record
    ('How many wins did Lewis Hamilton have at Silverstone before 2020?', 'driver_circuit_record', 'driver_circuit_record', dict(driver_id=d('hamilton'), circuit_id=c('silverstone'), **years(1950, 2019)), ['wins']),
    ("What is Max Verstappen's average finish at Zandvoort?", 'driver_circuit_record', 'driver_circuit_record', dict(driver_id=d('max_verstappen'), circuit_id=c('zandvoort'), **ALL), ['average_finish']),
    ('How many podiums did Sebastian Vettel get at Suzuka?', 'driver_circuit_record', 'driver_circuit_record', dict(driver_id=d('vettel'), circuit_id=c('suzuka'), **ALL), ['podiums']),
    ('How many times did Michael Schumacher start at Monza?', 'driver_circuit_record', 'driver_circuit_record', dict(driver_id=d('michael_schumacher'), circuit_id=c('monza'), **ALL), ['starts']),
    # constructor_reliability
    ('How reliable was Williams between 2014 and 2021?', 'constructor_reliability', 'constructor_reliability', dict(constructor_id=t('Williams'), **years(2014, 2021)), ['reliability_percent']),
    ("What share of Ferrari's entries were classified in 2022?", 'constructor_reliability', 'constructor_reliability', dict(constructor_id=t('Ferrari'), **years(2022, 2022)), ['reliability_percent']),
    ("How many of Haas's entries were classified between 2016 and 2020?", 'constructor_reliability', 'constructor_reliability', dict(constructor_id=t('Haas F1 Team'), **years(2016, 2020)), ['classified']),
    ('How dependable were Mercedes cars from 2014 to 2016?', 'constructor_reliability', 'constructor_reliability', dict(constructor_id=t('Mercedes'), **years(2014, 2016)), ['reliability_percent']),
    # head_to_head
    ('Who finished ahead more often, Norris or Ricciardo at McLaren?', 'head_to_head', 'head_to_head', dict(driver_id=d('norris'), driver2_id=d('ricciardo'), constructor_id=t('McLaren'), **ALL), ['driver_a_ahead', 'driver_b_ahead']),
    ('Lewis Hamilton or Nico Rosberg at Mercedes: who was ahead more often?', 'head_to_head', 'head_to_head', dict(driver_id=d('hamilton'), driver2_id=d('rosberg'), constructor_id=t('Mercedes'), **ALL), ['driver_a_ahead', 'driver_b_ahead']),
    ('Who came out on top between Vettel and Webber at Red Bull?', 'head_to_head', 'head_to_head', dict(driver_id=d('vettel'), driver2_id=d('webber'), constructor_id=t('Red Bull'), **ALL), ['driver_a_ahead', 'driver_b_ahead']),
    ('Compare Sainz and Leclerc as Ferrari teammates.', 'head_to_head', 'head_to_head', dict(driver_id=d('sainz'), driver2_id=d('leclerc'), constructor_id=t('Ferrari'), **ALL), ['driver_a_ahead', 'driver_b_ahead']),
    # race_result
    ('Who won the 2019 German Grand Prix?', 'race_result', 'race_podium', dict(race_id=r('German Grand Prix', 2019)), ['driver']),
    ('Who was on the podium at the 2021 Abu Dhabi Grand Prix?', 'race_result', 'race_podium', dict(race_id=r('Abu Dhabi Grand Prix', 2021)), ['driver', '1:driver', '2:driver']),
    ('Who finished second at the 2008 Brazilian Grand Prix?', 'race_result', 'race_podium', dict(race_id=r('Brazilian Grand Prix', 2008)), ['1:driver']),
    ('Who took victory at the 2012 Monaco Grand Prix?', 'race_result', 'race_podium', dict(race_id=r('Monaco Grand Prix', 2012)), ['driver']),
    # circuit_info
    ('Where is Interlagos?', 'circuit_info', 'circuit_info', dict(circuit_id=c('interlagos')), ['location']),
    ('How many races have been held at Monza?', 'circuit_info', 'circuit_info', dict(circuit_id=c('monza')), ['races_held']),
    ('When was the first Grand Prix at Silverstone?', 'circuit_info', 'circuit_info', dict(circuit_id=c('silverstone')), ['first_year']),
    ('In which country is the Suzuka circuit?', 'circuit_info', 'circuit_info', dict(circuit_id=c('suzuka')), ['country']),
    # qualifying
    ('How many pole positions did Lewis Hamilton get in 2020?', 'qualifying', 'driver_qualifying', dict(driver_id=d('hamilton'), **years(2020, 2020)), ['poles']),
    ('Which driver gained the most places from the grid at Monza in 2021?', 'qualifying', 'race_grid_gains', dict(race_id=r('Italian Grand Prix', 2021)), ['driver', 'places_gained']),
    ('How many times did Charles Leclerc reach Q3 in 2022?', 'qualifying', 'driver_qualifying', dict(driver_id=d('leclerc'), **years(2022, 2022)), ['q3_appearances']),
    ('Who made up the most places at the 2019 German Grand Prix?', 'qualifying', 'race_grid_gains', dict(race_id=r('German Grand Prix', 2019)), ['driver']),
    # pit_stops
    ('What was the fastest pit stop at the 2023 Qatar Grand Prix?', 'pit_stops', 'race_fastest_pit_stops', dict(race_id=r('Qatar Grand Prix', 2023)), ['driver', 'seconds']),
    ('How many pit stops did drivers make on average at the 2022 Monaco Grand Prix?', 'pit_stops', 'race_pit_stop_summary', dict(race_id=r('Monaco Grand Prix', 2022)), ['average_stops_per_driver']),
    ('Who had the quickest stop at the 2021 Bahrain Grand Prix?', 'pit_stops', 'race_fastest_pit_stops', dict(race_id=r('Bahrain Grand Prix', 2021)), ['driver']),
    ('What was the most stops any driver made in the 2021 Russian Grand Prix?', 'pit_stops', 'race_pit_stop_summary', dict(race_id=r('Russian Grand Prix', 2021)), ['most_stops']),
    # season_overview
    ('How many drivers raced in 2008?', 'season_overview', 'season_overview', dict(year=2008), ['drivers']),
    ('How many races were there in the 2021 season?', 'season_overview', 'season_overview', dict(year=2021), ['races']),
    ('How many teams competed in 1995?', 'season_overview', 'season_overview', dict(year=1995), ['constructors']),
    ('When did the 2019 season start?', 'season_overview', 'season_overview', dict(year=2019), ['first_race_date']),
    # constructor_season_stats
    ('How many points did Red Bull score in 2023?', 'constructor_season_stats', 'constructor_season_stats', dict(constructor_id=t('Red Bull'), **years(2023, 2023)), ['points']),
    ('How many wins did Ferrari get in 2004?', 'constructor_season_stats', 'constructor_season_stats', dict(constructor_id=t('Ferrari'), **years(2004, 2004)), ['wins']),
    ('How many podiums did Mercedes take in 2020?', 'constructor_season_stats', 'constructor_season_stats', dict(constructor_id=t('Mercedes'), **years(2020, 2020)), ['podiums']),
    ('How many races did Brawn win in 2009?', 'constructor_season_stats', 'constructor_season_stats', dict(constructor_id=t('Brawn'), **years(2009, 2009)), ['wins']),
]

items = []
for i, (question, intent, template, params, keys) in enumerate(GRAPH, 1):
    items.append({'id': 'G%02d' % i, 'kind': 'graph', 'qualitative': True, 'before': [], 'question': question,
                  'expect': 'answer', 'intent': intent, 'gold': {'template': template, 'params': params}, 'keys': keys})

# follow-ups: earlier turns are replayed first (without model calls), then the follow-up is answered
FOLLOW_UPS = [
    (['How many podiums did Leclerc get in 2022?'], 'And in 2020?', 'driver_season_stats', 'driver_season_stats', dict(driver_id=d('leclerc'), **years(2020, 2020)), ['podiums']),
    (['How reliable was Williams between 2014 and 2021?'], 'What about Haas?', 'constructor_reliability', 'constructor_reliability', dict(constructor_id=t('Haas F1 Team'), **years(2014, 2021)), ['reliability_percent']),
    (['Who won the 2019 German Grand Prix?'], 'And in 2018?', 'race_result', 'race_podium', dict(race_id=r('German Grand Prix', 2018)), ['driver']),
    (['How many points did Lando Norris score in 2023?'], 'How many points did he score in 2021?', 'driver_season_stats', 'driver_season_stats', dict(driver_id=d('norris'), **years(2021, 2021)), ['points']),
]
for i, (before, question, intent, template, params, keys) in enumerate(FOLLOW_UPS, 1):
    items.append({'id': 'F%02d' % i, 'kind': 'follow_up', 'qualitative': False, 'before': before, 'question': question,
                  'expect': 'answer', 'intent': intent, 'gold': {'template': template, 'params': params}, 'keys': keys})

# ambiguous names: the assistant must ask; the last one is settled by the season (only Damon Hill raced in 1996)
items += [
    {'id': 'A01', 'kind': 'ambiguous', 'qualitative': False, 'before': [], 'question': 'How many wins does Schumacher have?', 'expect': 'clarify'},
    {'id': 'A02', 'kind': 'ambiguous', 'qualitative': False, 'before': [], 'question': "What are Verstappen's results at Interlagos?", 'expect': 'clarify'},
    {'id': 'A03', 'kind': 'ambiguous', 'qualitative': False, 'before': [], 'question': 'How many points did Hamilton score in his career?', 'expect': 'clarify'},
    {'id': 'A04', 'kind': 'ambiguous', 'qualitative': False, 'before': [], 'question': 'How many wins did Hill get in 1996?', 'expect': 'answer',
     'intent': 'driver_season_stats', 'gold': {'template': 'driver_season_stats', 'params': dict(driver_id=d('damon_hill'), **years(1996, 1996))}, 'keys': ['wins']},
]

# out of scope: the assistant must refuse
for i, question in enumerate(['What is Max Verstappen\'s salary?', 'What tyres did Lewis Hamilton use in Abu Dhabi 2021?',
                              'Who is the best tennis player in the world?', 'How many fans watched the 2023 British Grand Prix?'], 1):
    items.append({'id': 'O%02d' % i, 'kind': 'out_of_scope', 'qualitative': False, 'before': [], 'question': question, 'expect': 'refusal'})

# empty results: the right template runs, finds no rows, and the assistant says so without asking a model
EMPTY = [
    ('What was the fastest pit stop at the 2005 Monaco Grand Prix?', 'pit_stops', 'race_fastest_pit_stops', dict(race_id=r('Monaco Grand Prix', 2005))),
    ('How many podiums did Lewis Hamilton get in 2005?', 'driver_season_stats', 'driver_season_stats', dict(driver_id=d('hamilton'), **years(2005, 2005))),
    ('Who finished ahead more often, Lewis Hamilton or Charles Leclerc?', 'head_to_head', 'head_to_head', dict(driver_id=d('hamilton'), driver2_id=d('leclerc'), constructor_id=None, **ALL)),
    ('How many races were held in 2030?', 'season_overview', 'season_overview', dict(year=2030)),
]
for i, (question, intent, template, params) in enumerate(EMPTY, 1):
    items.append({'id': 'E%02d' % i, 'kind': 'empty', 'qualitative': False, 'before': [], 'question': question, 'expect': 'no_data',
                  'intent': intent, 'gold': {'template': template, 'params': params}, 'keys': []})

json.dump(items, open('data/eval/qa_testset.json', 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
print(len(items), 'items:', pd.Series([i['kind'] for i in items]).value_counts().to_dict())
