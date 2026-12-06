"""Put scripts/spine on sys.path so control tests can `import cards`."""
import sys
from pathlib import Path

_SPINE = str(Path(__file__).resolve().parent.parent / "spine")
if _SPINE not in sys.path:
    sys.path.insert(0, _SPINE)
