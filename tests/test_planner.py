"""Planner engine: demo data, forecast accuracy, Erlang C, the MILP's hard rules, the baseline, the stored rotas."""

import numpy as np
import pandas as pd
import pytest

from config.markets import INDIA, MARKETS, UK, money
from engine import evaluate as ev
from engine import planner, rota, staffing, synth
from engine.evaluate import RULES


def test_money_formats():
    assert money(123456, INDIA) == "₹1.23 L" and money(12345678, INDIA) == "₹1.23 Cr"
    assert money(98765, INDIA) == "₹98,765" and money(1234.5, UK, 2) == "£1,234.50" and money(-50, UK) == "-£50"


@pytest.mark.parametrize("key", list(MARKETS))
def test_demo_data_is_deterministic(key):
    m = MARKETS[key]
    a, b = synth.generate_history(m), synth.generate_history(m)
    pd.testing.assert_frame_equal(a, b)
    s = synth.generate_staff(m)
    assert set(s["site_id"]) == {x.site_id for x in m.sites}
    assert s.groupby("site_id")["lead"].sum().min() >= 3  # enough key-holders to open and close


@pytest.mark.parametrize("key", list(MARKETS))
def test_forecast_backtest_is_accurate(plans, key):
    bt = plans[key][1]["backtest"]["daily_volume"]
    assert bt["wape"] < 12 and abs(bt["bias"]) < 6 and bt["mape"] < 15


def test_erlang_c_matches_textbook_value():
    # 10 Erlangs on 11 agents: probability of waiting 0.6821 (standard Erlang C table)
    assert staffing.erlang_c(np.array([11]), np.array([10.0]))[0] == pytest.approx(0.6821, abs=1e-3)
    n = staffing.agents_needed(np.array([60.0]), 300, 0.8, 20)  # 60 calls/h, 5-min AHT, 80/20
    assert n[0] == 8
    assert staffing.service_level(n, np.array([5.0]), 300, 20)[0] >= 0.8 > staffing.service_level(n - 1, np.array([5.0]), 300, 20)[0]


@pytest.mark.parametrize("key", list(MARKETS))
def test_optimised_rota_obeys_every_hard_rule(plans, key):
    p = plans[key][0]
    week, reg = p["week"], p["market"].region
    sh, pt = p["opt"]["shifts"], p["opt"]["people"]
    assert p["opt"]["kpis"]["violations"] == 0
    assert not sh.duplicated(["e", "day_idx"]).any()  # one shift a day
    assert (pt["paid_hours"] <= pt["cap_limit"] + 1e-9).all()
    assert (sh["span"] <= reg.spread_over_cap).all() and (sh["paid"] <= p["rules"]["daily_limit"] + 1e-9).all()
    assert (pt["min_rest"] >= reg.min_rest).all() and (pt["days"] <= 7 - reg.min_days_off).all()
    for r in sh.itertuples(index=False):  # availability
        a = p["people"][r.e].avail[r.day_idx]
        assert a and a[0] <= r.start and r.end <= a[1]
    assert (p["opt"]["sched"][week.mask] >= p["rules"]["min_staff"]).all()  # floor team every open hour
    assert p["opt"]["kpis"]["coverage_pct"] >= 100 * rota.FILL_RATE_MIN - 1e-9  # shift fill rate
    for d, w in enumerate(week.windows):  # key-holder opens and closes
        if w:
            day = sh[(sh["day_idx"] == d) & sh["lead"]]
            assert (day["start"] == w[0]).any() and (day["end"] == w[1]).any(), (key, d)


@pytest.mark.parametrize("key", list(MARKETS))
def test_optimiser_beats_the_static_baseline(plans, key):
    imp = plans[key][0]["impact"]
    assert imp["saved_week"] > 0 and imp["saved_year"] == pytest.approx(52 * imp["saved_week"])
    assert imp["violations_opt"] == 0 and imp["violations_resolved"] == imp["violations_base"]
    assert imp["peak_short_opt"] <= imp["peak_short_base"]


def test_stored_rotas_match_todays_inputs():
    """Every demo site-week has a stored rota for exactly today's inputs, so the demo never waits on the solver."""
    missing = []
    for key, m in MARKETS.items():
        hist, staff = synth.generate_history(m), synth.generate_staff(m)
        for site in m.sites:
            fcst = planner.forecast_site(hist, m, site)
            st_ = staff[staff["site_id"] == site.site_id].reset_index(drop=True)
            rules = planner.default_rules(m, site)
            for ws in planner.week_starts(fcst):
                p = planner.prepare(m, site, fcst, st_, ws, rules)
                k = planner.solve_key(m, site, ws, p["req"], p["floor"], st_, rules, m.flex_rate)
                if planner.stored_result(k) is None:
                    missing.append(f"{key} {site.site_id} {ws:%Y-%m-%d}")
    assert not missing, f"Re-run scripts/precompute_rotas.py: {missing[:5]}"


def test_solve_key_is_the_same_on_windows_and_linux(plans, monkeypatch):
    """pandas ends CSV lines with os.linesep; if the key depended on it, Streamlit Cloud (Linux) would never
    find the rotas precomputed on Windows and every demo view would be solved live."""
    import os
    p = plans["uk-retail"][0]
    staff = synth.generate_staff(p["market"]).query("site_id == @p['site'].site_id").reset_index(drop=True)
    keys = []
    for sep in ("\r\n", "\n"):
        monkeypatch.setattr(os, "linesep", sep)
        keys.append(planner.solve_key(p["market"], p["site"], p["week_start"], p["req"], p["floor"], staff,
                                      p["rules"], p["market"].flex_rate))
    assert keys[0] == keys[1] == p["solve_key"]


def test_budget_slider_does_not_force_a_resolve(plans):
    p = plans["india-retail"][0]
    rules = dict(p["rules"], labour_target_pct=20.0)
    k = planner.solve_key(p["market"], p["site"], p["week_start"], p["req"], p["floor"],
                          synth.generate_staff(p["market"]).query("site_id == @p['site'].site_id").reset_index(drop=True),
                          rules, p["market"].flex_rate)
    assert k == p["solve_key"]


def test_live_solve_and_fallbacks(plans):
    p = plans["uk-retail"][0]
    m, week, people = p["market"], p["week"], p["people"]
    res = rota.optimise(p["req"], p["floor"], week, people, m, p["rules"]["daily_limit"], time_limit=3)
    assert res.method.startswith("MILP") and res.solve_s < 15
    no_leads = [rota.Person(**{**x.__dict__, "lead": False}) for x in people]
    relaxed = rota.optimise(p["req"], p["floor"], week, no_leads, m, p["rules"]["daily_limit"], time_limit=3)
    assert relaxed.method in ("MILP (relaxed)", "Greedy fallback")
    g = rota.greedy(p["req"], week, people, m, p["rules"]["daily_limit"])
    assert g.method == "Greedy fallback" and len(g.assign)


def _fill_rate(res, people, week, m, req) -> float:
    sh = ev.to_shifts(res, people, week, m)
    sched = ev.grid(sh, week) if len(sh) else np.zeros_like(req)
    if res.flex is not None:
        for d, s, t, n in res.flex[["d", "start", "end", "count"]].itertuples(index=False):
            sched[int(d), int(s) - week.h0:int(t) - week.h0] += int(n)
    return float(np.minimum(sched, req).sum()) / float(req.sum())


def test_fill_rate_minimum_holds_under_a_demand_spike(plans):
    """A 40% demand spike is met with agency cover rather than left short: fill rate stays >= 95%."""
    p = plans["uk-retail"][0]
    m, week, people, dl = p["market"], p["week"], p["people"], p["rules"]["daily_limit"]
    spike = np.where(week.mask, np.ceil(p["req"] * 1.4), 0).astype(p["req"].dtype)
    res = rota.optimise(spike, p["floor"], week, people, m, dl, time_limit=6, flex_rate=m.flex_rate)
    assert res.method in ("MILP (optimal)", "MILP (best found in time limit)")
    assert _fill_rate(res, people, week, m, spike) >= rota.FILL_RATE_MIN - 1e-9
    # Without agency the same team can't reach 95%: the rule is softened and the page says so.
    short = rota.optimise(spike * 2, p["floor"], week, people, m, dl, time_limit=3, flex_rate=None)
    assert short.method in ("MILP (relaxed)", "Greedy fallback")
    assert short.method != "MILP (relaxed)" or "fill rate" in short.note


def test_compliance_audit_flags_a_bad_rota(plans):
    p = plans["uk-gcc"][0]
    m, week, people = p["market"], p["week"], p["people"]
    e = next(x.idx for x in people if x.ctype == "FT")
    open_days = [d for d in range(7) if week.windows[d]]
    rows = [(e, d, week.windows[d][0], week.windows[d][1]) for d in open_days]  # every open day, open to close
    rows[1] = (e, open_days[1], week.windows[open_days[1]][0], week.windows[open_days[1]][1])
    res = rota.RotaResult(pd.DataFrame(rows, columns=["e", "d", "start", "end"]), "test", 0)
    shifts = ev.to_shifts(res, people, week, m)
    pt = ev.person_table(shifts, people, m, p["rules"]["daily_limit"]).set_index("staff_id")
    row = pt.loc[people[e].staff_id]
    assert row["paid_hours"] > 48 and not row["Weekly hours cap"] and not row["2× overtime trigger"]
    assert row["Daily spread-over"] and set(RULES) <= set(pt.columns)
