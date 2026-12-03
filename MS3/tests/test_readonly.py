"""Stage 3 check: no application code path can open a WRITE transaction.

1. graph.run() always asks for a READ transaction (checked by recording the call).
2. graph.py is the only app file that imports neo4j, and no app file uses
   anything that could open a write transaction.
"""
import re
from pathlib import Path

from neo4j import RoutingControl

from assistant import graph

MS3 = Path(__file__).resolve().parents[1]

# all application code: the assistant package and the Streamlit app (once it exists)
APP_FILES = sorted(MS3.glob('assistant/*.py')) + sorted(MS3.glob('app.py'))

# driver calls that can open a write transaction or a session we do not control
WRITE_PATHS = [r'RoutingControl\.WRITE', r'execute_write', r'write_transaction', r'WRITE_ACCESS',
               r'\.session\(', r'begin_transaction', r'\.run\(\s*["\']\s*(CREATE|MERGE|DELETE|SET|REMOVE|DROP)']


class FakeDriver:
    # stands in for the real driver and remembers how it was called
    def __init__(self):
        self.calls = []

    def execute_query(self, cypher, params, **kwargs):
        self.calls.append(kwargs)
        return type('Result', (), {'records': []})()


def test_run_always_asks_for_a_read_transaction(monkeypatch):
    fake = FakeDriver()
    monkeypatch.setattr(graph, '_get_driver', lambda: fake)

    graph.run('MATCH (n) RETURN n LIMIT 1')
    graph.run('MATCH (d:Driver {driverId: $id}) RETURN d', {'id': 1})

    assert [c['routing_'] for c in fake.calls] == [RoutingControl.READ, RoutingControl.READ]


def test_only_graph_py_imports_neo4j():
    importers = [f.name for f in APP_FILES if re.search(r'^\s*(import|from)\s+neo4j', f.read_text(encoding='utf-8'), re.M)]
    assert importers == ['graph.py']


def test_no_app_code_can_open_a_write_transaction():
    found = []
    for f in APP_FILES:
        text = f.read_text(encoding='utf-8')
        found += [(f.name, p) for p in WRITE_PATHS if re.search(p, text)]
    assert found == []


def test_run_is_the_only_public_function_of_graph():
    # the raw driver stays private, so other modules can only go through run()
    public = [name for name in dir(graph) if callable(getattr(graph, name)) and not name.startswith('_')
              and getattr(getattr(graph, name), '__module__', '') == 'assistant.graph']
    assert public == ['run']


def test_no_app_file_reaches_for_the_private_driver():
    users = [f.name for f in APP_FILES if f.name != 'graph.py' and '_get_driver' in f.read_text(encoding='utf-8')]
    assert users == []
