"""What-if: demand uplift, unplanned absence and the temp / flex rate, on top of the optimised rota.

The scenario keeps the optimised rota as published and asks what it costs to fill the gap it opens:

  scenario requirement = requirement(forecast x (1 + uplift))          (Erlang C again for GCC)
  expected cover       = own staff x (1 - absence) + agency already booked
  gap                  = staff-hours still needed, hour by hour

Two ways to fill the gap, priced with the same pay rules as the rest of the app:

  Overtime  - own staff work extra hours. Part-timers' hours up to the overtime threshold are plain
              time; the rest is paid at the overtime multiplier (2x India, statutory; 1.5x UK, policy).
              Only hours inside each person's legal weekly cap count as capacity; anything beyond
              that cannot be covered with overtime without breaking the cap.
  Flex      - temp / agency staff at the flex rate, booked in blocks of at least 4 hours
              (so a 2-hour gap still costs 4 hours).

Breakeven flex rate = the overtime cost of the gap / the flex hours that must be booked to cover it.
Below it, flex is cheaper; above it, overtime is (as long as the legal capacity is there).
"""

from __future__ import annotations

import numpy as np

from . import staffing

MIN_FLEX_BLOCK = 4


def flex_hours_to_book(gap: np.ndarray, min_block: int = MIN_FLEX_BLOCK) -> float:
    """Hours of agency time to book to cover an hourly gap grid, with a minimum booking length."""
    total = 0
    for d in range(gap.shape[0]):
        row = np.clip(np.ceil(gap[d] - 1e-9), 0, None).astype(int)
        for level in range(1, int(row.max(initial=0)) + 1):
            on = np.concatenate([[0], (row >= level).astype(int), [0]])
            starts, ends = np.where(np.diff(on) == 1)[0], np.where(np.diff(on) == -1)[0]
            total += sum(max(e - s, min_block) for s, e in zip(starts, ends))
    return float(total)


def overtime_capacity(plan: dict) -> dict:
    """Spare hours inside each person's legal weekly cap, split into plain-time and premium hours."""
    reg = plan["market"].region
    pt = plan["opt"]["people"]
    plain, premium, rates_plain, rates_prem = 0.0, 0.0, [], []
    for p, row in zip(plan["people"], pt.itertuples(index=False)):
        spare = max(0.0, p.cap - row.paid_hours)
        if spare <= 0:
            continue
        threshold = max(p.contract, reg.ot_threshold) if reg.code == "uk" else reg.double_time_after
        plain_h = min(spare, max(0.0, threshold - row.paid_hours))
        prem_h = spare - plain_h
        plain += plain_h
        premium += prem_h
        rates_plain += [p.rate] * int(round(plain_h))
        rates_prem += [p.rate] * int(round(prem_h))
    return {"plain_hours": plain, "premium_hours": premium,
            "plain_rate": float(np.mean(rates_plain)) if rates_plain else 0.0,
            "premium_rate": float(np.mean(rates_prem)) if rates_prem else 0.0}


def scenario(plan: dict, uplift_pct: float, absence_pct: float, flex_rate: float) -> dict:
    m, site, rules, week = plan["market"], plan["site"], plan["rules"], plan["week"]
    reg = m.region
    vol = plan["vol"] * (1 + uplift_pct / 100)
    req = staffing.requirement(vol, week, m, site, rules)
    opt = plan["opt"]
    flex_grid = opt["sched"] - _staff_grid(opt, week)
    cover = _staff_grid(opt, week) * (1 - absence_pct / 100) + flex_grid
    gap = np.clip(req - cover, 0, None) * week.mask
    surplus = np.clip(cover - req, 0, None) * week.mask
    gap_hours = float(gap.sum())
    absent_hours = float(_staff_grid(opt, week).sum() * absence_pct / 100)

    cap = overtime_capacity(plan)
    avg_rate = float(np.mean([p.rate for p in plan["people"]]))
    mult = reg.ot_multiplier
    # Overtime route: plain-time headroom first (cheapest), then premium hours, within legal caps.
    plain_used = min(gap_hours, cap["plain_hours"])
    prem_used = min(gap_hours - plain_used, cap["premium_hours"])
    uncovered_ot = max(0.0, gap_hours - plain_used - prem_used)
    if uncovered_ot < 0.5:  # rounding dust, not a real shortfall
        uncovered_ot = 0.0
    ot_cost = plain_used * (cap["plain_rate"] or avg_rate) + prem_used * (cap["premium_rate"] or avg_rate) * mult
    # Hours beyond legal capacity priced at the premium rate, but flagged: they would break the weekly cap.
    ot_cost_all = ot_cost + uncovered_ot * avg_rate * mult
    flex_hours = flex_hours_to_book(gap)
    flex_cost = flex_hours * flex_rate
    breakeven = ot_cost_all / flex_hours if flex_hours else 0.0
    # Mixed: the overtime that is legal, flex for the rest (booked in 4-hour blocks).
    rest_gap = gap.copy()
    if gap_hours > 0 and uncovered_ot > 0:
        rest_gap *= uncovered_ot / gap_hours
    mixed_cost = ot_cost + (flex_hours_to_book(rest_gap) * flex_rate if uncovered_ot > 0 else 0.0)

    options = {"Overtime (own staff)": ot_cost_all, "Flex / agency": flex_cost}
    if uncovered_ot > 0:
        options["Legal overtime + flex for the rest"] = mixed_cost
    legal_ok = {"Overtime (own staff)": uncovered_ot <= 1e-9, "Flex / agency": True,
                "Legal overtime + flex for the rest": True}
    feasible = {k: v for k, v in options.items() if legal_ok[k]}
    best = min(feasible, key=feasible.get) if gap_hours > 0 else None

    base_cost = opt["kpis"]["labour_cost"]
    return {
        "uplift_pct": uplift_pct, "absence_pct": absence_pct, "flex_rate": flex_rate,
        "req": req, "cover": cover, "gap": gap,
        "required_hours": float(req.sum()), "gap_hours": gap_hours, "surplus_hours": float(surplus.sum()),
        "absent_hours": absent_hours, "plain_capacity": cap["plain_hours"], "premium_capacity": cap["premium_hours"],
        "ot_plain_hours": plain_used, "ot_premium_hours": prem_used, "ot_beyond_cap_hours": uncovered_ot,
        "ot_cost": ot_cost_all, "flex_hours": flex_hours, "flex_cost": flex_cost, "mixed_cost": mixed_cost,
        "breakeven_flex_rate": breakeven, "options": options, "best": best,
        "saving_vs_other": (max(feasible.values()) - feasible[best]) if best and len(feasible) > 1 else 0.0,
        "base_cost": base_cost, "scenario_cost": base_cost + (feasible[best] if best else 0.0),
        "ot_multiplier": mult, "avg_rate": avg_rate,
    }


def _staff_grid(ev: dict, week) -> np.ndarray:
    g = np.zeros((7, week.H))
    for d, s, t in ev["shifts"][["day_idx", "start", "end"]].itertuples(index=False):
        g[d, s - week.h0:t - week.h0] += 1
    return g


def recommendation(sc: dict, region) -> str:
    fmt = region.fmt
    if sc["gap_hours"] <= 0:
        spare = sc["surplus_hours"]
        return ("No extra cover needed: the published rota already covers this scenario"
                + (f", with {spare:.0f} staff-hours to spare (consider releasing flex or offering voluntary early "
                   "finishes)." if spare >= 1 else "."))
    be = sc["breakeven_flex_rate"]
    rate = sc["flex_rate"]
    best = sc["best"]
    lines = [f"Gap to fill: **{sc['gap_hours']:.0f} staff-hours**. Breakeven flex rate: **{fmt(be, 2)}/h**. "
             f"Your flex rate is {fmt(rate, 2)}/h, so **{best.lower()}** is the cheaper legal option "
             f"({fmt(sc['options'][best])} this week"
             + (f", {fmt(sc['saving_vs_other'])} less than the alternative)." if sc["saving_vs_other"] > 0 else ").")]
    if sc["ot_beyond_cap_hours"] > 0:
        lines.append(f"Only {sc['ot_plain_hours'] + sc['ot_premium_hours']:.0f} of those hours fit inside your team's "
                     f"legal weekly caps; the other {sc['ot_beyond_cap_hours']:.0f} would need flex or new hires.")
    return " ".join(lines)
