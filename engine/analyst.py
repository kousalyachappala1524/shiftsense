"""AI Analyst, offline mode: four one-click questions answered from the live plan, no API needed.

Every answer is built from figures the engine already computed, and every figure the text quotes is
listed in its Data Trace (figure, value, where it came from). The same trace is the only data sent to
Claude when a key is configured, so the live answer can't quote numbers the offline one couldn't.
tests/test_analyst.py checks that every amount in each answer appears in its trace (zero drift).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import staffing
from .synth import site_events
from .whatif import flex_hours_to_book, overtime_capacity

QUESTION_KEYS = ("saturday", "compliance", "peak", "cfo")
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


@dataclass
class Answer:
    key: str
    question: str
    text: str
    trace: list = field(default_factory=list)  # rows: Figure, Value, Source

    def trace_df(self) -> pd.DataFrame:
        return pd.DataFrame(self.trace, columns=["Figure", "Value", "Source"])


class _Trace:
    def __init__(self):
        self.rows = []

    def __call__(self, figure: str, value: str, source: str) -> str:
        self.rows.append({"Figure": figure, "Value": value, "Source": source})
        return value


def questions(market) -> list[tuple[str, str]]:
    peak = peak_event_for(market, None)[1]
    return [
        ("saturday", "Why is Saturday over budget?"),
        ("compliance", "Where are our biggest compliance risks?"),
        ("peak", f"Should we hire 2 part-timers or pay overtime for {peak} peak?"),
        ("cfo", "Draft Monday's CFO/HRD weekly summary"),
    ]


def context(plan: dict) -> dict:
    m = plan["market"]
    return {"region": m.region.label, "industry": m.industry.label, "currency": m.region.currency,
            "site": plan["site"].name, "week_commencing": f"{plan['week_start']:%d %b %Y}",
            "law": m.region.law_name, "brand": m.brand}


def answer(key: str, plan: dict, fcst: dict) -> Answer:
    q = dict(questions(plan["market"]))[key]
    fn = {"saturday": _saturday, "compliance": _compliance, "peak": _peak, "cfo": _cfo}[key]
    t = _Trace()
    text = fn(plan, fcst, t)
    return Answer(key, q, text, t.rows)


# ------------------------------------------------------------------ helpers

def _pct(x: float, d: int = 1) -> str:
    return f"{x:.{d}f}%"


def _h(x: float) -> str:
    return f"{x:,.0f} h"


def _people(n: int) -> str:
    return "person" if n == 1 else "people"


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def peak_event_for(market, site) -> tuple[str, str]:
    """(event name, label) for the 'hire or overtime' question: the market's headline peak if it moves
    this site, otherwise the site's biggest event."""
    if site is None or market.industry.code == "retail" or market.peak_event in site.sensitivity:
        return market.peak_event, market.peak_label
    best = max(site.sensitivity, key=site.sensitivity.get)
    return best, best


# ------------------------------------------------------------------ 1. Saturday over budget

def _saturday(plan, fcst, t) -> str:
    m = plan["market"]
    fmt = m.region.fmt
    daily = plan["opt"]["daily"]
    shifts = plan["opt"]["shifts"]
    src = "Optimised rota · daily cost vs budget"
    target = plan["rules"]["labour_target_pct"]
    open_days = [d for d in range(7) if plan["week"].windows[d]]
    sat_open = 5 in open_days
    worst = int(daily.loc[open_days, "Variance"].idxmax())
    lines = []
    if not sat_open:
        lines.append(f"**{plan['site'].name} is closed on Saturdays**, so Saturday has no labour cost this week. "
                     f"The day furthest over budget is **{DAY_NAMES[worst]}**.")
        d = worst
    else:
        sat = daily.loc[5]
        if sat["Variance"] > 0:
            lines.append(f"**Saturday is {t('Saturday over budget by', fmt(sat['Variance']), src)} over budget**: "
                         f"labour {t('Saturday labour cost', fmt(sat['Labour cost']), src)} against a budget of "
                         f"{t('Saturday budget', fmt(sat['Budget']), src)} "
                         f"({t('Saturday labour % of ' + m.industry.revenue_label.lower(), _pct(sat['Labour %']), src)}"
                         f" vs the {t('Labour target', _pct(target), 'Planning rules')} target).")
            d = 5
        else:
            lines.append(f"**Saturday is not over budget this week**: labour "
                         f"{t('Saturday labour cost', fmt(sat['Labour cost']), src)} is "
                         f"{t('Saturday under budget by', fmt(-sat['Variance']), src)} under its "
                         f"{t('Saturday budget', fmt(sat['Budget']), src)} budget "
                         f"({t('Saturday labour %', _pct(sat['Labour %']), src)} vs the "
                         f"{t('Labour target', _pct(target), 'Planning rules')} target). "
                         + (f"The day furthest over budget is **{DAY_NAMES[worst]}**; here is why."
                            if daily.loc[worst, "Variance"] > 0 else "No day is over budget."))
            d = worst
    row = daily.loc[d]
    if row["Variance"] <= 0 and d != 5:
        return "\n\n".join(lines)
    day = DAY_NAMES[d]
    req = plan["req"][d]
    mask = plan["week"].mask[d]
    floor = plan["rules"]["min_staff"]
    floor_only = int(((req <= floor) & mask).sum())
    open_h = int(mask.sum())
    diff = float(shifts.loc[shifts["day_idx"] == d, "diff_cost"].sum()) if len(shifts) else 0.0
    flex = plan["opt"]["result"].flex
    flex_h = float(((flex["end"] - flex["start"]) * flex["count"])[flex["d"] == d].sum()) if len(flex) else 0.0
    rev_per_h = row["Revenue"] / row["Required hrs"] if row["Required hrs"] else 0.0
    wk_days = [x for x in open_days if x < 5 and x != d]
    wk_rev_h = (float(daily.loc[wk_days, "Revenue"].sum()) / max(float(daily.loc[wk_days, "Required hrs"].sum()), 1)
                if wk_days else 0.0)
    rev_word = m.industry.revenue_label.lower()
    drivers = [f"- **Staff-hours needed:** {day} needs {t(day + ' required staff-hours', _h(row['Required hrs']), 'Staffing requirement')}"
               f" across {t(day + ' open hours', str(open_h), 'Site trading window')} open hours."]
    if wk_rev_h:
        drivers.append(f"- **{_cap(rev_word)} per staff-hour:** {t(day + ' ' + rev_word + ' per required staff-hour', fmt(rev_per_h), 'Forecast ÷ requirement')}"
                       f" on {day} vs {t('Other weekdays: ' + rev_word + ' per required staff-hour', fmt(wk_rev_h), 'Forecast ÷ requirement')}"
                       " on the other weekdays"
                       + (": each hour of cover earns less, so the same pay is a bigger share." if rev_per_h < wk_rev_h else "."))
    if floor_only:
        drivers.append(f"- **Floor team:** {t(day + ' hours where only the floor team is needed', str(floor_only), 'Staffing requirement')}"
                       f" of those hours {'needs' if floor_only == 1 else 'need'} no more than the {t('Minimum staff on the floor', str(floor), 'Planning rules')}-person"
                       f" floor team; those hours cost the same whatever the {rev_word}.")
    if diff > 0:
        drivers.append(f"- **Shift differentials:** {t(day + ' differential pay', fmt(diff), 'Pay rules (evening / weekend premium)')}"
                       " of evening or weekend premium.")
    if flex_h > 0:
        drivers.append(f"- **Agency cover:** {t(day + ' flex hours', _h(flex_h), 'Optimised rota · flex shifts')} booked to "
                       "cover peak hours your own team couldn't legally work.")
    lines.append("**What drives it**\n" + "\n".join(drivers))
    acts = []
    if floor_only >= 2:
        acts.append(f"Review the {floor}-person floor for {day}'s quiet hours, or open later / close earlier if trading allows.")
    if m.industry.code == "retail":
        acts.append(f"Cover {day}'s busiest hours with short part-time shifts instead of extending full-time shifts.")
        acts.append(f"Use the extra {day} staff to lift conversion and basket size (styling, fitting rooms, queue busting).")
    else:
        acts.append(f"Move non-urgent {day} work (reconciliations, QA) into the quiet hours so the floor team is billable.")
    if diff > 0:
        acts.append("Swap premium-window shifts to staff who prefer them on a flat-rate rota pattern, where contracts allow.")
    lines.append("**Actions**\n" + "\n".join(f"{i}. {a}" for i, a in enumerate(acts[:3], 1)))
    return "\n\n".join(lines)


# ------------------------------------------------------------------ 2. Compliance risks

def _compliance(plan, fcst, t) -> str:
    from .evaluate import RULES

    m = plan["market"]
    reg = m.region
    base, opt = plan["base"]["people"], plan["opt"]["people"]
    src_b, src_o = "Static baseline rota · compliance audit", "Optimised rota · compliance audit"
    vb, vo = plan["base"]["kpis"]["violations"], plan["opt"]["kpis"]["violations"]
    if vb == 0 and vo == 0:
        lines = [f"**Both rotas pass all five checks this week** "
                 f"({t('Rule failures in the static rota', str(vb), src_b)} failures in the static rota, "
                 f"{t('Rule failures in the optimised rota', str(vo), src_o)} in the optimised one). "
                 "The risk is in what changes after publishing: see the watch-list."]
    else:
        lines = [f"**The biggest risk is the copied-forward rota, not the optimised one.** The static rota carries "
                 f"{t('Rule failures in the static rota', str(vb), src_b)} rule failures; the optimised rota carries "
                 f"{t('Rule failures in the optimised rota', str(vo), src_o)}."]
    counts = {r: int((~base[r]).sum()) for r in RULES}
    rows = [f"- {r}: {t('Static rota · ' + r + ' failures', str(n), src_b)} {_people(n)}" for r, n in
            sorted(counts.items(), key=lambda x: -x[1]) if n > 0]
    if rows:
        lines.append(f"**Where the static rota breaks {reg.law_name}**\n" + "\n".join(rows))
    fails = base.assign(n=(~base[RULES]).sum(axis=1)).sort_values(["n", "paid_hours"], ascending=False)
    fails = fails[fails["n"] > 0].head(3)
    if len(fails):
        who = []
        for r in fails.itertuples(index=False):
            parts = [f"{t(r.name + ' paid hours (static rota)', _h(r.paid_hours), src_b)} paid"]
            if r.min_rest < reg.min_rest:
                parts.append(f"{t(r.name + ' shortest rest gap (static rota)', f'{r.min_rest:.0f} h', src_b)} shortest rest")
            if r.max_span > reg.spread_over_cap:
                parts.append(f"{t(r.name + ' longest day (static rota)', f'{r.max_span:.0f} h', src_b)} longest day")
            who.append(f"- **{r.name}** ({r.role}): " + ", ".join(parts))
        lines.append("**People most exposed if the old rota is published**\n" + "\n".join(who))
    near = opt[(opt["paid_hours"] >= opt["cap_limit"] - 2) & (opt["paid_hours"] > 0)]
    tight_rest = opt[(opt["min_rest"] < reg.min_rest + 1) & np.isfinite(opt["min_rest"])]
    watch = []
    if len(near):
        watch.append(f"{t('Optimised rota · staff within 2h of their weekly cap', str(len(near)), src_o)} people are "
                     "within 2 hours of their weekly cap: any swap or late finish tips them over.")
    if len(tight_rest):
        watch.append(f"{t('Optimised rota · staff with exactly the minimum rest', str(len(tight_rest)), src_o)} people "
                     f"have only the minimum {reg.min_rest:.0f}-hour rest between two shifts: no early-start swaps.")
    if reg.code == "india":
        late = int(opt["late_shifts_women"].sum())
        if late:
            watch.append(f"{t('Optimised rota · late shifts worked by women (after 19:00)', str(late), src_o)} late shifts "
                         "worked by women: keep written consent and safe-transport records (state Shops & Establishments rules).")
    if reg.opt_out_allowed:
        oo = int((opt["opt_out"] & (opt["paid_hours"] > reg.weekly_cap)).sum())
        if oo:
            watch.append(f"{t('Optimised rota · opted-out staff above 48h', str(oo), src_o)} opted-out staff work above "
                         "48 hours: keep the signed opt-out on file.")
    if watch:
        lines.append("**Watch-list in the optimised rota**\n" + "\n".join(f"- {w}" for w in watch))
    lines.append("**Actions**\n1. Publish the optimised rota instead of copying last week's.\n"
                 "2. Re-run the audit after any manual swap; the Compliance tab shows each person's pass/fail.\n"
                 "3. Keep consent and opt-out paperwork with the rota file.")
    lines.append("_Illustrative workforce compliance check — not legal advice._")
    return "\n\n".join(lines)


# ------------------------------------------------------------------ 3. Hire 2 part-timers or pay overtime

def peak_analysis(plan: dict, fcst: dict, hires: int = 2) -> dict:
    m, site, week, rules = plan["market"], plan["site"], plan["week"], plan["rules"]
    event, label = peak_event_for(m, site)
    uplift = fcst["model"]["uplifts"].get(event, {}).get("volume", 1.0)
    prof = fcst["model"]["profile"]
    normal = np.zeros((7, week.H))
    for r in prof.itertuples(index=False):
        h = int(r.hour) - week.h0
        if 0 <= h < week.H:
            normal[int(r.dow), h] = r.volume * fcst["model"]["level"]
    normal *= week.mask
    req_n = staffing.requirement(normal, week, m, site, rules)
    req_p = staffing.requirement(normal * uplift, week, m, site, rules)
    extra_week = float((req_p - req_n).clip(0).sum())
    ev = site_events(m, site)
    occ = ev[ev["event"] == event]
    days = int((occ["end_date"] - occ["start_date"]).dt.days.iloc[-1] + 1) if len(occ) else 7
    weeks = days / 7
    idle = plan["opt"]["kpis"]["idle_contract_hours"]
    absorbed = min(extra_week, idle)
    remaining_week = extra_week - absorbed
    remaining = remaining_week * weeks
    reg = m.region
    cap = overtime_capacity(plan)
    avg = float(np.mean([p.rate for p in plan["people"]]))
    ot_rate = (cap["premium_rate"] or avg) * reg.ot_multiplier
    ot_legal_week = cap["plain_hours"] + cap["premium_hours"]
    ot_cost = remaining * ot_rate
    pt_role = next((r for s in m.sites for r, c, _ in s.team if c == "PT"), None)
    pt_rate = m.roles[pt_role].rate if pt_role else 0.85 * avg
    pt_contract, pt_max, _ = m.contracts["PT"]
    pt_hours_week = min(remaining_week, hires * pt_max)
    pt_paid_week = max(hires * pt_contract, pt_hours_week)
    hire_cost = hires * m.hire_cost + pt_paid_week * pt_rate * weeks
    # Hours the part-timers can't take go to the cheapest legal cover: agency if it costs less per hour than
    # overtime, otherwise overtime up to the legal weekly headroom and agency for the rest.
    left_week = max(0.0, remaining_week - hires * pt_max)
    left_ot_week = 0.0 if m.flex_rate <= ot_rate else min(left_week, ot_legal_week)
    left_flex_week = left_week - left_ot_week
    hire_left = left_week * weeks
    hire_left_cover = ("overtime and agency cover" if left_ot_week > 0 and left_flex_week > 0
                       else "overtime" if left_ot_week > 0 else "agency cover")
    hire_total = hire_cost + (left_ot_week * ot_rate + left_flex_week * m.flex_rate) * weeks
    gap_grid = (req_p - req_n).clip(0).astype(float)
    if extra_week > 0:
        gap_grid *= remaining_week / extra_week
    flex_h = flex_hours_to_book(gap_grid) * weeks
    flex_cost = flex_h * m.flex_rate
    options = {"Pay overtime": ot_cost, f"Hire {hires} part-timers": hire_total, "Book flex / agency cover": flex_cost}
    legal_ot = remaining_week <= ot_legal_week + 1e-9
    feasible = {k: v for k, v in options.items() if k != "Pay overtime" or legal_ot}
    best = min(feasible, key=feasible.get) if remaining > 0 else None
    return {"event": event, "label": label, "uplift": uplift, "days": days, "weeks": weeks,
            "extra_week": extra_week, "idle": idle, "absorbed": absorbed, "remaining_week": remaining_week,
            "remaining": remaining, "ot_rate": ot_rate, "ot_cost": ot_cost, "ot_legal_week": ot_legal_week,
            "legal_ot": legal_ot, "pt_rate": pt_rate, "pt_contract": pt_contract, "pt_max": pt_max,
            "hire_cost_each": m.hire_cost, "hire_total": hire_total, "hire_left": hire_left,
            "hire_left_cover": hire_left_cover,
            "flex_hours": flex_h, "flex_cost": flex_cost, "options": options, "best": best, "hires": hires}


def _peak(plan, fcst, t) -> str:
    m = plan["market"]
    fmt = m.region.fmt
    a = peak_analysis(plan, fcst)
    src_f = "Forecast · event uplift learned from last year"
    src_c = "Peak cost model"
    label = a["label"]
    lines = []
    head = (f"**{a['best']}** is the cheapest legal way through the {label} peak"
            if a["best"] else f"**Neither**: your current team can absorb the {label} peak")
    lines.append(head + ".")
    uplift_txt = "{:.0f}%".format((a["uplift"] - 1) * 100)
    days_txt = "{} days".format(a["days"])
    lines.append(
        f"- {_cap(label)} lifted {m.industry.unit} by {t(label + ' volume uplift', uplift_txt, src_f)}"
        f" last time and runs {t(label + ' length', days_txt, 'Event calendar')}.\n"
        f"- That needs {t('Extra staff-hours per peak week', _h(a['extra_week']), src_c)} a week on top of a normal week; "
        f"{t('Unused contracted hours absorbed (already paid)', _h(a['absorbed']), 'Optimised rota · idle contract hours')}"
        f" can come from contracted hours you already pay for but don't roster, leaving "
        f"{t('Staff-hours to buy across the peak', _h(a['remaining']), src_c)} to buy across the peak.")
    if a["remaining"] <= 0:
        return "\n\n".join(lines + ["**Action:** roster the unused contracted hours into the peak days first; "
                                    "no overtime, hires or agency needed."])
    opt_lines = [
        f"- Pay overtime: {t('Overtime cost for the peak', fmt(a['ot_cost']), src_c)} at "
        f"{t('Overtime cost per hour', fmt(a['ot_rate'], 2), 'Pay rules × average rate')}/h"
        + ("" if a["legal_ot"] else
           f" — but only {t('Legal overtime headroom per week', _h(a['ot_legal_week']), 'Weekly caps vs rostered hours')}"
           " a week fits inside the weekly caps, so the rest would breach them"),
        f"- Hire {a['hires']} part-timers: {t('Hire 2 part-timers: total cost', fmt(a['hire_total']), src_c)} including "
        f"{t('Recruitment and training per hire', fmt(a['hire_cost_each']), 'Market assumption')} each to recruit and train"
        + (f" (plus {a['hire_left_cover']} for the {t('Hours 2 part-timers cannot cover', _h(a['hire_left']), src_c)} they can't cover)"
           if a["hire_left"] > 0 else ""),
        f"- Book flex / agency: {t('Flex cover cost for the peak', fmt(a['flex_cost']), src_c)} for "
        f"{t('Flex hours to book (4-hour minimum)', _h(a['flex_hours']), src_c)} at "
        f"{t('Flex rate', fmt(m.flex_rate, 2), 'Market assumption')}/h"]
    lines.append("**Cost of each option across the peak**\n" + "\n".join(opt_lines))
    why = {"Pay overtime": "the peak is short, so recruitment costs don't pay back",
           f"Hire {a['hires']} part-timers": "the peak is long enough for recruitment to pay back, and the new "
                                            "part-timers stay useful for "
                                            + ("weekends" if m.industry.code == "retail" else "the next month-end close")
                                            + " afterwards",
           "Book flex / agency cover": "agency cover costs less per hour than overtime and needs no recruitment"}[a["best"]]
    lines.append(f"**Recommendation:** {a['best'].lower()}, because {why}. Re-check once the {label} forecast "
                 "is updated; the What-If tab shows the breakeven flex rate for any week.")
    return "\n\n".join(lines)


# ------------------------------------------------------------------ 4. CFO / HRD summary

def _cfo(plan, fcst, t) -> str:
    m = plan["market"]
    fmt = m.region.fmt
    k, imp = plan["opt"]["kpis"], plan["impact"]
    bt = fcst["backtest"]["daily_volume"]
    so, sk, sf = "Optimised rota · KPIs", "Optimised vs static rota", "Forecast back-test (last 4 weeks)"
    site = plan["site"].name
    wk = f"{plan['week_start']:%d %b %Y}"
    lines = [f"**To:** CFO, HR Director · **Re:** {site}, week commencing {wk}", ""]
    lines.append("**Headline**")
    lines.append(
        f"- Labour cost {t('Labour cost (optimised)', fmt(k['labour_cost']), so)} against a budget of "
        f"{t('Labour budget', fmt(k['budget']), so)} "
        f"({t('Labour % of ' + m.industry.revenue_label.lower(), _pct(k['labour_pct']), so)}"
        f" vs {t('Labour target', _pct(plan['rules']['labour_target_pct']), 'Planning rules')} target).")
    lines.append(
        f"- The optimised rota costs {t('Saving vs static rota per week', fmt(imp['saved_week']), sk)} less than "
        f"copying last week's rota forward: {t('Annualised saving', fmt(imp['saved_year']), sk + ' × 52')} a year "
        "at this run-rate.")
    lines.append(
        f"- Overtime down {t('Overtime hours eliminated', _h(imp['ot_hours_eliminated']), sk)}; rule failures "
        f"{t('Rule failures (static rota)', str(imp['violations_base']), sk)} → "
        f"{t('Rule failures (optimised rota)', str(imp['violations_opt']), sk)}.")
    lines += ["", "**Service and risk**"]
    if m.industry.code == "gcc":
        lines.append(f"- SLA attained {t('SLA attained (optimised)', _pct(k['sla_attained_pct']), so)} "
                     f"(target {t('SLA target', _pct(plan['rules']['sla_pct'], 0), 'Planning rules')}); billable "
                     f"utilisation {t('Billable utilisation', _pct(k['billable_util_pct']), so)}.")
    lines.append(f"- Shift fill rate {t('Shift fill rate (required staff-hours covered)', _pct(k['coverage_pct']), so)}; peak hours short "
                 f"{t('Peak staff-hours short (static)', _h(imp['peak_short_base']), sk)} → "
                 f"{t('Peak staff-hours short (optimised)', _h(imp['peak_short_opt']), sk)}.")
    bias_txt = "{:+.1f}%".format(bt["bias"])
    lines.append(f"- Forecast accuracy: WAPE {t('Forecast WAPE', _pct(bt['wape']), sf)}, bias "
                 f"{t('Forecast bias', bias_txt, sf)}.")
    if k.get("flex_hours", 0) > 0:
        lines.append(f"- Agency cover: {t('Flex hours booked', _h(k['flex_hours']), so)} costing "
                     f"{t('Flex cost', fmt(k['flex_cost']), so)}, where own staff would have broken a weekly cap.")
    lines += ["", "**Decisions needed this week**",
              "1. Approve publishing the optimised rota (it replaces the copied-forward one).",
              "2. Confirm the overtime / flex policy for the next peak (see the What-If tab breakeven).",
              f"3. HR: keep consent and opt-out records current for {m.region.law_name} checks.",
              "", "_Illustrative workforce compliance check — not legal advice. Demo data is synthetic._"]
    return "\n".join(lines)
