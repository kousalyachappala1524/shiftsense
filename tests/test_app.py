"""The Streamlit app, headless: every region x industry x tab renders without an exception."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TABS = ["Overview", "Forecast", "Rota", "KPIs", "Compliance", "What-If", "AI Analyst"]


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.mark.parametrize("mode,industry", [("india", "retail"), ("uk", "retail"), ("india", "gcc"), ("uk", "gcc")])
def test_every_tab_renders(mode, industry):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.query_params["mode"], at.query_params["industry"] = mode, industry
    at.run()
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "Kousalya Chappala" in text and "60-Second Recruiter Walkthrough" in " ".join(e.label for e in at.expander)
    assert "Optimisation impact" in text
    for tab in TABS[1:] + (["UK Rota Checker"] if mode == "uk" else []):
        at.session_state[f"tab_{mode}"] = tab
        at.run()
        assert not at.exception, (mode, industry, tab, [e.value for e in at.exception])
    at.session_state[f"tab_{mode}"] = "AI Analyst"
    at.run()
    for q in ("saturday", "compliance", "peak", "cfo"):
        at.button(key=f"aq_{q}").click().run()
        assert not at.exception
        assert "Live Claude API mode available via API key" in " ".join(m.value for m in at.markdown)


def test_rule_change_resolves_live():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.query_params["mode"], at.query_params["industry"] = "uk", "gcc"
    at.run()
    at.slider(key="min_uk-gcc").set_value(3).run()
    assert not at.exception
    assert any("MILP" in m.value or "Greedy" in m.value for m in at.markdown)


def test_cached_plans_follow_code_changes(tmp_path):
    """st.cache_data keys on a cached function's own source and arguments, not on the engine code it calls.
    Every cached function in ui/data.py therefore takes CODE_VERSION, or after a push the running Cloud app
    keeps serving plans built by the old code (this is how the stored-rota fix first went unseen live)."""
    import ast

    from ui import data

    tree = ast.parse((ROOT / "ui" / "data.py").read_text(encoding="utf-8"))
    cached = [f for f in tree.body if isinstance(f, ast.FunctionDef)
              and any("cache_data" in ast.unparse(d) for d in f.decorator_list)]
    assert {f.name for f in cached} >= {"_demo", "_uploaded", "_forecast", "_plan"}
    for f in cached:
        assert "ver" in [a.arg for a in f.args.args], f"{f.name} must take the code version"
    assert data.CODE_VERSION == data._code_version() and len(data.CODE_VERSION) == 12

    (tmp_path / "engine").mkdir()
    (tmp_path / "engine" / "rota.py").write_text("FILL_RATE_MIN = 0.95\n")
    before = data._code_version(tmp_path)
    (tmp_path / "engine" / "rota.py").write_text("FILL_RATE_MIN = 0.96\n")
    assert data._code_version(tmp_path) != before
