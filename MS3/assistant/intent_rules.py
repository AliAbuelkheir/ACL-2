"""Rule-based intent classifier: keyword and paraphrase patterns plus the entities found.

The rules are checked in a fixed order; the first one that fits wins. Each rule
lists several ways people say the same thing, so a reworded question still maps
to the same intent ("pole" / "qualify first" / "started at the front").
"""
import re

from assistant.entities import extract, mostly_a_team, norm
from assistant.intents import FOLLOW_UP, UNSURE, is_follow_up, out_of_scope_evidence

PREDICTION = r'\b(predict|prediction|forecast|chance|chances|odds|probability|likely|estimate|do you think|going to|will .* podium|would .* podium|can .* podium)\b'
PIT_STOPS = r'\b(pit|pits|pitstop|pitstops|pit stop|pit stops|stops|stop|pit lane)\b'
QUALIFYING = (r'\b(pole|poles|pole position|pole positions|q3|qualify|qualified|qualifying|final qualifying|'
              r'grid slot|from the grid|starting grid|starting spot|places|positions gained|gained|gain|'
              r'climbed|climber|moved up|made up (?:the most |\d+ )?(?:places|positions|ground))\b')
# fix 2 (stage 10): "made up" only counts with places/positions/ground; "rounds made up the
# championship" is about a season, not about gaining places
HEAD_TO_HEAD = (r'\b(vs|versus|against|teammate|teammates|head to head|ahead more often|in front more often|'
                r'upper hand|beat whom|came out on top|came out ahead|who was ahead|compare)\b')
RELIABILITY = (r'\b(reliable|reliably|reliability|dependable|classified|finish rate|break down|broke down|'
               r'retire|retired|retirements|dnf|dnfs|fail to finish|fail to reach|mechanical|finish races|finished the race)\b')
SEASON = (r'\b(how many|number of|size of)\b.*\b(drivers|teams|constructors|races|rounds|grands prix|grand prix|field|grid)\b|'
          r'\b(overview|calendar|how big was the field|size of the grid|season start|season begin|season end|'
          r'start and finish|begin and end|summarise|summarize)\b')
CIRCUIT = (r'\b(where is|where can i find|located|location|which country|what country|what city|host|hosts|hosted|'
           r'staged|held at|take place|tell me about|first grand prix|last race|first and last|events|used the)\b')
RACE = (r'\b(won|win|winner|victory|podium|top three|first|second|third|runner up|came|stood|result|results|'
        r'topped|claimed|end|ended)\b')
STATS = (r'\b(points|wins|win|won|victories|podium|podiums|races|starts|entered|career|statistics|stats|tally|'
         r'score|scored|haul|successful|do|did)\b')


def classify(message):
    """Return {'label': ..., 'reason': ...}; label is an intent, FOLLOW_UP or UNSURE."""
    text = norm(message)
    found = extract(message)

    # fix 1 (stage 10): a name that is a team AND a driver surname ("McLaren", "Prost") counts as
    # whichever it refers to more often in the graph; before, it always counted as a driver
    both = found.get('both', [])
    both_teams = [b for b in both if mostly_a_team(b)]
    both_drivers = [b for b in both if not mostly_a_team(b)]

    # a pronoun points back to a cached driver or team ("How many points did he score in 2019?")
    has_driver = 'drivers' in found or bool(both_drivers) or re.search(r'\b(he|his|him)\b', text) is not None
    has_team = 'team' in found or bool(both_teams) or (not has_driver and re.search(r'\b(they|their|them)\b', text) is not None)
    has_circuit = 'circuit' in found
    has_race = 'race_name' in found or (has_circuit and 'years' in found)
    two_drivers = len(found.get('drivers', [])) + len(both_drivers) >= 2

    def result(label, reason):
        return {'label': label, 'reason': reason}

    # 1. things the graph cannot answer go first, so "Hamilton's salary" is not driver stats
    if out_of_scope_evidence(text, found):
        return result('out_of_scope', 'no F1 content, or a topic the graph has no data for')

    # 2. "And in 2020?" / "What about Norris?"
    if is_follow_up(text, found):
        return result(FOLLOW_UP, 'short message that continues the last question')

    # 3. the rules, most specific first
    if re.search(PREDICTION, text):
        return result('podium_prediction', 'prediction words')
    if re.search(PIT_STOPS, text):
        return result('pit_stops', 'pit stop words')
    if re.search(QUALIFYING, text):
        return result('qualifying', 'qualifying or grid words')
    if two_drivers or (has_driver and re.search(HEAD_TO_HEAD, text)):
        return result('head_to_head', 'two drivers, or comparison words')
    if re.search(RELIABILITY, text):
        return result('constructor_reliability', 'reliability words')
    if re.search(SEASON, text) and not (has_driver or has_team or has_circuit):
        return result('season_overview', 'counts about a whole season')
    if has_circuit and not has_driver and re.search(CIRCUIT, text):
        return result('circuit_info', 'a circuit and location or history words')
    if has_race and not has_driver and re.search(RACE, text):
        return result('race_result', 'a race and result words')
    if has_driver and has_circuit:
        return result('driver_circuit_record', 'a driver at a circuit')
    if has_team and not has_driver and re.search(STATS, text):
        return result('constructor_season_stats', 'a team and results words')
    if has_driver and re.search(STATS, text):
        return result('driver_season_stats', 'a driver and results words')
    if has_circuit:
        return result('circuit_info', 'only a circuit')

    return result(UNSURE, 'no rule fits')
