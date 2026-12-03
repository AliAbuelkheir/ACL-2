"""Stage 6 check: the intent datasets, both classifiers, and the rules they must follow."""
import json

import pandas as pd
import pytest

from assistant import intent_embed, intent_rules, intents
from assistant.entities import norm
from assistant.intents import FOLLOW_UP, LABELS, UNSURE

examples = json.load(open('data/intent_examples.json', encoding='utf-8'))
test_set = pd.read_csv('data/intent_testset.csv')


# ---------- the datasets ----------

def test_twelve_labels():
    assert len(LABELS) == 12 and len(set(LABELS)) == 12


def test_evaluation_set_size_and_coverage():
    counts = test_set['label'].value_counts()
    assert len(test_set) >= 60
    assert set(counts.index) == set(LABELS)
    assert counts.min() >= 5


def test_examples_cover_every_label():
    assert set(examples) == set(LABELS)
    assert min(len(v) for v in examples.values()) >= 4


def test_evaluation_questions_are_not_classifier_examples():
    example_texts = {norm(s) for sentences in examples.values() for s in sentences}
    assert not example_texts & {norm(q) for q in test_set['question']}


def test_no_evaluation_question_is_a_near_copy_of_an_example():
    model = intent_embed.model()
    sentences = [s for v in examples.values() for s in v]
    similarity = model.encode(list(test_set['question']), normalize_embeddings=True) @ model.encode(sentences, normalize_embeddings=True).T
    assert similarity.max() < 0.9


# ---------- the MS3 follow-up and pronoun cases ----------

@pytest.mark.parametrize('classifier', [intent_rules.classify, intent_embed.classify], ids=['rules', 'embedding'])
@pytest.mark.parametrize('message', ['And in 2020?', 'What about Norris?', '2021?'])
def test_elliptical_messages_are_follow_ups(classifier, message):
    assert classifier(message)['label'] == FOLLOW_UP


@pytest.mark.parametrize('classifier', [intent_rules.classify, intent_embed.classify], ids=['rules', 'embedding'])
@pytest.mark.parametrize('message, label', [
    ('How many points did he score in 2019?', 'driver_season_stats'),
    ('What was his record at Monza?', 'driver_circuit_record'),
    ('How many wins did they get in 2023?', 'constructor_season_stats'),
])
def test_pronoun_questions_keep_their_intent(classifier, message, label):
    assert classifier(message)['label'] == label


# ---------- out of scope and uncertainty ----------

def test_embedding_never_says_out_of_scope_on_similarity_alone():
    # nearest intent is out_of_scope with a clear lead, but the message is about F1 and an off-graph topic is absent
    ranked = [('out_of_scope', 0.95), ('driver_season_stats', 0.60)]
    text = norm('How many podiums did Leclerc get in 2022?')
    label, _ = intent_embed.decide(ranked, text, {'drivers': [[844]], 'years': (2022, 2022)})
    assert label == UNSURE


def test_embedding_out_of_scope_needs_the_rule_to_agree():
    ranked = [('out_of_scope', 0.95), ('driver_season_stats', 0.60)]
    label, _ = intent_embed.decide(ranked, norm('What is the weather in London?'), {})
    assert label == 'out_of_scope'


@pytest.mark.parametrize('ranked', [
    [('race_result', 0.60), ('circuit_info', 0.40)],    # best below the minimum score
    [('race_result', 0.85), ('circuit_info', 0.83)],    # runner-up within the margin
])
def test_embedding_asks_instead_of_guessing(ranked):
    label, _ = intent_embed.decide(ranked, norm('Who won at Monza in 2020?'), {'circuit': [14], 'years': (2020, 2020)})
    assert label == UNSURE


@pytest.mark.parametrize('message', ['Who is the best footballer in the world?', 'What is Max Verstappen\'s salary?',
                                     'What tyres did Hamilton use at Monaco 2019?', 'Tell me a joke.'])
def test_out_of_scope_examples(message):
    assert intent_rules.classify(message)['label'] == 'out_of_scope'


# ---------- the deployed classifier ----------

def test_deployed_classifier_is_the_one_chosen_in_the_notebook():
    assert intents.DEPLOYED == 'rules'
    assert intents.classify('Who won the 2019 German Grand Prix?')['label'] == 'race_result'


def test_deployed_classifier_keeps_its_evaluated_accuracy():
    # regression guard: the notebook reported 69/72 (0.958); a later change must not lower it
    predicted = [intents.classify(q)['label'] for q in test_set['question']]
    assert (pd.Series(predicted) == test_set['label']).sum() >= 69


def test_the_frozen_v1_classifier_keeps_the_official_result():
    from assistant import intent_rules_v1
    predicted = [intent_rules_v1.classify(q)['label'] for q in test_set['question']]
    assert (pd.Series(predicted) == test_set['label']).sum() == 69   # official, never changes


def test_improved_classifier_on_the_fresh_questions():
    # the before-and-after result reported in notebook 04: 33/36 -> 34/36, no question got worse
    from assistant import intent_rules_v1
    fresh = pd.read_csv('data/eval/intent_fresh_questions.csv')
    before = [intent_rules_v1.classify(q)['label'] for q in fresh['question']]
    after = [intent_rules.classify(q)['label'] for q in fresh['question']]
    assert (pd.Series(before) == fresh['label']).sum() == 33
    assert (pd.Series(after) == fresh['label']).sum() == 34
    assert not [q for q, b, a, label in zip(fresh['question'], before, after, fresh['label']) if b == label and a != label]


@pytest.mark.parametrize('message, label', [
    ('How many victories did McLaren take in 1988?', 'constructor_season_stats'),   # the team, not Bruce McLaren
    ('How many wins did Prost have?', 'driver_season_stats'),                       # Alain Prost, not the Prost team
    ('How many rounds made up the 2005 championship?', 'season_overview'),
    ('Which driver made up the most places at Monza in 2021?', 'qualifying'),
])
def test_the_two_fixes(message, label):
    assert intent_rules.classify(message)['label'] == label


def test_every_answer_explains_itself():
    out = intent_rules.classify('How reliable was Williams between 2014 and 2021?')
    assert out['label'] == 'constructor_reliability' and out['reason']
