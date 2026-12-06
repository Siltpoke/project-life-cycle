import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# splits the suite across CI machines when PLC_PYTEST_SHARD is set; a no-op otherwise.
from pytest_shard import pytest_collection_modifyitems  # noqa: E402,F401

# refuse to let the suite leave a commit behind in this checkout. The hook names must land
# in the conftest namespace for pytest to discover them; see repo_sentinel for why the guard keys
# off the observable signature (HEAD moved) rather than the unknown mechanism.
from repo_sentinel import (  # noqa: E402,F401
    install_checkout_sentinel,
    pytest_sessionfinish,
    pytest_runtest_teardown,
)

install_checkout_sentinel(Path(__file__).resolve().parents[1])
