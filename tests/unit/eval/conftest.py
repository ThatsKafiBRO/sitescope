"""The eval scripts are run as files, not installed; make them importable the same way."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[3] / "eval"))
