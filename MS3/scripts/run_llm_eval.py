"""Ask every compared model every answerable QA item, zero-shot and few-shot (MS3 section 6).

Resumable: answers already saved in data/eval/raw/llm_<run>.jsonl are never asked again.
Run from the MS3 folder:  .venv\\Scripts\\python.exe scripts\\run_llm_eval.py run1
"""
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
warnings.filterwarnings('ignore')

from assistant import evaluation as ev, llm  # noqa: E402

run = sys.argv[1]
items = ev.load_items()
for attempt in range(1, 5):
    print('--- pass', attempt)
    ev.run_models(run, items, list(llm.MODELS), ('zero', 'few'))
    answerable = [i for i in items if i['expect'] == 'answer']
    expected = len(answerable) * len(llm.MODELS) * 2
    done = len(ev.done_keys(run))
    print('done %d of %d' % (done, expected))
    if done >= expected:
        break
print('finished run', run)
