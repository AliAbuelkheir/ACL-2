"""Stage 4 check: every Cypher template is safe, uses the real MS2 schema, and gives the right answer.

The "right answer" is computed a second, independent way: with pandas, straight
from the MS2 CSV files the graph was built from. If a template has a wrong
direction, a wrong property or a wrong filter, the two numbers disagree.
"""
import re

import pandas as pd
import pytest

from assistant import graph
from assistant.retrieval import NO_DATA, retrieve
from assistant.templates import INTENTS, TEMPLATES

MS2 = '../MS2/'

# ---------- the MS2 schema, written out from MS2/Create_kg.py ----------

LABELS = {'Driver', 'Constructor', 'Circuit', 'Season', 'Status', 'Race', 'Result', 'Qualifying', 'PitStop'}
RELATIONSHIPS = {('Race', 'AT_CIRCUIT', 'Circuit'), ('Race', 'IN_SEASON', 'Season'),
                 ('Result', 'FOR_RACE', 'Race'), ('Result', 'BY_DRIVER', 'Driver'),
                 ('Result', 'FOR_CONSTRUCTOR', 'Constructor'), ('Result', 'HAS_STATUS', 'Status'),
                 ('Qualifying', 'FOR_RACE', 'Race'), ('Qualifying', 'BY_DRIVER', 'Driver'),
                 ('Qualifying', 'FOR_CONSTRUCTOR', 'Constructor'),
                 ('PitStop', 'FOR_RACE', 'Race'), ('PitStop', 'BY_DRIVER', 'Driver')}
REL_TYPES = {rel for _, rel, _ in RELATIONSHIPS}

# ---------- the MS2 CSVs, read with pandas ('\N' means missing) ----------

drivers = pd.read_csv(MS2 + 'drivers.csv', na_values='\\N')
constructors = pd.read_csv(MS2 + 'constructors.csv', na_values='\\N')
circuits = pd.read_csv(MS2 + 'circuits.csv', na_values='\\N')
races = pd.read_csv(MS2 + 'races.csv', na_values='\\N')
results = pd.read_csv(MS2 + 'results.csv', na_values='\\N').merge(races[['raceId', 'year', 'circuitId']], on='raceId')
status = pd.read_csv(MS2 + 'status.csv', na_values='\\N')
qualifying = pd.read_csv(MS2 + 'qualifying.csv', na_values='\\N').merge(races[['raceId', 'year']], on='raceId')
pit_stops = pd.read_csv(MS2 + 'pit_stops.csv', na_values='\\N')


def driver(ref):
    # by driverRef, which is unique; surnames are not (two Hamiltons, two Verstappens, three Schumachers)
    return int(drivers.loc[drivers['driverRef'] == ref, 'driverId'].item())   # .item() fails if not exactly one


def team(name):
    return int(constructors.loc[constructors['name'] == name, 'constructorId'].item())


def circuit(ref):
    return int(circuits.loc[circuits['circuitRef'] == ref, 'circuitId'].item())


def race(name, year):
    return int(races.loc[(races['name'] == name) & (races['year'] == year), 'raceId'].item())


ALL_YEARS = {'year_from': 1950, 'year_to': 2024}

# ---------- static checks on the template text ----------


def test_exactly_ten_graph_intents_each_with_a_template():
    assert len(INTENTS) == 10 and len(set(INTENTS)) == 10
    # the prediction view has its own read-only queries; every other template belongs to one of the 10 intents
    assert {t['intent'] for t in TEMPLATES.values()} - {'podium_prediction'} == set(INTENTS)


@pytest.mark.parametrize('name', TEMPLATES)
def test_template_is_read_only(name):
    words = re.findall(r'\b(create|merge|set|delete|detach|remove|drop|load|call|foreach)\b', TEMPLATES[name]['cypher'], re.I)
    assert words == []


@pytest.mark.parametrize('name', TEMPLATES)
def test_template_uses_exactly_its_declared_parameters(name):
    used = set(re.findall(r'\$(\w+)', TEMPLATES[name]['cypher']))
    assert used == set(TEMPLATES[name]['params'])


@pytest.mark.parametrize('name', TEMPLATES)
def test_template_ends_with_limit_or_aggregation(name):
    cypher = TEMPLATES[name]['cypher'].strip()
    # the aggregation can be in the final RETURN or in a WITH after the last MATCH
    after_last_match = cypher[cypher.rfind('MATCH'):]
    ends_with_limit = re.search(r'\bLIMIT \d+$', cypher) is not None
    aggregates = re.search(r'\b(count|sum|avg|min|max|collect)\(', after_last_match) is not None
    assert ends_with_limit or aggregates


@pytest.mark.parametrize('name', TEMPLATES)
def test_template_returns_named_columns(name):
    cypher = TEMPLATES[name]['cypher'].strip()
    returned = cypher[cypher.rfind('RETURN') + 6:].split('ORDER BY')[0].split('LIMIT')[0]
    # split on commas that are not inside brackets; each column is "... AS name" or a plain variable name
    columns = re.split(r',(?![^(\[]*[)\]])', returned)
    assert all(re.search(r'\bAS \w+$', c.strip()) or re.fullmatch(r'[a-z_]+', c.strip()) for c in columns)


@pytest.mark.parametrize('name', TEMPLATES)
def test_template_uses_only_ms2_labels_and_relationships(name):
    cypher = TEMPLATES[name]['cypher']
    assert set(re.findall(r'\(\w*:(\w+)', cypher)) <= LABELS
    assert set(re.findall(r'\[:(\w+)\]', cypher)) <= REL_TYPES


def test_templates_use_only_properties_that_exist_in_the_graph():
    existing = set(graph.run('CALL db.propertyKeys() YIELD propertyKey RETURN collect(propertyKey) AS k')[0]['k'])
    used = set()
    for t in TEMPLATES.values():
        used |= set(re.findall(r'\b[a-z_]+\.([a-zA-Z_]+)\b', t['cypher']))
        used |= set(re.findall(r'(?<!duration\()\{(\w+):', t['cypher']))   # {driverId: $driver_id}, not duration({years: 3})
    assert used <= existing, used - existing


@pytest.mark.parametrize('name', [n for n in TEMPLATES if 'graph' in TEMPLATES[n]])
def test_subgraph_edges_are_real_ms2_relationships(name):
    for start, _, rel, end, _ in TEMPLATES[name]['graph']:
        assert (start, rel, end) in RELATIONSHIPS


# ---------- live answers, compared with pandas on the MS2 CSVs ----------


def test_driver_season_stats_leclerc_2022():
    r = retrieve('driver_season_stats', {'driver_id': driver('leclerc'), 'year_from': 2022, 'year_to': 2022})['rows'][0]
    x = results[(results['driverId'] == driver('leclerc')) & (results['year'] == 2022)]
    assert r['races'] == len(x)
    assert r['points'] == pytest.approx(x['points'].sum())
    assert r['wins'] == (x['position'] == 1).sum()
    assert r['podiums'] == (x['position'] <= 3).sum()


def test_driver_season_stats_whole_career_hamilton():
    r = retrieve('driver_season_stats', {'driver_id': driver('hamilton'), **ALL_YEARS})['rows'][0]
    x = results[results['driverId'] == driver('hamilton')]
    assert (r['races'], r['wins'], r['podiums']) == (len(x), (x['position'] == 1).sum(), (x['position'] <= 3).sum())
    assert (r['first_season'], r['last_season']) == (x['year'].min(), x['year'].max())


def test_driver_circuit_record_hamilton_silverstone_before_2020():
    r = retrieve('driver_circuit_record', {'driver_id': driver('hamilton'), 'circuit_id': circuit('silverstone'),
                                           'year_from': 1950, 'year_to': 2019})['rows'][0]
    x = results[(results['driverId'] == driver('hamilton')) & (results['circuitId'] == circuit('silverstone'))
                & (results['year'] <= 2019)]
    assert r['starts'] == len(x)
    assert r['wins'] == (x['position'] == 1).sum()
    assert r['podiums'] == (x['position'] <= 3).sum()
    assert r['average_finish'] == pytest.approx(x['positionOrder'].mean(), abs=0.01)
    assert r['best_finish'] == x['position'].min()


def test_constructor_reliability_williams_2014_2021():
    r = retrieve('constructor_reliability', {'constructor_id': team('Williams'), 'year_from': 2014, 'year_to': 2021})['rows'][0]
    x = results[(results['constructorId'] == team('Williams')) & results['year'].between(2014, 2021)].merge(status, on='statusId')
    classified = ((x['status'] == 'Finished') | x['status'].str.startswith('+')).sum()
    assert (r['entries'], r['classified']) == (len(x), classified)
    assert r['reliability'] == pytest.approx(classified / len(x), abs=0.001)


def head_to_head_pandas(a, b, team_id):
    ra = results[results['driverId'] == a][['raceId', 'constructorId', 'positionOrder']]
    rb = results[results['driverId'] == b][['raceId', 'constructorId', 'positionOrder']]
    both = ra.merge(rb, on=['raceId', 'constructorId'], suffixes=('_a', '_b'))
    both = both[both['constructorId'] == team_id]
    return len(both), (both['positionOrder_a'] < both['positionOrder_b']).sum(), (both['positionOrder_b'] < both['positionOrder_a']).sum()


def test_head_to_head_norris_ricciardo_at_mclaren():
    params = {'driver_id': driver('norris'), 'driver2_id': driver('ricciardo'), 'constructor_id': team('McLaren'), **ALL_YEARS}
    rows = retrieve('head_to_head', params)['rows']
    assert len(rows) == 1 and rows[0]['constructor'] == 'McLaren'
    r = rows[0]
    assert (r['shared_races'], r['driver_a_ahead'], r['driver_b_ahead']) == head_to_head_pandas(driver('norris'), driver('ricciardo'), team('McLaren'))


def test_head_to_head_without_a_team_returns_one_row_per_shared_team():
    # Hamilton and Bottas only shared Mercedes; Hamilton and Rosberg shared Mercedes too
    params = {'driver_id': driver('hamilton'), 'driver2_id': driver('bottas'), 'constructor_id': None, **ALL_YEARS}
    rows = retrieve('head_to_head', params)['rows']
    assert [r['constructor'] for r in rows] == ['Mercedes']
    assert rows[0]['shared_races'] == head_to_head_pandas(driver('hamilton'), driver('bottas'), team('Mercedes'))[0]


def test_constructor_season_stats_red_bull_2023():
    r = retrieve('constructor_season_stats', {'constructor_id': team('Red Bull'), 'year_from': 2023, 'year_to': 2023})['rows'][0]
    x = results[(results['constructorId'] == team('Red Bull')) & (results['year'] == 2023)]
    assert (r['races'], r['entries']) == (x['raceId'].nunique(), len(x))
    assert r['points'] == pytest.approx(x['points'].sum())
    assert (r['wins'], r['podiums']) == ((x['position'] == 1).sum(), (x['position'] <= 3).sum())


def test_race_podium_2019_german_gp():
    rows = retrieve('race_podium', {'race_id': race('German Grand Prix', 2019)})['rows']
    x = results[(results['raceId'] == race('German Grand Prix', 2019)) & (results['position'] <= 3)].sort_values('position')
    x = x.merge(drivers, on='driverId')
    assert [r['position'] for r in rows] == [1, 2, 3]
    assert [r['driver'] for r in rows] == list(x['forename'] + ' ' + x['surname'])


def test_circuit_info_interlagos():
    r = retrieve('circuit_info', {'circuit_id': circuit('interlagos')})['rows'][0]
    x = races[races['circuitId'] == circuit('interlagos')]
    assert (r['races_held'], r['first_year'], r['last_year']) == (len(x), x['year'].min(), x['year'].max())
    assert r['location'] == circuits.loc[circuits['circuitRef'] == 'interlagos', 'location'].item()


def test_driver_qualifying_hamilton_2020():
    r = retrieve('driver_qualifying', {'driver_id': driver('hamilton'), 'year_from': 2020, 'year_to': 2020})['rows'][0]
    x = qualifying[(qualifying['driverId'] == driver('hamilton')) & (qualifying['year'] == 2020)]
    assert (r['qualifying_sessions'], r['poles'], r['q3_appearances']) == (len(x), (x['position'] == 1).sum(), x['q3'].notna().sum())


def test_race_grid_gains_monza_2021():
    rows = retrieve('race_grid_gains', {'race_id': race('Italian Grand Prix', 2021)})['rows']
    x = results[(results['raceId'] == race('Italian Grand Prix', 2021)) & (results['grid'] > 0)]
    gains = (x['grid'] - x['positionOrder']).sort_values(ascending=False)
    assert [r['places_gained'] for r in rows] == list(gains.head(5))


def test_race_fastest_pit_stops_qatar_2023():
    rows = retrieve('race_fastest_pit_stops', {'race_id': race('Qatar Grand Prix', 2023)})['rows']
    x = pit_stops[pit_stops['raceId'] == race('Qatar Grand Prix', 2023)].sort_values('milliseconds')
    assert [r['seconds'] for r in rows] == [round(ms / 1000, 3) for ms in x['milliseconds'].head(5)]


def test_race_pit_stop_summary_qatar_2023():
    r = retrieve('race_pit_stop_summary', {'race_id': race('Qatar Grand Prix', 2023)})['rows'][0]
    stops = pit_stops[pit_stops['raceId'] == race('Qatar Grand Prix', 2023)].groupby('driverId').size()
    assert (r['drivers_with_stops'], r['total_stops'], r['most_stops']) == (len(stops), stops.sum(), stops.max())
    assert r['average_stops_per_driver'] == pytest.approx(stops.mean(), abs=0.01)


def test_season_overview_2008():
    r = retrieve('season_overview', {'year': 2008})['rows'][0]
    x = results[results['year'] == 2008]
    assert (r['races'], r['drivers'], r['constructors']) == ((races['year'] == 2008).sum(), x['driverId'].nunique(), x['constructorId'].nunique())
    assert r['first_race_date'] == races.loc[races['year'] == 2008, 'date'].min()   # dates come back as plain text


# ---------- multi-hop and multi-entity, checked explicitly ----------

# each of these walks at least two relationships in one path
MULTI_HOP = {
    'driver_season_stats': '-[:FOR_RACE]->(ra:Race)-[:IN_SEASON]->(se:Season)',
    'driver_circuit_record': '-[:FOR_RACE]->(ra:Race)-[:AT_CIRCUIT]->(c:Circuit',
    'constructor_season_stats': '-[:FOR_RACE]->(ra:Race)-[:IN_SEASON]->(se:Season)',
    'driver_qualifying': '-[:FOR_RACE]->(ra:Race)-[:IN_SEASON]->(se:Season)',
    'season_overview': '(ra)<-[:FOR_RACE]-(r:Result)-[:BY_DRIVER]->(d:Driver)',
}


def test_at_least_three_multi_hop_templates():
    assert len(MULTI_HOP) >= 3
    for name, path in MULTI_HOP.items():
        assert path in TEMPLATES[name]['cypher'], name


def test_at_least_two_intents_take_more_than_one_entity():
    entity_params = {n: [p for p in t['params'] if not p.startswith('year')] for n, t in TEMPLATES.items()}
    multi = {TEMPLATES[n]['intent'] for n, p in entity_params.items() if len(p) >= 2}
    assert {'driver_circuit_record', 'head_to_head'} <= multi


def test_multi_entity_filter_changes_the_answer():
    # the same two drivers, with and without the team entity
    base = {'driver_id': driver('alonso'), 'driver2_id': driver('raikkonen'), **ALL_YEARS}
    all_teams = retrieve('head_to_head', {**base, 'constructor_id': None})['rows']
    one_team = retrieve('head_to_head', {**base, 'constructor_id': team('Ferrari')})['rows']
    assert len(all_teams) >= len(one_team) == 1
    assert one_team[0]['constructor'] == 'Ferrari'


# ---------- empty results and missing entities ----------

EMPTY = {
    'driver_season_stats': {'driver_id': 1, 'year_from': 1960, 'year_to': 1960},   # Hamilton did not race in 1960
    'head_to_head': {'driver_id': 1, 'driver2_id': 844, 'constructor_id': None, **ALL_YEARS},   # Hamilton and Leclerc, never teammates
    'race_fastest_pit_stops': {'race_id': 1},   # 2009 race, no pit stop data before 2011
    'circuit_info': {'circuit_id': -1},   # no such circuit
    'season_overview': {'year': 2030},   # no such season
}


@pytest.mark.parametrize('name', EMPTY)
def test_empty_result_says_no_data(name):
    out = retrieve(name, EMPTY[name])
    assert out['empty'] and out['rows'] == [] and out['message'] == NO_DATA


def test_missing_entity_is_refused_before_any_query():
    with pytest.raises(ValueError, match='driver_id'):
        retrieve('driver_season_stats', {'year_from': 2020, 'year_to': 2020})


def test_only_declared_parameters_reach_neo4j():
    out = retrieve('season_overview', {'year': 2008, 'driver_id': 1, 'evil': 'MATCH (n) DETACH DELETE n'})
    assert out['params'] == {'year': 2008}


def test_trace_has_everything_the_app_shows():
    out = retrieve('race_podium', {'race_id': race('German Grand Prix', 2019)})
    assert {'template', 'intent', 'cypher', 'params', 'scope', 'rows', 'empty', 'message'} <= set(out)
    for start, start_col, rel, end, end_col in TEMPLATES['race_podium']['graph']:
        assert all(start_col in row and end_col in row for row in out['rows'])
