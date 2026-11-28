# run pytest from the MS3 folder; this makes "from assistant import ..." work
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
