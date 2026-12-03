"""One chat turn from start to finish, without any Streamlit code (so it is easy to test).

message -> intent classifier -> session (cache, follow-ups, clarification)
        -> Cypher template -> the SAME rows and prompt for both models -> log

understand() does everything before the language model; handle() adds the models.
The evaluation uses understand() to replay earlier turns of a conversation without
spending model calls on them.
"""
import re

from assistant import entities, intents, limits, llm, log
from assistant.entities import norm
from assistant.intents import FOLLOW_UP, UNSURE
from assistant.session import OUT_OF_SCOPE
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
    'ready' (rows to be answered by the models), 'no_data', 'clarify', 'refusal', 'rephrase', 'prediction',
    'limitation' (we can only answer part of it, so we explain instead). A 'note' is added when
    the message held a second question that was not answered."""
    progress('Understanding your question...')
    note = None
    # read the answer to our clarifying question first: "Michael" alone looks out of scope to the classifier
    if session.pending and pick_option(session.pending['options'], message) is not None:
        label = FOLLOW_UP
    else:
        label = intents.classify(message)['label']
        parts = limits.split_questions(message)
        if len(parts) > 1 and intents.classify(parts[0])['label'] != intents.classify(' '.join(parts[1:]))['label']:
            # two different questions: answer the first one and say so about the rest
            note = ('Your message asks more than one thing. I only answered the first part; please ask this '
                    'part separately: "%s"' % ' '.join(parts[1:]))
            message = parts[0]
            label = intents.classify(message)['label']
        topic = limits.unsupported_topic(message) if label != OUT_OF_SCOPE else None
        if topic:
            return {'kind': 'limitation', 'text': topic, 'label': label, 'cache': session.cache_view()}
        if label == FOLLOW_UP and session.intent:
            # "and his poles?" / "What about Ferrari?": change the question type, keep the names and seasons
            session.intent = follow_up_intent(session, message) or session.intent

    turn = understand_one(session, message, label, progress)
    turn['question'] = message   # the part that was answered; the models get only this part
    if note:
        turn['note'] = note
    return turn


# a follow-up that names something the current question type cannot use, and the type that can
SWITCH_FOR = {('driver_season_stats', 'team'): 'constructor_season_stats',
              ('constructor_season_stats', 'driver'): 'driver_season_stats',
              ('driver_season_stats', 'circuit'): 'driver_circuit_record'}


def follow_up_intent(session, message):
    """The question type a follow-up switches to, or None to keep the cached one."""
    rest = re.sub(intents.FOLLOW_UP_START, '', norm(message)).strip()   # "and his poles" -> "his poles"
    asked = intents.classify(rest)['label'] if rest else None
    if asked in intents.GRAPH_INTENTS and asked != session.intent:
        return asked   # it asks for another statistic
    found = entities.extract(message)
    named = [kind for kind in ('team', 'circuit') if kind in found] + (['driver'] if 'drivers' in found else [])
    if len(named) == 1:
        return SWITCH_FOR.get((session.intent, named[0]))
    return None


def understand_one(session, message, label, progress):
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
    if out['status'] == 'clarify' and out['intent'] and session.template and not session.pending:
        # "Who was on pole at Monza in 2021?": don't ask for a driver when Monza could not be used anyway
        limit = limits.partial_answer(session.template, session.named_now, session.cache, message)
        if limit:
            return {'kind': 'limitation', 'text': limit, 'label': label, 'cache': session.cache_view()}
    if out['status'] == 'clarify':
        options = [text for _, text in session.pending['options']] if session.pending else []
        return {'kind': 'clarify', 'text': out['question'], 'options': options, 'label': label, 'cache': session.cache_view()}
    if out['status'] == 'prediction':
        return {'kind': 'prediction', 'prediction': out, 'message': message, 'label': label, 'cache': session.cache_view()}

    # something the user named or asked for that this template cannot give: explain, never substitute
    limit = limits.partial_answer(out['template'], session.named_now, session.cache, message)
    if limit:
        return {'kind': 'limitation', 'text': limit, 'label': label, 'cache': session.cache_view()}

    progress('Searching the knowledge graph...')
    retrieval = retrieve(out['template'], out['params'])
    turn = {'kind': 'no_data' if retrieval['empty'] else 'ready', 'retrieval': retrieval, 'intent': out['intent'],
            'defaults': out['defaults'], 'label': label, 'cache': session.cache_view()}
    if retrieval['empty']:
        turn['text'] = retrieval['message']
    return turn


def handle(session, message, models, few_shot=False, progress=no_progress):
    """Return one assistant turn as a dict. kind is one of:
    'answer', 'no_data', 'clarify', 'refusal', 'rephrase', 'prediction', 'limitation'."""
    turn = understand(session, message, progress)
    if turn['kind'] != 'ready':
        log.log_turn(log.other_turn_record(message, turn))   # refusals, clarifications, limitations... are turns too
        return turn

    # the same question, entities and rows for every model
    answers = []
    for model in models:
        progress(model + ' is writing an answer...')
        answer = llm.answer(turn['question'], turn['intent'], turn['cache'], turn['retrieval'], model, few_shot)
        log.log_turn(log.turn_record(message, turn['intent'], turn['cache'], turn['retrieval'], answer))
        answers.append(answer)
    return dict(turn, kind='answer', answers=answers)
