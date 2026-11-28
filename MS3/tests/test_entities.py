"""Stage 5 check: entity extraction finds real MS2 entities in the ways people write them."""
import pytest

from assistant.entities import extract, find_years, norm

# ids from the MS2 CSVs
HAMILTON, DUNCAN_HAMILTON, LECLERC, NORRIS, RICCIARDO = 1, 708, 844, 846, 817
MAX_VERSTAPPEN, JOS_VERSTAPPEN = 830, 50
MICHAEL_SCHUMACHER, RALF_SCHUMACHER, MICK_SCHUMACHER = 30, 23, 854
RAIKKONEN, PEREZ = 8, 815
MCLAREN, WILLIAMS, RED_BULL, MERCEDES, ASTON_MARTIN, FERRARI = 1, 3, 9, 131, 117, 6
SILVERSTONE, MONZA, INTERLAGOS, AMERICAS, RED_BULL_RING, ALBERT_PARK, MONACO, SPA, CATALUNYA = 9, 14, 18, 69, 70, 1, 6, 13, 4


# ---------- drivers ----------

@pytest.mark.parametrize('message, expected', [
    ('How many podiums did Charles Leclerc get?', [[LECLERC]]),   # full name
    ('How many podiums did Leclerc get?', [[LECLERC]]),           # surname
    ('leclerc podiums', [[LECLERC]]),                             # lower case
    ('Kimi Räikkönen career wins', [[RAIKKONEN]]),                # accents
    ('kimi raikkonen career wins', [[RAIKKONEN]]),                # accents left out
    ('How many wins did Checo get?', [[PEREZ]]),                  # nickname
    ('Norris or Ricciardo?', [[NORRIS], [RICCIARDO]]),            # two drivers, in the order written
    ('Max Verstappen wins', [[MAX_VERSTAPPEN]]),                  # a full name settles a shared surname
])
def test_driver_names(message, expected):
    assert extract(message)['drivers'] == expected


@pytest.mark.parametrize('message, candidates', [
    ('How many wins does Schumacher have?', {MICHAEL_SCHUMACHER, RALF_SCHUMACHER, MICK_SCHUMACHER}),
    ('Verstappen podiums', {MAX_VERSTAPPEN, JOS_VERSTAPPEN}),
    ('Hamilton wins', {HAMILTON, DUNCAN_HAMILTON}),
])
def test_shared_surnames_return_every_candidate(message, candidates):
    assert set(extract(message)['drivers'][0]) == candidates


def test_everyday_words_are_not_drivers():
    # Driver, May and Speed are real surnames, but here they are ordinary words
    found = extract('Which driver had the best speed in May?')
    assert 'drivers' not in found


# ---------- teams ----------

@pytest.mark.parametrize('message, team', [
    ('How many points did Red Bull score?', RED_BULL),
    ('How many points did redbull score?', RED_BULL),        # compact alias
    ('red bull racing points', RED_BULL),
    ('mercedes amg points', MERCEDES),                        # alias from MS3
    ('merc wins', MERCEDES),
    ('Aston Martin points in 2023', ASTON_MARTIN),
    ('Scuderia Ferrari wins', FERRARI),
])
def test_team_names_and_aliases(message, team):
    assert extract(message)['team'] == [team]


def test_aston_is_a_team_alias_and_a_driver_surname():
    # Bill Aston raced in the 1950s, so "Aston" is left for the session to decide
    found = extract('Aston points in 2023')
    assert found['both'][0]['team'] == [ASTON_MARTIN] and found['both'][0]['driver']


def test_team_that_is_also_a_surname_is_left_for_the_session():
    found = extract('Who finished ahead more often, Norris or Ricciardo at McLaren?')
    assert found['drivers'] == [[NORRIS], [RICCIARDO]]
    assert found['both'][0]['team'] == [MCLAREN]


def test_march_the_month_is_not_the_march_team():
    assert 'team' not in extract('Who won in March 2021?')


# ---------- circuits ----------

@pytest.mark.parametrize('message, circuit', [
    ('Hamilton at Silverstone', SILVERSTONE),
    ('races at Monza', MONZA),
    ('Where is Interlagos?', INTERLAGOS),            # circuit ref
    ('races held in Sao Paulo', INTERLAGOS),         # city
    ('Who won in Austin?', AMERICAS),                # city
    ('races at COTA', AMERICAS),                     # alias
    ('Albert Park winners', ALBERT_PARK),
    ('races in Melbourne', ALBERT_PARK),             # city
    ('races in Monte Carlo', MONACO),                # city, written without the dash
    ('Spa-Francorchamps winners', SPA),
])
def test_circuit_names_and_cities(message, circuit):
    assert extract(message)['circuit'] == [circuit]


def test_red_bull_ring_is_a_circuit_and_red_bull_a_team():
    found = extract('How did Red Bull do at the Red Bull Ring?')
    assert found['circuit'] == [RED_BULL_RING] and found['team'] == [RED_BULL]


def test_a_city_with_several_circuits_returns_all_of_them():
    assert CATALUNYA in extract('races in Barcelona')['circuit'] and len(extract('races in Barcelona')['circuit']) == 3
    assert len(extract('races in Las Vegas')['circuit']) == 2


def test_george_russell_is_not_prince_george_circuit():
    found = extract('George Russell wins')
    assert 'circuit' not in found and len(found['drivers']) == 1


# ---------- races ----------

@pytest.mark.parametrize('message, race_name', [
    ('Who won the 2019 German Grand Prix?', 'German Grand Prix'),
    ('Who won the German GP in 2019?', 'German Grand Prix'),
    ('Who won the Brazil GP in 2008?', 'Brazilian Grand Prix'),        # country instead of adjective
    ('fastest pit stop at the 2023 Qatar Grand Prix', 'Qatar Grand Prix'),
])
def test_grand_prix_names(message, race_name):
    assert extract(message)['race_name'] == race_name


# ---------- seasons ----------

@pytest.mark.parametrize('message, years', [
    ('in 2022', (2022, 2022)),
    ('before 2020', (1950, 2019)),
    ('after 2015', (2016, 2024)),
    ('since 2015', (2015, 2024)),
    ('between 2014 and 2021', (2014, 2021)),
    ('from 2014 to 2021', (2014, 2021)),
    ('2014-2021', (2014, 2021)),
    ('in his career', (1950, 2024)),
    ('all time', (1950, 2024)),
    ('How many wins?', None),
])
def test_seasons(message, years):
    assert find_years(norm(message)) == years
