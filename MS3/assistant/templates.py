"""Parameterised Cypher templates for the 10 graph question types (intents).

Rules (MS3 section 2):
- the language model never writes Cypher; only these fixed strings run
- user text never goes into the string, only into $parameters
- only MS2 labels, relationships, directions and properties are used
- every template returns named columns and ends with LIMIT or an aggregation
- nothing here writes (and graph.run() would refuse it anyway)

MS2 schema (MS2/Create_kg.py):
  (Race)-[:AT_CIRCUIT]->(Circuit)          (Race)-[:IN_SEASON]->(Season)
  (Result)-[:FOR_RACE]->(Race)             (Result)-[:BY_DRIVER]->(Driver)
  (Result)-[:FOR_CONSTRUCTOR]->(Constructor)    (Result)-[:HAS_STATUS]->(Status)
  (Qualifying)-[:FOR_RACE | BY_DRIVER | FOR_CONSTRUCTOR]->(...)
  (PitStop)-[:FOR_RACE | BY_DRIVER]->(...)

Each template has:
  intent  - the question type it answers
  params  - the $parameters it needs (filled from the extracted entities)
  scope   - what the numbers cover; the LLM must state it in the answer
  graph   - only for results that are nodes and edges: which returned columns
            are the nodes of each edge, so the app can draw the subgraph
  cypher  - the query
"""

# the 10 graph intents, in the order of the MS3 table
INTENTS = [
    'driver_season_stats', 'driver_circuit_record', 'constructor_reliability', 'head_to_head',
    'constructor_season_stats', 'race_result', 'circuit_info', 'qualifying', 'pit_stops', 'season_overview',
]

# a classified finish, same rule as MS2 query 2
CLASSIFIED = "(s.status = 'Finished' OR s.status STARTS WITH '+')"

TEMPLATES = {
    # 1. driver performance: points, wins and podiums in a season, a range of seasons or a whole career
    'driver_season_stats': {
        'intent': 'driver_season_stats',
        'params': ['driver_id', 'year_from', 'year_to'],
        'scope': 'Grand Prix results only; sprint races are not in the graph. A podium is a finishing position of 1 to 3.',
        'cypher': '''
MATCH (d:Driver {driverId: $driver_id})<-[:BY_DRIVER]-(r:Result)-[:FOR_RACE]->(ra:Race)-[:IN_SEASON]->(se:Season)
WHERE se.year >= $year_from AND se.year <= $year_to
RETURN d.forename + ' ' + d.surname AS driver,
       min(se.year) AS first_season,
       max(se.year) AS last_season,
       count(r) AS races,
       sum(r.points) AS points,
       sum(CASE WHEN r.position = 1 THEN 1 ELSE 0 END) AS wins,
       sum(CASE WHEN r.position <= 3 THEN 1 ELSE 0 END) AS podiums
''',
    },

    # 2. driver performance at one circuit
    'driver_circuit_record': {
        'intent': 'driver_circuit_record',
        'params': ['driver_id', 'circuit_id', 'year_from', 'year_to'],
        'scope': 'Grand Prix starts at this circuit in the given seasons. Average finish uses the final classification order (positionOrder).',
        'cypher': '''
MATCH (d:Driver {driverId: $driver_id})<-[:BY_DRIVER]-(r:Result)-[:FOR_RACE]->(ra:Race)-[:AT_CIRCUIT]->(c:Circuit {circuitId: $circuit_id})
WHERE ra.year >= $year_from AND ra.year <= $year_to
RETURN d.forename + ' ' + d.surname AS driver,
       c.circuit_name AS circuit,
       min(ra.year) AS first_season,
       max(ra.year) AS last_season,
       count(r) AS starts,
       sum(CASE WHEN r.position = 1 THEN 1 ELSE 0 END) AS wins,
       sum(CASE WHEN r.position <= 3 THEN 1 ELSE 0 END) AS podiums,
       round(avg(r.positionOrder), 2) AS average_finish,
       min(r.position) AS best_finish
''',
    },

    # 3. constructor reliability over a period
    'constructor_reliability': {
        'intent': 'constructor_reliability',
        'params': ['constructor_id', 'year_from', 'year_to'],
        'scope': "Reliability is the share of the team's entries that were classified ('Finished' or '+N Laps'), the same rule as MS2 query 2.",
        'cypher': '''
MATCH (c:Constructor {constructorId: $constructor_id})<-[:FOR_CONSTRUCTOR]-(r:Result)-[:FOR_RACE]->(ra:Race)
MATCH (r)-[:HAS_STATUS]->(s:Status)
WHERE ra.year >= $year_from AND ra.year <= $year_to
WITH c, min(ra.year) AS first_season, max(ra.year) AS last_season, count(r) AS entries,
     sum(CASE WHEN ''' + CLASSIFIED + ''' THEN 1 ELSE 0 END) AS classified
RETURN c.constructor_name AS constructor,
       first_season,
       last_season,
       entries,
       classified,
       round(toFloat(classified) / entries, 3) AS reliability,
       round(100.0 * classified / entries, 1) AS reliability_percent
''',
    },

    # 4. head to head: two drivers in the races where they drove for the same team
    'head_to_head': {
        'intent': 'head_to_head',
        'params': ['driver_id', 'driver2_id', 'constructor_id', 'year_from', 'year_to'],
        'scope': 'Only races where both drivers drove for the same team. Ahead means a better final classification order.',
        'cypher': '''
MATCH (a:Driver {driverId: $driver_id})<-[:BY_DRIVER]-(res_a:Result)-[:FOR_RACE]->(ra:Race)
MATCH (ra)<-[:FOR_RACE]-(res_b:Result)-[:BY_DRIVER]->(b:Driver {driverId: $driver2_id})
MATCH (res_a)-[:FOR_CONSTRUCTOR]->(c:Constructor)<-[:FOR_CONSTRUCTOR]-(res_b)
WHERE ($constructor_id IS NULL OR c.constructorId = $constructor_id)
  AND ra.year >= $year_from AND ra.year <= $year_to
RETURN a.forename + ' ' + a.surname AS driver_a,
       b.forename + ' ' + b.surname AS driver_b,
       c.constructor_name AS constructor,
       count(ra) AS shared_races,
       sum(CASE WHEN res_a.positionOrder < res_b.positionOrder THEN 1 ELSE 0 END) AS driver_a_ahead,
       sum(CASE WHEN res_b.positionOrder < res_a.positionOrder THEN 1 ELSE 0 END) AS driver_b_ahead
ORDER BY shared_races DESC
LIMIT 5
''',
    },

    # 5. constructor performance: points, wins and podiums
    'constructor_season_stats': {
        'intent': 'constructor_season_stats',
        'params': ['constructor_id', 'year_from', 'year_to'],
        'scope': "Grand Prix results of all the team's cars; sprint races are not in the graph.",
        'cypher': '''
MATCH (c:Constructor {constructorId: $constructor_id})<-[:FOR_CONSTRUCTOR]-(r:Result)-[:FOR_RACE]->(ra:Race)-[:IN_SEASON]->(se:Season)
WHERE se.year >= $year_from AND se.year <= $year_to
RETURN c.constructor_name AS constructor,
       min(se.year) AS first_season,
       max(se.year) AS last_season,
       count(DISTINCT ra) AS races,
       count(r) AS entries,
       sum(r.points) AS points,
       sum(CASE WHEN r.position = 1 THEN 1 ELSE 0 END) AS wins,
       sum(CASE WHEN r.position <= 3 THEN 1 ELSE 0 END) AS podiums
''',
    },

    # 6. race facts: winner and podium of one race
    'race_podium': {
        'intent': 'race_result',
        'params': ['race_id'],
        'scope': 'The final classification of this one race, top 3.',
        'graph': [('Result', 'result_id', 'FOR_RACE', 'Race', 'race'),
                  ('Result', 'result_id', 'BY_DRIVER', 'Driver', 'driver'),
                  ('Result', 'result_id', 'FOR_CONSTRUCTOR', 'Constructor', 'constructor')],
        'cypher': '''
MATCH (ra:Race {raceId: $race_id})<-[:FOR_RACE]-(r:Result)-[:BY_DRIVER]->(d:Driver)
MATCH (r)-[:FOR_CONSTRUCTOR]->(c:Constructor)
WHERE r.position <= 3
RETURN ra.name + ' ' + toString(ra.year) AS race,
       r.resultId AS result_id,
       r.position AS position,
       d.forename + ' ' + d.surname AS driver,
       c.constructor_name AS constructor,
       r.grid AS grid,
       r.points AS points
ORDER BY position
LIMIT 3
''',
    },

    # 7. circuit facts: where it is and the races held there
    'circuit_info': {
        'intent': 'circuit_info',
        'params': ['circuit_id'],
        'scope': 'All Grand Prix races in the graph (1950-2024) held at this circuit.',
        'cypher': '''
MATCH (c:Circuit {circuitId: $circuit_id})
OPTIONAL MATCH (ra:Race)-[:AT_CIRCUIT]->(c)
RETURN c.circuit_name AS circuit,
       c.circuit_loc AS location,
       c.circuit_country AS country,
       count(ra) AS races_held,
       min(ra.year) AS first_year,
       max(ra.year) AS last_year,
       collect(DISTINCT ra.name)[0..5] AS race_names
''',
    },

    # 8a. qualifying: a driver's poles and Q3 appearances
    'driver_qualifying': {
        'intent': 'qualifying',
        'params': ['driver_id', 'year_from', 'year_to'],
        'scope': 'Pole means qualifying position 1. Qualifying data is complete from 2003 and missing or patchy before; Q3 exists from 2006.',
        'cypher': '''
MATCH (d:Driver {driverId: $driver_id})<-[:BY_DRIVER]-(q:Qualifying)-[:FOR_RACE]->(ra:Race)-[:IN_SEASON]->(se:Season)
WHERE se.year >= $year_from AND se.year <= $year_to
RETURN d.forename + ' ' + d.surname AS driver,
       count(q) AS qualifying_sessions,
       sum(CASE WHEN q.position = 1 THEN 1 ELSE 0 END) AS poles,
       sum(CASE WHEN q.q3 IS NOT NULL THEN 1 ELSE 0 END) AS q3_appearances
''',
    },

    # 8b. qualifying and grid: places gained from the grid in one race
    'race_grid_gains': {
        'intent': 'qualifying',
        'params': ['race_id'],
        'scope': 'Places gained = grid position minus final classification order. Pit-lane starts (grid 0) are left out.',
        'graph': [('Result', 'result_id', 'FOR_RACE', 'Race', 'race'),
                  ('Result', 'result_id', 'BY_DRIVER', 'Driver', 'driver')],
        'cypher': '''
MATCH (ra:Race {raceId: $race_id})<-[:FOR_RACE]-(r:Result)-[:BY_DRIVER]->(d:Driver)
WHERE r.grid > 0
RETURN ra.name + ' ' + toString(ra.year) AS race,
       r.resultId AS result_id,
       d.forename + ' ' + d.surname AS driver,
       r.grid AS grid,
       r.positionOrder AS finish,
       r.grid - r.positionOrder AS places_gained
ORDER BY places_gained DESC
LIMIT 5
''',
    },

    # 9a. pit stops: the fastest stops of one race
    'race_fastest_pit_stops': {
        'intent': 'pit_stops',
        'params': ['race_id'],
        'scope': 'Pit stop data exists from 2011. The time is the pit-lane time in seconds, not the stationary time.',
        'graph': [('PitStop', 'stop_id', 'FOR_RACE', 'Race', 'race'),
                  ('PitStop', 'stop_id', 'BY_DRIVER', 'Driver', 'driver')],
        'cypher': '''
MATCH (ra:Race {raceId: $race_id})<-[:FOR_RACE]-(p:PitStop)-[:BY_DRIVER]->(d:Driver)
RETURN ra.name + ' ' + toString(ra.year) AS race,
       p.eventId AS stop_id,
       d.forename + ' ' + d.surname AS driver,
       p.lap AS lap,
       p.stop AS stop_number,
       round(p.milliseconds / 1000.0, 3) AS seconds
ORDER BY p.milliseconds
LIMIT 5
''',
    },

    # 9b. pit stops: how many stops the drivers made in one race
    'race_pit_stop_summary': {
        'intent': 'pit_stops',
        'params': ['race_id'],
        'scope': 'Pit stop data exists from 2011. Only drivers with at least one recorded stop are counted.',
        'cypher': '''
MATCH (ra:Race {raceId: $race_id})<-[:FOR_RACE]-(p:PitStop)-[:BY_DRIVER]->(d:Driver)
WITH ra, d, count(p) AS stops
RETURN ra.name + ' ' + toString(ra.year) AS race,
       count(d) AS drivers_with_stops,
       sum(stops) AS total_stops,
       round(avg(stops), 2) AS average_stops_per_driver,
       max(stops) AS most_stops
''',
    },

    # ---------- for the podium-prediction view (not one of the 10 question intents) ----------

    # facts for the explanation: only races strictly BEFORE the predicted race
    'driver_circuit_before': {
        'intent': 'podium_prediction',
        'params': ['driver_id', 'circuit_id', 'before_date'],
        'scope': 'Only races at this circuit strictly before the predicted race.',
        'cypher': '''
MATCH (d:Driver {driverId: $driver_id})<-[:BY_DRIVER]-(r:Result)-[:FOR_RACE]->(ra:Race)-[:AT_CIRCUIT]->(c:Circuit {circuitId: $circuit_id})
WHERE ra.date < date($before_date)
RETURN d.forename + ' ' + d.surname AS driver,
       c.circuit_name AS circuit,
       count(r) AS starts_before,
       sum(CASE WHEN r.position <= 3 THEN 1 ELSE 0 END) AS podiums_before,
       sum(CASE WHEN r.position = 1 THEN 1 ELSE 0 END) AS wins_before
''',
    },
    'constructor_reliability_before': {
        'intent': 'podium_prediction',
        'params': ['constructor_id', 'before_date'],
        'scope': "The team's entries in the 3 years strictly before the predicted race.",
        'cypher': '''
MATCH (c:Constructor {constructorId: $constructor_id})<-[:FOR_CONSTRUCTOR]-(r:Result)-[:FOR_RACE]->(ra:Race)
MATCH (r)-[:HAS_STATUS]->(s:Status)
WHERE ra.date < date($before_date) AND ra.date >= date($before_date) - duration({years: 3})
WITH c, count(r) AS entries, sum(CASE WHEN ''' + CLASSIFIED + ''' THEN 1 ELSE 0 END) AS classified
RETURN c.constructor_name AS constructor,
       entries,
       classified,
       round(100.0 * classified / entries, 1) AS reliability_percent
''',
    },
    # the real finish, shown in the app next to the prediction; it never goes into the model or the prompt
    'actual_result': {
        'intent': 'podium_prediction',
        'params': ['driver_id', 'race_id'],
        'scope': 'The real result of this race, shown only after the prediction.',
        'cypher': '''
MATCH (ra:Race {raceId: $race_id})<-[:FOR_RACE]-(r:Result)-[:BY_DRIVER]->(d:Driver {driverId: $driver_id})
MATCH (r)-[:HAS_STATUS]->(s:Status)
RETURN d.forename + ' ' + d.surname AS driver,
       ra.name + ' ' + toString(ra.year) AS race,
       r.positionOrder AS finish_order,
       r.position AS position,
       s.status AS status
LIMIT 1
''',
    },

    # 10. season overview: races, drivers and teams in one season
    'season_overview': {
        'intent': 'season_overview',
        'params': ['year'],
        'scope': 'Drivers and teams counted from race result entries of that season.',
        'cypher': '''
MATCH (se:Season {year: $year})<-[:IN_SEASON]-(ra:Race)
OPTIONAL MATCH (ra)<-[:FOR_RACE]-(r:Result)-[:BY_DRIVER]->(d:Driver)
OPTIONAL MATCH (r)-[:FOR_CONSTRUCTOR]->(c:Constructor)
RETURN se.year AS season,
       count(DISTINCT ra) AS races,
       count(DISTINCT d) AS drivers,
       count(DISTINCT c) AS constructors,
       min(ra.date) AS first_race_date,
       max(ra.date) AS last_race_date
''',
    },
}
