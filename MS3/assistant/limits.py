"""Questions we can only partly answer: say so, instead of quietly answering a different question.

The checks run before the graph is asked:
1. a topic the graph has no data for, although it sounds like a normal F1 question
   (championship titles, "last year")
2. something the user named that the chosen template cannot use
   ("Vettel's wins at Ferrari": the driver statistics cannot be limited to one team)
3. a statistic the user asked for that the chosen template does not return
   ("points of Leclerc and Sainz": the head-to-head only counts who finished ahead)
4. two questions in one message: we answer the first and say the second was not answered
"""
import re

from assistant import entities
from assistant.entities import norm
from assistant.templates import TEMPLATES

NOT_ANSWERED = "I haven't answered, so that I don't give you figures for a different question."

# 1. topics the graph has no data for
TOPICS = [
    (r'\b(champion|champions|championships|title|titles|standings)\b|\b(win|wins|won|winning)\b.*\bchampionship\b',
     "The knowledge graph has no championship standings or titles, so I can't say who won a championship or how "
     "many titles someone has. I can give race wins, podiums and points of a driver or a team, for example "
     '"How many wins did Michael Schumacher get in 2004?"'),
    (r'\b(last|next|previous) (year|season)\b|\bthis year\b',
     'I can\'t work out dates like "last year". Please name the season, for example "Who won the 2024 Monaco '
     'Grand Prix?" (the graph covers 1950 to 2024).'),
]

# what each template gives, in plain words
DESCRIBE = {
    'driver_season_stats': 'driver statistics (races, points, wins and podiums over seasons)',
    'driver_circuit_record': "a driver's record at one circuit (starts, wins, podiums, average and best finish)",
    'constructor_reliability': "a team's reliability (the share of its entries that finished)",
    'head_to_head': 'a head-to-head (who finished ahead in the races two drivers drove for the same team)',
    'constructor_season_stats': 'team statistics (races, points, wins and podiums over seasons)',
    'race_podium': 'race results (the top 3 of one race)',
    'circuit_info': 'circuit facts (where it is and the races held there)',
    'driver_qualifying': 'qualifying statistics (poles and Q3 appearances over seasons)',
    'race_grid_gains': 'grid gains (the drivers who gained the most places in one race)',
    'race_fastest_pit_stops': 'pit stop times (the fastest stops of one race)',
    'race_pit_stop_summary': 'pit stop counts (how many stops the drivers made in one race)',
    'season_overview': 'a season overview (races, drivers and teams in one season)',
}

# 2. which cache slots each template parameter uses
USES = {'driver_id': {'driver'}, 'driver2_id': {'driver2'}, 'constructor_id': {'team'}, 'circuit_id': {'circuit'},
        'year_from': {'years'}, 'year_to': {'years'}, 'year': {'years'}, 'race_id': {'race_name', 'circuit', 'years'}}

SLOT_WORDS = {'driver': 'one driver', 'driver2': 'a second driver', 'team': 'one team', 'circuit': 'one circuit',
              'years': 'the seasons you gave', 'race_name': 'one race'}

# 3. statistics people ask for, and the columns that answer them
MEASURES = [
    ('points', r'\bpoints\b', {'points'}),
    ('wins', r'\b(win|wins|won|winner|victory|victories)\b', {'wins', 'position'}),
    ('podiums', r'\b(podium|podiums)\b', {'podiums', 'position'}),
    ('pole positions', r'\b(pole|poles)\b', {'poles'}),
]


def unsupported_topic(message):
    text = norm(message)
    for pattern, answer in TOPICS:
        if re.search(pattern, text):
            return answer
    return None


def columns(template):
    return set(re.findall(r'\bAS (\w+)', TEMPLATES[template]['cypher']))


def slot_value(slot, cache):
    if slot == 'years':
        a, b = cache['year_from'], cache['year_to']
        return str(a) if a == b else '%s-%s' % (a, b)
    if slot == 'race_name':
        return cache['race_name']
    kind = 'driver' if slot == 'driver2' else slot
    return entities.name(kind, cache[slot])


def dropped(template, named, cache):
    """What the message named that this template cannot use, as text; '' when nothing is dropped."""
    used = set()
    for p in TEMPLATES[template]['params']:
        used |= USES[p]
    unused = [s for s in ['driver', 'driver2', 'team', 'circuit', 'race_name', 'years'] if s in named and s not in used]
    return ', '.join('%s (%s)' % (SLOT_WORDS[s], slot_value(s, cache)) for s in unused)


def missing_measures(template, message):
    """The statistics the message asks for that this template does not return."""
    text, have = norm(message), columns(template)
    return [name for name, pattern, cols in MEASURES if re.search(pattern, text) and not cols & have]


def partial_answer(template, named, cache, message):
    """A message explaining why we do not answer, or None when the template answers the whole question."""
    text = dropped(template, named, cache)
    if text:
        return "I can't answer that exactly. I can give %s, but not limited to %s. %s You can ask again without " \
               "that part." % (DESCRIBE[template], text, NOT_ANSWERED)
    measures = missing_measures(template, message)
    if measures:
        return "I can't answer that exactly. For this question I can give %s, which does not include %s. %s" \
               % (DESCRIBE[template], ' or '.join(measures), NOT_ANSWERED)
    return None


# 4. "Who won the 2019 German GP and what was the fastest pit stop?"
SECOND_QUESTION = r'\?\s+(?=\w)|,?\s+and\s+(?=(?:what|who|whose|how|which|where|when|did|does|was|were)\b)'


def split_questions(message):
    return [part.strip() for part in re.split(SECOND_QUESTION, message, flags=re.IGNORECASE) if part.strip()]
