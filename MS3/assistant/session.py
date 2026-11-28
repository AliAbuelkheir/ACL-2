"""The conversation state: cached intent and entities, follow-ups and clarifying questions.

How a turn works (Session.turn):
1. An out-of-scope message changes nothing in the cache.
2. If we asked a clarifying question last turn, try to read the answer.
3. A message with no new intent (intent=None) is a follow-up: it keeps the cached
   intent and entities ("And in 2020?", "What about Norris?").
   A new, complete question starts fresh and keeps only what it points back to
   ("he" -> the cached driver, "that season" -> the cached seasons).
4. Every entity the message names replaces only that slot of the cache.
5. A name that fits several drivers or circuits -> ask, never guess.
6. A missing entity -> ask for it.
7. Otherwise return the template and its parameters, ready for retrieval.
"""
import re

from assistant import entities
from assistant.entities import FIRST_YEAR, LAST_YEAR, norm
from assistant.templates import TEMPLATES

OUT_OF_SCOPE = 'out_of_scope'
PREDICTION = 'podium_prediction'

# the templates of each graph intent (two intents have a choice)
INTENT_TEMPLATES = {
    'driver_season_stats': ['driver_season_stats'],
    'driver_circuit_record': ['driver_circuit_record'],
    'constructor_reliability': ['constructor_reliability'],
    'head_to_head': ['head_to_head'],
    'constructor_season_stats': ['constructor_season_stats'],
    'race_result': ['race_podium'],
    'circuit_info': ['circuit_info'],
    'qualifying': ['driver_qualifying', 'race_grid_gains'],
    'pit_stops': ['race_fastest_pit_stops', 'race_pit_stop_summary'],
    'season_overview': ['season_overview'],
}

TEAM_INTENTS = {'constructor_reliability', 'constructor_season_stats'}

ASK = {
    'driver': 'Which driver do you mean?',
    'driver2': 'Which second driver should I compare with?',
    'team': 'Which team do you mean?',
    'circuit': 'Which circuit do you mean?',
    'race': 'Which race do you mean? Please give the Grand Prix (or the circuit) and the season.',
    'year': 'Which season do you mean?',
}

# which kind of entity sits in each cache slot
KIND = {'driver': 'driver', 'driver2': 'driver', 'team': 'team', 'circuit': 'circuit'}

# words in a new, complete question that point back to something cached
REFERENCES = {
    r'\b(he|him|his|himself)\b': ['driver'],
    r'\b(they|them|their|that team|this team|the same team)\b': ['team'],
    r'\b(that circuit|that track|this circuit|this track|the same circuit|the same track)\b': ['circuit'],
    r'\b(that race|this race|that grand prix|that gp|the same race)\b': ['race_name', 'circuit', 'year_from', 'year_to'],
    r'\b(that season|that year|this season|the same season|the same year|then)\b': ['year_from', 'year_to'],
}


class Session:
    def __init__(self):
        self.intent = None
        self.template = None
        self.cache = {}        # driver, driver2, team, circuit, race_name, year_from, year_to
        self.pending = None    # a clarifying question we are waiting on: {'slot', 'options': [(value, label)]}
        self.named_now = set()  # slots the current message named
        self.followup = False   # True when this turn keeps the previous intent
        self.pointed_at = set() # slots a new question points back to ("he", "that season")

    # ---------- one turn ----------

    def turn(self, intent, message):
        """intent comes from the classifier; None means a follow-up that names no new intent."""
        if intent == OUT_OF_SCOPE:
            return {'status': 'out_of_scope'}   # the cache stays exactly as it was

        followup = intent is None
        found = entities.extract(message)
        self.named_now = set()
        self.pointed_at = set()

        # the user may be answering our last clarifying question
        if self.pending:
            value = pick_option(self.pending['options'], message)
            slot = self.pending['slot']
            self.pending = None
            if value is not None:
                self.cache[slot] = value
                self.named_now.add(slot)
                followup = True   # carry on with the question we asked about
                found = {}        # the message was only the answer ("Lewis" is also a surname!)

        self.followup = followup
        if followup:
            intent = self.intent
        else:
            # a new, complete question: keep only what it points back to ("he", "that season")
            self.cache = self.referenced_slots(norm(message))
        if intent is None:
            return self.ask('What would you like to know about Formula 1?', None)
        self.intent = intent

        self.merge(found, followup)
        self.template = self.pick_template(intent, norm(message), followup)

        question = self.resolve_candidates()
        if question:
            return self.ask(question, intent)

        # "that season" / "that team" pointed at something we do not have: ask for it
        for slot in self.pointed_at:
            if slot not in self.cache:
                return self.ask(ASK['year'] if slot == 'year_from' else ASK.get(slot, ASK['race']), intent)

        if intent == PREDICTION:
            return self.prediction()

        params, missing, defaults = self.params_for(self.template)
        if missing:
            return self.ask(missing, intent)
        return {'status': 'ready', 'intent': intent, 'template': self.template, 'params': params, 'defaults': defaults}

    def ask(self, question, intent):
        return {'status': 'clarify', 'intent': intent, 'question': question}

    def referenced_slots(self, text):
        """The cached slots a new question points back to; everything else is dropped.

        Also remembers which slots were pointed at, so that "that season" with no
        season in the cache is asked about instead of quietly becoming "all seasons".
        """
        keep, self.pointed_at = {}, set()
        for pattern, slots in REFERENCES.items():
            if re.search(pattern, text):
                self.pointed_at.add(slots[0])
                keep.update({s: self.cache[s] for s in slots if s in self.cache})
        return keep

    # ---------- step 4: put what the message named into the cache ----------

    def merge(self, found, followup):
        if 'years' in found:
            self.cache['year_from'], self.cache['year_to'] = found['years']
            self.named_now.add('years')
        if 'race_name' in found:
            self.cache['race_name'] = found['race_name']
            self.named_now.add('race_name')
        if 'circuit' in found:
            self.cache['circuit'] = found['circuit']
            self.named_now.add('circuit')
            if 'race_name' not in found:
                self.cache.pop('race_name', None)   # "What about Monza?" -> the race is now found by circuit
        if 'team' in found:
            self.cache['team'] = found['team']
            self.named_now.add('team')

        drivers = list(found.get('drivers', []))
        needed = 2 if self.intent == 'head_to_head' else 1
        for item in found.get('both', []):
            # "McLaren" is a team and a driver surname: fill the slot the question still needs
            if self.intent in TEAM_INTENTS or len(drivers) >= needed:
                self.cache['team'] = item['team']
                self.named_now.add('team')
            else:
                drivers.append(item['driver'])

        if len(drivers) >= 2:
            self.cache['driver'], self.cache['driver2'] = drivers[0], drivers[1]
            self.named_now |= {'driver', 'driver2'}
        elif len(drivers) == 1:
            # in a head-to-head follow-up, "What about Sainz?" swaps the second driver
            slot = 'driver2' if followup and self.intent == 'head_to_head' and 'driver2' in self.cache else 'driver'
            self.cache[slot] = drivers[0]
            self.named_now.add(slot)

    # ---------- step 5: a name that fits several entities ----------

    def resolve_candidates(self):
        """Turn candidate lists into one id, or return a clarifying question."""
        for slot in ['driver', 'driver2', 'team', 'circuit']:
            ids = self.cache.get(slot)
            if not isinstance(ids, list):
                continue
            if len(ids) > 1 and 'year_from' in self.cache:
                # only keep the ones that raced in the seasons the user asked about
                active = entities.active_in(KIND[slot], ids, self.cache['year_from'], self.cache['year_to'])
                ids = active or ids
            if len(ids) == 1:
                self.cache[slot] = ids[0]
                continue
            self.cache.pop(slot)
            options = [(i, entities.label(KIND[slot], i)) for i in ids]
            self.pending = {'slot': slot, 'options': options}
            return 'Which one do you mean: ' + ' or '.join(text for _, text in options) + '?'
        return None

    # ---------- which template inside an intent ----------

    def pick_template(self, intent, text, followup):
        options = INTENT_TEMPLATES.get(intent, [None])
        if len(options) == 1:
            return options[0]
        if intent == 'qualifying':
            if re.search(r'\b(gain|gained|gains|places|grid|climbed|moved up)\b', text):
                return 'race_grid_gains'
            if re.search(r'\b(pole|poles|q3|qualifying|qualified)\b', text):
                return 'driver_qualifying'
        if intent == 'pit_stops':
            if re.search(r'\b(average|how many|number of|per driver|most stops)\b', text):
                return 'race_pit_stop_summary'
            if re.search(r'\b(fastest|quickest|slowest|shortest)\b', text):
                return 'race_fastest_pit_stops'
        if followup and self.template in options:
            return self.template   # "And in 2022?" keeps the same kind of question
        return options[0]

    # ---------- step 6: build the parameters, or say what is missing ----------

    def single_year(self):
        if 'year_from' in self.cache and self.cache['year_from'] == self.cache['year_to']:
            return self.cache['year_from']
        return None

    def find_race(self):
        """Return (race_id or None, question or None)."""
        year = self.single_year()
        race_name, circuit = self.cache.get('race_name'), self.cache.get('circuit')
        if not race_name and not circuit:
            return None, ASK['race']
        if year is None:
            return None, ASK['year']
        races = entities.races_for(race_name, circuit, year)
        if len(races) > 1:   # e.g. Silverstone 2020 had two races
            self.pending = {'slot': 'race_name', 'options': [(r['name'], r['name'] + ' ' + str(year)) for r in races]}
            self.cache.pop('race_name', None)
            return None, 'Which one do you mean: ' + ' or '.join(r['name'] + ' ' + str(year) for r in races) + '?'
        if not races:
            return None, None   # no such race: the template then returns no rows -> "no data"
        return races[0]['id'], None

    def params_for(self, template):
        params, defaults = {}, []
        for p in TEMPLATES[template]['params']:
            if p == 'driver_id':
                if 'driver' not in self.cache:
                    return None, ASK['driver'], []
                params[p] = self.cache['driver']
            elif p == 'driver2_id':
                if 'driver2' not in self.cache:
                    return None, ASK['driver2'], []
                params[p] = self.cache['driver2']
            elif p == 'constructor_id':
                if template == 'head_to_head':
                    # the team is optional here; a fresh head-to-head question does not inherit
                    # a team from an older, unrelated question, but a follow-up keeps it
                    use_team = 'team' in self.named_now or self.followup
                    params[p] = self.cache.get('team') if use_team else None
                elif 'team' not in self.cache:
                    return None, ASK['team'], []
                else:
                    params[p] = self.cache['team']
            elif p == 'circuit_id':
                if 'circuit' not in self.cache:
                    return None, ASK['circuit'], []
                params[p] = self.cache['circuit']
            elif p in ('year_from', 'year_to'):
                if p not in self.cache:
                    defaults.append(p)
                params[p] = self.cache.get(p, FIRST_YEAR if p == 'year_from' else LAST_YEAR)
            elif p == 'year':
                if self.single_year() is None:
                    return None, ASK['year'], []
                params[p] = self.single_year()
            elif p == 'race_id':
                race_id, question = self.find_race()
                if question:
                    return None, question, []
                params[p] = race_id
        return params, None, defaults

    def prediction(self):
        """The podium-prediction intent: hand the driver and race to the prediction view."""
        if 'driver' not in self.cache:
            return self.ask(ASK['driver'], PREDICTION)
        race_id, question = self.find_race()
        if question:
            return self.ask(question, PREDICTION)
        return {'status': 'prediction', 'intent': PREDICTION, 'driver_id': self.cache['driver'], 'race_id': race_id,
                'race_name': self.cache.get('race_name'), 'circuit_id': self.cache.get('circuit'), 'year': self.single_year()}

    # ---------- for the sidebar in the app ----------

    def cache_view(self):
        view = {'intent': self.intent, 'template': self.template}
        for slot in ['driver', 'driver2', 'team', 'circuit']:
            if isinstance(self.cache.get(slot), int):
                view[slot] = entities.name(KIND[slot], self.cache[slot])
        if 'race_name' in self.cache:
            view['race'] = self.cache['race_name']
        if 'year_from' in self.cache:
            a, b = self.cache['year_from'], self.cache['year_to']
            view['seasons'] = str(a) if a == b else str(a) + '-' + str(b)
        return view


def pick_option(options, message):
    """Read the answer to 'Which one do you mean: A or B?'. Returns the chosen value or None."""
    text = norm(message)
    if re.fullmatch(r'(1|first|the first|first one|the first one)', text):
        return options[0][0]
    if re.fullmatch(r'(2|second|the second|second one|the second one)', text):
        return options[1][0]
    labels = [norm(re.sub(r'\(.*\)', '', label)) for _, label in options]
    chosen = []
    for (value, _), label in zip(options, labels):
        others = set(' '.join(l for l in labels if l != label).split())
        own_words = set(label.split()) - others   # e.g. 'lewis' for Lewis Hamilton vs Duncan Hamilton
        if own_words & set(text.split()):
            chosen.append(value)
    return chosen[0] if len(chosen) == 1 else None
