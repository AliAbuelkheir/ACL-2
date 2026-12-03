"""Stage 8 check: the podium prediction (no LLM here; see test_explain.py)."""
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sklearn.linear_model import LogisticRegression

from assistant import predictor

TABLE = pd.read_csv('../MS1/data/processed/modeling_table.csv')
FEATURES = predictor.saved()['features']

# (driver, race) cases from the MS1 data, and what the model predicts for them
CASES = {
    'Verstappen, Bahrain 2023 (pole)': (830, 1098),
    'Leclerc, Bahrain 2022 (pole)': (844, 1074),
    'Sargeant, Bahrain 2023 (P16)': (858, 1098),
    'Norris, Miami 2024 (P5)': (846, 1126),
    'Hamilton, British GP 2024 (P2)': (1, 1132),
    'Russell, Hungarian GP 2022 (pole)': (847, 1086),
}


def ms1_probability(driver_id, race_id):
    """The MS1 inference function (section 16), written out again from the saved files."""
    s = predictor.saved()
    row = TABLE[(TABLE['raceId'] == race_id) & (TABLE['driverId'] == driver_id)][FEATURES].astype(float)
    row = (row.fillna(s['medians']) - s['mean']) / s['std']
    return float(s['model'].predict_proba(row)[0, 1])


# ---------- the saved model, never a new one ----------

def test_the_app_never_fits_a_model(monkeypatch):
    def no_training(*args, **kwargs):
        raise AssertionError('a model was trained inside the app')
    monkeypatch.setattr(LogisticRegression, 'fit', no_training)
    predictor.saved.cache_clear()
    values, _, _ = predictor.prefill(846, 1126)
    assert predictor.predict(values)['ok']


def test_no_app_code_calls_fit():
    for f in Path('assistant').glob('*.py'):
        assert not re.search(r'\.fit\(', f.read_text(encoding='utf-8')), f.name


def test_threshold_is_exactly_the_ms1_one():
    assert round(predictor.saved()['threshold'], 3) == 0.268
    assert predictor.saved()['threshold'] == pytest.approx(0.2677368456, abs=1e-9)   # the exact stored value


def test_classification_uses_the_exact_threshold_not_the_rounded_one(monkeypatch):
    # 0.2678 is above the exact threshold (0.2677...) but below the rounded one (0.268)
    model = predictor.saved()['model']
    monkeypatch.setattr(model, 'predict_proba', lambda X: np.array([[1 - 0.2678, 0.2678]]))
    assert predictor.predict(predictor.prefill(846, 1126)[0])['podium'] is True


@pytest.mark.parametrize('case', CASES)
def test_probability_matches_the_ms1_pipeline(case):
    driver_id, race_id = CASES[case]
    values, _, _ = predictor.prefill(driver_id, race_id)
    out = predictor.predict(values)
    assert out['probability'] == pytest.approx(ms1_probability(driver_id, race_id), abs=1e-9)
    assert out['podium'] == (out['probability'] >= 0.268 - 1e-12) and out['threshold'] == predictor.saved()['threshold']


def test_cases_include_a_predicted_podium_and_a_predicted_non_podium():
    predicted = [predictor.predict(predictor.prefill(*CASES[c])[0])['podium'] for c in CASES]
    assert len(CASES) >= 5 and any(predicted) and not all(predicted)


# ---------- input checking ----------

def test_ranges_come_from_the_data():
    ranges = predictor.valid_ranges()
    assert len(ranges) == 23
    assert ranges['grid_position'] == (TABLE['grid_position'].min(), TABLE['grid_position'].max())
    assert ranges['driver_age'] == (TABLE['driver_age'].min(), TABLE['driver_age'].max())
    assert ranges['driver_career_podium_rate'] == (0.0, 1.0) and ranges['home_race'] == (0, 1)


def valid_values():
    return predictor.prefill(846, 1126)[0]


def test_a_valid_row_has_no_errors():
    assert predictor.validate(valid_values()) == []


@pytest.mark.parametrize('feature, value, message', [
    ('grid_position', None, 'Starting grid position: a value is required.'),
    ('grid_position', 50, 'Starting grid position: 50 is outside the valid range 1 to 34'),
    ('grid_position', 0, 'outside the valid range'),
    ('grid_position', 3.5, 'Starting grid position: must be a whole number.'),
    ('driver_age', 'abc', 'Driver age: "abc" is not a number.'),
    ('driver_age', 12, 'Driver age: 12 is outside the valid range'),
    ('driver_podium_rate_last_5_races', 1.5, 'outside the valid range 0 to 1'),
    ('home_race', 2, 'Home race: must be 0 (no) or 1 (yes).'),
])
def test_bad_values_are_refused_with_a_clear_message(feature, value, message):
    values = dict(valid_values(), **{feature: value})
    errors = predictor.validate(values)
    assert any(message in e for e in errors), errors
    out = predictor.predict(values)
    assert out['ok'] is False and 'probability' not in out   # no probability for a refused input


def test_every_feature_is_required():
    for feature in FEATURES:
        values = valid_values()
        del values[feature]
        assert predictor.validate(values), feature + ' was not required'


def test_front_row_flag_must_match_the_grid():
    errors = predictor.validate(dict(valid_values(), grid_position=8, front_row_start=1))
    assert errors == ['Starts from the front row: must be 1 exactly when the grid position is 1 or 2.']


# ---------- filling the form: data, user, derived, default ----------

def test_known_race_is_filled_from_the_ms1_pre_race_values():
    values, sources, team = predictor.prefill(846, 1126)
    assert set(sources.values()) == {'data'} and team == 1   # McLaren
    row = TABLE[(TABLE['raceId'] == 1126) & (TABLE['driverId'] == 846)].iloc[0]
    assert all(values[f] == pytest.approx(row[f]) for f in FEATURES)


def test_missing_history_is_marked_as_default():
    _, sources, _ = predictor.prefill(830, 1098)   # round 1 of 2023: no standings yet
    defaults = [f for f, s in sources.items() if s == 'default']
    assert defaults and all('standing_position' in f for f in defaults)


def test_race_not_in_the_data_uses_defaults_and_the_message():
    values, sources, team = predictor.prefill(846, None, 'Predict Norris at the 2025 Miami Grand Prix starting third')
    assert values['grid_position'] == 3 and sources['grid_position'] == 'user'
    assert values['front_row_start'] == 0 and sources['front_row_start'] == 'derived'
    assert sources['grid_position_relative'] == 'derived'
    assert sum(s == 'default' for s in sources.values()) == 20 and team is None
    assert predictor.validate(values) == []


@pytest.mark.parametrize('message, grid', [
    ('Predict Sainz from pole in Bahrain 2024', 1), ('Norris starting from P3 at Miami 2024', 3),
    ('Hamilton starting third at Silverstone', 3), ('Russell on grid 5', 5), ('Alonso qualified second', 2),
    ('Predict Norris at the 2024 Miami Grand Prix', None),   # "2024" is not a grid position
])
def test_grid_position_from_the_message(message, grid):
    assert predictor.grid_from_message(message) == grid


# ---------- leakage ----------

def test_the_model_input_never_contains_post_race_columns():
    post_race = {'podium', 'position', 'positionOrder', 'points', 'laps', 'status', 'statusId', 'milliseconds',
                 'fastestLap', 'rank', 'retired', 'mechanical_retirement'}
    assert not set(predictor.table().columns) & post_race   # the app does not even load them
    values, _, _ = predictor.prefill(846, 1126)
    assert set(values) == set(FEATURES)


def test_the_actual_result_does_not_change_the_prediction():
    values, _, _ = predictor.prefill(846, 1126)
    before = predictor.predict(values)['probability']
    actual = predictor.actual_result(846, 1126)
    assert actual['position'] == 1   # Norris won Miami 2024 ...
    assert predictor.predict(values)['probability'] == before   # ... and that is not an input anywhere


def test_supporting_facts_are_strictly_before_the_race():
    results = pd.read_csv('../MS2/results.csv', na_values='\\N').merge(pd.read_csv('../MS2/races.csv')[['raceId', 'date', 'circuitId']], on='raceId')
    info = predictor.race_info(1126)
    facts = predictor.supporting_facts(846, 1, info['circuit_id'], info['date'])
    before = results[(results['driverId'] == 846) & (results['circuitId'] == 79) & (results['date'] < '2024-05-05')]
    assert facts[0]['starts_before'] == len(before) == 2   # 2022 and 2023; the 2024 race itself is left out
    assert facts[0]['wins_before'] == 0                     # his Miami 2024 win is not counted

    window = results[(results['constructorId'] == 1) & (results['date'] < '2024-05-05') & (results['date'] >= '2021-05-05')]
    assert facts[1]['entries'] == len(window)


def test_race_not_in_the_graph_uses_only_earlier_seasons():
    info = predictor.race_info(None, 'Miami Grand Prix', None, 2025)
    assert info['date'] == '2025-01-01' and info['circuit_id'] == 79


# ---------- SHAP and LIME ----------

@pytest.mark.parametrize('case', CASES)
def test_shap_contributions_add_up_to_the_prediction(case):
    values, _, _ = predictor.prefill(*CASES[case])
    contributions, base = predictor.shap_contributions(values)
    total = base + contributions['shap_log_odds'].sum()   # log-odds
    assert predictor.sigmoid(total) == pytest.approx(predictor.predict(values)['probability'], abs=1e-9)
    assert np.allclose(contributions['odds_factor'], np.exp(contributions['shap_log_odds']))


def test_top_contributions_split_up_and_down():
    contributions, _ = predictor.shap_contributions(predictor.prefill(858, 1098)[0])
    up, down = predictor.top_contributions(contributions)
    assert len(up) == len(down) == 3
    assert (up['shap_log_odds'] > 0).all() and (down['shap_log_odds'] < 0).all()
    assert up['shap_log_odds'].is_monotonic_decreasing and down['shap_log_odds'].is_monotonic_increasing


def test_lime_runs_with_the_ms1_setup_and_is_repeatable():
    values, _, _ = predictor.prefill(830, 1098)
    first, second = predictor.lime_weights(values).as_list(), predictor.lime_weights(values).as_list()
    assert len(first) == 10 and first == second


def test_global_importance_is_the_ms1_finding():
    top = predictor.global_importance()
    assert list(top['feature'][:2]) == ['driver_age', 'grid_position']
    assert len(top) == 5 and (top['mean_abs_shap'] > 0).all()
