"""Find drivers, teams, circuits, races and seasons in a user message.

The names come from the graph itself (read-only), so every match is a real
MS2 node. This module only *finds candidates*. When a name fits more than one
driver or circuit, it returns all of them; session.py then asks the user
instead of guessing.
"""
import copy
import re
import unicodedata
from functools import lru_cache

from assistant import graph

FIRST_YEAR, LAST_YEAR = 1950, 2024   # seasons in the MS2 graph

# ---------- extra names people use ----------

TEAM_ALIASES = {
    'redbull': 'red_bull', 'red bull racing': 'red_bull',
    'mercedes amg': 'mercedes', 'merc': 'mercedes', 'amg': 'mercedes',
    'scuderia ferrari': 'ferrari',
    'aston': 'aston_martin', 'astonmartin': 'aston_martin',
    'haas': 'haas', 'alpine': 'alpine',
    'alfa': 'alfa', 'kick sauber': 'sauber',
    'racing bulls': 'rb', 'vcarb': 'rb', 'visa cash app rb': 'rb',
    'tororosso': 'toro_rosso', 'alpha tauri': 'alphatauri',
    'force india': 'force_india', 'racing point': 'racing_point',
}

CIRCUIT_ALIASES = {
    'cota': 'americas', 'circuit of the americas': 'americas',
    'barcelona': 'catalunya', 'catalunya': 'catalunya',   # Barcelona also matches Montjuic and Pedralbes
    'singapore': 'marina_bay', 'lusail': 'losail', 'qatar': 'losail',
    'spa francorchamps': 'spa', 'paul ricard': 'ricard', 'gilles villeneuve': 'villeneuve',
    'hermanos rodriguez': 'rodriguez', 'algarve': 'portimao', 'yas marina': 'yas_marina',
    'nordschleife': 'nurburgring', 'osterreichring': 'red_bull_ring',
}

# "Brazil GP" means the Brazilian Grand Prix
COUNTRY_TO_GP = {
    'brazil': 'brazilian', 'britain': 'british', 'uk': 'british', 'italy': 'italian', 'germany': 'german',
    'spain': 'spanish', 'japan': 'japanese', 'hungary': 'hungarian', 'australia': 'australian',
    'austria': 'austrian', 'belgium': 'belgian', 'canada': 'canadian', 'china': 'chinese',
    'france': 'french', 'mexico': 'mexican', 'netherlands': 'dutch', 'holland': 'dutch',
    'usa': 'united states', 'us': 'united states', 'america': 'united states', 'saudi': 'saudi arabian',
    'saudi arabia': 'saudi arabian', 'russia': 'russian', 'portugal': 'portuguese', 'turkey': 'turkish',
    'malaysia': 'malaysian', 'korea': 'korean', 'india': 'indian', 'styria': 'styrian', 'tuscany': 'tuscan',
    'brasil': 'brazilian', 'south africa': 'south african', 'argentina': 'argentine',
}
# "Imola GP" is left out on purpose: both the San Marino and the Emilia Romagna GP were held there,
# so Imola + a year is looked up as circuit + season instead

DRIVER_NICKNAMES = {'checo': 'perez', 'kimi': 'raikkonen', 'schumi': 'michael_schumacher', 'ham': 'hamilton'}

# real surnames that are also everyday words; they only count as part of a full name
COMMON_WORD_SURNAMES = {'driver', 'speed', 'may', 'green', 'cross', 'ward', 'bell', 'brown', 'rose'}

# team names that are everyday words
COMMON_WORD_TEAMS = {'march', 'life', 'shadow', 'eagle', 'arrows', 'spirit', 'token', 'pacific', 'virgin'}

# circuit refs that are also first names or common words
BAD_CIRCUIT_KEYS = {'george', 'charade'}


def norm(text):
    """Lowercase, no accents, no punctuation: 'Räikkönen' -> 'raikkonen', 'Monte-Carlo' -> 'monte carlo'."""
    # unicode dashes and special spaces (e.g. "2019‑03‑17" with non-breaking hyphens) become spaces,
    # instead of being deleted, so "2019-03-17" still matches
    text = re.sub(r'[‐-―−   ]', ' ', str(text))
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', text).split())


def find(key, text):
    """Position of key as whole words in text, or -1."""
    match = re.search(r'\b' + re.escape(key) + r'\b', text)
    return match.start() if match else -1


def blank(key, text):
    """Remove every copy of a matched name, so it is not matched again as something else
    (a second "Lewis Hamilton" must not become the drivers "Lewis" and "Hamilton")."""
    return re.sub(r'\b' + re.escape(key) + r'\b', ' ', text)


# ---------- the names, loaded once from the graph ----------

@lru_cache(maxsize=1)
def lookups():
    drivers = graph.run('''
        MATCH (d:Driver) OPTIONAL MATCH (d)<-[:BY_DRIVER]-(:Result)-[:FOR_RACE]->(ra:Race)
        RETURN d.driverId AS id, d.forename AS forename, d.surname AS surname, d.driverRef AS ref,
               min(ra.year) AS first_year, max(ra.year) AS last_year, count(ra) AS entries''')
    teams = graph.run('''
        MATCH (c:Constructor) OPTIONAL MATCH (c)<-[:FOR_CONSTRUCTOR]-(:Result)-[:FOR_RACE]->(ra:Race)
        RETURN c.constructorId AS id, c.constructor_name AS name, c.constructorRef AS ref,
               min(ra.year) AS first_year, max(ra.year) AS last_year, count(ra) AS entries''')
    circuits = graph.run('''
        MATCH (c:Circuit) OPTIONAL MATCH (ra:Race)-[:AT_CIRCUIT]->(c)
        RETURN c.circuitId AS id, c.circuit_name AS name, c.circuitRef AS ref, c.circuit_loc AS location,
               min(ra.year) AS first_year, max(ra.year) AS last_year''')
    races = graph.run('MATCH (ra:Race)-[:AT_CIRCUIT]->(c:Circuit) RETURN ra.raceId AS id, ra.name AS name, ra.year AS year, '
                      'toString(ra.date) AS date, c.circuitId AS circuit_id')

    by_id = {'driver': {d['id']: d for d in drivers}, 'team': {t['id']: t for t in teams},
             'circuit': {c['id']: c for c in circuits}}
    for d in drivers:
        d['label'] = d['forename'] + ' ' + d['surname']
    for c in circuits:
        c['label'] = c['name']
    for t in teams:
        t['label'] = t['name']

    # every way to write each name -> the ids it can mean
    driver_full, driver_surname = {}, {}
    for d in drivers:
        driver_full.setdefault(norm(d['label']), []).append(d['id'])
        if norm(d['surname']) not in COMMON_WORD_SURNAMES:
            driver_surname.setdefault(norm(d['surname']), []).append(d['id'])
    ref_to_driver = {d['ref']: d['id'] for d in drivers}
    for nick, ref in DRIVER_NICKNAMES.items():
        driver_full[nick] = [ref_to_driver[ref]]

    team_names = {}
    for t in teams:
        if norm(t['name']) not in COMMON_WORD_TEAMS:
            team_names.setdefault(norm(t['name']), []).append(t['id'])
    ref_to_team = {t['ref']: t['id'] for t in teams}
    for alias, ref in TEAM_ALIASES.items():
        team_names[alias] = [ref_to_team[ref]]

    circuit_names = {}
    for c in circuits:
        for key in {norm(c['name']), norm(c['ref'].replace('_', ' ')), norm(c['location'])} - BAD_CIRCUIT_KEYS:
            circuit_names.setdefault(key, [])
            if c['id'] not in circuit_names[key]:
                circuit_names[key].append(c['id'])
    ref_to_circuit = {c['ref']: c['id'] for c in circuits}
    for alias, ref in CIRCUIT_ALIASES.items():
        circuit_names.setdefault(alias, [])
        if ref_to_circuit[ref] not in circuit_names[alias]:
            circuit_names[alias].append(ref_to_circuit[ref])

    # "german grand prix" / "german gp" -> "German Grand Prix"
    gp_names = {}
    for name in {r['name'] for r in races}:
        key = norm(name.replace('Grand Prix', ''))
        gp_names[key + ' grand prix'] = name
        gp_names[key + ' gp'] = name
        if 'Grand Prix' not in name:   # e.g. "Indianapolis 500"
            gp_names[norm(name)] = name
    for country, adjective in COUNTRY_TO_GP.items():
        if adjective + ' grand prix' in gp_names:
            gp_names[country + ' grand prix'] = gp_names[adjective + ' grand prix']
            gp_names[country + ' gp'] = gp_names[adjective + ' grand prix']

    return {'by_id': by_id, 'races': races, 'driver_full': driver_full, 'driver_surname': driver_surname,
            'team_names': team_names, 'circuit_names': circuit_names, 'gp_names': gp_names}


# ---------- seasons ----------

YEAR = r'(19[5-9]\d|20[0-3]\d)'


def find_years(text):
    """Return (year_from, year_to) or None. 'before 2020' -> (1950, 2019)."""
    patterns = [
        (r'between ' + YEAR + r' and ' + YEAR, lambda a, b: (int(a), int(b))),
        (r'from ' + YEAR + r' (?:to|until|till) ' + YEAR, lambda a, b: (int(a), int(b))),
        (YEAR + r' ?(?:-|to) ?' + YEAR, lambda a, b: (int(a), int(b))),
        (r'before ' + YEAR, lambda a: (FIRST_YEAR, int(a) - 1)),
        (r'(?:until|up to) ' + YEAR, lambda a: (FIRST_YEAR, int(a))),
        (r'after ' + YEAR, lambda a: (int(a) + 1, LAST_YEAR)),
        (r'since ' + YEAR, lambda a: (int(a), LAST_YEAR)),
    ]
    for pattern, make in patterns:
        match = re.search(pattern, text)
        if match:
            return make(*match.groups())

    years = [int(y) for y in re.findall(r'\b' + YEAR + r'\b', text)]
    if years:
        return min(years), max(years)
    if re.search(r'\b(career|all time|ever|in total|overall|all seasons)\b', text):
        return FIRST_YEAR, LAST_YEAR
    return None


# ---------- everything at once ----------

def extract(message):
    """Find every entity in one message (cached: the same text always gives the same entities)."""
    return copy.deepcopy(_extract(message))


@lru_cache(maxsize=20000)
def _extract(message):
    """Find every entity in one message.

    Returns a dict with only the things the message names:
      drivers   - list (in the order written) of candidate id lists
      team      - candidate id list
      both      - names that are a team AND a driver surname: {'team': [...], 'driver': [...]}
      circuit   - candidate id list
      race_name - a Grand Prix name, e.g. 'German Grand Prix'
      years     - (year_from, year_to)
    """
    names = lookups()
    text = norm(message)
    found = {}

    years = find_years(text)
    if years:
        found['years'] = years

    # 1. Grand Prix names first ("Monaco GP" is a race, not just the circuit)
    for key in sorted(names['gp_names'], key=len, reverse=True):
        if find(key, text) >= 0:
            found['race_name'] = names['gp_names'][key]
            text = blank(key, text)
            break

    # 2. circuits ("Red Bull Ring" is a circuit, not the team)
    for key in sorted(names['circuit_names'], key=len, reverse=True):
        if find(key, text) >= 0:
            found['circuit'] = names['circuit_names'][key]
            text = blank(key, text)
            break

    # 3. full driver names and nicknames, remembering where they were written
    drivers = []
    for key in sorted(names['driver_full'], key=len, reverse=True):
        pos = find(key, text)
        if pos >= 0:
            drivers.append((pos, names['driver_full'][key]))
            text = blank(key, text)

    # 4. team names, longest first ("red bull racing" before "red bull");
    #    also "redbull" style: the name with its spaces removed
    for key in sorted(names['team_names'], key=len, reverse=True):
        compact = key.replace(' ', '')
        hit = key if find(key, text) >= 0 else (compact if compact != key and find(compact, text) >= 0 else None)
        if hit:
            if key in names['driver_surname']:
                # e.g. "McLaren": a team and a driver surname; session.py decides from the question
                found.setdefault('both', []).append({'team': names['team_names'][key], 'driver': names['driver_surname'][key],
                                                     'pos': find(hit, text)})
            elif 'team' not in found:
                found['team'] = names['team_names'][key]
            text = blank(hit, text)

    # 5. surnames left over
    for key in sorted(names['driver_surname'], key=len, reverse=True):
        pos = find(key, text)
        if pos >= 0:
            drivers.append((pos, names['driver_surname'][key]))
            text = blank(key, text)

    if drivers:
        found['drivers'] = [ids for pos, ids in sorted(drivers)]
    return found


# ---------- masking, for the embedding classifier ----------

def mask(message):
    """Replace names with neutral words: 'Leclerc podiums at Monza in 2022' -> 'the driver podiums at the circuit in the year'.

    Without this, sentence embeddings group questions by the names they share
    instead of by what they ask (see notebooks/01_intent_eval.ipynb).
    """
    names = lookups()
    text = norm(message)
    text = re.sub(r'\b' + YEAR + r'\b', 'the year', text)
    # pronouns point back to a driver or team, so they are masked the same way as names
    text = re.sub(r'\b(he|him)\b', 'the driver', text)
    text = re.sub(r'\bhis\b', 'the driver s', text)
    text = re.sub(r'\b(they|them|their)\b', 'the team', text)
    groups = [(names['gp_names'], 'the race'), (names['circuit_names'], 'the circuit'),
              (names['driver_full'], 'the driver'), (names['team_names'], 'the team'),
              (names['driver_surname'], 'the driver')]
    for keys, placeholder in groups:
        for key in sorted(keys, key=len, reverse=True):
            if key in ('the', 'the year'):
                continue
            text = re.sub(r'\b' + re.escape(key) + r'\b', placeholder, text)
    return re.sub(r'\b(the )+the\b', 'the', text)   # "the the year" -> "the year"


# ---------- helpers for session.py ----------

def label(kind, entity_id):
    """'Lewis Hamilton (2007-2024)' style text for clarifying questions and the cache view."""
    item = lookups()['by_id'][kind][entity_id]
    if item.get('first_year'):
        return item['label'] + ' (' + str(item['first_year']) + '-' + str(item['last_year']) + ')'
    return item['label']


def mostly_a_team(item):
    """For a name that is a team AND a driver surname ("McLaren", "Prost"): True if the graph has
    more race entries for the team than for the driver(s) of that name."""
    by_id = lookups()['by_id']
    team_entries = max(by_id['team'][i]['entries'] for i in item['team'])
    driver_entries = max(by_id['driver'][i]['entries'] for i in item['driver'])
    return team_entries >= driver_entries


def name(kind, entity_id):
    return lookups()['by_id'][kind][entity_id]['label']


def active_in(kind, ids, year_from, year_to):
    """Keep only the candidates that raced in the given seasons."""
    by_id = lookups()['by_id'][kind]
    return [i for i in ids if by_id[i]['first_year'] and by_id[i]['first_year'] <= year_to and by_id[i]['last_year'] >= year_from]


def races_for(race_name, circuit_id, year):
    """Race ids for a Grand Prix name (or a circuit) in one season."""
    races = lookups()['races']
    if race_name:
        return [r for r in races if r['name'] == race_name and r['year'] == year]
    return [r for r in races if r['circuit_id'] == circuit_id and r['year'] == year]
