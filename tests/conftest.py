import os
import tempfile

import pytest


@pytest.fixture(autouse=True, scope="session")
def _isolated_state_dir():
    """Keep recorded races and retrained selectors out of the working tree during tests."""
    old = os.environ.get("AACP_STATE_DIR")
    with tempfile.TemporaryDirectory(prefix="aacp-state-") as d:
        os.environ["AACP_STATE_DIR"] = d
        yield d
    if old is None:
        os.environ.pop("AACP_STATE_DIR", None)
    else:
        os.environ["AACP_STATE_DIR"] = old
