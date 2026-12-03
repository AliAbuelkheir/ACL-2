"""One chat turn from start to finish, without any Streamlit code (so it is easy to test).

message -> intent classifier -> session (cache, follow-ups, clarification)
        -> Cypher template -> the SAME rows and prompt for both models -> log

understand() does everything before the language model; handle() adds the models.
The evaluation uses understand() to replay earlier turns of a conversation without
spending model calls on them.
"""
from assistant import intents, llm, log
from assistant.intents import FOLLOW_UP, UNSURE
from assistant.retrieval import retrieve
from assistant.session import pick_option

REFUSAL = ("I don't have the knowledge to answer that. I can answer questions about Formula 1 drivers, teams, races, "
           "circuits, qualifying, pit stops and seasons from 1950 to 2024 that are in my knowledge graph, "
           "and I can predict podium chances.")

REPHRASE = ("Sorry, I'm not sure what you are asking. Could you rephrase it? For example: "
            "\"How many podiums did Leclerc get in 2022?\" or \"Who won the 2019 German Grand Prix?\"")


def no_progress(text):
    pass


def understand(session, message, progress=no_progress):
    """Classify, update the session and retrieve. Returns a turn dict whose kind is one of
    'ready' (rows to be answered by the models), 'no_data', 'clarify', 'refusal', 'rephrase', 'prediction'."""
    progress('Understanding your question...')
    # read the answer to our clarifying question first: "Michael" alone looks out of scope to the classifier
    if session.pending and pick_option(session.pending['options'], message) is not None:
        label = FOLLOW_UP
    else:
        label = intents.classify(message)['label']

    # a reply to our clarifying question, or "And in 2020?", keeps the previous intent
    if label == FOLLOW_UP or (label == UNSURE and session.pending):
        intent = None
    elif label == UNSURE:
        return {'kind': 'rephrase', 'text': REPHRASE, 'label': label, 'cache': session.cache_view()}
    else:
        intent = label

    out = session.turn(intent, message)

    if out['status'] == 'out_of_scope':
        return {'kind': 'refusal', 'text': REFUSAL, 'label': label, 'cache': session.cache_view()}
    if out['status'] == 'clarify':
        options = [text for _, text in session.pending['options']] if session.pending else []
        return {'kind': 'clarify', 'text': out['question'], 'options': options, 'label': label, 'cache': session.cache_view()}
    if out['status'] == 'prediction':
        return {'kind': 'prediction', 'prediction': out, 'message': message, 'label': label, 'cache': session.cache_view()}

    progress('Searching the knowledge graph...')
    retrieval = retrieve(out['template'], out['params'])
    turn = {'kind': 'no_data' if retrieval['empty'] else 'ready', 'retrieval': retrieval, 'intent': out['intent'],
            'defaults': out['defaults'], 'label': label, 'cache': session.cache_view()}
    if retrieval['empty']:
        turn['text'] = retrieval['message']
    return turn


def handle(session, message, models, few_shot=False, progress=no_progress):
    """Return one assistant turn as a dict. kind is one of:
    'answer', 'no_data', 'clarify', 'refusal', 'rephrase', 'prediction'."""
    turn = understand(session, message, progress)
    if turn['kind'] != 'ready':
        return turn

    # the same question, entities and rows for every model
    answers = []
    for model in models:
        progress(model + ' is writing an answer...')
        answer = llm.answer(message, turn['intent'], turn['cache'], turn['retrieval'], model, few_shot)
        log.log_turn(log.turn_record(message, turn['intent'], turn['cache'], turn['retrieval'], answer))
        answers.append(answer)
    return dict(turn, kind='answer', answers=answers)
