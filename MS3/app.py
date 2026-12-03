"""PitWall: the MS3 Graph-RAG Formula 1 assistant (Streamlit).

Two views:
- Chat assistant: questions answered from the Neo4j graph by two LLMs side by side
- Podium prediction: the saved MS1 model, its SHAP/LIME explanation and an LLM explanation

Run from the MS3 folder:  .venv\\Scripts\\streamlit run app.py
All the logic lives in assistant/; this file only draws the screens.
"""
import json

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st

from assistant import explain, graph, llm, log, pipeline, predictor, subgraph
from assistant.caveats import caveats_for
from assistant.entities import name
from assistant.session import Session

CHAT, PREDICT = 'Chat assistant', 'Podium prediction'

GRAPH_DOWN = ("⚠️ I can't reach the Formula 1 knowledge graph right now, so I can't answer this. Nothing was made up. "
              "Please try again in a minute. (Running the app yourself? Check that the Neo4j Aura instance is running.)")

st.set_page_config(page_title='PitWall - F1 assistant', page_icon='🏁', layout='wide')

# ---------- look and feel: one accent colour, readable type, consistent cards ----------

st.markdown('''
<style>
@import url('https://fonts.googleapis.com/css2?family=Titillium+Web:wght@400;600;700&display=swap');
html, body, [class*="css"], .stMarkdown, .stButton button, input, textarea { font-family: 'Titillium Web', sans-serif; }
.pw-header { background: #15151E; color: #FFFFFF; padding: 14px 22px; border-radius: 10px;
             border-bottom: 4px solid #C8102E; margin-bottom: 18px; }
.pw-header h1 { color: #FFFFFF; font-size: 1.6rem; margin: 0; letter-spacing: .5px; }
.pw-header p { color: #D1D5DB; margin: 2px 0 0 0; font-size: .95rem; }
.pw-muted { color: #4B5563; font-size: .85rem; }
.pw-badge { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: .78rem; margin-right: 4px;
            border: 1px solid #D1D5DB; background: #F9FAFB; color: #374151; }
.pw-big { font-size: 2.4rem; font-weight: 700; line-height: 1.1; }
/* default (training median) inputs are shown in gray, as MS3 asks; the caption under them also says so in words */
[class*="st-key-src-default"] label p, [class*="st-key-src-default"] input { color: #6B7280 !important; }
[class*="st-key-src-default"] input { background-color: #F9FAFB !important; font-style: italic; }
/* the chat box's focus border used the red accent, which reads as an error; a selected box is shown in dark gray */
[data-testid="stChatInput"] > div, [data-testid="stChatInput"] > div:focus-within { border-color: #6B7280 !important; }
/* sidebar captions: slightly larger and darker for readability (contrast) without widening the sidebar */
[data-testid="stSidebar"] [data-testid="stCaptionContainer"], [data-testid="stSidebar"] [data-testid="stWidgetLabel"] p,
[data-testid="stSidebar"] .stRadio div[data-testid="stCaptionContainer"] p { font-size: 0.95rem !important; color: #374151 !important; }
/* the real race result is shown apart from the model's prediction: muted, with its own heading */
.pw-actual { color: #4B5563; font-weight: 600; }
.pw-actual-card { border-left: 3px solid #D1D5DB; padding-left: 14px; }
</style>
''', unsafe_allow_html=True)

INTENT_NAMES = {
    'driver_season_stats': 'Driver results (points, wins, podiums)', 'driver_circuit_record': 'Driver record at a circuit',
    'constructor_reliability': 'Team reliability', 'head_to_head': 'Teammate head-to-head',
    'constructor_season_stats': 'Team results (points, wins, podiums)', 'race_result': 'Race winner and podium',
    'circuit_info': 'Circuit facts', 'qualifying': 'Qualifying and grid', 'pit_stops': 'Pit stops',
    'season_overview': 'Season overview', 'podium_prediction': 'Podium prediction',
}
CACHE_NAMES = {'driver': 'Driver', 'driver2': 'Second driver', 'team': 'Team', 'circuit': 'Circuit', 'race': 'Race',
               'seasons': 'Seasons'}
SOURCE_BADGES = {'data': '📊 MS1 data (known before the race)', 'user': '✏️ You entered',
                 'derived': '🔗 Calculated from your input', 'default': '◌ Default: typical value (training median)'}
GROUPS = {
    'Grid & qualifying': ['grid_position', 'grid_position_relative', 'front_row_start', 'grid_penalty_places',
                          'qualifying_gap_to_pole_percent'],
    'Driver form': ['driver_races_before', 'driver_podium_rate_last_5_races', 'driver_average_finish_last_5_races',
                    'driver_retirement_rate_last_10_races', 'driver_career_podium_rate', 'driver_podium_rate_at_circuit'],
    'Team form': ['constructor_podium_rate_last_5_races', 'constructor_average_finish_last_5_races',
                  'constructor_mechanical_retirement_rate_last_10_races'],
    'Championship before the race': ['driver_points_share_before_race', 'driver_standing_position_before_race',
                                     'driver_season_wins_before_race', 'constructor_points_share_before_race',
                                     'constructor_standing_position_before_race'],
    'Race context': ['driver_age', 'home_race', 'season_progress', 'circuit_podium_rate_for_grid_group'],
}
MANY_DEFAULTS = 5   # from this many typical values on, the result gets a clear warning

# plain-language examples for the help icons of the more technical inputs (help text only)
HELP_EXAMPLES = {
    'grid_position_relative': 'Example: grid 5 in a 20-car race is 5 / 20 = 0.25; small numbers mean near the front.',
    'grid_penalty_places': 'Example: qualified 3rd but started 8th after an engine penalty = +5. Usually 0.',
    'qualifying_gap_to_pole_percent': 'Example: 0.5 means the best qualifying lap was half a percent slower than pole.',
    'driver_points_share_before_race': "Example: 100 points while the leader has 200 = 0.5. The leader is 1.",
    'constructor_points_share_before_race': "Example: 300 points while the leading team has 400 = 0.75. The leading team is 1.",
    'circuit_podium_rate_for_grid_group': 'Grid groups are starting places 1-3, 4-6, 7-10 and 11+. Example: 0.6 means 6 in 10 '
                                          'earlier starters from this group finished on the podium at this circuit.',
    'season_progress': 'Example: round 11 of a 22-round season = 0.5; the last race of the season is 1.',
    'driver_retirement_rate_last_10_races': 'Example: did not finish 2 of the last 10 races = 0.2.',
    'constructor_mechanical_retirement_rate_last_10_races': "Example: 0.1 means one in ten of the team's cars stopped with a "
                                                            'technical failure (engine, gearbox...) over its last 10 races.',
}


def model_label(model):
    # short enough for the sidebar; the full model id is shown on each answer panel
    return model.split('/')[-1] + '  ·  ' + llm.MODELS[model]['size']


# ---------- state: everything per browser session, nothing shared between users ----------

def init_state():
    defaults = {'view': CHAT, 'goto': None, 'session': Session(), 'history': [], 'clicked_option': None,
                'prediction_context': None, 'prediction_result': None, 'form_version': 0}
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value
    # a switch of view asked for during the last run (a widget's value can only change before it is drawn)
    if st.session_state.goto:
        st.session_state.view, st.session_state.goto = st.session_state.goto, None


def clear_form():
    # form fields remember their last value by key, so a new prediction gets brand-new field keys
    st.session_state.form_version += 1


def start_manual_prediction():
    values, sources, _ = predictor.prefill(None, None)
    st.session_state.prediction_context = {'values': values, 'sources': sources, 'team': None, 'driver_id': None,
                                           'race_id': None, 'info': None, 'message': None}
    st.session_state.prediction_result = None
    clear_form()


def start_chat_prediction(turn):
    p = turn['prediction']
    values, sources, team = predictor.prefill(p['driver_id'], p['race_id'], turn['message'])
    info = predictor.race_info(p['race_id'], p['race_name'], p['circuit_id'], p['year'])
    info['driver'] = name('driver', p['driver_id'])
    st.session_state.prediction_context = {'values': values, 'sources': sources, 'team': team,
                                           'driver_id': p['driver_id'], 'race_id': p['race_id'], 'info': info,
                                           'message': turn['message']}
    st.session_state.prediction_result = None
    clear_form()


# ---------- sidebar: where am I, which models, what is remembered ----------

def sidebar():
    with st.sidebar:
        st.markdown('### 🏁 PitWall')
        st.radio('Go to', [CHAT, PREDICT], key='view', captions=['Ask questions about F1 history',
                                                                  "Estimate a driver's podium chance"])
        st.divider()
        models = list(llm.MODELS)
        if st.session_state.view == CHAT:
            st.markdown('**Compare two language models**')
            model_picker('Left answer', 'model_a', llm.DEFAULT_MODELS[0])
            model_picker('Right answer', 'model_b', llm.DEFAULT_MODELS[1])
            if st.session_state.model_a == st.session_state.model_b:
                st.warning('Both sides use the same model. Pick two different ones to compare them.')
            st.divider()
            show_cache()
            if st.button('Start a new conversation', width='stretch'):
                st.session_state.session = Session()
                st.session_state.history = []
                st.rerun()
        else:
            st.markdown('**Explanation**')
            model_picker('Language model that explains the prediction', 'explain_model', llm.DEFAULT_MODELS[0])
            if st.button('Start a new manual prediction', width='stretch'):
                start_manual_prediction()
                st.rerun()


def model_picker(label, key, default):
    """A model selectbox that remembers its choice when the other view is open.

    Streamlit forgets a widget's value while the widget is not on screen, so the
    choice is also kept under 'chosen_<key>', which Streamlit never clears.
    """
    models = list(llm.MODELS)
    chosen = st.session_state.get('chosen_' + key, default)
    st.selectbox(label, models, index=models.index(chosen), key=key, format_func=model_label)
    st.session_state['chosen_' + key] = st.session_state[key]


def show_cache():
    st.markdown('**What I remember** ')
    st.caption('Names and seasons from your questions. A follow-up like "And in 2020?" reuses them.')
    view = st.session_state.session.cache_view()
    rows = [(CACHE_NAMES[k], v) for k, v in view.items() if k in CACHE_NAMES]
    if view.get('intent'):
        rows.insert(0, ('Question type', INTENT_NAMES.get(view['intent'], view['intent'])))
    if rows:
        # a list wraps long values instead of cutting them off like a narrow table
        st.markdown('\n'.join('- **%s:** %s' % (key, value) for key, value in rows))
    else:
        st.caption('_Nothing yet._')


def header(title, subtitle):
    st.markdown('<div class="pw-header"><h1>%s</h1><p>%s</p></div>' % (title, subtitle), unsafe_allow_html=True)


# ---------- chat view ----------

def chat_view():
    header('🏁 PitWall · Chat assistant',
           'Ask about drivers, teams, races, circuits, qualifying, pit stops and seasons (1950-2024). '
           'Every answer comes from the Formula 1 knowledge graph.')
    if not st.session_state.history:
        st.info('**Try asking:** "How many podiums did Leclerc get in 2022?" · "Who won the 2019 German Grand Prix?" · '
                '"How reliable was Williams between 2014 and 2021?" · "Predict Norris at the 2024 Miami Grand Prix"')

    history = st.session_state.history
    for i, turn in enumerate(history):
        show_turn(turn, i, latest=(i == len(history) - 1))

    message = st.chat_input('Ask a Formula 1 question...')
    if st.session_state.clicked_option:   # an answer chosen with a button under a clarifying question
        message, st.session_state.clicked_option = st.session_state.clicked_option, None
    if message:
        process(message)


def process(message):
    st.session_state.history.append({'role': 'user', 'text': message})
    models = [st.session_state.chosen_model_a, st.session_state.chosen_model_b]
    try:
        with st.status('Working on your question...', expanded=False) as status:
            turn = pipeline.handle(st.session_state.session, message, models,
                                   progress=lambda text: status.update(label=text))
            status.update(label='Done', state='complete')
        if turn['kind'] == 'prediction':
            start_chat_prediction(turn)
            st.session_state.goto = PREDICT
    except graph.ERRORS:
        # the database is paused or unreachable: say so instead of showing a Python error; asking again retries
        turn = {'kind': 'db_error', 'text': GRAPH_DOWN}
        log.log_turn(log.other_turn_record(message, turn))   # the error details are not logged
    st.session_state.history.append(dict(turn, role='assistant'))
    st.rerun()


def show_turn(turn, index, latest):
    if turn['role'] == 'user':
        with st.chat_message('user'):
            st.markdown(turn['text'])
        return

    with st.chat_message('assistant', avatar='🏁'):
        kind = turn['kind']
        if kind == 'answer':
            show_answers(turn)
            show_trace(turn)
        elif kind == 'no_data':
            st.info('ℹ️ ' + turn['text'] + ' This means the data is missing from the graph; it is not a connection '
                    'problem, and no answer was made up.')
            show_trace(turn)
        elif kind == 'clarify':
            st.markdown('🤔 ' + turn['text'])
            if latest and turn['options']:
                cols = st.columns(len(turn['options']))
                for col, option in zip(cols, turn['options']):
                    if col.button(option, key='option-' + option, width='stretch'):
                        st.session_state.clicked_option = option.split(' (')[0]
                        st.rerun()
        elif kind == 'refusal':
            st.markdown('🚫 ' + turn['text'])
        elif kind == 'rephrase':
            st.markdown('🔁 ' + turn['text'])
        elif kind == 'db_error':
            st.error(turn['text'])
        elif kind == 'limitation':
            st.markdown('ℹ️ ' + turn['text'])
        if turn.get('note'):   # a second question in the same message that was not answered
            st.info(turn['note'])
        elif kind == 'prediction':
            context = st.session_state.prediction_context or {}
            label = (context.get('info') or {}).get('race', 'the race')
            st.markdown('🏆 I opened **Podium prediction** with your details filled in (%s).' % label)
            if st.button('Open podium prediction', key='open-prediction-%d' % index):
                st.session_state.goto = PREDICT
                st.rerun()


def show_answers(turn):
    if turn.get('defaults'):
        st.caption('No season was given, so the figures cover every season in the graph (1950-2024).')
    columns = st.columns(len(turn['answers']))
    for column, answer in zip(columns, turn['answers']):
        with column.container(border=True):
            info = llm.MODELS[answer['model']]
            st.markdown('**%s**  \n<span class="pw-muted">%s · %s</span>' % (answer['model'], info['family'], info['size']),
                        unsafe_allow_html=True)
            if answer['error']:
                st.error('API connection error', icon='⚠️')
                st.caption('The model could not be reached, so here are the facts straight from the knowledge graph:')
                st.markdown(answer['answer'].split('\n\n', 1)[1].replace('\n', '  \n'))
            else:
                st.markdown(answer['answer'].replace('\n', '  \n'))
                st.caption('⏱ %.2f s · %s tokens in / %s out' % (answer['latency_s'], answer['input_tokens'], answer['output_tokens']))


def show_trace(turn):
    retrieval = turn['retrieval']
    with st.expander('🔍 How this answer was found (retrieval trace)'):
        tabs = st.tabs(['Understood as', 'Graph query', 'Raw results', 'Subgraph', 'Prompt'])
        with tabs[0]:
            st.markdown('**Question type:** ' + INTENT_NAMES.get(retrieval['intent'], retrieval['intent']))
            entities = {CACHE_NAMES[k]: v for k, v in turn['cache'].items() if k in CACHE_NAMES}
            st.markdown('**Entities used:** ' + (' '.join('<span class="pw-badge">%s: %s</span>' % (k, v)
                                                            for k, v in entities.items()) or 'none'), unsafe_allow_html=True)
            st.markdown('**What the figures cover:** ' + retrieval['scope'])
        with tabs[1]:
            st.caption('Cypher is the query language of the Neo4j graph. The assistant only runs fixed, tested queries '
                       'like this one; your words are passed in as parameters, never as code.')
            st.markdown('**Template:** `%s`' % retrieval['template'])
            st.code(retrieval['cypher'], language='cypher')
            st.markdown('**Parameters**')
            st.code(json.dumps(retrieval['params'], indent=2), language='json')
        with tabs[2]:
            if retrieval['rows']:
                st.dataframe(pd.DataFrame(retrieval['rows']), hide_index=True, width='stretch')
            else:
                st.caption('The query returned no rows.')
        with tabs[3]:
            if subgraph.is_graphical(retrieval['template']) and retrieval['rows']:
                nodes, edges, statements = subgraph.build(retrieval)
                figure = subgraph.draw(retrieval)
                st.pyplot(figure)
                plt.close(figure)
                left, right = st.columns(2)
                left.markdown('**Nodes**')
                left.dataframe(nodes, hide_index=True, width='stretch')
                right.markdown('**Edges**')
                right.dataframe(edges, hide_index=True, width='stretch')
                st.markdown('**Relationship statements**')
                st.code('\n'.join(statements), language='cypher')
            else:
                st.caption('This answer is a count, sum, average or similar value worked out over many graph records, '
                           'so there is no single subgraph to draw. The value itself is in "Raw results".')
        with tabs[4]:
            if turn.get('answers'):
                st.caption('Both models received exactly this prompt and these rows.')
                st.code(turn['answers'][0]['prompt'], language='text')
            else:
                st.caption('No model was asked, because the graph had no data for this question.')


# ---------- prediction view ----------

def prediction_view():
    header('🏆 PitWall · Podium prediction',
           'The Milestone 1 model estimates the chance of a top-3 finish from information known before the race.')
    if st.session_state.prediction_context is None:
        start_manual_prediction()
    context = st.session_state.prediction_context

    if context['message']:
        st.success('✏️ Filled in from your chat message: "%s" · **%s, %s**'
                   % (context['message'], context['info']['driver'], context['info']['race']))
    else:
        st.info('Manual entry: the fields start at typical values (training medians). Change any of them, then press '
                '**Predict podium chance**. Or ask in the chat, e.g. "Predict Norris at the 2024 Miami Grand Prix".')

    st.markdown(' '.join('<span class="pw-badge">%s</span>' % badge for badge in SOURCE_BADGES.values()),
                unsafe_allow_html=True)
    st.caption('Each field shows where its value came from. Default values are shown in gray.')
    defaults = sum(s == 'default' for s in context['sources'].values())
    if defaults >= MANY_DEFAULTS:
        st.warning('⚠️ %d of the 23 inputs are typical values (training medians), not facts about a real driver and race. '
                   'Replace the ones you know for a more meaningful prediction.' % defaults)

    result = st.session_state.prediction_result
    values = prediction_form(context, result)
    if values is not None:
        try:
            run_prediction(context, values)
        except graph.ERRORS:
            st.session_state.prediction_result = {'db_error': True}   # pressing the button again retries
        st.rerun()   # redraw, so every field shows its new source ("You entered") straight away
    if result and result.get('db_error'):
        st.error(GRAPH_DOWN)
    elif result and result.get('errors'):
        show_errors(result['errors'])
    elif result:
        show_prediction(context, result)


def group_of_error(error):
    label = error.split(':')[0]
    return next((group for group, features in GROUPS.items()
                 if any(predictor.FEATURES[f][0] == label for f in features)), 'Grid & qualifying')


def show_errors(errors):
    lines = ['- **%s** › %s' % (group_of_error(e), e) for e in errors]
    st.error('⚠️ No prediction yet: please fix %d input%s (marked ⚠ on its tab), then press the button again.\n\n%s'
             % (len(errors), '' if len(errors) == 1 else 's', '\n'.join(lines)))


def prediction_form(context, result):
    """The 23 inputs in five groups. Returns the submitted values, or None if not submitted."""
    entered = {}
    bad_groups = {group_of_error(e) for e in (result or {}).get('errors', [])}
    with st.form('prediction_form'):
        tabs = st.tabs(['%s%s (%d)' % ('⚠ ' if group in bad_groups else '', group, len(features))
                        for group, features in GROUPS.items()])
        for tab, features in zip(tabs, GROUPS.values()):
            with tab:
                columns = st.columns(2)
                for i, feature in enumerate(features):
                    with columns[i % 2]:
                        entered[feature] = feature_input(feature, context)
        submitted = st.form_submit_button('Predict podium chance', type='primary', width='stretch')
    return entered if submitted else None


def feature_input(feature, context):
    label, unit, kind = predictor.FEATURES[feature]
    low, high = predictor.valid_ranges()[feature]
    source = context['sources'][feature]
    value = context['values'][feature]
    version = st.session_state.form_version
    help_text = '%s. Valid range: %g to %g.' % (unit[0].upper() + unit[1:], low, high)
    if feature in HELP_EXAMPLES:
        help_text += ' ' + HELP_EXAMPLES[feature]
    # the container key carries the source, so CSS can gray out the default fields
    with st.container(key='src-%s-%d-%s' % (source, version, feature)):
        if kind in ('count', 'yes/no'):
            entered = st.number_input(label, value=None if value is None else int(round(value)), step=1,
                                      help=help_text, key='in-%d-%s' % (version, feature), placeholder='required')
        else:
            entered = st.number_input(label, value=value, step=0.01, format='%.3f', help=help_text,
                                      key='in-%d-%s' % (version, feature), placeholder='required')
        st.caption(SOURCE_BADGES[source])
    return entered


def run_prediction(context, values):
    # an edited field counts as entered by the user from now on
    for feature, value in values.items():
        if value is not None and context['values'][feature] is not None and float(value) != float(context['values'][feature]):
            context['sources'][feature] = 'user'
        context['values'][feature] = value

    errors = predictor.validate(values)
    if errors:
        st.session_state.prediction_result = {'errors': errors}   # no probability for invalid input
        return

    with st.spinner('Calculating the podium chance and its explanation...'):
        prediction = predictor.predict(values)
        contributions, base = predictor.shap_contributions(values)
        info = context['info'] or {'driver': 'This driver', 'race': 'this race', 'circuit_id': None, 'date': None}
        facts = predictor.supporting_facts(context['driver_id'], context['team'], info['circuit_id'], info['date']) \
            if context['driver_id'] is not None else []
        model = st.session_state.get('chosen_explain_model', llm.DEFAULT_MODELS[0])
        explanation = explain.explain(info, prediction, contributions, base, facts, model)
        lime = predictor.lime_weights(values).as_list()   # kept as data; the chart is drawn fresh each time
        # read once here, so redrawing the result never needs the graph again
        actual = predictor.actual_result(context['driver_id'], context['race_id']) if context['driver_id'] else None
    st.session_state.prediction_result = {'prediction': prediction, 'contributions': contributions, 'base': base,
                                          'facts': facts, 'explanation': explanation, 'lime': lime, 'actual': actual,
                                          'defaults': sum(s == 'default' for s in context['sources'].values())}


def show_prediction(context, result):
    prediction = result['prediction']
    threshold = prediction['threshold']
    st.divider()
    if result['defaults'] >= MANY_DEFAULTS:
        st.warning('⚠️ **%d of the 23 inputs are typical values (training medians), not facts about this driver and race.** '
                   'Treat this prediction as a rough what-if, not a forecast.' % result['defaults'])

    one, two, three = st.columns(3)
    with one:
        st.markdown('**Podium probability** (model prediction)')
        st.markdown('<div class="pw-big">%.1f%%</div>' % (100 * prediction['probability']), unsafe_allow_html=True)
        st.caption('How likely the model thinks a top-3 finish is.')
    with two:
        st.markdown('**Predicted class** (model prediction)')
        if prediction['podium']:
            st.markdown('<div class="pw-big">🏆 Podium</div>', unsafe_allow_html=True)
        else:
            st.markdown('<div class="pw-big">✖ No podium</div>', unsafe_allow_html=True)
        st.caption('Podium when the probability is at least %.4f (%.1f%%), the threshold chosen in Milestone 1. '
                   'It is low because podiums are rare: 3 of about 20 drivers.' % (threshold, 100 * threshold))
    with three:
        # kept visually apart from the prediction: its own heading, a muted colour and a side rule
        st.markdown('<div class="pw-actual-card"><b>Actual result</b> (what really happened)</div>', unsafe_allow_html=True)
        actual = result['actual']
        if actual:
            finish = '🏁 P%s' % actual['position'] if actual['position'] else '🏁 not classified'
            st.markdown('<div class="pw-actual-card"><div class="pw-big"><span class="pw-actual">%s</span></div></div>' % finish,
                        unsafe_allow_html=True)
            st.caption('%s · %s. Shown for comparison only; the model never sees it.' % (actual['race'], actual['status']))
        else:
            st.markdown('<div class="pw-actual-card"><div class="pw-big"><span class="pw-actual">–</span></div></div>',
                        unsafe_allow_html=True)
            st.caption('Not available: this race is not in the knowledge graph, or no driver and race were chosen.')

    left, right = st.columns([1.15, 1])
    with left:
        tab_shap, tab_lime = st.tabs(['What the model relied on (SHAP)', 'Local check (LIME)'])
        with tab_shap:
            shap_chart(result['contributions'])
            st.caption('**How to read it:** bars to the right pushed the prediction towards a podium, bars to the left '
                       'away from it. The size is in log-odds, the scale the model adds things up on: +0.7 roughly '
                       'doubles the odds of a podium and -0.7 roughly halves them. These are not percentage points.')
        with tab_lime:
            lime_chart(result['lime'])
            st.caption('**How to read it:** LIME fits a small, simple model around this one prediction as a second '
                       'opinion. Its conditions use standardized values (0 = the training average, 1 = one standard '
                       'deviation above it), so "Starting grid position <= -0.83" means a start near the front. Its weights are '
                       'on the probability scale and are best compared with each other, not with the SHAP numbers.')
    with right:
        answer = result['explanation']
        st.markdown('**In plain words**')
        st.markdown('<span class="pw-badge">%s</span>' % answer['model'], unsafe_allow_html=True)
        if answer['error']:
            st.error('API connection error', icon='⚠️')
            st.caption('The model could not be reached; this summary is built directly from the numbers:')
            st.markdown(answer['explanation'].split('\n\n', 1)[1].replace('\n', '  \n'))
        else:
            st.markdown(answer['explanation'])
        st.caption('This describes what the model relies on. A strong factor is not a reason why a driver finishes '
                   'on the podium.')
        with st.expander('Facts from the knowledge graph (races before this one)'):
            if result['facts']:
                for fact in result['facts']:
                    st.markdown('- ' + explain.fact_sentence(fact))
            else:
                st.caption('None: no driver, circuit or team is known for this prediction.')
        with st.expander('What the model relies on in general'):
            importance = predictor.global_importance()
            st.dataframe(importance[['label', 'mean_abs_shap']].rename(columns={'label': 'Feature', 'mean_abs_shap': 'Average size of its effect (log-odds)'}),
                         hide_index=True, width='stretch')


def bar_chart(labels, numbers, xlabel, number_format):
    """One horizontal bar chart style for SHAP and LIME: green right, red left, the number on each bar
    (so the direction is never shown by colour alone). Fonts are sized for the half-width column the
    chart is shown in, and long labels are wrapped onto two lines."""
    import textwrap
    labels = ['\n'.join(textwrap.wrap(label, 34)) for label in labels]
    fig, ax = plt.subplots(figsize=(7, 6))
    colors = ['#00857C' if v > 0 else '#C8102E' for v in numbers]
    ax.barh(labels, numbers, color=colors)
    for y, v in enumerate(numbers):
        ax.text(v, y, ' ' + number_format % v + ' ', va='center', ha='left' if v > 0 else 'right', fontsize=12)
    ax.axvline(0, color='#15151E', linewidth=0.8)
    ax.set_xlabel(xlabel, fontsize=12)
    ax.spines[['top', 'right']].set_visible(False)
    ax.tick_params(axis='y', labelsize=12)
    ax.tick_params(axis='x', labelsize=11)
    # room on both sides for the numbers, so a short bar's label never runs into the axis labels
    lo, hi = min(min(numbers), 0), max(max(numbers), 0)
    span = (hi - lo) or 1
    ax.set_xlim(lo - 0.3 * span, hi + 0.25 * span)
    fig.tight_layout()
    st.pyplot(fig)
    plt.close(fig)


def shap_chart(contributions):
    top = contributions.head(10).iloc[::-1]
    bar_chart(list(top['label']), list(top['shap_log_odds']),
              '← lowers the podium chance   |   raises it →   (log-odds)', '%+.2f')


def plain_condition(condition):
    """'grid_position <= -0.83' -> 'Starting grid position <= -0.83' (no internal variable names on screen)."""
    for feature in sorted(predictor.FEATURES, key=len, reverse=True):   # longest first: grid_position_relative before grid_position
        if feature in condition:
            return condition.replace(feature, predictor.FEATURES[feature][0])
    return condition


def lime_chart(weights):
    weights = weights[::-1]
    bar_chart([plain_condition(condition) for condition, _ in weights], [w for _, w in weights],
              '← towards no podium   |   towards podium →   (LIME weight, probability scale)', '%+.3f')


# ---------- page ----------

init_state()
sidebar()
if st.session_state.view == CHAT:
    chat_view()
else:
    prediction_view()
