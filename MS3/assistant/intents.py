"""Intent labels and the checks both classifiers share.

classify(message) is what the app calls. It returns one of:
  - one of the 12 LABELS
  - FOLLOW_UP: the message names no new intent ("And in 2020?"), keep the cached one
  - UNSURE: the classifier is not confident; the app asks the user to rephrase
"""
import re

from assistant.entities import norm

GRAPH_INTENTS = [
    'driver_season_stats', 'driver_circuit_record', 'constructor_reliability', 'head_to_head',
    'constructor_season_stats', 'race_result', 'circuit_info', 'qualifying', 'pit_stops', 'season_overview',
]
LABELS = GRAPH_INTENTS + ['out_of_scope', 'podium_prediction']
FOLLOW_UP = 'follow_up'
UNSURE = 'unsure'

REPHRASE = "Sorry, I am not sure what you are asking. Could you rephrase it?"

# words that only make sense in a Formula 1 question
F1_WORDS = (r'\b(f1|formula 1|formula one|grand prix|grands prix|gp|race|races|raced|racing|driver|drivers|team|teams|'
            r'constructor|constructors|circuit|track|pole|poles|podium|podiums|pit|qualifying|q3|lap|laps|grid|'
            r'season|championship|teammate|teammates|win|wins|won|points)\b')

# things the knowledge graph has no data for, even when the question is about F1
NOT_IN_GRAPH = (r'\b(salary|salaries|worth|earn|earns|money|cost|costs|price|ticket|tickets|weather|temperature|rain|'
                r'tyre|tyres|tire|tires|compound|engine mode|horsepower|top speed|how fast|fastest lap|lap record|'
                r'joke|recipe|football|footballer|soccer|champions league|nba|capital of|fans|attendance|attended|'
                r'girlfriend|wife|instagram|sponsor|sponsors|crash|crashes)\b')

# short messages that continue the last question
FOLLOW_UP_START = r'^(and|what about|how about|and what about|same for|now|ok and|then)\b'


def has_f1_words(text, found):
    return bool(found) or re.search(F1_WORDS, text) is not None


def out_of_scope_evidence(text, found):
    """True when a rule says the graph cannot answer this: no F1 content at all, or a topic the graph lacks.

    Out-of-scope is never decided by embedding similarity alone; it needs this evidence.
    """
    return re.search(NOT_IN_GRAPH, text) is not None or not has_f1_words(text, found)


def is_follow_up(text, found):
    """'And in 2020?', 'What about Norris?', '2021?': short, starts like a follow-up or is only an entity."""
    words = text.split()
    if re.search(FOLLOW_UP_START, text) and len(words) <= 6:
        return True
    return bool(found) and len(words) <= 2


# which classifier the app uses; chosen from the results in notebooks/01_intent_eval.ipynb, section 7:
# rule-based 0.958 accuracy vs embedding 0.778 on the same 72 questions, and ~3x faster
DEPLOYED = 'rules'


def classify(message):
    """Run the deployed classifier and return its full result: {'label', 'reason', ...}."""
    if DEPLOYED == 'rules':
        from assistant import intent_rules
        return intent_rules.classify(message)
    if DEPLOYED == 'embedding':
        from assistant import intent_embed
        return intent_embed.classify(message)
    raise RuntimeError('no classifier deployed yet: run the evaluation notebook first')
