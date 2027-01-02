import os
import sys
import tempfile
from pathlib import Path

# Isolated database + data dir, set before the app is imported
_tmp = Path(tempfile.mkdtemp(prefix="plotwise-test-"))
os.environ["PLOTWISE_ENV_FILE"] = str(_tmp / "no.env")  # never read the real .env in tests
os.environ["DATABASE_URL"] = f"sqlite:///{(_tmp / 'test.db').as_posix()}"
os.environ["DATA_DIR"] = str(_tmp)
os.environ["GEMINI_API_KEY"] = ""
os.environ["LEAD_WORKER"] = "0"  # no background loop in tests: they call the steps directly
os.environ["TNGIS_USER"] = ""
os.environ["PLOTWISE_SEARCH_HOME"] = str(_tmp / "search")  # our own search is never started by a test
os.environ["TNGIS_PASSWORD"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402


@pytest.fixture()
def client():
    from app.main import app

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _nothing_remembered():
    """What the app keeps in memory (keys without credit, wrong logins) does not pass from one test to the next."""
    from app import auth
    from app.services import jina_keys

    jina_keys._states.clear()
    jina_keys._last_check = 0.0
    auth._fails.clear()
    auth._all_fails.clear()
