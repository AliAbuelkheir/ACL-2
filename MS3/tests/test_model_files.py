"""Stage 2 check: the saved MS1 model files load and behave exactly like MS1.

Nothing here fits a model; we only load and score.
"""
import json

import joblib
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score

MODELS = 'models'
TABLE = '../MS1/data/processed/modeling_table.csv'

# columns that only exist after the race (MS1 notebook, section 9)
POST_RACE = ['position', 'positionText', 'positionOrder', 'points', 'laps', 'time', 'milliseconds', 'fastestLap',
             'rank', 'fastestLapTime', 'fastestLapSpeed', 'statusId', 'status', 'retired', 'mechanical_retirement',
             'podium']


def load():
    model = joblib.load(MODELS + '/podium_model.joblib')
    prep = json.load(open(MODELS + '/preprocessing.json'))
    return model, prep


def test_features_are_pre_race_only():
    model, prep = load()
    assert len(prep['features']) == 23
    assert not set(prep['features']) & set(POST_RACE)
    assert list(model.feature_names_in_) == prep['features']


def test_threshold_is_the_ms1_one():
    _, prep = load()
    assert round(prep['threshold'], 3) == 0.268


def test_saved_model_scores_like_ms1_on_test_seasons():
    model, prep = load()
    test = pd.read_csv(TABLE)
    test = test[test['split'] == 'test']   # 2022-2024

    X = test[prep['features']].fillna(pd.Series(prep['medians']))
    X = (X - pd.Series(prep['mean'])) / pd.Series(prep['std'])
    p = model.predict_proba(X)[:, 1]

    assert round(roc_auc_score(test['podium'], p), 3) == 0.937
    assert round(average_precision_score(test['podium'], p), 3) == 0.725


def test_background_and_importance_files():
    _, prep = load()
    background = pd.read_csv(MODELS + '/train_background.csv')
    assert list(background.columns) == prep['features']
    assert len(background) == 6782   # the 2003-2019 training rows

    importance = pd.read_csv(MODELS + '/shap_global_importance.csv')
    assert set(importance['feature']) == set(prep['features'])
