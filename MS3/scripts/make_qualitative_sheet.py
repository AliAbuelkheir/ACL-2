"""Print the qualitative-evaluation items and write the rating workbooks (MS3 section 6:
"Qualitative sheet: a 1-5 fluency rubric for two raters, and a flag for causal language, covering the
answers of every compared model to the 4 questions per intent (40 in total). The script prints the
items. The scores are filled in by hand.").

Items: the 40 graph questions (G01-G40) x the 4 models, zero-shot answers from run1 = 160 answers.
Output (data/eval/qualitative/):
  qualitative_rater1.xlsx, qualitative_rater2.xlsx  - one workbook per rater, the same 160 answers
  answer_key.csv                                    - which model wrote each answer (raters: do not open)
Run from the MS3 folder:  .venv\\Scripts\\python.exe scripts\\make_qualitative_sheet.py run1
"""
import random
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
warnings.filterwarnings('ignore')

import pandas as pd  # noqa: E402
from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402
from openpyxl.worksheet.datavalidation import DataValidation  # noqa: E402

from assistant import evaluation as ev, llm  # noqa: E402

OUT = ev.EVAL_DIR / 'qualitative'
INTENT_NAMES = {
    'driver_season_stats': 'Driver results', 'driver_circuit_record': 'Driver record at a circuit',
    'constructor_reliability': 'Team reliability', 'head_to_head': 'Teammate head-to-head',
    'constructor_season_stats': 'Team results', 'race_result': 'Race winner and podium', 'circuit_info': 'Circuit facts',
    'qualifying': 'Qualifying and grid', 'pit_stops': 'Pit stops', 'season_overview': 'Season overview',
}

INSTRUCTIONS = [
    'Qualitative evaluation of the PitWall assistant (MS3, section 6)',
    '',
    'You will rate 160 answers: 40 Formula 1 questions, each answered by 4 different language models.',
    'The answers are shuffled and labelled with a code; you are not told which model wrote which answer.',
    '',
    'How to rate',
    '1. Work ALONE. Do not discuss answers or scores with the other rater until both of you are finished.',
    '2. For every row, fill in two columns on the "Ratings" sheet:',
    '   - Fluency (1-5): how natural, clear and easy to read the answer is (see the "Rubric and examples" sheet).',
    '   - Causal language (Yes/No): Yes if the answer presents something as the CAUSE of a result',
    '     (e.g. "because", "led to", "thanks to", "caused"); No otherwise.',
    '3. Rate the WRITING only. Do not check whether the numbers are correct: factual correctness is measured',
    '   separately and automatically against the knowledge graph.',
    '4. Every answer may end with a fixed data note added by the program (e.g. about sprint points). That note is',
    '   the same for every model and is NOT shown here.',
    '5. Use the drop-down lists. Leave the "Comment" column empty unless something is worth noting.',
    '6. Do not change any other column, add rows, or re-sort the sheet.',
    '7. Save the file under the same name when you are done and give it back.',
    '',
    'Please do not open data/eval/qualitative/answer_key.csv before you have finished: it shows which model wrote each answer.',
]

RUBRIC = [
    (5, 'Excellent', 'Natural, clear and well organised; reads like a knowledgeable person wrote it; no awkward wording.',
     'Charles Leclerc finished on the podium 11 times in 2022. These figures count Grand Prix results only.'),
    (4, 'Good', 'Clear and correct English with small awkward spots (a stiff phrase, slight repetition).',
     'In the 2022 season, Charles Leclerc achieved a total of 11 podiums. The figures cover Grand Prix results.'),
    (3, 'Acceptable', 'Understandable, but clearly mechanical, repetitive or oddly structured; needs some effort.',
     'Driver: Charles Leclerc. Podiums: 11. Season 2022. The result is 11 podiums for the driver Charles Leclerc.'),
    (2, 'Poor', 'Hard to read: broken sentences, confusing order, raw field names or unexplained symbols.',
     'leclerc podiums=11 first_season 2022 races 22 points 291.0 the answer podiums 11 for season.'),
    (1, 'Very poor', 'Very hard or impossible to understand, or not an answer to the question at all.',
     'Please provide the question you would like me to answer.'),
]
CAUSAL_EXAMPLES = [
    ('Yes', 'He won because he started from pole position.'),
    ('Yes', 'The strong team pace led to his 11 podiums.'),
    ('No', 'He started from pole position and won the race.'),
    ('No', 'He finished on the podium 11 times in 2022.'),
]

HEADER_FILL = PatternFill('solid', fgColor='15151E')
INPUT_FILL = PatternFill('solid', fgColor='FFF7E6')


def model_text(answer):
    # the fixed caveat note added by code is the same for every model; raters judge the model's own words
    return answer.split('\n\nNote:')[0].strip()


def build_rows(run):
    items = {i['id']: i for i in ev.load_items() if i.get('qualitative')}
    answers = [a for a in ev.latest_answers(run) if a['style'] == 'zero' and a['item'] in items]
    expected = len(items) * len(llm.MODELS)
    if len(answers) != expected:
        raise SystemExit('run %s has %d of %d zero-shot answers for the 40 questions; finish the run first' % (run, len(answers), expected))
    random.Random(2026).shuffle(answers)   # fixed seed: both raters see the same order
    rows = []
    for number, a in enumerate(answers, 1):
        rows.append({'row': number, 'item': a['item'], 'code': 'R%03d' % number, 'model': a['model'],
                     'question type': INTENT_NAMES[items[a['item']]['intent']], 'question': a['question'],
                     'answer': model_text(a['answer'])})
    return rows


def write_workbook(path, rater, rows):
    wb = Workbook()
    ws = wb.active
    ws.title = 'Instructions'
    for i, line in enumerate(INSTRUCTIONS + ['', 'This workbook is for: ' + rater], 1):
        ws.cell(row=i, column=1, value=line).font = Font(bold=(i == 1 or line in ('How to rate',)), size=13 if i == 1 else 11)
    ws.column_dimensions['A'].width = 120

    rubric = wb.create_sheet('Rubric and examples')
    rubric.append(['Fluency score', 'Meaning', 'What it looks like', 'Illustrative example (invented for this rubric)'])
    for score, meaning, description, example in RUBRIC:
        rubric.append([score, meaning, description, example])
    rubric.append([])
    rubric.append(['Causal language', '', 'Example sentence'])
    for flag, sentence in CAUSAL_EXAMPLES:
        rubric.append([flag, '', sentence])
    for column, width in zip('ABCD', (14, 14, 70, 80)):
        rubric.column_dimensions[column].width = width
    for row in rubric.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical='top')
    for cell in rubric[1]:
        cell.font, cell.fill = Font(bold=True, color='FFFFFF'), HEADER_FILL

    ratings = wb.create_sheet('Ratings')
    columns = ['Row', 'Answer code', 'Question type', 'Question', 'Answer', 'Fluency (1-5)', 'Causal language (Yes/No)', 'Comment (optional)']
    ratings.append(columns)
    for r in rows:
        ratings.append([r['row'], r['code'], r['question type'], r['question'], r['answer'], None, None, None])
    for column, width in zip('ABCDEFGH', (6, 12, 22, 40, 90, 14, 16, 30)):
        ratings.column_dimensions[column].width = width
    for row in ratings.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical='top')
        row[5].fill = row[6].fill = INPUT_FILL
    for cell in ratings[1]:
        cell.font, cell.fill = Font(bold=True, color='FFFFFF'), HEADER_FILL
    ratings.freeze_panes = 'A2'
    last = len(rows) + 1
    fluency = DataValidation(type='whole', operator='between', formula1='1', formula2='5', allow_blank=True,
                             showErrorMessage=True, errorTitle='Fluency', error='Please enter a whole number from 1 to 5.')
    causal = DataValidation(type='list', formula1='"Yes,No"', allow_blank=True, showErrorMessage=True,
                            errorTitle='Causal language', error='Please choose Yes or No.')
    ratings.add_data_validation(fluency)
    ratings.add_data_validation(causal)
    fluency.add('F2:F%d' % last)
    causal.add('G2:G%d' % last)
    wb.active = wb.index(ws)
    wb.save(path)


def main(run):
    rows = build_rows(run)
    OUT.mkdir(parents=True, exist_ok=True)
    for row in rows:   # MS3: "The script prints the items."
        print('%s  [%s]  %s\n      %s\n' % (row['code'], row['question type'], row['question'], row['answer'].replace('\n', ' ')))
    for rater in ('rater1', 'rater2'):
        path = OUT / ('qualitative_%s.xlsx' % rater)
        if path.exists():
            raise SystemExit('%s exists already; not overwriting a rating file' % path)
        write_workbook(path, 'Rater %s' % rater[-1], rows)
    pd.DataFrame(rows)[['row', 'code', 'item', 'model']].to_csv(OUT / 'answer_key.csv', index=False)
    print(len(rows), 'answers written to', OUT)


if __name__ == '__main__':
    main(sys.argv[1])
