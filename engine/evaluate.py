"""One engine scores every rota (optimised and baseline) the same way: cost, KPIs, compliance.

Pay model per person per week
  contracted hours are guaranteed:            rate x max(paid hours, contract)
  India: work beyond the daily limit or 48h:  + rate x statutory overtime hours (so 2x in total)
         statutory overtime = max(sum of daily excess, weekly excess)   (OSH Code)
  UK:    hours above max(contract, 37.5h):    + rate x (premium - 1)   (company policy, 1.5x default)
         hours above 48 (opted-out staff):    + rate x (2 - premium)   (double time in total)
  shift differentials (GCC evenings / weekends): + rate x premium % x hours in the window

Compliance audit per person (pass / fail): weekly hours cap, daily spread-over, rest gap between
days, the 2x overtime trigger, and one day off in seven. Illustrative only, not legal advice.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from config.markets import DAY_LABELS

from .rota import Person, RotaResult, paid_hours
from .staffing import Week, achieved_service

RULES = ["Weekly hours cap", "Daily spread-over", "Rest between shifts", "2× overtime trigger", "Day off in 7"]


def to_shifts(res: RotaResult, people: list[Person], week: Week, market) -> pd.DataFrame:
    reg = market.region
    cols = ["staff_id", "name", "role", "contract_type", "lead", "gender", "e", "day_idx", "day", "date", "start",
            "end", "span", "paid", "break_h", "diff_cost", "start_ts", "end_ts"]
    if res.assign.empty:
        return pd.DataFrame(columns=cols)
    from .rota import diff_premium

    rows = []
    for e, d, s, t in res.assign[["e", "d", "start", "end"]].itertuples(index=False):
        p = people[int(e)]
        span = int(t) - int(s)
        paid = paid_hours(span, reg)
        date = week.dates[int(d)]
        rows.append({"staff_id": p.staff_id, "name": p.name, "role": p.role, "contract_type": p.ctype,
                     "lead": p.lead, "gender": p.gender, "e": int(e), "day_idx": int(d), "day": DAY_LABELS[int(d)],
                     "date": date, "start": int(s), "end": int(t), "span": span, "paid": paid,
                     "break_h": span - paid, "diff_cost": diff_premium(int(d), int(s), int(t), p.rate, market)})
    out = pd.DataFrame(rows)
    out["start_ts"] = (out["date"] + pd.to_timedelta(out["start"], unit="h")).dt.tz_localize(reg.timezone)
    out["end_ts"] = (out["date"] + pd.to_timedelta(out["end"], unit="h")).dt.tz_localize(reg.timezone)
    return out.sort_values(["day_idx", "start", "name"]).reset_index(drop=True)


def grid(shifts: pd.DataFrame, week: Week) -> np.ndarray:
    g = np.zeros((7, week.H), int)
    for d, s, t in shifts[["day_idx", "start", "end"]].itertuples(index=False):
        g[d, s - week.h0:t - week.h0] += 1
    return g


def person_table(shifts: pd.DataFrame, people: list[Person], market, daily_limit: float) -> pd.DataFrame:
    reg = market.region
    m = reg.ot_multiplier
    rows = []
    by_e = {e: g for e, g in shifts.groupby("e")} if len(shifts) else {}
    for p in people:
        g = by_e.get(p.idx)
        H = float(g["paid"].sum()) if g is not None else 0.0
        days = int(g["day_idx"].nunique()) if g is not None else 0
        max_span = float(g["span"].max()) if g is not None else 0.0
        daily_excess = float(np.clip(g["paid"] - daily_limit, 0, None).sum()) if g is not None else 0.0
        min_rest = np.inf
        if g is not None and len(g) > 1:
            g2 = g.sort_values("start_ts")
            gaps = (g2["start_ts"].iloc[1:].reset_index(drop=True)
                    - g2["end_ts"].iloc[:-1].reset_index(drop=True)).dt.total_seconds() / 3600
            min_rest = float(gaps.min())
        if reg.code == "india":
            ot2 = max(daily_excess, max(0.0, H - reg.double_time_after))
            ot_hours = ot2
            premium = p.rate * ot2
        else:
            ot_hours = max(0.0, H - max(p.contract, reg.ot_threshold))
            ot2 = max(0.0, H - reg.double_time_after)
            premium = p.rate * ((m - 1) * ot_hours + (2 - m) * ot2)
        diff = float(g["diff_cost"].sum()) if g is not None else 0.0
        base = p.rate * max(H, p.contract)
        cap_limit = reg.opt_out_cap if p.opt_out else reg.weekly_cap
        late_women = int((g["end"] > 19).sum()) if (g is not None and reg.code == "india" and p.gender == "F") else 0
        rows.append({
            "staff_id": p.staff_id, "name": p.name, "role": p.role, "contract_type": p.ctype, "lead": p.lead,
            "opt_out": p.opt_out, "contract_hours": p.contract, "paid_hours": H, "days": days, "max_span": max_span,
            "min_rest": min_rest, "daily_excess": daily_excess, "extra_hours": max(0.0, H - p.contract),
            "ot_hours": ot_hours, "double_hours": ot2, "rate": p.rate, "base_pay": base, "premium_pay": premium,
            "differential_pay": diff, "cost": base + premium + diff,
            "utilisation_pct": 100 * H / p.contract if p.contract else 0.0,
            "weekend_shifts": int(g["day_idx"].isin([5, 6]).sum()) if g is not None else 0,
            "late_shifts_women": late_women,
            # compliance (True = pass)
            "Weekly hours cap": H <= cap_limit + 1e-9,
            "Daily spread-over": max_span <= reg.spread_over_cap + 1e-9,
            "Rest between shifts": min_rest >= reg.min_rest - 1e-9,
            "2× overtime trigger": ot2 <= 1e-9,
            "Day off in 7": days <= 7 - reg.min_days_off,
            "cap_limit": cap_limit,
        })
    return pd.DataFrame(rows)


def violations(pt: pd.DataFrame) -> int:
    return int((~pt[RULES]).sum().sum()) if len(pt) else 0


def evaluate(res: RotaResult, people: list[Person], req: np.ndarray, vol: np.ndarray, week: Week, market, site,
             rules: dict, daily_limit: float, week_fc: pd.DataFrame) -> dict:
    shifts = to_shifts(res, people, week, market)
    sched = grid(shifts, week) if len(shifts) else np.zeros_like(req)
    flex = res.flex if res.flex is not None else pd.DataFrame(columns=["d", "start", "end", "count"])
    flex_grid = np.zeros_like(sched)
    for d, s, t, n in flex[["d", "start", "end", "count"]].itertuples(index=False):
        flex_grid[int(d), int(s) - week.h0:int(t) - week.h0] += int(n)
    flex_hours = float(flex_grid.sum())
    flex_cost = flex_hours * market.flex_rate  # agency hours are outside the per-person compliance audit
    sched = sched + flex_grid
    pt = person_table(shifts, people, market, daily_limit)
    mask = week.mask
    short = np.clip(req - sched, 0, None) * mask
    over = np.clip(sched - req, 0, None) * mask
    peak = (req >= np.percentile(req[mask], 75)) & mask if mask.any() else mask
    revenue_d = week_fc.groupby(week_fc["date"].dt.day_of_week)["revenue"].sum().reindex(range(7), fill_value=0)
    volume_d = vol.sum(1)
    cost = float(pt["cost"].sum()) + flex_cost
    paid = float(pt["paid_hours"].sum())
    revenue = float(revenue_d.sum())
    budget = revenue * rules["labour_target_pct"] / 100
    k = {
        "volume": float(vol.sum()), "revenue": revenue, "required_hours": float(req.sum()),
        "scheduled_hours": float(sched.sum()), "paid_hours": paid, "labour_cost": cost,
        "labour_pct": 100 * cost / revenue if revenue else 0.0, "budget": budget, "budget_variance": cost - budget,
        "coverage_pct": 100 * float(np.minimum(sched, req).sum()) / max(float(req.sum()), 1),
        "understaffed_hours": float(short.sum()), "overstaffed_hours": float(over.sum()),
        "understaffed_peak_hours": float(short[peak].sum()), "peak_cells": int(peak.sum()),
        "ot_hours": float(pt["ot_hours"].sum()), "double_hours": float(pt["double_hours"].sum()),
        "extra_hours": float(pt["extra_hours"].sum()), "premium_pay": float(pt["premium_pay"].sum()),
        "differential_pay": float(pt["differential_pay"].sum()),
        "idle_contract_hours": float(np.clip(pt["contract_hours"] - pt["paid_hours"], 0, None).sum()),
        "utilisation_pct": 100 * paid / max(float(pt["contract_hours"].sum()), 1),
        "headcount": int(len(pt)), "violations": violations(pt),
        "flex_hours": flex_hours, "flex_cost": flex_cost,
        "revenue_per_paid_hour": revenue / paid if paid else 0.0,
        "weekend_max": int(pt["weekend_shifts"].max()) if len(pt) else 0,
        "weekend_min": int(pt.loc[pt["paid_hours"] > 0, "weekend_shifts"].min()) if (pt["paid_hours"] > 0).any() else 0,
    }
    sl = None
    if market.industry.code == "gcc":
        sl = achieved_service(vol, sched, site, rules["shrinkage"])
        workload = vol * site.aht_min / 60
        k["workload_hours"] = float(workload.sum())
        k["sla_attained_pct"] = 100 * float((sl * vol).sum() / max(vol.sum(), 1))
        k["billable_util_pct"] = 100 * k["workload_hours"] / paid if paid else 0.0
        k["cost_per_unit"] = cost / k["volume"] if k["volume"] else 0.0
    # cost by day: each person's week cost split by their paid hours per day (unrostered contract pay spread evenly)
    open_days = [d for d in range(7) if week.windows[d]] or list(range(7))
    day_cost = flex_grid.sum(1).astype(float) * market.flex_rate
    by_e = {e: g for e, g in shifts.groupby("e")} if len(shifts) else {}
    for p, row in zip(people, pt.itertuples(index=False)):
        g = by_e.get(p.idx)
        if g is None or row.paid_hours <= 0:
            day_cost[open_days] += row.cost / len(open_days)
            continue
        share = g.groupby("day_idx")["paid"].sum() / row.paid_hours
        for d, sh in share.items():
            day_cost[int(d)] += row.cost * sh
    ev = week_fc.groupby(week_fc["date"].dt.day_of_week)["event"].first().reindex(range(7))
    daily = pd.DataFrame({
        "Day": DAY_LABELS, "Date": [d.strftime("%d %b") for d in week.dates],
        "Event": [e if isinstance(e, str) else "" for e in ev],
        "Volume": np.round(volume_d).astype(int), "Revenue": revenue_d.to_numpy().round(0),
        "Required hrs": req.sum(1), "Scheduled hrs": sched.sum(1), "Short hrs": short.sum(1), "Over hrs": over.sum(1),
        "Paid hrs": [float(shifts.loc[shifts["day_idx"] == d, "paid"].sum()) if len(shifts) else 0.0 for d in range(7)],
        "Labour cost": day_cost.round(0), "Budget": (revenue_d.to_numpy() * rules["labour_target_pct"] / 100).round(0),
    })
    daily["Variance"] = daily["Labour cost"] - daily["Budget"]
    daily["Labour %"] = np.where(daily["Revenue"] > 0, 100 * daily["Labour cost"] / daily["Revenue"].clip(lower=1), 0.0).round(1)
    if sl is not None:
        daily["SLA %"] = [round(100 * float((sl[d] * vol[d]).sum() / vol[d].sum()), 1) if vol[d].sum() else None
                          for d in range(7)]
    return {"result": res, "shifts": shifts, "sched": sched, "people": pt, "kpis": k, "daily": daily, "sl": sl,
            "short": short, "peak": peak}


def impact(opt: dict, base: dict) -> dict:
    o, b = opt["kpis"], base["kpis"]
    saved = b["labour_cost"] - o["labour_cost"]
    peak_red = 100 * (b["understaffed_peak_hours"] - o["understaffed_peak_hours"]) / b["understaffed_peak_hours"] \
        if b["understaffed_peak_hours"] > 0 else 0.0
    return {
        "saved_week": saved, "saved_year": saved * 52,
        "ot_hours_eliminated": b["ot_hours"] - o["ot_hours"],
        "base_ot_hours": b["ot_hours"], "opt_ot_hours": o["ot_hours"],
        "peak_short_base": b["understaffed_peak_hours"], "peak_short_opt": o["understaffed_peak_hours"],
        "peak_short_reduction_pct": peak_red,
        "violations_base": b["violations"], "violations_opt": o["violations"],
        "violations_resolved": b["violations"] - o["violations"],
        "coverage_base": b["coverage_pct"], "coverage_opt": o["coverage_pct"],
        "cost_base": b["labour_cost"], "cost_opt": o["labour_cost"],
    }
