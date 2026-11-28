"""The podium prediction: load the saved MS1 model, check the input, predict, explain.

Nothing here trains a model. Everything comes from MS3/models/ (written once by
notebooks/00_export_ms1_model.ipynb) and from the MS1 modeling table, which holds
the pre-race features MS1 computed without leakage.

Units, so nobody mixes them up:
- probability: 0 to 1 (shown as %)
- SHAP contribution: log-odds, the scale the logistic regression adds things up on.
  A contribution c multiplies the odds of a podium by e**c. It is NOT percentage points.
- LIME weight: the slope of a small local model fitted on probabilities; shown as a plot only.
"""
import json
import math
import re
from functools import lru_cache

import joblib
import numpy as np
import pandas as pd

from assistant.config import MS3_DIR

MODELS_DIR = MS3_DIR / 'models'
TABLE = MS3_DIR.parent / 'MS1' / 'data' / 'processed' / 'modeling_table.csv'

# label, unit/help text and kind for the form. kind: 'count' (whole number), 'number', 'share' (0 to 1), 'yes/no'
FEATURES = {
    'grid_position': ('Starting grid position', 'position on the grid, 1 = pole', 'count'),
    'grid_position_relative': ('Grid position relative to the field', 'grid position divided by the last grid slot of the race (0 to 1)', 'number'),
    'front_row_start': ('Starts from the front row', '1 = grid position 1 or 2', 'yes/no'),
    'grid_penalty_places': ('Grid penalty places', 'grid position minus qualifying position; negative = moved up', 'count'),
    'qualifying_gap_to_pole_percent': ('Qualifying gap to pole', 'percent slower than the pole lap', 'number'),
    'driver_races_before': ("Driver's earlier F1 races", 'number of earlier races', 'count'),
    'driver_podium_rate_last_5_races': ('Driver podium rate, last 5 races', 'share of the last 5 races on the podium (0 to 1)', 'share'),
    'driver_average_finish_last_5_races': ('Driver average finish, last 5 races', 'average finishing position', 'number'),
    'driver_retirement_rate_last_10_races': ('Driver retirement rate, last 10 races', 'share of the last 10 races not finished (0 to 1)', 'share'),
    'driver_career_podium_rate': ('Driver career podium rate', 'share of all earlier races on the podium (0 to 1)', 'share'),
    'driver_podium_rate_at_circuit': ('Driver podium rate at this circuit', 'share of earlier races here on the podium (0 to 1)', 'share'),
    'constructor_podium_rate_last_5_races': ('Team podium rate, last 5 races', 'average share of the team\'s cars on the podium (0 to 1)', 'share'),
    'constructor_average_finish_last_5_races': ('Team average finish, last 5 races', 'average finishing position of the team\'s cars', 'number'),
    'constructor_mechanical_retirement_rate_last_10_races': ('Team mechanical retirement rate, last 10 races', 'share of the team\'s cars stopped by a technical failure (0 to 1)', 'share'),
    'driver_points_share_before_race': ("Driver's points compared with the leader", "driver's points divided by the leader's points before this race (1 = leading)", 'share'),
    'driver_standing_position_before_race': ('Driver championship position before the race', 'position in the standings', 'count'),
    'driver_season_wins_before_race': ('Driver wins this season so far', 'number of wins', 'count'),
    'constructor_points_share_before_race': ("Team's points compared with the leading team", "team's points divided by the leading team's points (1 = leading)", 'share'),
    'constructor_standing_position_before_race': ('Team championship position before the race', 'position in the standings', 'count'),
    'driver_age': ('Driver age', 'years on race day', 'number'),
    'home_race': ('Home race', '1 = the race is in the driver\'s home country', 'yes/no'),
    'season_progress': ('Season progress', 'round number divided by the rounds in the season (0 to 1)', 'number'),
    'circuit_podium_rate_for_grid_group': ('Podium rate of this grid group at this circuit', 'share of earlier starters from the same grid group (1-3, 4-6, 7-10, 11+) who reached the podium here (0 to 1)', 'share'),
}


# ---------- loading the saved files (never training) ----------

@lru_cache(maxsize=1)
def saved():
    prep = json.load(open(MODELS_DIR / 'preprocessing.json'))
    return {
        'model': joblib.load(MODELS_DIR / 'podium_model.joblib'),
        'features': prep['features'],
        'medians': pd.Series(prep['medians']),
        'mean': pd.Series(prep['mean']),
        'std': pd.Series(prep['std']),
        'threshold': prep['threshold'],
        'background': pd.read_csv(MODELS_DIR / 'train_background.csv'),
        'importance': pd.read_csv(MODELS_DIR / 'shap_global_importance.csv'),
    }


@lru_cache(maxsize=1)
def table():
    """The MS1 modeling table: keys and the pre-race features only (never the podium column)."""
    features = saved()['features']
    return pd.read_csv(TABLE, usecols=['raceId', 'driverId', 'constructorId', 'circuitId', 'year', 'date'] + features)


@lru_cache(maxsize=1)
def valid_ranges():
    """Smallest and largest value MS1 ever recorded for each feature (1950-2024); shares and yes/no fixed."""
    data = table()
    ranges = {}
    for feature, (_, _, kind) in FEATURES.items():
        if kind == 'share':
            ranges[feature] = (0.0, 1.0)
        elif kind == 'yes/no':
            ranges[feature] = (0, 1)
        else:
            ranges[feature] = (float(data[feature].min()), float(data[feature].max()))
    return ranges


# ---------- checking the input ----------

def validate(values):
    """Return a list of clear error messages; an empty list means the input is fine."""
    errors = []
    for feature, (label, unit, kind) in FEATURES.items():
        value = values.get(feature)
        if value is None or value == '' or (isinstance(value, float) and math.isnan(value)):
            errors.append(label + ': a value is required.')
            continue
        try:
            value = float(value)
        except (TypeError, ValueError):
            errors.append(label + ': "' + str(value) + '" is not a number.')
            continue
        low, high = valid_ranges()[feature]
        if kind == 'yes/no' and value not in (0, 1):
            errors.append(label + ': must be 0 (no) or 1 (yes).')
        elif kind == 'count' and value != int(value):
            errors.append(label + ': must be a whole number.')
        elif value < low or value > high:
            errors.append('%s: %g is outside the valid range %g to %g (%s).' % (label, value, low, high, unit))
    # the front-row flag must agree with the grid position, as in MS1
    if not errors and int(float(values['front_row_start'])) != int(float(values['grid_position']) <= 2):
        errors.append('Starts from the front row: must be 1 exactly when the grid position is 1 or 2.')
    return errors


# ---------- predicting ----------

def scaled_row(values):
    s = saved()
    row = pd.DataFrame([{f: float(values[f]) for f in s['features']}])
    return (row - s['mean']) / s['std']


def predict(values):
    """Probability and class for one row. Refuses (returns the errors) when the input is not valid."""
    errors = validate(values)
    if errors:
        return {'ok': False, 'errors': errors}
    s = saved()
    probability = float(s['model'].predict_proba(scaled_row(values))[0, 1])
    return {'ok': True, 'probability': probability, 'podium': probability >= s['threshold'], 'threshold': s['threshold']}


def logit(p):
    return math.log(p / (1 - p))


def sigmoid(x):
    return 1 / (1 + math.exp(-x))


# ---------- explaining (same setup as MS1) ----------

@lru_cache(maxsize=1)
def shap_explainer():
    import shap
    s = saved()
    return shap.LinearExplainer(s['model'], s['background'])   # MS1: shap.LinearExplainer(lr, X_train_s)


def shap_contributions(values):
    """One row per feature: value, SHAP contribution (log-odds) and its effect on the odds (x e**contribution)."""
    s = saved()
    explanation = shap_explainer()(scaled_row(values))
    contributions = pd.DataFrame({
        'feature': s['features'],
        'label': [FEATURES[f][0] for f in s['features']],
        'value': [float(values[f]) for f in s['features']],
        'shap_log_odds': explanation.values[0],
    })
    contributions['odds_factor'] = np.exp(contributions['shap_log_odds'])
    base = float(np.ravel(explanation.base_values)[0])
    return contributions.sort_values('shap_log_odds', key=abs, ascending=False).reset_index(drop=True), base


def top_contributions(contributions, n=3):
    """The n strongest features pushing up and the n strongest pushing down."""
    up = contributions[contributions['shap_log_odds'] > 0].nlargest(n, 'shap_log_odds')
    down = contributions[contributions['shap_log_odds'] < 0].nsmallest(n, 'shap_log_odds')
    return up, down


def lime_weights(values, num_features=10):
    """LIME with the MS1 setup; a new explainer each time so the result does not depend on earlier calls."""
    from lime.lime_tabular import LimeTabularExplainer
    s = saved()
    explainer = LimeTabularExplainer(s['background'].values, feature_names=s['features'],
                                     class_names=['no podium', 'podium'], mode='classification', random_state=42)
    predict_fn = lambda a: s['model'].predict_proba(pd.DataFrame(a, columns=s['features']))
    explanation = explainer.explain_instance(scaled_row(values).iloc[0].values, predict_fn, num_features=num_features)
    return explanation


def global_importance(n=5):
    """The MS1 global SHAP finding: mean absolute SHAP value per feature on the validation seasons (log-odds)."""
    importance = saved()['importance'].head(n).copy()
    importance['label'] = [FEATURES[f][0] for f in importance['feature']]
    return importance


# ---------- the race, its facts before the start, and (separately) its real result ----------

def race_info(race_id, race_name=None, circuit_id=None, year=None):
    """Name, circuit and date of the race. A race not in the graph (e.g. 2025) gets 1 January of its
    year as the cut-off, so every graph fact used is from an earlier season."""
    from assistant.entities import lookups
    race = next((r for r in lookups()['races'] if r['id'] == race_id), None)
    if race:
        return {'race': race['name'] + ' ' + str(race['year']), 'circuit_id': race['circuit_id'], 'date': race['date']}
    if circuit_id is None and race_name:
        earlier = [r for r in lookups()['races'] if r['name'] == race_name]
        circuit_id = max(earlier, key=lambda r: r['year'])['circuit_id'] if earlier else None
    return {'race': (race_name or 'Race') + ' ' + str(year), 'circuit_id': circuit_id, 'date': str(year) + '-01-01'}


def supporting_facts(driver_id, team_id, circuit_id, before_date):
    """Graph facts for the explanation, only from races strictly before before_date."""
    from assistant.retrieval import retrieve
    facts = []
    if circuit_id is not None:
        facts += retrieve('driver_circuit_before', {'driver_id': driver_id, 'circuit_id': circuit_id, 'before_date': before_date})['rows']
    if team_id is not None:
        facts += retrieve('constructor_reliability_before', {'constructor_id': team_id, 'before_date': before_date})['rows']
    return facts


def actual_result(driver_id, race_id):
    """The real finish, for display after the prediction only. Never passed to the model or the prompt."""
    from assistant.retrieval import retrieve
    if race_id is None:
        return None
    rows = retrieve('actual_result', {'driver_id': driver_id, 'race_id': race_id})['rows']
    return rows[0] if rows else None


# ---------- filling the form ----------

def grid_from_message(message):
    """'starting from pole' -> 1, 'from P3' / 'starting third' / 'grid 5' -> that number; None if not said."""
    text = message.lower()
    if re.search(r'\bpole\b', text):
        return 1
    words = {'first': 1, 'second': 2, 'third': 3, 'fourth': 4, 'fifth': 5, 'sixth': 6, 'seventh': 7, 'eighth': 8,
             'ninth': 9, 'tenth': 10}
    match = re.search(r'\b(?:p|grid|grid position|position|starting|starts|start|from)\s*(\d{1,2})(?:st|nd|rd|th)?\b', text)
    if match:
        return int(match.group(1))
    match = re.search(r'\b(?:starting|starts|start|from|qualified|qualifies)\s+(?:in\s+)?(' + '|'.join(words) + r')\b', text)
    if match:
        return words[match.group(1)]
    return None


def prefill(driver_id, race_id, message=''):
    """Values for the 23 inputs and where each one came from.

    source per feature:
      'data'    - the pre-race value MS1 computed for this driver and race (known before the start)
      'user'    - said in the chat message (e.g. "starting from pole")
      'derived' - follows from a user value (front-row flag, relative grid)
      'default' - nothing known: the training median, shown in gray in the app
    """
    s = saved()
    data = table()
    row = data[(data['raceId'] == race_id) & (data['driverId'] == driver_id)] if race_id is not None else data.iloc[0:0]
    values, sources = {}, {}
    for f in s['features']:
        if len(row) and not pd.isna(row.iloc[0][f]):
            values[f], sources[f] = float(row.iloc[0][f]), 'data'
        else:
            values[f], sources[f] = float(s['medians'][f]), 'default'

    grid = grid_from_message(message)
    if grid is not None:
        values['grid_position'], sources['grid_position'] = float(grid), 'user'
        values['front_row_start'], sources['front_row_start'] = float(grid <= 2), 'derived'
        # the last grid slot of this race if we know it, otherwise 20 (the usual field size)
        field = data.loc[data['raceId'] == race_id, 'grid_position'].max() if len(row) else 20
        values['grid_position_relative'], sources['grid_position_relative'] = round(min(grid / field, 1.0), 3), 'derived'

    team = int(row.iloc[0]['constructorId']) if len(row) else None
    return values, sources, team
