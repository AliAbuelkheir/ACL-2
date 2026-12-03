"""The only way the app talks to Neo4j.

There is just one public function, run(), and it always opens a READ
transaction. Neo4j itself refuses any write inside a read transaction
(error Neo.ClientError.Statement.AccessMode), so even a wrong template
cannot change the MS2 graph.

Note: the Aura Free account the app logs in with is the instance admin.
Aura Free does not allow creating a separate reader-only user, so the
read-only guarantee comes from the READ transactions, not from the
account's permissions. See the README.
"""
from neo4j import GraphDatabase, RoutingControl
from neo4j.exceptions import DriverError, Neo4jError

from assistant import config

# what a graph outage raises: database paused or unreachable (DriverError), login refused (Neo4jError)
ERRORS = (DriverError, Neo4jError)

_driver = None


def _get_driver():
    # one driver for the whole app, created on first use
    global _driver
    if _driver is None:
        _driver = GraphDatabase.driver(config.NEO4J_URI, auth=(config.NEO4J_USERNAME, config.NEO4J_PASSWORD),
                                       notifications_min_severity='OFF')   # hide "label does not exist" notices
    return _driver


def run(cypher, params=None):
    """Run one read-only query and return the rows as a list of dicts."""
    records = _get_driver().execute_query(cypher, params or {}, routing_=RoutingControl.READ,
                                          database_=config.NEO4J_DATABASE).records
    return [dict(r) for r in records]
