"""Stage 3 check: the live graph is exactly the MS2 graph, and the app can only read it.

Needs Neo4j running with the MS2 graph loaded (MS2/Create_kg.py) and MS3/.env filled in.
The expected numbers come from the counts Create_kg.py prints.
"""
import pytest
from neo4j.exceptions import ClientError

from assistant import graph

NODES = {'Driver': 861, 'Constructor': 212, 'Circuit': 77, 'Season': 75, 'Status': 139,
         'Race': 1125, 'Result': 26759, 'Qualifying': 10494, 'PitStop': 11371}

# every (start label, relationship, end label) that Create_kg.py makes, with its count
RELATIONSHIPS = {
    ('Race', 'AT_CIRCUIT', 'Circuit'): 1125,
    ('Race', 'IN_SEASON', 'Season'): 1125,
    ('Result', 'FOR_RACE', 'Race'): 26759,
    ('Result', 'BY_DRIVER', 'Driver'): 26759,
    ('Result', 'FOR_CONSTRUCTOR', 'Constructor'): 26759,
    ('Result', 'HAS_STATUS', 'Status'): 26759,
    ('Qualifying', 'FOR_RACE', 'Race'): 10494,
    ('Qualifying', 'BY_DRIVER', 'Driver'): 10494,
    ('Qualifying', 'FOR_CONSTRUCTOR', 'Constructor'): 10494,
    ('PitStop', 'FOR_RACE', 'Race'): 11371,
    ('PitStop', 'BY_DRIVER', 'Driver'): 11371,
}

KEYS = {'Driver': 'driverId', 'Constructor': 'constructorId', 'Circuit': 'circuitId', 'Season': 'year',
        'Status': 'statusId', 'Race': 'raceId', 'Result': 'resultId', 'Qualifying': 'qualifyId', 'PitStop': 'eventId'}


def test_total_counts():
    assert graph.run('MATCH (n) RETURN count(n) AS c')[0]['c'] == 51113
    assert graph.run('MATCH ()-[r]->() RETURN count(r) AS c')[0]['c'] == 163510


def test_labels_and_node_counts():
    rows = graph.run('MATCH (n) RETURN labels(n) AS labels, count(*) AS c')
    found = {tuple(r['labels']): r['c'] for r in rows}
    assert found == {(label,): count for label, count in NODES.items()}   # one label per node, no extras


def test_relationship_types_directions_and_counts():
    rows = graph.run('MATCH (a)-[r]->(b) RETURN labels(a)[0] AS start, type(r) AS rel, labels(b)[0] AS end, count(*) AS c')
    found = {(r['start'], r['rel'], r['end']): r['c'] for r in rows}
    assert found == RELATIONSHIPS


def test_uniqueness_constraints_are_there():
    rows = graph.run('SHOW CONSTRAINTS YIELD labelsOrTypes, properties, type RETURN labelsOrTypes, properties, type')
    # Neo4j 5 calls it NODE_PROPERTY_UNIQUENESS (older versions: UNIQUENESS)
    found = {(r['labelsOrTypes'][0], r['properties'][0]) for r in rows if 'UNIQUENESS' in r['type']}
    assert set(KEYS.items()) <= found


# one of each kind of write; the patterns only touch a label that does not exist,
# so even if the server let one through, no MS2 data would change
WRITES = {
    'create': 'CREATE (n:WriteProbe)',
    'merge': 'MERGE (n:WriteProbe {id: 1})',
    'set': 'MATCH (n:WriteProbe) SET n.x = 1',
    'delete': 'MATCH (n:WriteProbe) DETACH DELETE n',
    'remove': 'MATCH (n:WriteProbe) REMOVE n.x',
    'schema': 'CREATE INDEX write_probe IF NOT EXISTS FOR (n:WriteProbe) ON (n.x)',
    'procedure': "CALL db.createLabel('WriteProbe')",
}


@pytest.mark.parametrize('cypher', WRITES.values(), ids=WRITES.keys())
def test_server_refuses_every_kind_of_write(cypher):
    # graph.run opens a READ transaction, so Neo4j itself must refuse the write
    with pytest.raises(ClientError) as error:
        graph.run(cypher)
    assert error.value.code == 'Neo.ClientError.Statement.AccessMode'   # refused by the server, not a typo


def test_nothing_was_written_by_the_probes():
    # checked with a read query only; the tests never open a write transaction
    assert 'WriteProbe' not in graph.run('CALL db.labels() YIELD label RETURN collect(label) AS l')[0]['l']
    assert 'write_probe' not in [r['name'] for r in graph.run('SHOW INDEXES YIELD name RETURN name')]


def test_parameters_are_passed_not_pasted():
    # a name with a quote breaks nothing, because it goes in as a $parameter
    rows = graph.run('MATCH (d:Driver {surname: $name}) RETURN count(d) AS c', {'name': "O'Hamilton' OR 1=1"})
    assert rows[0]['c'] == 0
