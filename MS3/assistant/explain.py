"""Explain one podium prediction in plain language.

The prompt gets only: the feature values, the strongest local SHAP contributions
(up and down), the MS1 global SHAP importance, and graph facts from races strictly
before the predicted race. It never gets the actual result of the race.
"""
import re
import time

from assistant import llm, predictor
from assistant.llm import API_ERROR

PERSONA = ('You are PitWall, a Formula 1 assistant who explains a statistical podium model to fans '
           'with no technical background.')

TASK = '''Explain this prediction using ONLY the information above.
Rules:
1. Say which features pushed the podium chance up and which pushed it down, and roughly by how much.
2. Contributions are in log-odds, NOT in percentage points. Never say "percentage points" or turn a contribution into
   a percentage. To say how much, use the given odds effect, for example "multiplies the odds of a podium by about 2.3".
3. Describe what the model relies on, not what causes a podium: write "the model gives weight to" or "pushes the
   prediction up", never "because", "causes", "leads to" or "thanks to".
4. Copy every number exactly as written above. Do not invent any feature, value, race or fact.
5. Mention the supporting facts only if they are listed above.
6. Refer to each feature by its name exactly as written above (for example "Starting grid position").
7. Use four to six short sentences that a casual fan can follow.'''

# words that present a contribution as a cause
CAUSAL = r'\b(because|cause|causes|caused|causing|leads? to|led to|due to|results? in|resulted in|thanks to|makes? (?:him|her|them|it)|guarantees?|ensures?)\b'


def contribution_line(row):
    line = ('- %s = %s: changes the log-odds by %+.2f, so it multiplies the odds of a podium by %.2f'
            % (row['label'], round(row['value'], 2), row['shap_log_odds'], row['odds_factor']))
    if row['odds_factor'] < 1:
        # models like to say "divides the odds by 1.30" instead of "multiplies by 0.77"; give them that number too
        line += ' (that is, divides them by %.2f)' % (1 / row['odds_factor'])
    return line


def fact_sentence(fact):
    """Graph rows as plain sentences, so no raw column names reach the answer."""
    if 'starts_before' in fact:
        return ('%s at %s, in races before this one: %s starts, %s podiums, %s wins.'
                % (fact['driver'], fact['circuit'], fact['starts_before'], fact['podiums_before'], fact['wins_before']))
    return ('%s in the 3 years before this race: %s of %s entries classified as finishers (%s%%).'
            % (fact['constructor'], fact['classified'], fact['entries'], fact['reliability_percent']))


def build_prompt(info, prediction, contributions, base, facts):
    """info: driver and race names. facts: rows from the 'before the race' templates (may be empty)."""
    up, down = predictor.top_contributions(contributions)
    importance = predictor.global_importance()
    lines = [
        'Driver: ' + info['driver'],
        'Race: ' + info['race'],
        'Predicted podium probability: %.1f%% (model threshold %.4f = %.1f%%, so the predicted class is %s)'
        % (100 * prediction['probability'], prediction['threshold'], 100 * prediction['threshold'],
           'podium' if prediction['podium'] else 'no podium'),
        "Model's average starting point before looking at this driver: %.1f%%" % (100 * predictor.sigmoid(base)),
        '',
        'Features that pushed the prediction UP (strongest first):',
    ]
    lines += [contribution_line(r) for _, r in up.iterrows()] or ['- none']
    lines += ['', 'Features that pushed the prediction DOWN (strongest first):']
    lines += [contribution_line(r) for _, r in down.iterrows()] or ['- none']
    lines += ['', 'What the model relies on most in general (MS1 global SHAP importance, mean absolute log-odds):']
    lines += ['- %s (%.3f)' % (r['label'], r['mean_abs_shap']) for _, r in importance.iterrows()]
    lines += ['', 'Supporting facts from the knowledge graph (races before this one only):']
    lines += ['- ' + fact_sentence(fact) for fact in facts] or ['- none available']
    return PERSONA, '\n'.join(lines) + '\n\n' + TASK


def fallback_explanation(prediction, contributions):
    """Plain text from the same numbers, used when the API call fails."""
    up, down = predictor.top_contributions(contributions)
    text = 'Predicted podium probability: %.1f%% (%s).' % (100 * prediction['probability'], 'podium' if prediction['podium'] else 'no podium')
    if len(up):
        text += '\nPushed the prediction up: ' + '; '.join('%s (%+.2f log-odds, odds x%.2f)' % (r['label'], r['shap_log_odds'], r['odds_factor']) for _, r in up.iterrows())
    if len(down):
        text += '\nPushed the prediction down: ' + '; '.join('%s (%+.2f log-odds, odds x%.2f)' % (r['label'], r['shap_log_odds'], r['odds_factor']) for _, r in down.iterrows())
    return text + '\nThese show what the model relies on; they are not reasons why a driver finishes on the podium.'


MAX_TOKENS = 900   # explanations are longer than graph answers; 400 cut some off mid-sentence

RETRY_NOTE = ('\n\nYour previous explanation used causal words (such as "because"). Rewrite it without any causal '
              'words: describe what the model relies on, never what causes a podium.')


def unsupported_note(unsupported):
    return ('\n\nYour previous explanation mentioned things that are NOT in the information above: ' +
            '; '.join(unsupported) + '. Explain again using only the information above, without them.')


def explain(info, prediction, contributions, base, facts, model):
    """Explain with one model. Causal wording, or numbers, names or features that are not in the
    prompt (audit fix), get one retry; if a problem is still there, the plain fallback text built
    from the verified numbers is shown instead. API failures show 'API connection error' + the fallback."""
    system, user = build_prompt(info, prediction, contributions, base, facts)
    result = {'model': model, 'prompt': system + '\n\n' + user, 'error': None, 'latency_s': None,
              'input_tokens': None, 'output_tokens': None, 'retried': False}
    start = time.perf_counter()
    try:
        text, result['input_tokens'], result['output_tokens'] = llm.call_model(model, system, user, MAX_TOKENS)
        result['first_draft'] = text   # kept for the evaluation: how often the first draft is causal
        unsupported = unsupported_content(text, user)
        if causal_phrases(text) or unsupported:
            result['retried'] = True
            note = (RETRY_NOTE if causal_phrases(text) else '') + (unsupported_note(unsupported) if unsupported else '')
            text, _, _ = llm.call_model(model, system, user + note, MAX_TOKENS)
        if causal_phrases(text):
            result['explanation'], result['source'] = fallback_explanation(prediction, contributions), 'fallback (causal wording)'
        elif unsupported_content(text, user):
            result['explanation'], result['source'] = fallback_explanation(prediction, contributions), 'fallback (unsupported content)'
        else:
            result['explanation'], result['source'] = text, 'model'
    except Exception:
        result['error'] = API_ERROR
        result['explanation'] = API_ERROR + '\n\n' + fallback_explanation(prediction, contributions)
        result['source'] = 'fallback'
    result['latency_s'] = round(time.perf_counter() - start, 3)
    return result


# ---------- checks used by the tests and the evaluation ----------

def causal_phrases(text):
    return re.findall(CAUSAL, text, flags=re.I)


def unsupported_content(text, user):
    """Numbers, names and features in an explanation that are not in what the model was given (empty = faithful).
    Same rules as the evaluation (notebook 07) and the chat guard: only the context counts, not the
    instructions, which hold an example number ("about 2.3")."""
    from assistant import grounding   # imported here: grounding needs the entity lookups from the graph
    context = user.split(TASK)[0]
    numbers = grounding.numbers_in(text) - grounding.numbers_in(context)
    known = set().union(*[grounding.names_in(line) for line in context.splitlines()])
    # "Lewis" alone means Lewis Hamilton here, not the driver Jackie Lewis
    named_text = text
    for kind, i in known:
        for word in llm.entity_name(kind, i).split() if kind == 'driver' else []:
            named_text = re.sub(r'\b%s\b' % re.escape(word), ' ', named_text)
    names = [group for group in grounding.name_groups(named_text) if not group & known]
    features = [f for f in features_named(text) if f not in features_named(context)]
    return (['%g' % n for n in sorted(numbers)]
            + [', '.join(sorted({llm.entity_name(kind, i) for kind, i in group})) for group in names]
            + [predictor.FEATURES[f][0] for f in features])


def features_named(text):
    """Which of the 23 feature labels the explanation mentions (by a few key words of each label)."""
    named = []
    lower = text.lower()
    for feature, (label, _, _) in predictor.FEATURES.items():
        if label.lower() in lower:
            named.append(feature)
    return named


def fidelity(text, contributions):
    """Explanation fidelity: are the features it names among the ones it was given (top 3 up + top 3 down)?"""
    up, down = predictor.top_contributions(contributions)
    given = set(up['feature']) | set(down['feature']) | set(predictor.global_importance()['feature'])
    named = features_named(text)
    return {'named': named, 'not_given': [f for f in named if f not in given],
            'faithful': all(f in given for f in named)}
