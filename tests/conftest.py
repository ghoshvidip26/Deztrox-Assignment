import pytest

from app.services.pipeline import run_pipeline


@pytest.fixture(scope="session")
def result():
    """Full run over the supplied source files."""
    return run_pipeline()
