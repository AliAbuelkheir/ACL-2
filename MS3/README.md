# MS3: Graph-RAG Formula 1 assistant

A Streamlit assistant that answers Formula 1 questions from the Milestone 2 Neo4j knowledge graph and explains predictions from the saved Milestone 1 podium model. The language model only turns retrieved facts into sentences; the graph and the model supply the facts.

**Contents:**
- [Architecture](#architecture)
- [Setup](#setup)
- [The app](#the-app)
- [Supported questions](#supported-questions-intents-and-retrieval)
- [Refused and limited questions](#refused-and-limited-questions)
- [Language models and safeguards](#language-models-and-hallucination-safeguards)
- [Podium prediction](#podium-prediction-and-its-explanation)
- [Evaluation](#evaluation-how-to-run-it-and-the-results)
- [Limitations](#limitations-and-future-work)
- [The MS1 model](#the-ms1-model-is-loaded-never-trained)
- [The graph schema](#the-graph-schema-is-unchanged)
- [Database access](#database-access-read-only-and-its-limitation)

## Architecture

Questions and predictions share **one** knowledge graph. There is no vector database and no document chunking. Retrieval is a choice among fixed, parameterised Cypher templates. The language model never writes Cypher; it only writes the final sentences.

```mermaid
flowchart TD
    Q([User question in the chat view]) --> PEND
    M([Manual entry in the prediction view]) --> PF

    subgraph PRE[1. Preprocessing - pipeline.py, intent_rules.py, entities.py, session.py, limits.py]
        PEND{Answer to a pending<br/>clarifying question?}
        IC[Intent classifier<br/>rule-based, deployed]
        LIM1[Topic check<br/>titles, standings, 'last year',<br/>two questions in one message]
        FU[Follow-up handling<br/>keep or switch the intent]
        EE[Entity extraction<br/>drivers, teams, circuits, races, seasons<br/>names loaded from the graph]
        SC[Session cache and disambiguation<br/>replace only the named slot,<br/>ask when a name fits several]
        LIM2[Template check<br/>can it use everything the user named?]
    end

    subgraph RET[2. Graph retrieval - templates.py, retrieval.py, graph.py]
        TPL[Parameterised Cypher template<br/>12 templates for 10 intents]
        RUN[READ transaction<br/>entities as parameters, never user text]
        KG[(Neo4j knowledge graph<br/>MS2 schema, unchanged)]
        ROWS[Retrieved rows<br/>named columns, LIMIT or aggregation]
    end

    subgraph LLM_LAYER[3. Language model - llm.py, grounding.py, caveats.py]
        PROMPT[Prompt: persona, context, task<br/>question, intent, entities, rows]
        GEN[Two chosen Groq models<br/>same prompt, same rows]
        FV{Faithfulness check<br/>numbers or names<br/>not in the rows?}
        RETRY[One retry naming<br/>the unsupported content]
        FB[Fallback: the rows read out<br/>also after 'API connection error']
        CAV[Data caveats added by code]
    end

    SHORT[Reply without a model<br/>clarifying question, refusal,<br/>limitation, 'no data']

    subgraph PRED[4. Prediction path - predictor.py, explain.py]
        PF[Pre-race features<br/>MS1 modeling table, defaults in gray]
        VAL[Validation of the 23 inputs]
        M1[Saved MS1 logistic regression<br/>and preprocessing, never refit]
        PROB[Probability and class<br/>MS1 threshold 0.2677]
        XAI[SHAP and LIME<br/>computed live, MS1 setup]
        FACTS[Graph facts strictly<br/>before the race]
        EXP[Explanation by a language model<br/>causal and invented-content checks,<br/>retry, then plain fallback]
    end

    subgraph UI[5. Streamlit interface - app.py]
        CHAT[Chat view<br/>two answers side by side, entity cache,<br/>retrieval trace and subgraph]
        PVIEW[Prediction view<br/>probability, class, actual result,<br/>SHAP and LIME charts, explanation]
    end

    LOG[(Turn log<br/>logs/turns.jsonl)]

    PEND -- no --> IC --> LIM1 --> FU --> EE --> SC
    PEND -- yes --> SC
    SC --> LIM2 --> TPL --> RUN --> KG --> ROWS
    ROWS --> PROMPT --> GEN --> FV
    FV -- yes --> RETRY
    RETRY -- still unsupported --> FB
    RETRY -- grounded now --> CAV
    FV -- no --> CAV
    FB --> CAV --> CHAT
    ROWS -. trace .-> CHAT

    LIM1 -. not answerable .-> SHORT
    SC -. missing, ambiguous or out of scope .-> SHORT
    LIM2 -. not answerable .-> SHORT
    ROWS -. no rows .-> SHORT
    SHORT --> CHAT

    SC -- podium_prediction --> PF
    PF --> VAL --> M1 --> PROB --> XAI --> EXP
    VAL --> FACTS -- read-only templates --> KG
    FACTS --> EXP
    EXP --> PVIEW
    CHAT --> LOG
```

**One question, step by step.** Take "How many podiums did Leclerc get in 2022?":

1. The rule-based classifier picks `driver_season_stats`.
2. The extractor finds Charles Leclerc and the season 2022. The session cache stores them and shows them in the sidebar.
3. The `driver_season_stats` template runs with `{driver_id: 844, year_from: 2022, year_to: 2022}` in a read-only transaction.
4. The row (`podiums: 11`, …) and the same prompt go to the two chosen models.
5. Each answer is checked against the row before it is shown.
6. The trace shows every step.

A follow-up such as "And in 2021?" keeps Leclerc and replaces only the season.

## Setup

1. **Python 3.13** with its own virtual environment (the library versions match Milestone 1; every dependency is pinned in `requirements.txt`):

   ```
   py -3.13 -m venv MS3/.venv
   MS3\.venv\Scripts\python.exe -m pip install -r MS3/requirements.txt
   ```

2. **Neo4j with the MS2 graph.** We use one shared Neo4j **Aura Free** instance. Load it once with `MS2/Create_kg.py` (it prints `nodes 51113 relationships 163510`). If your network inspects encrypted traffic, use the `neo4j+ssc://` scheme instead of `neo4j+s://`: it still encrypts, but accepts the self-signed certificate. An Aura Free instance pauses after a few days without use: resume it in the Aura console before running the app.

3. **Secrets.** Copy `MS3/.env.example` to `MS3/.env` and fill in the values below. `.env` is ignored by git; no key or password is ever committed.

   | Variable | Meaning |
   |---|---|
   | `NEO4J_URI` | Aura connection URI, e.g. `neo4j+s://<id>.databases.neo4j.io` |
   | `NEO4J_USERNAME` | Aura user |
   | `NEO4J_PASSWORD` | Aura password |
   | `NEO4J_DATABASE` | optional; empty = the server's default database |
   | `GROQ_API_KEY` | key for the Groq API (free tier is enough) |

4. **Run the app** (from the `MS3` folder, with the Aura instance running):

   ```
   .venv\Scripts\streamlit.exe run app.py
   ```

   It opens on the **Chat assistant**; the sidebar switches to **Podium prediction**.

5. **Tests** (run from the `MS3` folder, with the Aura instance running):

   ```
   .venv\Scripts\python.exe -m pytest tests/
   ```

   `tests/test_app.py` drives the real Streamlit app with Streamlit's `AppTest`. The language model is replaced by a fake there; the live model tests are in `test_llm_live.py` and `test_explain.py`, and they use a few Groq calls.

## The app

**Chat assistant.** Ask a question in plain English. The answer comes from the knowledge graph and is written by two language models side by side. You choose them in the sidebar, and both get exactly the same rows and prompt. Each answer panel shows the model id, the time taken and the tokens used.

"How this answer was found" opens the retrieval trace:
- the question type and the entities
- the Cypher template and its parameters
- the raw rows
- the prompt
- for race podiums, grid gains and fastest pit stops, the subgraph: drawing, node table, edge table and relationship statements

The sidebar shows what the assistant remembers, so follow-ups like "And in 2020?" or "What about Norris?" work. Ambiguous names get a clarifying question with one button per option; typing the answer works too. Questions the graph cannot answer are refused without a trace.

**Podium prediction.** You open it in one of two ways:
- by asking in the chat, e.g. "Predict Norris at the 2024 Miami Grand Prix" (the fields are filled in)
- from the sidebar, for manual entry

The 23 inputs are grouped in five tabs. Each field shows its unit, its valid range and where its value came from:
- MS1 pre-race data
- entered by you
- calculated from your input
- a gray default (the training median)

Invalid values are refused with a message, and the tab with the problem is marked.

The result shows:
- the podium probability and the class at the MS1 threshold (0.2677), both labelled as model predictions
- the actual result when the race is known, in its own card; the model never uses it
- the SHAP and LIME charts, with how to read them
- a plain-language explanation

**Failures.**
- If the language model cannot be reached, the app shows "API connection error" and the facts read straight from the graph, or the explanation built from the numbers.
- If the knowledge graph cannot be reached, it says so in plain words. Asking again retries; no Python error is ever shown.

### Usability review (developer heuristic evaluation)

The developers reviewed the interface against Nielsen's 10 usability heuristics. They used screenshots of the running app (`docs/screenshots/`) and seven representative tasks:
- asking a first question
- a follow-up
- comparing two models
- inspecting the trace
- requesting a prediction
- correcting an invalid input
- reading the SHAP/LIME explanation

**This was a heuristic evaluation by the developers, not user testing: no outside users took part.**

It found 13 problems (1 critical, 8 major, 3 minor, 1 cosmetic), and all were fixed. For example:
- a new manual prediction showed the previous driver's values
- irrelevant data notes appeared on answers
- LIME showed internal variable names
- an edited field still looked like a default until the next submit

A second review in the final stage fixed five more presentation issues (screenshots 12-16):
- the red focus outline of the chat box looked like an error
- the sidebar text was small and pale
- the chart text was too small
- the "?" help gave units but no plain examples
- the actual result looked like part of the prediction

Remaining minor limitations:

- In the subgraph drawing, labels of nodes that sit close together can overlap; the node and edge tables below it give the exact content.
- The prediction explanation takes about 10 seconds (a spinner is shown), because the model writes a longer text.
- The layout was checked at desktop width only.

## Supported questions: intents and retrieval

Twelve intent labels: the 10 graph question types below, plus `out_of_scope` and `podium_prediction`. Each graph intent maps to one or two parameterised Cypher templates (`assistant/templates.py`). Every template:
- uses only MS2 labels, relationships and directions
- returns named columns
- ends with `LIMIT` or an aggregation
- receives the entities as `$parameters`

Seasons are optional everywhere. Without them the figures cover 1950-2024, and the answer says so.

| Intent | Template(s) | Entities | Example (checked against the live graph) |
|---|---|---|---|
| `driver_season_stats` | `driver_season_stats` | driver, seasons | "How many podiums did Leclerc get in 2022?" → 11 |
| `driver_circuit_record` | `driver_circuit_record` | driver, circuit, seasons | "How many wins did Lewis Hamilton have at Silverstone before 2020?" → 6 |
| `constructor_reliability` | `constructor_reliability` | team, seasons | "How reliable was Williams between 2014 and 2021?" → 83.1% |
| `head_to_head` | `head_to_head` | two drivers, team (optional), seasons | "Who finished ahead more often, Norris or Ricciardo at McLaren?" → 32 to 12 |
| `constructor_season_stats` | `constructor_season_stats` | team, seasons | "How many points did Ferrari score in 2023 and 2024?" → 958 |
| `race_result` | `race_podium` | race (Grand Prix + year, or circuit + year) | "Who won the 2019 German Grand Prix?" → Max Verstappen |
| `circuit_info` | `circuit_info` | circuit (name or city) | "Where is the Suzuka circuit?" → Suzuka, Japan |
| `qualifying` | `driver_qualifying`, `race_grid_gains` | driver + seasons, or race | "Which driver gained the most places from the grid at Monza in 2021?" → Bottas, +16 |
| `pit_stops` | `race_fastest_pit_stops`, `race_pit_stop_summary` | race | "What was the fastest pit stop at the 2023 Qatar Grand Prix?" → Piastri, 27.489 s pit-lane time |
| `season_overview` | `season_overview` | season | "How many drivers raced in the 2021 season?" → 21 |
| `out_of_scope` | none | none | "Who is the best footballer in the world?" → refusal |
| `podium_prediction` | MS1 model + `driver_circuit_before`, `constructor_reliability_before` | driver, race | "Predict Norris at the 2024 Miami Grand Prix" → prediction view |

**Intent classification.** Two classifiers were built and compared on the same 12 labels (`notebooks/01_intent_eval.ipynb`):
- **Rule-based** (`intent_rules.py`, deployed): keywords and paraphrase patterns, checked in a fixed order.
- **Embedding similarity** (`intent_embed.py`): all-MiniLM-L6-v2 with entity masking, a minimum score of 0.70 and a margin of 0.06. Below either, it asks the user to rephrase. Out of scope is never decided by similarity alone.

A follow-up that names no new intent keeps the cached one ("And in 2021?"). A follow-up that asks for another statistic or names another kind of entity switches to the matching intent and keeps the cached names and seasons:
- "and his poles?" → qualifying
- "What about Ferrari?" after a driver question → team statistics

**Entity extraction** (`entities.py`). The names come from the graph itself:
- driver full names, surnames and a few nicknames ("checo", "schumi", "ham")
- constructor names and compact aliases ("redbull", "mercedes amg")
- circuit names and cities
- Grand Prix names with a year
- seasons and ranges ("2014 to 2021", "before 2020")

A name that fits several drivers ("Schumacher", "Hamilton") is asked about instead of guessed, unless the season decides it. A missing entity is asked for. The session cache (`session.py`):
- replaces only the slot a follow-up names
- keeps everything when a question is refused
- lets a new question keep only what it points back to ("he", "that season")

## Refused and limited questions

The assistant never answers a different question from the one asked. Three kinds of question are not answered from the graph:

1. **Out of scope**, with the reply "I don't have the knowledge to answer that…" and no retrieval trace. This covers questions outside Formula 1 (football, recipes, …) and Formula 1 topics the graph has no data for:
   - salaries, money and tickets
   - weather and tyres
   - fastest laps and lap records
   - crashes, sponsors and private life
2. **Limited, explained instead of answered** (`assistant/limits.py`). The reply says what can be given instead, and no model is asked:
   - **Championship titles and standings**: the graph has no standings.
   - **Relative dates** ("last year", "next season"): the user is asked to name the season.
   - **Something named that the template cannot use**, e.g. "How many races did Vettel win *at Ferrari*?" (driver statistics cannot be limited to one team), "Red Bull's wins *at Monaco*", "who was on pole *at Monza*".
   - **A statistic the template does not return**, e.g. the points of two drivers from a head-to-head, which only counts who finished ahead.
3. **Two questions in one message**: the first is answered, and a note asks the user to send the second separately.

Questions without an intent ("tell me about Lewis Hamilton", "How old is Alonso?") get "please rephrase" with examples. An empty result says that the knowledge graph has no data for that question. No model is asked to fill the gap.

## Language models and hallucination safeguards

Four Groq models of three families and four sizes were compared on the same prompts and the same retrieved rows:
- `openai/gpt-oss-120b` (OpenAI, 120B)
- `qwen/qwen3.8-27b` (Alibaba, 27B)
- `openai/gpt-oss-20b` (OpenAI, 20B)
- `allam-2-7b` (SDAIA, 7B)

The chat lets the user pick any two; the defaults are gpt-oss-120b and Qwen3.8-27B.

The grounded-answer prompt (`assistant/llm.py`) has three parts:
- **Persona**: PitWall, a Formula 1 statistics assistant.
- **Context**: the question, the intent, the entities, the rows, and the scope of the figures.
- **Task**: use only the context, quote numbers exactly, state the scope, say when the context is insufficient, add no count or name that is not in the context.

A few-shot variant adds worked examples. Few-shot was evaluated but not used in the app.

**Safeguards, in order:**
1. A model is asked only when the template returned rows.
2. **Faithfulness check** (`grounding.py`): numbers and driver/team/circuit names in the answer that are not in the rows trigger one retry, which names them. If they remain, the rows are shown read out as plain text instead.
3. **Data caveats** are added by code from the seasons the rows cover, for example that sprint points are missing or that pit-stop time is pit-lane time.
4. API failure: "API connection error" plus the plain reading of the rows.
5. **Turn log**: every turn is written to `logs/turns.jsonl` (ignored by git), with these fields:
   - the kind (answer, refusal, clarification, limitation, no data, prediction, database error)
   - the message, intent and entities
   - the template, Cypher, parameters and rows
   - the prompt and the answer
   - the model, the latency and the tokens

   No credentials are logged.

## Podium prediction and its explanation

**How the pre-race features are computed.** The 23 features are the ones the MS1 model was trained on (`assistant/predictor.py`). MS1 computed them from the MS1 CSVs with its leakage rules: only information known before the race, such as the starting grid, qualifying gap, recent form, standings before the race, and earlier results at the circuit. MS1 saved them in `MS1/data/processed/modeling_table.csv`. The app does **not** recompute them, and does not extend the graph for them.
- **From the chat**: the driver and race are extracted from the message, and that row of the modeling table fills the form. A starting position in the message ("starting third", "from pole") replaces the grid value; the front-row flag and the relative grid are then recomputed from it.
- **Unknown values** (a race not in the data, e.g. 2025, or manual entry) start at the training median and are shown in gray. Several defaults trigger a warning.
- **Valid ranges** are the smallest and largest values in the MS1 data; shares and yes/no fields are fixed to 0-1.

**Prediction.** The saved logistic regression and its preprocessing (feature order, medians, mean, standard deviation) are loaded from `models/`; nothing is refit. The class uses the exact MS1 threshold, 0.2677368456.

**Explanation.** Both explanations are computed live for the scored row, with the MS1 setup:
- **SHAP**: `LinearExplainer` with the MS1 training rows as background (SHAP samples 100 of them); contributions are in log-odds.
- **LIME**: `LimeTabularExplainer`, `random_state=42`; its conditions are in standardized units.

The explanation prompt gets:
- the feature values
- the three strongest contributions up and down
- the MS1 global SHAP importance
- graph facts restricted to races strictly before the scored race (the driver's record at the circuit, the team's reliability over the previous 3 years)

It never gets the actual result. The text must describe what the model *relies on*, never a cause. A draft with causal wording, or with numbers, names or features that are not in the prompt, gets one retry; if the problem remains, a plain explanation built from the verified SHAP numbers is shown.

## Evaluation: how to run it and the results

All results are in `notebooks/`. **`09_final_results.ipynb` is the report notebook**: it collects every result, with its source, and reads only saved files. To re-execute a notebook without changing the saved one:

```
cd MS3
.venv\Scripts\python.exe -m nbconvert --to notebook --execute notebooks\09_final_results.ipynb --output-dir <some folder>
```

| Notebook | Contents | Calls models? |
|---|---|---|
| `00_export_ms1_model` | exports the MS1 model and preprocessing to `models/` and checks the MS1 scores | no (**re-running rewrites `models/`**) |
| `01_intent_eval` | both classifiers on the 72 official questions: accuracy, confusion matrices, deployed choice | no |
| `02_llm_grounding_check` | first grounding check (preliminary, stage 7; the reported numbers are frozen in `data/eval/preliminary/`) | **yes**, 64 live answers; a re-run gives different numbers because the answers are new and the faithfulness guard now applies |
| `03_prediction_cases` | the 7 prediction cases and their explanations | yes (explanations) |
| `04_intent_improvement` | the classifier fix, judged on 36 fresh questions | no |
| `05_llm_eval` | 4 models × zero-/few-shot on the QA set: correctness, faithfulness, refusals, latency, tokens, error analysis | no (reads `data/eval/raw/`) |
| `06_llm_improvement` | before/after of the weakest metric (faithfulness) | no |
| `07_prediction_eval` | explanation fidelity, causal wording, invented numbers | no |
| `08_qualitative_results` | the two raters' fluency and causal flags, agreement | no |
| `09_final_results` | everything above in one place, plus the realistic post-audit check | no |

The model answers were collected by these resumable scripts. They skip what is already saved, so no call is ever repeated:
- `scripts/run_llm_eval.py run1`
- `scripts/run_explanation_eval.py run1`

`scripts/make_qualitative_sheet.py` prints the qualitative items and refuses to overwrite a rating file.

**Test sets** (`data/eval/`):
- 72 official intent questions (6 per label, frozen in `official/`)
- 36 fresh intent questions
- 56 QA items (graph questions, ambiguous names, follow-ups, out of scope, empty results; gold = the correct template's rows)
- 7 driver-and-race explanation cases (podium and non-podium)
- 160 blindly rated answers

**Final results:**

| What | Result | Source |
|---|---|---|
| Intent classification, 72 official questions | rule-based **69/72 (0.958)**, embedding 56/72 (0.778); rule-based deployed | 01 |
| Intent fix on 36 fresh questions | 33/36 → 34/36 | 04 |
| Pipeline on the QA set (intent, entities, query) | every item correct; out-of-scope refusal 1.0 | 05 |
| Answer correctness / faithfulness (zero-shot) | gpt-oss-120b, Qwen3.8-27B, gpt-oss-20b: 1.000 / 1.000; ALLaM-2-7B: 0.933 / 0.844 | 05 |
| Zero-shot vs few-shot | no gain; ALLaM less faithful with examples (0.756); input tokens about ×2 | 05 |
| Before/after: faithfulness guard | faithfulness 0.950 → 1.000 overall (ALLaM: 14 of its 18 flagged drafts shown as plain rows) | 06 |
| Explanations (7 cases × 4 models) | fidelity 1.0 for all; causal wording in final text 0; ALLaM invented numbers in 5 of 7 | 07 |
| Fluency (1-5, two raters, 160 answers) | Qwen 4.79, gpt-oss-20b 4.68, gpt-oss-120b 4.66, ALLaM 4.00; causal flags 1 of 160 | 08 |
| Rater agreement | exact 55%, within ±1 95%, causal flag 100% | 08 |
| Realistic questions (audit, separate from the official evaluation) | confidently wrong answers 7 of 22 → **0 of 22** after the fixes (the fixes were designed on these questions, so this is not an independent accuracy figure) | 09 section 8, `docs/MS3_audit_report.md` |

The full audit (technical review, HCI review, limitation register, fixes and their tests) is in [`docs/MS3_audit_report.md`](docs/MS3_audit_report.md). The screenshots are in `docs/screenshots/`.

## Limitations and future work

- **Coverage.** Only the 10 question types are supported; no season leader, standings, fastest laps, retirements per race, or team changes. These are refused or explained, never guessed.
- **Wording.** The rules are written by hand. Unusual phrasings get "please rephrase", forenames alone ("Max") are not guessed, and only the first of two questions in one message is answered.
- **Evaluation bias.** The same developers wrote the rules and the test questions, so the official scores are optimistic. The realistic audit (section 8 of notebook 09) shows the difference.
- **Checks compare values, not meaning.** A correct number in a misleading sentence can pass. The explanation check matches numbers exactly, so a number that also appears in a feature name cannot be told apart from an invented one.
- **The podium model** is a linear model on 23 pre-race features with no weather, strategy or upgrades. Correlated features split credit in SHAP. Races not in the data use medians.
- **Operations.** Groq's free tier has rate limits, and its model list can change. Aura Free pauses when unused.

Each item is listed with its evidence and priority in the [limitation register](docs/MS3_audit_report.md#4-limitation-register).

## The MS1 model is loaded, never trained

`notebooks/00_export_ms1_model.ipynb` repeats the Milestone 1 v2 steps once and saves the logistic regression, its preprocessing (feature order, train medians, mean, std) and the decision threshold (0.2677, reported as 0.268 in MS1; the exact stored value is used) to `models/`. It stops if the threshold or the validation/test scores differ from Milestone 1. The app only loads these files; it never calls `fit`.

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
| User text never becomes Cypher: entities are passed as `$parameters` to fixed templates, and the language model never writes Cypher. | `assistant/graph.py`, `assistant/templates.py` | `test_parameters_are_passed_not_pasted`, `tests/test_templates.py` |
| The graph is the same after the test run as before it: node and relationship counts, property counts, sums of result values, indexes and labels. The tests themselves only ever read. | `tests/conftest.py` | runs around the whole test session |

**What this does not protect against:** anyone with the `.env` credentials can still write with their own tools (Neo4j Browser, a script). Keeping `.env` private is what protects the graph from that. On a Neo4j setup that supports user management (for example a local Enterprise instance), the next step would be a user with only the built-in `reader` role. We chose to keep the one shared cloud graph instead of asking every team member to run a local database.
