"""The core every program uses: settings, tables, services, rules, judge and approval queue."""

import sys
from pathlib import Path

# The supplement claim rules live in the main project, one folder up.
_ROOT = str(Path(__file__).resolve().parents[2])
if _ROOT not in sys.path:
    sys.path.append(_ROOT)
