# MS3 audit report: evaluation completion, technical audit, HCI review, limitation register

Date: 3 December 2026. Branch `Milestone3`. Scope: the whole MS3 implementation (`MS3/`), its evaluation and its interface.
Method: code reading, the existing test suite, and a new **probe set** of realistic and awkward questions sent through the real pipeline (classifier, session, retrieval; no model calls), plus screenshots of the running app.

**Verdict in one paragraph.** The system meets the MS3 requirements and its evaluation is complete and honestly reported. Retrieval is safe and correct for the questions it recognises, and the three larger models turn retrieved rows into correct, faithful answers. The weak point is **understanding real users' wording**: on 22 realistic probe questions, 7 were answered with a confidently wrong scope (a named team or circuit silently dropped, a second question ignored, "who won" read as circuit facts). Our own test sets did not show this because the same person wrote the questions and the rules. One genuine defect breaks a core MS3 flow (typing a first name to answer "Which Schumacher?" is refused), and the app shows a raw error when the database is unreachable, which happened during this audit when the Aura instance paused. Those two should be fixed before submission; the rest can be documented.

**Update (same day):** both defects and the five strongly recommended items were fixed after approval; on the same 22 probe questions there are now **no** confidently wrong answers. See section 7.

---

## 1. Phase 1: qualitative evaluation (complete)

**Validation before decoding the models**

| Check | Result |
|---|---|
| Both workbooks saved, no Excel lock files | yes (rater 2 saved 30 Nov, rater 1 saved 3 Dec) |
| 160 of 160 rows rated by each rater | yes |
| Fluency whole numbers 1-5, causal Yes/No | yes, no invalid or missing values |
| Duplicate answer codes | none |
| Same answers, codes and order in both sheets | yes; only the unused "Row" column differs in rater 1's file (values like 32.99999999999999, typical of dragging Excel's fill handle). Ratings are matched by answer code, so nothing is affected |
| Raters independent | consistent with the evidence (separate files, different save dates, different scoring styles), but it cannot be proven from the files |

The answer key was read only after these checks. Raw ratings were not changed.

**Results** (`notebooks/08_qualitative_results.ipynb`, consolidated in `09_final_results.ipynb`)

| Model | Fluency rater 1 | Fluency rater 2 | Fluency, both | Causal rate |
|---|---|---|---|---|
| qwen/qwen3.8-27b | 4.70 | 4.88 | **4.79** | 0.000 |
| openai/gpt-oss-20b | 4.50 | 4.85 | 4.68 | 0.000 |
| openai/gpt-oss-120b | 4.50 | 4.83 | 4.66 | 0.025 (1 of 40) |
| allam-2-7b | 3.68 | 4.33 | **4.00** | 0.000 |

Agreement: exact 55%, within ±1 95%, causal flag 100%.

**Interpretation.** Both raters rank ALLaM-2-7B clearly last (rater 1 gave 18 of its 40 answers a 3 or lower, against 1 of the other 120), which matches the automated finding that ALLaM is also the only model that invents facts. The three larger models are too close to rank among themselves. Exact agreement is limited by a systematic offset: rater 2 scored 0.375 points higher on average (higher on 64 answers, lower on only 8). The single causal flag is on *"…So Hamilton was ahead more often"*, where "so" summarises counts rather than claiming a cause; it is reported as rated.

---

## 2. Phase 2: technical and architectural audit

### 2.1 The probe set (real usage, not our test sets)

| Probe question | What the system did | Verdict |
|---|---|---|
| leclerc 2022 podiums | driver_season_stats, Leclerc 2022 | correct |
| Alonso podiums in 2005 and 2006 | driver_season_stats 2005-2006 | correct |
| How many points did Ferrari score in 2023 and 2024? | constructor_season_stats 2023-2024 | correct |
| Norris vs Piastri | head_to_head | correct |
| Who set the fastest lap at Monza in 2019? | refused | correct refusal (but see R1: the data exists) |
| **How many races did Vettel win at Ferrari?** | driver_season_stats, **all teams** (career) | **wrong scope: team dropped** |
| **How many wins did Red Bull get at Monaco in 2023?** | constructor_season_stats, **whole season** | **wrong scope: circuit dropped** |
| **who won monaco last year** | **circuit_info** (location, races held) | **wrong question type; "last year" not understood** |
| **how did ham do at silverstone** | **circuit_info** | **"ham" not recognised; wrong type** |
| **Who won the 2019 German GP and what was the fastest pit stop?** | pit stops only | **second question silently dropped** |
| **Points of Leclerc and Sainz in 2022** | head_to_head | **wrong type: two drivers always mean head-to-head** |
| **How many championships did Michael Schumacher win?** | driver_season_stats | **championships are not in the graph; the rows show wins/points** |
| Who was on pole at Monza in 2021? | asks "Which driver?" | safe failure: no "pole sitter of a race" template |
| Who won the most races in 2021? | please rephrase | safe failure (season leader not supported) |
| Which team won the 2021 constructors championship? | please rephrase | safe failure |
| How many wins did Max have in 2023? | please rephrase | safe failure (forename only) |
| tell me about lewis hamilton | please rephrase | safe failure |
| How old is Fernando Alonso? | please rephrase | safe failure (should be a refusal) |
| How many wins in 2023? | please rephrase | safe failure (should ask "which driver or team?") |
| verstappen wins | "What would you like to know?" | safe failure |
| Who retired from the 2021 Azerbaijan Grand Prix? | asks "Which team?" | safe failure (per-race retirements not supported) |
| Did Hamilton win in 2021? | driver_season_stats 2021 (Lewis) | acceptable |

**Conversations**

| Conversation | Result |
|---|---|
| Norris/Ricciardo at McLaren → "And Sainz?" | correct (second driver replaced, team kept) |
| 2019 German GP → "What about Monaco?" | correct (2019 Monaco GP) |
| Leclerc 2022 → footballer question → "And in 2021?" | correct (refusal keeps the cache) |
| Williams reliability → "How many points did they score in 2016?" | correct (pronoun → Williams) |
| Hamilton and Schumacher at Mercedes → "Lewis" → asks for Schumacher | correct, one name at a time |
| **Schumacher wins at Monza → "Michael"** | **refused as out of scope (defect, see I2)** |
| **Leclerc 2022 podiums → "and his poles?"** | **repeats the podium stats (defect, see I3)** |
| **Leclerc 2022 podiums → "What about Ferrari?"** | **Ferrari ignored, Leclerc repeated (see I4)** |

Totals: of 22 single questions, 5 correct, 1 acceptable, 9 safe failures, 7 confidently wrong scopes. Of 8 conversations, 5 correct, 3 wrong. Our official sets reported 69/72 (intent) and 56/56 (pipeline); the probe shows those sets are **easier than real use** (see V3).

**Why the wrong scopes matter most:** the grounding checks cannot catch them. The model faithfully reports rows from the wrong query, so the answer is fluent, "faithful" and wrong.

### 2.2 Findings by area (details and evidence are in the register, section 4)

- **A. Intent classification.** The rules are precise for the phrasings they were written for and fail on unusual ones: silent entity dropping, multi-question messages, relative time, nicknames, two-driver non-comparisons. Thresholds and margins of the embedding classifier were chosen properly (leave-one-out on the examples), but that classifier is not deployed. The evaluation datasets were written by the rule author (bias).
- **B. Entities and conversation.** Ambiguity handling, follow-ups and cache isolation work as designed. Defects: a typed first-name answer to a clarification is refused (I2); a follow-up naming a new measure keeps the old intent (I3); a follow-up naming a different entity type is ignored (I4).
- **C. Retrieval.** Parameterised, read-only, verified against pandas for every template (stage 4); multi-hop paths correct; LIMIT/aggregation everywhere; empty results never reach a model; traces accurate. Gaps are coverage (data in the graph with no template: fastest laps, retirements per race, season standings, team changes) and that templates have no slot for some entities users name (team in driver stats, circuit in team stats). Graph-RAG with fixed templates is the right approach here; nothing in the findings calls for vector retrieval.
- **D. LLM layer.** Three models are fully grounded; ALLaM-2-7B invents teams from memory. The faithfulness guard stops invented names and numbers from reaching the user, mostly by falling back to plain rows. The checker compares values, not meaning, and does not protect against a wrong query (section 2.1).
- **E. Prediction.** Model loaded, never retrained; exact threshold 0.2677; leakage checks pass; SHAP adds up exactly. **The faithfulness guard does not cover explanations**: ALLaM's explanations contained invented numbers in 5 of 7 cases and would be shown if a user picked ALLaM as the explanation model (P7). Model limits (linear model, no weather or strategy data, medians for unknown races) cannot be fixed by the interface.
- **F. Evaluation.** Complete, reproducible from saved files, official results frozen and unchanged (verified with `git diff` against the freeze commit). Weaknesses: author bias, small samples, the pipeline score is optimistic, and session tests that bypassed the classifier missed defect I2.
- **G. Security, reliability, performance.** No secret in any tracked file or in the git history (scanned). Cypher injection is prevented by parameters (tested). The real operational risk is **Aura Free pausing**, which made the app unusable during this audit; the app then shows a raw error. A five-day-old app server was also found still running with stale code in memory.

---

## 3. Phase 3: HCI review

**The five reported items** (inspected in code first; all genuine; presentation-only fixes in `app.py`):

| # | Item | Root cause | Fix |
|---|---|---|---|
| 1 | Red outline on the empty chat input | not an error state: Streamlit draws the **focus** border in the theme colour, which is red (`primaryColor`), and red reads as an error (H4, H9) | focus border shown in neutral gray |
| 2 | Small sidebar text | Streamlit's caption size and light gray colour (weak contrast) | sidebar captions and labels 0.95 rem, darker gray; sidebar width unchanged |
| 3 | Small chart text | 9 pt fonts on a 7-inch figure scaled into a half-width column (~8-9 px); long LIME labels; numbers on short negative bars overlapped the labels | 12 pt labels and values, long labels wrapped, margins sized from the data range |
| 4 | "?" help | correct but technical (units and ranges only) | plain-language examples added for the 9 most technical inputs (help text only; validation messages unchanged) |
| 5 | Prediction vs actual result | all three result cards had the same large bold style | prediction cards labelled "(model prediction)"; the actual result is a separate muted card "Actual result (what really happened)" with a side rule and 🏁 |

New screenshots: `docs/screenshots/12_hci_*` to `16_hci_*` (13 shows the full result page; its SHAP chart was taken just before the final margin tweak, which 14 and 15 show). All 19 app tests pass after the changes.

**Heuristic check of the rest of the interface** (developer heuristic evaluation, not user testing):

| Heuristic | Status after this review |
|---|---|
| H1 Visibility of system status | good: step-by-step status ("Searching the knowledge graph…", "<model> is writing…"), spinners, latency and tokens shown |
| H2 Real-world language | good after fix 4; LIME's standardized units remain inherently technical (explained under the chart) |
| H3 User control and freedom | good: editable fields, clarification buttons, new conversation, model choice kept across views |
| H4 Consistency | good after fix 1 (red is now only used for actions and errors) |
| H5 Error prevention | good: validation, defaults marked, warnings on many defaults; **gap: silent entity dropping (I1) is an error the interface cannot reveal** |
| H6 Recognition over recall | good: cache visible, options as buttons |
| H7 Flexibility | good: follow-ups; gap: forename-only and nicknames (I10) |
| H8 Minimalist design | good: trace collapsed, advanced details in tabs |
| H9 Error recovery | **gap: raw Python error when the database is unreachable (U1)**; API failures are handled well |
| H10 Help | good after fix 4; "How to read it" under both charts |

---

## 4. Limitation register

Importance: **Critical** threatens correctness, security or a core MS3 requirement; **High** significantly affects reliability, user experience or evaluation credibility; **Medium** meaningful but usable without; **Low** minor.
Category: **Defect** (should be fixed), **Accepted** (known limitation acceptable for MS3), **Improvement** (better but not necessary), **Unnecessary** (would add complexity or features).

### 4.1 Intent classification

| ID | Description | Evidence | Impact | Imp. | Recommended enhancement (and why it matters) | Effort | Risk of changing | MS3 | Category | Recommendation |
|---|---|---|---|---|---|---|---|---|---|---|
| I1 | A team or circuit the user names is silently dropped when the chosen template has no slot for it ("Vettel at Ferrari", "Red Bull at Monaco") | probe 2.1; `session.params_for` only fills the template's own params | confidently wrong numbers (career instead of Ferrari wins); grounding checks cannot see it | High | Detect a named entity the template ignores and either ask ("I can only count all of Vettel's wins, not per team") or state it in the answer. Matters because it is the only failure that produces a wrong number with no warning | Low-Medium | more clarification turns; follow-up tests to re-check | answer correctness | Defect | Fix now (strongly recommended) |
| I2 | Typing a first name to answer a clarifying question ("Michael") is refused as out of scope | probe 2.1; `pipeline.understand` classifies before the session reads the pending question; session tests called `Session.turn` directly | breaks MS3's "ask the user instead of guessing" flow when the user types; the buttons work | **Critical** | Check `session.pending` before classifying: if the message matches an option, treat it as the answer. Matters because a TA is likely to type a name in the demo | Low | low; add pipeline-level tests | core MS3 requirement (1.b) | Defect | **Must fix** |
| I3 | A follow-up that names a new measure ("and his poles?") keeps the old intent | probe 2.1; `is_follow_up` runs before the rules | wrong answer to a follow-up (repeats podium stats) | High | Run the intent rules first when the short message contains an intent keyword; only fall back to "follow-up" when none fires. Matters because follow-ups are a highlighted MS3 feature | Low-Medium | follow-up tests may need updating | MS3 1.a (follow-ups) | Defect | Fix now (strongly recommended) |
| I4 | A follow-up naming a different entity type ("What about Ferrari?" after a driver question) is ignored | probe 2.1 | the same driver answer is repeated | Medium | Switch to the matching team intent, or ask. Matters for natural conversations | Low-Medium | intent-switch logic is new behaviour | MS3 1.b | Defect | Fix later |
| I5 | "Who won <circuit>" without a year falls to circuit facts | probe 2.1; final `if has_circuit` fallback in `intent_rules` | wrong question type | Medium | Winner words + circuit → race_result, which then asks for the season | Low | low | answer correctness | Defect | Fix later (or now if time) |
| I6 | Several questions in one message: only one is answered, silently | probe 2.1 | user may think the second was answered | Medium | Detect two intent keyword sets joined by "and" and say "I answered the first question; please ask the second separately" | Low | low | none | Improvement | Fix later |
| I7 | Two drivers always mean head-to-head ("points of Leclerc and Sainz") | probe 2.1; `two_drivers` rule | wrong question type | Medium | Require comparison words for head-to-head; otherwise ask | Low | may lower head-to-head recall | none | Improvement | Fix later |
| I8 | Relative time ("last year", "this season") is not understood | probe 2.1 | wrong season scope or wrong type | Medium | Map relative phrases to the latest season in the graph (2024) and say so | Low | "last year" is ambiguous in 2026 (the graph ends in 2024) | none | Improvement | Fix later |
| I9 | Question types the graph could answer but has no template for: pole sitter of a race, fastest lap, retirements per race, season leader, championships, team changes | probe 2.1; the 10 intents chosen in stage 4 | refusal, rephrase or wrong type; the fastest-lap refusal says "no knowledge" although `Result.fastestLapTime` exists | Medium | Add templates only if needed; MS3 requires 10 intents and they are met | Medium | more intents → more rule conflicts | met (10 intents) | Accepted | Document |
| I10 | Nicknames and forenames ("ham", "Max", "Lewis" alone) not recognised | probe 2.1; small nickname list | rephrase requests or wrong type | Low | Add common nicknames and forename+context matching | Low | forenames are ambiguous (many "Max") | none | Improvement | Fix later |
| I11 | Rules are brittle to wording; evaluation sets written by the rule author | 7/22 probe questions confidently wrong vs 69/72 official | official accuracy overstates real-use accuracy | High | Evaluate with questions written by people who did not write the rules; report the probe result next to the official one | Medium | none to the system | evaluation credibility | Accepted | Document honestly (done here) |
| I12 | Out-of-scope detection is keyword-based; "won" counts as F1 vocabulary, so "Who won the Tour de France?" gets "please rephrase" instead of a refusal | notebook 04 (fresh errors) | safe but slightly wrong message | Low | Require an F1 entity or stronger F1 words before treating a message as F1 | Low | could refuse real F1 questions | none | Accepted | Document |
| I13 | "How old is Alonso?" gets "rephrase" instead of a refusal | probe 2.1 | minor confusion | Low | Add age/biography words to the not-in-graph list | Low | low | none | Improvement | Fix later |
| I14 | The embedding classifier asks to rephrase on 15/72 questions (threshold chosen to avoid wrong answers) | notebook 01 | not deployed, so no user impact | Low | none needed | - | - | met | Accepted | Document |

### 4.2 Entity extraction and conversation management

| ID | Description | Evidence | Impact | Imp. | Recommended enhancement (and why) | Effort | Risk | MS3 | Category | Recommendation |
|---|---|---|---|---|---|---|---|---|---|---|
| E1 | A message that answers a clarification is used only as the answer; other content in it is dropped ("Michael, in 2004") | `session.turn` sets `found = {}` | the season in the same message is lost | Low | Parse the rest of the message after picking the option | Low | the original reason ("Lewis" is also a surname) must stay handled | none | Improvement | Fix later |
| E2 | Strict ambiguity: "Hamilton" always asks (Lewis or Duncan) when the season cannot decide | stage 5 decision | one extra turn in common questions, including MS3's own example | Low | none: required by MS3 ("ask instead of guessing") | - | - | MS3 1.b | Accepted | Document (decision) |
| E3 | Team-or-surname names are read by graph entry counts ("Brabham" → team) | stage 10 fix | rare misreads for famous drivers whose surname is a bigger team | Low | none needed | - | - | none | Accepted | Document |
| E4 | Countries are not circuits ("races in Italy" asks which circuit) | stage 5 | one extra turn | Low | Map countries with a single circuit | Low | multi-circuit countries still ask | none | Accepted | Document |
| E5 | "they/them" is read as a team; it could also mean two drivers | `REFERENCES` in session | rare wrong slot | Low | Use the cached intent to decide | Low | low | none | Accepted | Document |
| E6 | Only the first circuit and first team in a message are used | `extract` keeps one of each | questions with two circuits use one | Low | Report "I used X" in the trace (already visible) | Low | low | none | Accepted | Document |
| E7 | Cache and session isolation | `tests/test_app.py` (two sessions) | none found | - | - | - | - | MS3 5 | - | No action |

### 4.3 Retrieval (Graph-RAG)

| ID | Description | Evidence | Impact | Imp. | Recommended enhancement (and why) | Effort | Risk | MS3 | Category | Recommendation |
|---|---|---|---|---|---|---|---|---|---|---|
| R1 | Graph data without a template (fastest laps, laps, per-race status, standings, team changes) | stage 4 scope; MS2 schema | narrower coverage | Medium | Add templates if extending; not needed for MS3 | Medium | rule conflicts | met | Accepted | Document |
| R2 | Points exclude sprint races (not in the graph) | caveats.py | totals from 2021 lower than official | Low | none (caveat in every answer) | - | - | - | Accepted | Document (done) |
| R3 | Raw MS2 rows (shared drives, Indianapolis 500 in 1950-60) | stage 4 | early counts differ from other sources | Low | none (caveat added for ≤1960) | - | - | - | Accepted | Document (done) |
| R4 | Qualifying data before 2003 incomplete; pit stops only from 2011 | stage 4 | old-era counts too low or empty | Low | none (caveats and "no data") | - | - | - | Accepted | Document (done) |
| R5 | Lists are limited (top 3 / top 5) | templates `LIMIT` | answers can only cover the top rows | Low | none: MS3 requires small context | - | - | MS3 2.b | Accepted | Document |
| R6 | Correctness gold comes from our own templates (circular) | evaluation design | a template bug would be invisible | Low | already mitigated: every template was verified against pandas on the MS2 CSVs (stage 4) | - | - | - | Accepted | Document |
| R7 | Graph-RAG vs vector retrieval | architecture | none: structured questions over structured data; fixed templates give exact counts and safety | - | Do not add vector retrieval; no requirement found | - | - | MS3 intro | - | No action |

### 4.4 LLM layer and grounding

| ID | Description | Evidence | Impact | Imp. | Recommended enhancement (and why) | Effort | Risk | MS3 | Category | Recommendation |
|---|---|---|---|---|---|---|---|---|---|---|
| L1 | ALLaM-2-7B adds facts from memory (18/90 answers in run1); with the guard, 14/90 are shown as plain rows | notebooks 05, 06 | if a user picks ALLaM, many answers are stiff tables of values | Medium | Label it in the selector ("small model, comparison only") | Low | none | MS3 3.a (mix of sizes) | Improvement | Fix later |
| L2 | The grounding checker compares values, not meaning; misses wrong relations without field words; number words are not checked for faithfulness; can flag correct paraphrases ("finished 11 races in first place") | notebook 05 section "measurement fixes"; `evaluation.misattributions` | hallucinations in words can pass; rare false alarms | Medium | Add more field phrases; check number words for faithfulness | Medium | more false alarms | evaluation | Accepted | Document |
| L3 | The guard can reject a correct answer that derives a number (percentages, sums) → plain-rows fallback | design; none observed for the three larger models in 360 answers | stiffer answer, never a wrong one | Low | Precompute common derived values in templates (as done for reliability_percent) | Low | - | - | Accepted | Document |
| L4 | No guard against a faithful answer to the wrong query | section 2.1 | see I1 | (see I1) | Fix at the intent level (I1) | - | - | - | - | See I1 |
| L5 | Two model calls per question run one after the other (median ~2 s each, up to 10-40 s when Groq rate-limits) | notebook 05/06 latency; screenshot 12 (10.5 s) | slow answers in the demo | Medium | Call both models in parallel | Low-Medium | thread-safety of the client | none | Improvement | Fix later |
| L6 | Groq free tier: 8,000 tokens/min and 1,000 requests/day per model; model list can change (no Llama available) | stage 7/10 checks | rate-limit waits; a model may disappear | Medium | Fallback reading already shows the facts; keep the key's usage low before the demo | - | - | - | Accepted | Document |
| L7 | Temperature 0 is not fully repeatable | run1 vs run2 | small run-to-run differences | Low | none | - | - | - | Accepted | Document |
| L8 | Few-shot gave no benefit and doubles input tokens; the app uses zero-shot | notebook 05 | none | - | - | - | - | - | - | No action |

### 4.5 Prediction and explainability

| ID | Description | Evidence | Impact | Imp. | Recommended enhancement (and why) | Effort | Risk | MS3 | Category | Recommendation |
|---|---|---|---|---|---|---|---|---|---|---|
| P1 | MS1 model limits: logistic regression on 23 pre-race features, PR-AUC 0.725, no weather, strategy, upgrades or penalties beyond grid | MS1, stage 2 | predictions are rough; the interface cannot fix this | Medium | none in MS3 (retraining forbidden) | - | - | MS3 4 | Accepted | Document |
| P2 | Correlated features split credit (driver age vs races before): SHAP says "Driver age pushes up" for young drivers, which looks odd to fans | MS1 section 15; notebook 03 | explanations can seem counter-intuitive | Medium | Add one sentence under the SHAP chart about correlated features | Low | none | MS3 4.c | Improvement | Fix later |
| P3 | Races not in the graph (2025+): 20 of 23 inputs are medians | notebook 03 | near-meaningless prediction (warned in the app) | Medium | none (warning shown) | - | - | - | Accepted | Document |
| P4 | Round-1 races have no standings → medians | notebook 03 (Verstappen Bahrain 2023) | small distortion | Low | none | - | - | - | Accepted | Document |
| P5 | SHAP uses a 100-row background sample (MS1 setup); LIME conditions are in standardized units | MS1; stage 8 | approximate; LIME hard to read | Low | none (MS1 setup must be kept; explained under the chart) | - | - | MS3 4.b | Accepted | Document |
| P6 | Explanation fidelity is checked by exact feature names only | `explain.fidelity` | a paraphrased feature is not counted | Low | Add paraphrase matching | Low | - | evaluation | Accepted | Document |
| P7 | The faithfulness guard covers chat answers, **not explanations**; ALLaM explanations had invented numbers in 5 of 7 cases and would be shown if chosen | notebook 07; `explain.explain` | a user can see invented numbers in an explanation | High | Apply the same number check (retry, then plain explanation) to explanations, or offer only the larger models for explanations | Low | slightly more API calls for ALLaM | MS3 4.c ("do not invent a value") | Defect | Fix now (strongly recommended) |
| P8 | Manual mode has no driver or race, so no graph facts and no actual result | design | thinner explanation | Low | none (by design) | - | - | - | Accepted | Document |
| P9 | Only the front-row flag is cross-checked; other dependent fields (relative grid) can be inconsistent with the grid | `predictor.validate` | inconsistent manual inputs accepted | Low | Recompute derived fields on submit | Low | - | - | Improvement | Fix later |

### 4.6 Evaluation methodology

| ID | Description | Evidence | Impact | Imp. | Recommended enhancement (and why) | Effort | Risk | MS3 | Category | Recommendation |
|---|---|---|---|---|---|---|---|---|---|---|
| V1 | Same author for rules, test questions, checker | notebooks 01, 04, 05 | optimistic intent and pipeline scores | High | Report the probe set alongside (this report); ideally questions from outsiders | Low | - | evaluation | Accepted | Document (done) |
| V2 | Small samples (72 / 36 / 45 / 7 / 2 raters) | all notebooks | one item moves a rate by 1.4-3 points | Medium | none for MS3 | - | - | - | Accepted | Document |
| V3 | Pipeline 56/56 on our QA set vs 7/22 wrong on the probe | section 2.1 | the QA set does not represent real users | High | State this in the report; add probe-style items to future test sets | Low | - | evaluation | Accepted | Document (done) |
| V4 | Checker errors were fixed after reading run1 results (before choosing the weakest metric) | notebook 05 | could look like tuning; it was measurement correction, fully documented | Medium | none | - | - | - | Accepted | Document (done) |
| V5 | Qualitative: two team raters, systematic offset, 55% exact agreement; rated answers are pre-guard | notebook 08 | means must be read together | Medium | none for MS3 | - | - | MS3 6 | Accepted | Document (done) |
| V6 | The one causal flag is likely a false positive ("so" as a summary) | notebook 08 | causal rate slightly overstated for gpt-oss-120b | Low | none (reported as rated) | - | - | - | Accepted | Document |
| V7 | The faithfulness improvement comes mainly from fallback (14 of 18), not better answers | notebook 06 | "1.000" must not be read as "ALLaM is faithful" | Medium | none (stated in 06 and 09) | - | - | MS3 6 | Accepted | Document (done) |
| V8 | Latency includes rate-limit waits and depends on the machine | notebooks 01, 05, 06 | means unreliable; medians reported | Low | none | - | - | - | Accepted | Document (done) |
| V9 | Tests passed while a core flow was broken: session tests bypassed the classifier | I2 | false confidence | High | Add end-to-end tests through `pipeline.understand` for clarifications and follow-ups | Low | none | testing | Defect (test gap) | Fix now with I2 |
| V10 | Scoring notebooks take minutes (entity extraction over all context) | notebooks 05, 09 | slow re-runs only | Low | none | - | - | - | Accepted | Document |

### 4.7 User interface

| ID | Description | Evidence | Impact | Imp. | Recommended enhancement (and why) | Effort | Risk | MS3 | Category | Recommendation |
|---|---|---|---|---|---|---|---|---|---|---|
| U1 | When Neo4j is unreachable the app shows a raw Python error | observed during this audit (Aura paused); no try/except around the pipeline in `app.py` | the demo shows a crash instead of a message (H9) | High | Catch connection errors in `process()`/prediction and show "The knowledge graph is not reachable right now" | Low | none | MS3 5 (graceful failures) | Defect | **Must fix** |
| U2 | Five HCI items (focus colour, sidebar text, chart fonts, help, prediction vs actual) | section 3 | - | - | done | - | - | - | - | Fixed |
| U3 | Subgraph labels can overlap when nodes cluster | screenshot 04 | minor; node and edge tables give the exact data | Low | none | - | - | - | Accepted | Document |
| U4 | Explanation takes ~3-10 s (spinner shown) | stage 9 | waiting | Low | parallel calls (L5) | - | - | - | Accepted | Document |
| U5 | Checked at desktop width only | stage 9 | unknown on phones | Low | none (desktop demo) | - | - | - | Accepted | Document |
| U6 | ALLaM can be chosen without a hint about its weaknesses | stage 9 UI | users may judge the system by its weakest model | Low | label (L1) | Low | - | - | Improvement | Fix later |

### 4.8 Security, reliability, performance

| ID | Description | Evidence | Impact | Imp. | Recommended enhancement (and why) | Effort | Risk | MS3 | Category | Recommendation |
|---|---|---|---|---|---|---|---|---|---|---|
| S1 | Aura Free pauses after a few days without use; the app is then unusable | happened on 3 Dec during this audit | the demo can fail before it starts | **Critical (operational)** | Resume the instance the day before and on the morning of the evaluation; open the app once to check; keep `Create_kg.py` ready to reload a new instance | none (procedure) | none | demo | Operational | **Must do before the demo** |
| S2 | The app's database account can write (Aura Free has no reader-only users); reads are protected by READ transactions | stage 3 | anyone with `.env` could write with other tools | Medium | none on Aura Free (documented in README) | - | - | - | Accepted | Document (done) |
| S3 | `MS2/config.txt` holds the real password in the working copy, protected only by git's skip-worktree flag | scan in this audit; history scan clean | one wrong command commits the password | Medium | Restore the placeholder after loading the graph, or read MS2's credentials from `MS3/.env` | Low | none | security | Defect (local risk) | Fix now (simple) |
| S4 | Some dependencies are not pinned (neo4j, streamlit, sentence-transformers, langchain-groq, networkx) | `requirements.txt` | a future install may behave differently | Medium | Pin the versions used here (`pip freeze`) | Low | none | README "how to run" | Improvement | Fix now (strongly recommended) |
| S5 | Logs keep every message, prompt and answer locally (308 turns) | `logs/turns.jsonl`, gitignored | none (no secrets, local only) | Low | none | - | - | MS3 3.b | Accepted | Document |
| S6 | No authentication | local Streamlit app | none for a local demo | Low | none | - | - | - | Unnecessary | Accept |
| S7 | Raw HTML is only used with fixed text, model ids and graph names; model answers are rendered as Markdown | `app.py` inspection | a model could render a link; no script injection | Low | none | - | - | - | Accepted | Document |
| S8 | A stale app server (started 28 Nov) was still running with old code in memory | process list in this audit | screenshots or demos may show old behaviour | Low | Restart the server after any code change; stop it after use | none (procedure) | - | - | Operational | Document |
| S9 | First question loads the name lookups from the graph (seconds) | `entities.lookups` | slower first answer | Low | none | - | - | - | Accepted | Document |
| S10 | Cypher injection | parameters only; `tests/test_graph.py`, `test_templates.py` | none found | - | - | - | - | MS3 2.b | - | No action |

---

## 5. Prioritisation

**Must fix or do before submission**

1. **I2** a typed first name answering a clarification is refused (core MS3 flow) - with **V9** (pipeline-level tests).
2. **U1** friendly message instead of a raw error when the database is unreachable.
3. **S1** resume and check the Aura instance before the demo (procedure, no code).

**Strongly recommended**

4. **I1** do not silently drop a named team or circuit (the only confident wrong-number failure).
5. **P7** apply the faithfulness check to explanations too (or offer only the larger models for explanations).
6. **I3** a follow-up that names a new measure should switch intent.
7. **S3** stop keeping the real password in `MS2/config.txt`.
8. **S4** pin all dependency versions.

**Safe to keep as documented limitations:** I9, I11-I14, E2-E6, R1-R6, L2, L3, L6, L7, P1, P3-P6, P8, V1-V8, V10, U3-U5, S2, S5, S7-S9.

**Future version:** I4-I8, I10, E1, L1, L5, P2, P9, U6.

**Not recommended (unnecessary complexity):** vector retrieval or document chunking (R7), LLM-generated Cypher (forbidden), authentication for a local demo (S6), an LLM intent classifier replacing the rules (adds cost and failure modes for little gain).

---

## 6. What was verified, and how

- Official intent results unchanged since the freeze commit `0290822` (`git diff` empty for `data/eval/official`, the fresh questions, notebook 01 and `intent_rules_v1.py`).
- Qualitative workbooks validated before decoding; raw ratings unchanged.
- No real secret in any tracked file except the local, skip-worktree `MS2/config.txt`; none anywhere in the git history.
- Probe set run through the real pipeline after the Aura instance was resumed; graph intact (51,113 nodes, 163,510 relationships).
- HCI changes: app tests pass; screenshots taken from a freshly started server.
- Full test suite: 374 passed, 1 failed, 1 skipped on the first run. The failure was a stage-10 test that checked the dropdown rules of the *blank* rating sheets; rater 1's Excel save removed some of those rules (the values themselves are all valid). The test now checks the sheets, the instructions and the rating values of the completed files; that test file then passed (6 passed, 1 skipped), and the 19 app tests pass on the final `app.py`.

## 7. Fixes made after the audit (approved 3 December)

The two required fixes and the five strongly recommended ones were implemented one at a time. Each one got a failing regression test first, then the smallest fix, then the related tests. Templates, Cypher, retrieval, prompts, model choice, the MS1 model, SHAP/LIME, the threshold and the MS2 graph are unchanged.

| # | Issue (register ID) | Fix | Regression tests | Commit |
|---|---|---|---|---|
| 1 | Typed answer to a clarifying question refused (I2, V9) | `pipeline.understand` checks the pending options before classifying | `test_app.py`: typed "Michael" and "ralf" continue the original question through the real app; a different question instead of the answer is still handled | `7302ce0` |
| 2 | Raw error when Neo4j is unreachable (U1) | `graph.ERRORS`; the chat turn and the prediction show a plain message; asking again or pressing the button again retries; the actual result is read once with the prediction | `test_app.py`: simulated outage in chat and prediction, no Python error shown, retry works after the database is back | `50197f4` |
| 3 | Named constraints silently dropped (I1, I4 partly, I5, I6, I8, championships) | new `limits.py`: a team, circuit, race or season the template cannot use, a statistic it does not return, championship titles or "last year" get an explanation instead of other figures; a second question in one message is named in a note | `test_limits.py`: the audit questions (fail on the old code: 10 of 10), plus all 56 QA-set questions keep their outcome | `c1bc007` |
| 4 | Explanations not checked for invented content (P7) | `explain.unsupported_content`: numbers, names and features not in the prompt get one retry, then the plain explanation built from the verified numbers | `test_explain.py`: retry names the invented value; fallback when it persists; catches ALLaM's 5 of 7 saved explanations; no false alarm on the 21 saved explanations of the larger models | `af9f738` |
| 5 | Follow-ups could not change the statistic or entity (I3, I4) | `pipeline.follow_up_intent`: "and his poles?" switches to qualifying; a team after driver stats → team stats, a driver after team stats → driver stats, a circuit after driver stats → driver at that circuit; names and seasons kept | `test_limits.py`, `test_app.py`: poles, Ferrari, Monaco, Sainz, 2021 follow-ups and team → driver | `e0a1d10` |
| 6 | Real password in `MS2/config.txt` (S3) | placeholder restored and the skip-worktree flag removed; the password is now only in the gitignored `MS3/.env`, which the app always used | graph and read-only tests connect with `.env` only; no project file outside `.env` and no commit in the history contains the password | no commit needed |
| 7 | Unpinned dependencies (S4) | every package pinned to the version installed in the working venv | `pip install --dry-run` installs nothing; `pip check` clean | `3072dae` |
| 8 | Found in the real-app check: for a two-part message the models got the whole message and wrote that the graph has no pit stop data (false) | the models get only the part that was looked up; the note covers the rest | `test_app.py`: the prompt contains no "pit stop" | `c97fc07` |

**Complete test suite on the final code:** 463 passed, 1 skipped (the "sheets handed out empty" check, which no longer applies), 0 failed. This includes the live tests that call the real models.

**Checked in the real app** (Streamlit in a browser, real Groq models, real Aura graph):
- the typed "Michael" continues the Monza question (5 wins, 17 starts); screenshot 17
- "and his poles?" answers with 9 poles for Leclerc in 2022
- Vettel at Ferrari gets the limitation message
- the two-part question answers the winner and shows the note; screenshot 18
- the prediction still shows 34.1%, the actual-result card and the explanation
- with an unreachable Neo4j address, the chat shows the plain message and no traceback; screenshot 19
- with an invalid Groq key, both panels show "API connection error" and the facts from the graph, with no traceback

**The 22 probe questions again** (real pipeline):

| | Before | After |
|---|---|---|
| Answered correctly | 5 (+1 acceptable) | 7 (one with a note about its second question) |
| Confidently wrong (wrong scope, wrong statistic or a dropped question) | **7** | **0** |
| Honest limitation message | 0 | 8 |
| Refusal | 1 | 1 |
| Clarifying question | 3 | 1 |
| Please rephrase | 6 | 5 |

The 8 probe conversations are all correct now, including the typed "Michael", "and his poles?" (qualifying, Leclerc 2022) and "What about Ferrari?" (Ferrari 2022).

**Nothing else changed:** the 56 QA-set questions, the 72 official intent questions and the fresh intent questions were replayed through the pipeline before and after the fixes; all keep exactly the same outcome. The official frozen results and all evaluation notebooks are unchanged. They describe the system as it was evaluated, and no evaluation was rerun.

**Still open (documented, not fixed):**

- **Coverage, not correctness.** Questions without a template still get a limitation, a refusal or "please rephrase": season leader, standings, fastest laps, retirements per race, team poles, a team at one circuit, ages, "tell me about…". 
- **Forenames are not names.** "Max" is ambiguous, so it is never guessed.
- **Multi-part questions.** Only the first part is answered; the note asks the user to send the rest.
- **The explanation guard matches numbers exactly.** A number that also appears in a feature label ("last 10 races") cannot be told apart from an invented "10th place". A rounded figure ("about 34%") would be treated as new and fall back. Neither happened in the saved explanations of the three larger models.
- **New messages can still be rare false alarms.** The limitation check reads keywords like "win" and "points": a head-to-head question phrased as "who won more often" now gets an explanation instead of the ahead counts. None of the evaluation questions is affected.

## 8. Still open for MS3 (not part of this audit)

- Stage 11: README sections and the report material, including the **system architecture diagram** MS3 section 6 asks for.
- Pushing the `Milestone3` branch and making the repository public only at the evaluation.
