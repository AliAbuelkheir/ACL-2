# MS3: Graph-RAG Formula 1 assistant

A Streamlit assistant that answers Formula 1 questions from the Milestone 2 Neo4j knowledge graph and explains predictions from the saved Milestone 1 podium model. The language model only turns retrieved facts into sentences; the graph and the model supply the facts.

> Work in progress. This README grows with each build stage. Sections for the intents, the app, the prediction explainer, the evaluation and the refused questions are added as those stages are finished.

## Setup

1. **Python 3.13** with its own virtual environment (the library versions match Milestone 1):

   ```
   py -3.13 -m venv MS3/.venv
   MS3\.venv\Scripts\python.exe -m pip install -r MS3/requirements.txt
   ```

2. **Neo4j with the MS2 graph.** We use one shared Neo4j **Aura Free** instance. Load it once with `MS2/Create_kg.py` (it prints `nodes 51113 relationships 163510`). If your network inspects encrypted traffic, use the `neo4j+ssc://` scheme instead of `neo4j+s://`: it still encrypts, but accepts the self-signed certificate.

3. **Secrets.** Copy `MS3/.env.example` to `MS3/.env` and fill in the Neo4j URI, username, password and the Groq API key. `.env` is ignored by git; no key or password is ever committed.

4. **Tests** (run from the `MS3` folder, with the Aura instance running):

   ```
   .venv\Scripts\python.exe -m pytest tests/
   ```

## The MS1 model is loaded, never trained

`notebooks/00_export_ms1_model.ipynb` repeats the Milestone 1 v2 steps once and saves the logistic regression, its preprocessing (feature order, train medians, mean, std) and the decision threshold (0.268) to `models/`. It stops if the threshold or the validation/test scores differ from Milestone 1. The app only loads these files; it never calls `fit`.

## The graph schema is unchanged

The app uses the Milestone 2 graph exactly as `MS2/Create_kg.py` builds it: 9 labels, 6 relationship types, the same directions. Nothing is renamed, removed or added. `tests/test_graph.py` checks every label, every `(start)-[TYPE]->(end)` pattern and its count, and the 9 uniqueness constraints against the live database.

## Database access: read-only, and its limitation

**Limitation.** Aura Free does not allow creating database users or roles (`SHOW USERS` and `SHOW ROLES` return *Forbidden*), so we **cannot** create a separate user that has only read privileges. The app logs in with the instance's own account, and **that account can write**. The application is read-only; the account is not.

**Safeguards** that make the application read-only anyway:

| Safeguard | Where | Test |
|---|---|---|
| Every query runs in a **READ transaction**. Neo4j itself refuses any write inside one with `Neo.ClientError.Statement.AccessMode`. | `assistant/graph.py`, function `run()` | `test_run_always_asks_for_a_read_transaction` |
| The server refusal is checked for every kind of write: CREATE, MERGE, SET, DELETE, REMOVE, a schema change and a write procedure. | live database | `test_server_refuses_every_kind_of_write` (7 cases) |
| `graph.py` is the only file that imports the Neo4j driver, the driver itself is private, and `run()` is the only public function. | `assistant/` | `test_only_graph_py_imports_neo4j`, `test_run_is_the_only_public_function_of_graph`, `test_no_app_file_reaches_for_the_private_driver` |
| No application file uses anything that can open a write transaction (`RoutingControl.WRITE`, `execute_write`, `session()`, `begin_transaction`, ...). | `assistant/`, `app.py` | `test_no_app_code_can_open_a_write_transaction` |
| User text never becomes Cypher: entities are passed as `$parameters` to fixed templates, and the language model never writes Cypher. | `assistant/graph.py`, templates | `test_parameters_are_passed_not_pasted` (template tests follow in stage 4) |
| The graph is the same after the test run as before it: node and relationship counts, property counts, sums of result values, indexes and labels. The tests themselves only ever read. | `tests/conftest.py` | runs around the whole test session |

**What this does not protect against:** anyone with the `.env` credentials can still write with their own tools (Neo4j Browser, a script). Keeping `.env` private is what protects the graph from that. On a Neo4j setup that supports user management (for example a local Enterprise instance), the next step would be a user with only the built-in `reader` role. We chose to keep the one shared cloud graph instead of asking every team member to run a local database.
