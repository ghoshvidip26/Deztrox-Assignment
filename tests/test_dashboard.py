from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "streamlit_app.py")


def test_dashboard_renders():
    app = AppTest.from_file(APP, default_timeout=60).run()
    assert not app.exception
    assert not app.error or all("DOMAIN" in e.value for e in app.error)
    assert len(app.tabs) == 5
    assert any("Customer outstanding" == m.label for m in app.metric)


def test_password_hides_figures_until_entered():
    app = AppTest.from_file(APP, default_timeout=60)
    app.secrets["APP_PASSWORD"] = "example-only"
    app.run()
    assert not app.metric
    app.text_input[0].input("wrong").run()
    assert not app.metric
    app.text_input[0].input("example-only").run()
    assert app.metric and not app.exception
