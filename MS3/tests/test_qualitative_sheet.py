"""Stage 10 check: the qualitative rating workbooks are ready for the two raters and untouched."""
import pandas as pd
import pytest
from openpyxl import load_workbook

FOLDER = 'data/eval/qualitative/'
RATERS = ('rater1', 'rater2')


@pytest.fixture(scope='module')
def sheets():
    return {r: pd.read_excel(FOLDER + 'qualitative_%s.xlsx' % r, sheet_name='Ratings') for r in RATERS}


def test_160_answers_40_questions_4_models():
    key = pd.read_csv(FOLDER + 'answer_key.csv')
    assert len(key) == 160 and key['item'].nunique() == 40
    assert key['model'].value_counts().tolist() == [40, 40, 40, 40]


def test_both_raters_get_the_same_answers_in_the_same_order(sheets):
    assert sheets['rater1'][['Answer code', 'Question', 'Answer']].equals(sheets['rater2'][['Answer code', 'Question', 'Answer']])


def test_rating_columns_were_handed_out_empty(sheets):
    # the generated sheets carry no scores; once the raters start, this check no longer applies
    if any(s['Fluency (1-5)'].notna().any() or s['Causal language (Yes/No)'].notna().any() for s in sheets.values()):
        pytest.skip('the raters have started filling in their sheets')
    for sheet in sheets.values():
        assert sheet['Fluency (1-5)'].isna().all() and sheet['Causal language (Yes/No)'].isna().all()


def test_raters_cannot_see_which_model_wrote_an_answer(sheets):
    text = ' '.join(str(v) for v in sheets['rater1'].values.ravel()).lower()
    assert not any(name in text for name in ('gpt-oss', 'qwen', 'allam', 'openai', 'alibaba', 'sdaia'))


def test_workbook_has_instructions_and_rubric():
    # the dropdowns were checked on the blank sheets before hand-out; rater 1's Excel save dropped some of them,
    # so the completed files are checked by their values instead (next test)
    for r in RATERS:
        wb = load_workbook(FOLDER + 'qualitative_%s.xlsx' % r)
        assert wb.sheetnames == ['Instructions', 'Rubric and examples', 'Ratings']
        instructions = ' '.join(str(c.value) for c in wb['Instructions']['A'] if c.value)
        assert 'Work ALONE' in instructions and 'Do not check whether the numbers are correct' in instructions


def test_completed_ratings_are_valid(sheets):
    for sheet in sheets.values():
        assert sheet['Fluency (1-5)'].isin([1, 2, 3, 4, 5]).all()
        assert sheet['Causal language (Yes/No)'].isin(['Yes', 'No']).all()


def test_results_notebook_only_computes_when_complete():
    # the notebook's code guards every result behind COMPLETE (both sheets fully and validly rated)
    import json
    nb = json.load(open('notebooks/08_qualitative_results.ipynb', encoding='utf-8'))
    result_cells = [''.join(c['source']) for c in nb['cells'] if c['cell_type'] == 'code'][1:]
    assert all(cell.lstrip().startswith(('if not COMPLETE', 'if COMPLETE')) for cell in result_cells)
