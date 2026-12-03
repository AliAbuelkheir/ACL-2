# run pytest from the MS3 folder; this makes "from assistant import ..." work
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assistant import graph  # noqa: E402  (needs the path above)


def graph_fingerprint():
    """Counts and sums that change if anything in the graph is created, deleted or edited."""
    nodes = graph.run('MATCH (n) RETURN labels(n) AS labels, count(n) AS nodes, sum(size(keys(n))) AS properties ORDER BY nodes')
    rels = graph.run('MATCH (a)-[r]->(b) RETURN labels(a)[0] AS start, type(r) AS rel, labels(b)[0] AS end, count(r) AS c ORDER BY start, rel, end')
    values = graph.run('MATCH (r:Result) RETURN sum(r.points) AS points, sum(r.positionOrder) AS order, sum(r.grid) AS grid')
    schema = graph.run('SHOW INDEXES YIELD name, labelsOrTypes, properties RETURN name, labelsOrTypes, properties ORDER BY name')
    tokens = graph.run('CALL db.labels() YIELD label RETURN collect(label) AS labels')
    return nodes, rels, values, schema, tokens


@pytest.fixture(autouse=True)
def log_to_a_temporary_file(tmp_path, monkeypatch):
    # turns made by the tests must not end up in the real log (logs/turns.jsonl)
    from assistant import log
    monkeypatch.setattr(log, 'LOG_FILE', tmp_path / 'turns.jsonl')


@pytest.fixture(scope='session', autouse=True)
def graph_is_unchanged_by_the_tests():
    # snapshot before any test runs, compare after the last one
    before = graph_fingerprint()
    yield
    assert graph_fingerprint() == before, 'the graph changed during the tests'
