"""The LLM layer: turn retrieved graph rows into a grounded sentence.

The model never sees the graph and never writes Cypher. It only gets the rows
that retrieval.py returned, and it is told to use nothing else.

answer()  -> one model, one question
compare() -> several models, the SAME prompt, each one on its own (one failing
             does not stop the others)
"""
import json
import time

from langchain_core.messages import HumanMessage, SystemMessage

from assistant import config
from assistant.caveats import caveats_for

API_ERROR = 'API connection error'

# the compared models: three families (OpenAI open weights, Alibaba Qwen, SDAIA ALLaM), four sizes
MODELS = {
    'openai/gpt-oss-120b': {'family': 'OpenAI gpt-oss', 'size': '120B', 'extra': {'reasoning_effort': 'low', 'reasoning_format': 'hidden'}},
    'qwen/qwen3.8-27b': {'family': 'Alibaba Qwen', 'size': '27B', 'extra': {'reasoning_format': 'hidden'}},
    'openai/gpt-oss-20b': {'family': 'OpenAI gpt-oss', 'size': '20B', 'extra': {'reasoning_effort': 'low', 'reasoning_format': 'hidden'}},
    'allam-2-7b': {'family': 'SDAIA ALLaM', 'size': '7B', 'extra': {}},
}

# the two models shown side by side when the app opens (the user can pick any two);
# both were 100% faithful and correct in notebooks/02_llm_grounding_check.ipynb
DEFAULT_MODELS = ['openai/gpt-oss-120b', 'qwen/qwen3.8-27b']

# ---------- the prompt: persona, context, task ----------

PERSONA = ('You are PitWall, a Formula 1 statistics assistant. You explain results from a Formula 1 knowledge graph '
           'to fans in a friendly, precise way.')

TASK = '''Answer the question using ONLY the results above.
Rules:
1. Copy every number, driver name and team name exactly as it is written in the results. Do not round, convert or recalculate.
2. Do not add any number, name, date or fact that is not in the results, and do not use your own knowledge.
3. If the results do not answer the question, say that the knowledge graph does not have that information.
4. In one short clause, say what the figures cover, using the scope above.
5. Answer in one to three sentences.'''

# worked examples for the few-shot version (not from the evaluation questions)
FEW_SHOT = '''Here are examples of good answers to OTHER questions. They only show the style; never use their facts.

Question: How many wins did Alonso get in 2006?
Results: driver: Fernando Alonso | first_season: 2006 | last_season: 2006 | races: 18 | points: 134.0 | wins: 7 | podiums: 14
Scope: Grand Prix results only.
Answer: Fernando Alonso won 7 races in 2006, from 18 starts. These figures count Grand Prix results only.

Question: Who was on the podium at the 2010 Turkish Grand Prix?
Results:
race: Turkish Grand Prix 2010 | position: 1 | driver: Lewis Hamilton | constructor: McLaren | grid: 2 | points: 25.0
race: Turkish Grand Prix 2010 | position: 2 | driver: Jenson Button | constructor: McLaren | grid: 4 | points: 18.0
race: Turkish Grand Prix 2010 | position: 3 | driver: Mark Webber | constructor: Red Bull | grid: 1 | points: 15.0
Scope: The final classification of this one race, top 3.
Answer: Lewis Hamilton won the 2010 Turkish Grand Prix for McLaren, ahead of his teammate Jenson Button, with Mark Webber of Red Bull third. This is the race's final classification, top 3.

Question: How many points did Button score in 2009?
Results: driver: Jenson Button | races: 17
Scope: Grand Prix results only.
Answer: The knowledge graph does not have Jenson Button's points for that season in these results; it only shows that he started 17 races.'''


def format_rows(rows):
    """'driver: Charles Leclerc | points: 291.0', one line per row."""
    return '\n'.join(' | '.join(str(k) + ': ' + str(v) for k, v in row.items()) for row in rows)


def build_prompt(question, intent, entities, retrieval, few_shot=False):
    """Return (system text, user text). The same strings go to every compared model.

    Few-shot only adds worked examples to the system text; the user text (the real
    question and its rows) is exactly the same in both versions. Putting the examples
    in front of the real question confused the gpt-oss models (they answered
    "please provide the question"), so they live in the system text instead.
    """
    context = ('Question: ' + question + '\n'
               'Intent: ' + intent + '\n'
               'Entities: ' + json.dumps(entities, ensure_ascii=False) + '\n'
               'Scope: ' + retrieval['scope'] + '\n'
               'Results:\n' + format_rows(retrieval['rows']))
    user = context + '\n\n' + TASK
    system = PERSONA
    if few_shot:
        system = PERSONA + '\n\n' + FEW_SHOT
    return system, user


def direct_reading(retrieval):
    """The fallback when the API fails: the rows read out as plain text, so the user still sees the facts."""
    return 'From the knowledge graph:\n' + format_rows(retrieval['rows'])


def with_caveats(text, retrieval):
    notes = caveats_for(retrieval['template'], retrieval['params'], retrieval['rows'])
    return text if not notes else text + '\n\n' + '\n'.join(notes)


# ---------- calling a model ----------

def call_model(model, system, user, max_tokens=400):
    """One API call. Returns (text, input tokens, output tokens). Raises on any API problem.
    max_tokens includes the hidden reasoning tokens of the gpt-oss and Qwen models."""
    from langchain_groq import ChatGroq   # imported here so the rest of the app works without it
    llm = ChatGroq(model=model, api_key=config.GROQ_API_KEY, temperature=0, max_tokens=max_tokens, max_retries=2,
                   **MODELS[model]['extra'])
    reply = llm.invoke([SystemMessage(system), HumanMessage(user)])
    usage = reply.usage_metadata or {}
    return reply.content.strip(), usage.get('input_tokens'), usage.get('output_tokens')


def unsupported_content(text, question, retrieval, entities):
    """Names and numbers in an answer that are not in what the model was given (empty list = faithful)."""
    from assistant import grounding   # imported here: grounding needs the entity lookups from the graph
    check = grounding.check(text, question, retrieval, None, entities)
    names = [', '.join(sorted({entity_name(kind, i) for kind, i in group})) for group in check['unsupported_names']]
    return [('%g' % n) for n in check['unsupported_numbers']] + names


def entity_name(kind, entity_id):
    from assistant.entities import name
    return name(kind, entity_id)


def retry_note(unsupported):
    return ('\n\nYour previous answer mentioned things that are NOT in the results: ' + '; '.join(unsupported) +
            '. Answer again using only the results above, without them.')


def answer(question, intent, entities, retrieval, model, few_shot=False):
    """Answer one question with one model. Never raises: errors become 'API connection error' + the rows."""
    system, user = build_prompt(question, intent, entities, retrieval, few_shot)
    result = {'model': model, 'few_shot': few_shot, 'prompt': system + '\n\n' + user, 'error': None,
              'latency_s': None, 'input_tokens': None, 'output_tokens': None, 'retried': False, 'first_draft': None}

    if retrieval['empty']:
        # no rows: nothing to ground an answer on, so the model is not asked
        result['answer'] = retrieval['message']
        result['source'] = 'no data'
        return result

    start = time.perf_counter()
    try:
        text, result['input_tokens'], result['output_tokens'] = call_model(model, system, user)
        result['first_draft'] = text
        # faithfulness guard (stage 10 improvement): an answer that adds a name or number that is not
        # in the results gets one retry that says exactly what to remove; if it still adds something,
        # the user sees the plain reading of the rows instead
        unsupported = unsupported_content(text, question, retrieval, entities)
        result['retried'] = bool(unsupported)
        if unsupported:
            text, _, _ = call_model(model, system, user + retry_note(unsupported))
            unsupported = unsupported_content(text, question, retrieval, entities)
        if unsupported:
            result['answer'] = with_caveats(direct_reading(retrieval), retrieval)
            result['source'] = 'fallback (unsupported content)'
        else:
            result['answer'] = with_caveats(text, retrieval)
            result['source'] = 'model'
    except Exception:   # any API problem: wrong key, network, rate limit, unknown model
        result['error'] = API_ERROR
        result['answer'] = API_ERROR + '\n\n' + with_caveats(direct_reading(retrieval), retrieval)
        result['source'] = 'fallback'
    result['latency_s'] = round(time.perf_counter() - start, 3)
    return result


def compare(question, intent, entities, retrieval, models, few_shot=False):
    """The same question, rows and prompt for each model; each model is answered on its own."""
    return [answer(question, intent, entities, retrieval, model, few_shot) for model in models]
