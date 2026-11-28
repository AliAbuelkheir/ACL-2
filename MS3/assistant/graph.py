"""The only way the app talks to Neo4j.

There is just one function, run(), and it always opens a READ transaction.
The server itself refuses any write inside a read transaction, so even a
wrong template cannot change the MS2 graph.
"""
from neo4j import GraphDatabase, RoutingControl

from assistant import config

_driver = None


def get_driver():
    # one driver for the whole app, created on first use
    global _driver
    if _driver is None:
        _driver = GraphDatabase.driver(config.NEO4J_URI, auth=(config.NEO4J_USERNAME, config.NEO4J_PASSWORD))
    return _driver


def run(cypher, params=None):
    """Run one read-only query and return the rows as a list of dicts."""
    records = get_driver().execute_query(cypher, params or {}, routing_=RoutingControl.READ,
                                         database_=config.NEO4J_DATABASE).records
    return [dict(r) for r in records]
