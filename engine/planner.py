"""Glue: history -> forecast -> requirement -> optimised + baseline rota -> impact, for one site-week.

The MILP takes 2-7 s for a site-week, so the 48 demo site-weeks are solved offline with a longer
time limit (scripts/precompute_rotas.py) and stored in sample_data/precomputed_rotas.json, keyed by
the SHA-256 of every input the solver sees (requirement grid, staff table, rules, flex rate and the
model version). Any change - a rule slider, an upload, a new seed - changes the key and the rota is
re-solved live within a time limit. tests/test_planner.py checks that the stored rotas still match.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from config import india_rates
from config.markets import HISTORY_END, HORIZON_WEEKS, Market

from . import forecaster as fc
from . import rota, staffing
from .evaluate import evaluate, impact
from .synth import site_events


def default_rules(market: Market, site) -> dict:
    return {
        "productivity": market.productivity, "min_staff": market.min_staff,
        "sla_pct": site.sla_pct or 80.0, "shrinkage": market.shrinkage,
        "labour_target_pct": market.labour_target_pct, "daily_limit": daily_limit_for(market, site),
    }


def daily_limit_for(market: Market, site) -> float:
    """India: the state's daily working-hours limit (Labour Codes presets); UK: the region policy value."""
    if market.region.code == "india":
        state = india_rates.CITY_STATE.get(site.city, "Central sphere")
        return float(india_rates.PRESETS[state].daily_hours)
    return market.region.daily_limit


def state_for(site) -> str:
    return india_rates.CITY_STATE.get(site.city, "Central sphere")


def events_for(market: Market, site) -> pd.DataFrame:
    return site_events(market, site)[["event", "start_date", "end_date"]]


def forecast_site(history: pd.DataFrame, market: Market, site, events: pd.DataFrame | None = None) -> dict:
    hist = history[history["site_id"] == site.site_id]
    ev = events_for(market, site) if events is None else events
    model = fc.fit(hist, ev)
    start = model["last_date"] + pd.Timedelta(days=1)
    start = start + pd.Timedelta(days=(7 - start.day_of_week) % 7)  # planning weeks run Monday-Sunday
    pred = fc.predict(model, ev, start, HORIZON_WEEKS * 7, market.closures)
    bt = fc.backtest(hist, ev, 28, market.closures)
    return {"model": model, "forecast": pred, "backtest": bt, "start": start, "history": hist, "events": ev}


def week_starts(fcst: dict) -> list[pd.Timestamp]:
    return [fcst["start"] + pd.Timedelta(weeks=i) for i in range(HORIZON_WEEKS)]


def week_forecast(fcst: dict, week_start: pd.Timestamp) -> pd.DataFrame:
    p = fcst["forecast"]
    return p[(p["date"] >= week_start) & (p["date"] < week_start + pd.Timedelta(days=7))]


MODEL_VERSION = "2026-12-07.2"  # bump when the MILP formulation changes: stored rotas are then ignored
CACHE_FILE = Path(__file__).resolve().parent.parent / "sample_data" / "precomputed_rotas.json"
LIVE_TIME_LIMIT = 4.0
OFFLINE_TIME_LIMIT = 25.0


def prepare(market: Market, site, fcst: dict, staff: pd.DataFrame, week_start: pd.Timestamp, rules: dict,
            uplift_pct: float = 0.0) -> dict:
    week = staffing.make_week(week_start, site.windows, market.closures)
    wfc = week_forecast(fcst, week_start).copy()
    if uplift_pct:
        wfc[["volume", "transactions", "revenue"]] *= 1 + uplift_pct / 100
    vol = staffing.volume_grid(wfc, week)
    req = staffing.requirement(vol, week, market, site, rules)
    floor = np.where(week.mask, rules["min_staff"], 0).astype(np.int64)
    return {"week": week, "week_fc": wfc, "vol": vol, "req": req.astype(np.int64), "floor": floor,
            "people": rota.people_from(staff, market)}


SOLVER_RULES = ("daily_limit", "min_staff")  # the rest (productivity, SLA, shrinkage) reach the solver via req


def solve_key(market: Market, site, week_start, req, floor, staff: pd.DataFrame, rules: dict, flex_rate) -> str:
    """SHA-256 of everything the MILP reads. Budget-only settings (labour target %) are left out on
    purpose, so moving the budget slider never forces a re-solve."""
    h = hashlib.sha256()
    for part in (MODEL_VERSION, market.key, site.site_id, f"{pd.Timestamp(week_start):%Y-%m-%d}",
                 json.dumps({k: float(rules[k]) for k in SOLVER_RULES}), repr(flex_rate),
                 # lineterminator fixed: pandas defaults to os.linesep, which would give Windows and Linux
                 # (Streamlit Cloud) different keys for the same staff table
                 staff.to_csv(index=False, float_format="%.4f", lineterminator="\n")):
        h.update(part.encode("utf-8") + b"|")
    h.update(np.ascontiguousarray(req, dtype=np.int64).tobytes())
    h.update(np.ascontiguousarray(floor, dtype=np.int64).tobytes())
    return h.hexdigest()


@lru_cache(maxsize=1)
def _stored() -> dict:
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data.get("plans", {}) if data.get("model_version") == MODEL_VERSION else {}


def stored_result(key: str) -> rota.RotaResult | None:
    hit = _stored().get(key)
    if not hit:
        return None
    assign = pd.DataFrame(hit["assign"], columns=["e", "d", "start", "end"])
    flex = pd.DataFrame(hit["flex"], columns=["d", "start", "end", "count"])
    return rota.RotaResult(assign, hit["method"], hit["solve_s"], hit.get("gap"),
                           f"Solved offline with a {OFFLINE_TIME_LIMIT:.0f}-second limit and stored, so the demo opens "
                           "instantly. Change a rule or upload data and it re-solves live.", flex=flex)


def to_stored(res: rota.RotaResult, label: str) -> dict:
    return {"label": label, "method": res.method, "solve_s": round(res.solve_s, 2), "gap": res.gap,
            "assign": res.assign[["e", "d", "start", "end"]].astype(int).values.tolist(),
            "flex": res.flex[["d", "start", "end", "count"]].astype(int).values.tolist()}


def plan_week(market: Market, site, fcst: dict, staff: pd.DataFrame, week_start: pd.Timestamp, rules: dict,
              uplift_pct: float = 0.0, time_limit: float = LIVE_TIME_LIMIT, use_flex: bool = True,
              use_stored: bool = True) -> dict:
    p = prepare(market, site, fcst, staff, week_start, rules, uplift_pct)
    week, wfc, vol, req, floor, people = (p[k] for k in ("week", "week_fc", "vol", "req", "floor", "people"))
    dl = rules["daily_limit"]
    flex_rate = market.flex_rate if use_flex else None
    key = solve_key(market, site, week_start, req, floor, staff, rules, flex_rate)
    opt_res = stored_result(key) if use_stored else None
    if opt_res is None:
        opt_res = rota.optimise(req, floor, week, people, market, dl, time_limit=time_limit, flex_rate=flex_rate)
    base_res = rota.static_baseline(req, week, people, market)
    opt = evaluate(opt_res, people, req, vol, week, market, site, rules, dl, wfc)
    base = evaluate(base_res, people, req, vol, week, market, site, rules, dl, wfc)
    return {"week": week, "week_fc": wfc, "vol": vol, "req": req, "floor": floor, "people": people, "opt": opt,
            "base": base, "impact": impact(opt, base), "rules": rules, "site": site, "market": market,
            "week_start": pd.Timestamp(week_start), "solve_key": key, "use_flex": use_flex}


def history_end() -> pd.Timestamp:
    return HISTORY_END
