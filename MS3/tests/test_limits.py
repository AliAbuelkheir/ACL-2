"""Audit fix 3: never answer a different question than the one asked.

All through the real pipeline (classifier, session, graph); no language model is called.
"""
import json

import pytest

from assistant.pipeline import understand
from assistant.session import Session


def last(*messages):
    session = Session()
    turns = [understand(session, m) for m in messages]
    return turns[-1]


# the audit questions that used to get figures for a different question
@pytest.mark.parametrize('question, words', [
    ('How many races did Vettel win at Ferrari?', 'not limited to one team (Ferrari)'),               # was: career wins
    ('How many wins did Red Bull get at Monaco in 2023?', 'not limited to one circuit (Circuit de Monaco)'),  # was: whole season
    ('Who was on pole at Monza in 2021?', 'not limited to one circuit'),                             # was: asked for a driver
    ('Points of Leclerc and Sainz in 2022', 'does not include points'),                              # was: head-to-head
    ('Who retired from the 2021 Azerbaijan Grand Prix?', 'not limited to one race'),                 # was: asked for a team
    ('How many championships did Michael Schumacher win?', 'no championship standings or titles'),   # was: wins and points
    ('Which team won the 2021 constructors championship?', 'no championship standings or titles'),
    ('who won monaco last year', 'like "last year"'),                                                # was: circuit facts
])
def test_what_the_templates_cannot_use_is_explained_not_dropped(question, words):
    turn = last(question)
    assert turn['kind'] == 'limitation' and words in turn['text']
    assert 'retrieval' not in turn   # nothing was looked up, so no model can answer a different question


def test_a_second_question_in_one_message_is_reported_not_ignored():
    # was: only the pit stops were answered, the winner question silently dropped
    turn = last('Who won the 2019 German GP and what was the fastest pit stop?')
    assert turn['retrieval']['template'] == 'race_podium' and turn['retrieval']['params'] == {'race_id': 1020}
    assert 'please ask this part separately: "what was the fastest pit stop?"' in turn['note']


def test_two_parts_of_the_same_question_type_stay_one_question():
    turn = last('How many points did Ferrari score in 2023 and 2024?')
    assert turn['kind'] == 'ready' and 'note' not in turn
    assert turn['retrieval']['params'] == {'constructor_id': 6, 'year_from': 2023, 'year_to': 2024}


def test_ham_is_lewis_hamilton():
    # was: "ham" unknown, so circuit facts about Silverstone were returned
    turn = last('how did ham do at silverstone')
    assert turn['retrieval']['template'] == 'driver_circuit_record' and turn['retrieval']['params']['driver_id'] == 1


def test_a_season_that_is_not_relative_still_works():
    assert last('Who won the 2024 Monaco Grand Prix?')['kind'] == 'ready'
    assert last('How many races were in the 2021 season?')['kind'] == 'ready'


# no false alarms: every question of our QA set still gets the same outcome as before the fix
QA = json.load(open('data/eval/qa_testset.json', encoding='utf-8'))
EXPECTED_KIND = {'answer': 'ready', 'refusal': 'refusal', 'no_data': 'no_data', 'clarify': 'clarify'}


@pytest.mark.parametrize('item', QA, ids=[item['id'] for item in QA])
def test_qa_questions_keep_their_outcome(item):
    turn = last(*(item['before'] + [item['question']]))
    assert turn['kind'] == EXPECTED_KIND[item['expect']]
    if item['expect'] == 'answer':
        assert turn['retrieval']['template'] == item['gold']['template']
        assert turn['retrieval']['params'] == item['gold']['params']
