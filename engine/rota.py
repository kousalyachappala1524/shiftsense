"""Rota builders for one site-week: a MILP optimiser, a greedy fallback and the static baseline.

Optimiser (scipy.optimize.milp, HiGHS). One binary per (person, day, shift template).
  Minimise   overtime and premium pay + shift differentials
           + a penalty for every staff-hour of demand left uncovered (3x the average rate, so
             overtime is always preferred to leaving a peak short when the law allows it)
           + soft terms: idle cover, staff below 90% of contract (target utilisation band),
             and the largest number of weekend shifts any one person gets (fair weekends).
  Hard constraints
    - floor team on every open hour (min staff), key-holder / lead opening and closing every day
    - shift fill rate of at least 95%: no more than 5% of the week's required staff-hours uncovered
      (own staff plus agency cover)
    - weekly paid-hours cap (48; UK staff with a signed opt-out up to their own cap)
    - shift length and daily paid hours within the limits (no double-time days are planned)
    - 11 hours' rest between finishing one day and starting the next
    - one shift a day, at least one day off in seven, availability windows
Contracted hours are paid whether or not they are rostered, so the cost the optimiser can change is
the pay above contract (plain time, then the overtime premium, then double time) and differentials.

If the model is infeasible (e.g. no key-holder available on a day, or too few people and no agency to
reach 95% fill), it is re-solved with the floor, key-holder and fill-rate rules softened; if that fails
too, a fast greedy heuristic builds the rota.

Baseline ("copied-forward rota"): every person works their contract on a fixed early/late pattern
that ignores the forecast, then the manager patches peak gaps by extending shifts or calling people
in on a day off, without checking weekly hours, spread-over or rest. This is how rotas are built in
spreadsheets, and it is evaluated with exactly the same cost and compliance engine.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .staffing import Week
from .synth import parse_window

UNDER_PENALTY = 3.0  # x average hourly rate per uncovered staff-hour of demand
FILL_RATE_MIN = 0.95  # share of the week's required staff-hours the rota must cover (hard rule)
IDLE_PENALTY = 0.05
UTIL_BAND = 0.90
UNDER_UTIL_PENALTY = 0.30
WEEKEND_PENALTY = 0.50
MIP_GAP = 0.005
START_STEP = 1
FLEX_SPANS = (4, 5, 6)  # agency / flex shifts
FLEX_MAX_PER_SHIFT = 2


@dataclass
class Person:
    idx: int
    staff_id: str
    name: str
    role: str
    ctype: str
    lead: bool
    contract: float
    cap: float
    rate: float
    opt_out: bool
    gender: str
    avail: list
    spans: tuple


def people_from(staff: pd.DataFrame, market) -> list[Person]:
    reg = market.region
    out = []
    for i, r in enumerate(staff.itertuples(index=False)):
        opt = bool(getattr(r, "opt_out_48h", False)) and reg.opt_out_allowed
        cap = min(float(r.max_hours), reg.opt_out_cap if opt else reg.weekly_cap)
        ctype = str(getattr(r, "contract_type", "FT"))
        spans = market.contracts.get(ctype, market.contracts["FT"])[2]
        out.append(Person(i, r.staff_id, r.name, r.role, ctype, bool(r.lead), float(r.contract_hours), cap,
                          float(r.hourly_rate), opt, str(getattr(r, "gender", "") or ""),
                          [parse_window(getattr(r, f"avail_{d}")) for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")],
                          tuple(spans)))
    return out


def paid_hours(span: int, region) -> float:
    return span - (region.break_hours if span > region.break_after else 0.0)


def diff_premium(d: int, s: int, e: int, rate: float, market) -> float:
    total = 0.0
    for days, hs, he, pct in market.differentials:
        if d in days:
            total += max(0, min(e, he) - max(s, hs)) * pct * rate
    return total


def candidates(people: list[Person], week: Week, market, daily_limit: float) -> pd.DataFrame:
    """Every legal (person, day, start, end) the optimiser may choose."""
    reg = market.region
    rows = []
    for p in people:
        for d in range(7):
            w, a = week.windows[d], p.avail[d]
            if not w or not a:
                continue
            lo, hi = max(w[0], a[0]), min(w[1], a[1])
            spans = p.spans
            if w[1] - w[0] < min(spans):  # short opening day (e.g. Saturday 09-14): one shift covers it
                spans = (w[1] - w[0],) if w[1] - w[0] >= 4 else ()
            for L in spans:
                paid = paid_hours(L, reg)
                if L > hi - lo or paid > daily_limit + 1e-9 or L > reg.spread_over_cap:
                    continue
                starts = set(range(lo, hi - L + 1, START_STEP)) | {hi - L}
                for s in sorted(starts):
                    rows.append((p.idx, d, s, s + L, L, paid, diff_premium(d, s, s + L, p.rate, market)))
    return pd.DataFrame(rows, columns=["e", "d", "start", "end", "span", "paid", "diff"])


@dataclass
class RotaResult:
    assign: pd.DataFrame  # e, d, start, end
    method: str  # "MILP (optimal)", "MILP (best found in time limit)", "MILP (relaxed)", "Greedy fallback", "Static baseline"
    solve_s: float
    gap: float | None = None
    note: str = ""
    flex: pd.DataFrame = None  # d, start, end, count: agency / flex shifts

    def __post_init__(self):
        if self.flex is None:
            self.flex = pd.DataFrame(columns=["d", "start", "end", "count"])


def flex_templates(week: Week) -> pd.DataFrame:
    rows = []
    for d, w in enumerate(week.windows):
        if not w:
            continue
        for L in FLEX_SPANS:
            if L > w[1] - w[0]:
                continue
            for s in range(w[0], w[1] - L + 1):
                rows.append((d, s, s + L, L))
    return pd.DataFrame(rows, columns=["d", "start", "end", "span"])


# ------------------------------------------------------------------ MILP

def optimise(req: np.ndarray, floor: np.ndarray, week: Week, people: list[Person], market, daily_limit: float,
             time_limit: float = 6.0, flex_rate: float | None = None) -> RotaResult:
    """flex_rate: cost per agency hour, or None to plan with own staff only."""
    t0 = time.perf_counter()
    cand = candidates(people, week, market, daily_limit)
    if cand.empty:
        return greedy(req, week, people, market, daily_limit, t0, "No shift templates fit the availability.")
    try:
        res = _solve(req, floor, week, people, market, cand, False, time_limit, flex_rate)
        if res is None:
            res = _solve(req, floor, week, people, market, cand, True, time_limit, flex_rate)
            if res is not None:
                res.method = "MILP (relaxed)"
                res.note = (f"The {FILL_RATE_MIN:.0%} shift fill rate, floor team or key-holder rules could not all be "
                            "met with this team and the agency limit; they were softened.")
    except Exception as e:  # noqa: BLE001 - never let a solver problem break the page
        return greedy(req, week, people, market, daily_limit, t0, f"Solver error ({type(e).__name__}); greedy fallback used.")
    if res is None:
        return greedy(req, week, people, market, daily_limit, t0, "The MILP found no feasible rota in time.")
    res.solve_s = time.perf_counter() - t0
    return res


def _solve(req, floor, week, people, market, cand, soft: bool, time_limit: float, flex_rate) -> RotaResult | None:
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import csr_matrix

    reg = market.region
    nE, nJ = len(people), len(cand)
    mask = week.mask
    cell_id = -np.ones(mask.shape, int)
    cell_id[mask] = np.arange(int(mask.sum()))
    nC = int(mask.sum())
    rates = np.array([p.rate for p in people])
    avg_rate = float(rates.mean())
    flex = flex_templates(week) if flex_rate else pd.DataFrame(columns=["d", "start", "end", "span"])
    nF = len(flex)

    # variable layout: shifts | flex | under | idle | o1 | o2 | o3 | util | weekend | key-holder slack
    ix_f = nJ
    ix_u = ix_f + nF
    ix_v = ix_u + nC
    ix_o1 = ix_v + nC
    ix_o2 = ix_o1 + nE
    ix_o3 = ix_o2 + nE
    ix_ut = ix_o3 + nE
    ix_w = ix_ut + nE
    ix_k = ix_w + nE
    nV = ix_k + (14 if soft else 0)

    e_arr, d_arr = cand["e"].to_numpy(), cand["d"].to_numpy()
    s_arr, t_arr = cand["start"].to_numpy(), cand["end"].to_numpy()
    paid = cand["paid"].to_numpy(float)

    c = np.zeros(nV)
    c[:nJ] = cand["diff"].to_numpy() + 0.02 * rates[e_arr] * paid
    if nF:
        c[ix_f:ix_u] = flex_rate * flex["span"].to_numpy(float)
    req_c = req[mask].astype(float)
    floor_c = floor[mask].astype(float)
    c[ix_u:ix_v] = UNDER_PENALTY * avg_rate
    c[ix_v:ix_o1] = IDLE_PENALTY * avg_rate
    m = reg.ot_multiplier
    c[ix_o1:ix_o2] = rates
    c[ix_o2:ix_o3] = rates * (m - 1)
    c[ix_o3:ix_ut] = rates * max(2 - m, 0)
    c[ix_ut:ix_w] = UNDER_UTIL_PENALTY * rates
    c[ix_w:ix_k] = WEEKEND_PENALTY * avg_rate
    c[ix_k:] = 5 * UNDER_PENALTY * avg_rate

    rows, cols, vals, lb, ub = [], [], [], [], []
    r = 0

    def add(cols_, vals_, lo, hi):
        nonlocal r
        rows.extend([r] * len(cols_))
        cols.extend(cols_)
        vals.extend(vals_)
        lb.append(lo)
        ub.append(hi)
        r += 1

    # 1. one shift per person per day
    for _, idx in cand.groupby(["e", "d"]).groups.items():
        if len(idx) > 1:
            add(list(idx), [1.0] * len(idx), -np.inf, 1)
    # 2. coverage (hard floor, demand above it soft) and idle cover
    cov_r, cov_c = [], []
    for j in range(nJ):
        ids = cell_id[d_arr[j], s_arr[j] - week.h0:t_arr[j] - week.h0]
        cov_c.extend([j] * len(ids))
        cov_r.extend(ids.tolist())
    for fj, (d, s, t) in enumerate(flex[["d", "start", "end"]].itertuples(index=False)):
        ids = cell_id[d, s - week.h0:t - week.h0]
        cov_c.extend([ix_f + fj] * len(ids))
        cov_r.extend(ids.tolist())
    by_cell: dict[int, list] = {}
    for ci, j in zip(cov_r, cov_c):
        by_cell.setdefault(ci, []).append(j)
    for ci in range(nC):
        js = by_cell.get(ci, [])
        add(js + [ix_u + ci], [1.0] * (len(js) + 1), req_c[ci], np.inf)
        add(js + [ix_v + ci], [1.0] * len(js) + [-1.0], -np.inf, req_c[ci])
    if not soft:  # shift fill rate: uncovered staff-hours at most (1 - FILL_RATE_MIN) of the week's need
        add(list(range(ix_u, ix_v)), [1.0] * nC, -np.inf, (1 - FILL_RATE_MIN) * float(req_c.sum()))
    # 3. key-holder / lead opens and closes every open day
    lead = np.array([people[e].lead for e in e_arr])
    k = 0
    for d in range(7):
        w = week.windows[d]
        if not w:
            continue
        for kind in ("open", "close"):
            sel = lead & (d_arr == d) & ((s_arr == w[0]) if kind == "open" else (t_arr == w[1]))
            js = np.where(sel)[0].tolist()
            if soft:
                add(js + [ix_k + k], [1.0] * (len(js) + 1), 1, np.inf)
                k += 1
            elif js:
                add(js, [1.0] * len(js), 1, np.inf)
            else:
                return None
    # 4. weekly hours cap, overtime bands, days worked, utilisation band, weekend fairness, rest
    weekend_days = [d for d in (5, 6) if week.windows[d]]
    for e, p in enumerate(people):
        js = np.where(e_arr == e)[0]
        if not len(js):
            continue
        jl, pj = js.tolist(), paid[js].tolist()
        add(jl, pj, -np.inf, p.cap)
        add(jl + [ix_o1 + e], pj + [-1.0], -np.inf, p.contract)
        add(jl + [ix_o2 + e], pj + [-1.0], -np.inf, max(p.contract, reg.ot_threshold))
        add(jl + [ix_o3 + e], pj + [-1.0], -np.inf, reg.double_time_after)
        add(jl, [1.0] * len(jl), -np.inf, 7 - reg.min_days_off)
        if p.contract > 0:
            add(jl + [ix_ut + e], pj + [1.0], UTIL_BAND * p.contract, np.inf)
        wj = [j for j in jl if d_arr[j] in weekend_days]
        if len(weekend_days) > 1 and wj:  # a second weekend day for the same person is penalised
            add(wj + [ix_w + e], [1.0] * len(wj) + [-1.0], -np.inf, 1)
        for d in range(6):
            today, tomorrow = js[d_arr[js] == d], js[d_arr[js] == d + 1]
            if not len(today) or not len(tomorrow):
                continue
            for s_next in np.unique(s_arr[tomorrow]):
                clash = today[t_arr[today] > 24 + s_next - reg.min_rest]
                if len(clash):
                    nxt = tomorrow[s_arr[tomorrow] == s_next]
                    add(nxt.tolist() + clash.tolist(), [1.0] * (len(nxt) + len(clash)), -np.inf, 1)

    A = csr_matrix((vals, (rows, cols)), shape=(r, nV))
    lo_b, hi_b = np.zeros(nV), np.full(nV, np.inf)
    hi_b[:nJ] = 1
    hi_b[ix_f:ix_u] = FLEX_MAX_PER_SHIFT
    hi_b[ix_u:ix_v] = req_c if soft else np.maximum(req_c - floor_c, 0)
    integrality = np.zeros(nV)
    integrality[:ix_u] = 1
    res = milp(c, constraints=LinearConstraint(A, lb, ub), integrality=integrality, bounds=Bounds(lo_b, hi_b),
               options={"time_limit": time_limit, "mip_rel_gap": MIP_GAP, "disp": False})
    if res.x is None:
        return None
    chosen = np.where(res.x[:nJ] > 0.5)[0]
    fx = np.round(res.x[ix_f:ix_u]).astype(int) if nF else np.zeros(0, int)
    flex_out = flex.assign(count=fx)[fx > 0][["d", "start", "end", "count"]].reset_index(drop=True) if nF else None
    gap = getattr(res, "mip_gap", None)
    method = "MILP (optimal)" if res.status == 0 else "MILP (best found in time limit)"
    return RotaResult(cand.iloc[chosen][["e", "d", "start", "end"]].reset_index(drop=True), method, 0.0,
                      None if gap is None else float(gap), flex=flex_out)


# ------------------------------------------------------------------ greedy fallback

def greedy(req, week, people, market, daily_limit, t0=None, note="") -> RotaResult:
    t0 = t0 or time.perf_counter()
    reg = market.region
    cand = candidates(people, week, market, daily_limit)
    sched = np.zeros_like(req)
    hours = np.zeros(len(people))
    shifts: dict[tuple, tuple] = {}

    def ok(j) -> bool:
        e, d, s, t, paid = cand.at[j, "e"], cand.at[j, "d"], cand.at[j, "start"], cand.at[j, "end"], cand.at[j, "paid"]
        if (e, d) in shifts or sum(1 for (ee, _) in shifts if ee == e) >= 7 - reg.min_days_off:
            return False
        if hours[e] + paid > people[e].cap:
            return False
        prev, nxt = shifts.get((e, d - 1)), shifts.get((e, d + 1))
        if prev and 24 - prev[1] + s < reg.min_rest:
            return False
        return not (nxt and 24 - t + nxt[0] < reg.min_rest)

    def take(j):
        e, d, s, t = (int(cand.at[j, c]) for c in ("e", "d", "start", "end"))
        shifts[(e, d)] = (s, t)
        hours[e] += cand.at[j, "paid"]
        sched[d, s - week.h0:t - week.h0] += 1

    for d in range(7):  # key-holders first
        w = week.windows[d]
        if not w:
            continue
        for kind in ("start", "end"):
            pool = cand[(cand["d"] == d) & (cand[kind] == (w[0] if kind == "start" else w[1]))
                        & cand["e"].map(lambda e: people[e].lead)]
            for j in pool.sort_values("span", ascending=False).index:
                if ok(j):
                    take(j)
                    break
    for _ in range(3000):
        gap = req - sched
        if gap.max() <= 0:
            break
        d, h = np.unravel_index(int(np.argmax(gap)), gap.shape)
        hh = week.h0 + h
        pool = cand[(cand["d"] == d) & (cand["start"] <= hh) & (cand["end"] > hh)]
        best, best_sc = None, -1e9
        for j in pool.index:
            if not ok(j):
                continue
            s, t, e = cand.at[j, "start"] - week.h0, cand.at[j, "end"] - week.h0, cand.at[j, "e"]
            useful = int((gap[d, s:t] > 0).sum())
            over = max(0.0, hours[e] + cand.at[j, "paid"] - people[e].contract)
            sc = useful - 0.5 * ((t - s) - useful) - 0.8 * over - 0.001 * people[e].rate
            if sc > best_sc:
                best, best_sc = j, sc
        if best is None:
            req = req.copy()
            req[d, h] = sched[d, h]  # nobody can cover this hour; leave it short
            continue
        take(best)
    assign = pd.DataFrame([(e, d, s, t) for (e, d), (s, t) in shifts.items()], columns=["e", "d", "start", "end"])
    return RotaResult(assign, "Greedy fallback", time.perf_counter() - t0, None, note)


# ------------------------------------------------------------------ static baseline

def static_baseline(req: np.ndarray, week: Week, people: list[Person], market, patch_from: int = 2,
                    max_extend: int = 3) -> RotaResult:
    """Copied-forward rota: fixed early / late pattern at contract hours, then overtime patches for peaks."""
    t0 = time.perf_counter()
    reg = market.region
    shifts: dict[tuple, list] = {}
    sched = np.zeros_like(req)
    open_days = [d for d in range(7) if week.windows[d]]

    def put(e, d, s, t):
        shifts[(e, d)] = [s, t]
        sched[d, s - week.h0:t - week.h0] += 1

    order = sorted(people, key=lambda p: (not p.lead, p.ctype != "FT", p.idx))
    for rank, p in enumerate(order):
        days = [d for d in open_days if p.avail[d]]
        if not days:
            continue
        if p.ctype == "FT":
            span = p.spans[0]
            n_days = min(len(days), int(round(p.contract / paid_hours(span, reg))), 7 - reg.min_days_off)
            days = sorted(days, key=lambda d: (d - rank) % 7)[:n_days]  # staggered fixed days off
            for d in sorted(days):
                w, a = week.windows[d], p.avail[d]
                lo, hi = max(w[0], a[0]), min(w[1], a[1])
                L = min(span, hi - lo, w[1] - w[0])
                early = ((d // 3) + rank) % 2 == 0  # "three earlies, then lates" pattern
                s = lo if early or hi - L < lo else hi - L
                put(p.idx, d, s, s + L)
        else:
            span = max(p.spans)
            need = int(np.ceil(p.contract / paid_hours(span, reg)))
            for d in sorted(days, key=lambda d: -(d >= 4))[:need]:  # fixed evening and weekend shifts
                w, a = week.windows[d], p.avail[d]
                lo, hi = max(w[0], a[0]), min(w[1], a[1])
                L = min(span, hi - lo)
                if L >= 3:
                    put(p.idx, d, hi - L, hi)

    # Peak patching: extend adjacent shifts (overtime) or call someone in on a day off. No legal checks.
    extended = np.zeros((len(people), 7))
    called_in = set()
    peak = req >= np.percentile(req[week.mask], 75) if week.mask.any() else req > 0
    for _ in range(4000):
        gap = (req - sched) * week.mask
        need = (gap >= patch_from) | ((gap >= 1) & peak)
        if not need.any():
            break
        d, h = np.unravel_index(int(np.argmax(np.where(need, gap, -99))), gap.shape)
        hh = week.h0 + h
        best = None
        for (e, dd), (s, t) in shifts.items():
            if dd != d or extended[e, d] >= max_extend:
                continue
            a = people[e].avail[d] or (0, 24)
            if t == hh and hh + 1 <= min(week.windows[d][1], a[1]):
                cand = (people[e].rate, e, "end")
            elif s == hh + 1 and hh >= max(week.windows[d][0], a[0]):
                cand = (people[e].rate, e, "start")
            else:
                continue
            best = min(best, cand) if best else cand
        if best:
            _, e, side = best
            if side == "end":
                shifts[(e, d)][1] += 1
            else:
                shifts[(e, d)][0] -= 1
            sched[d, h] += 1
            extended[e, d] += 1
            continue
        w = week.windows[d]
        callers = [p for p in people if (p.idx, d) not in shifts and p.avail[d] and p.idx not in called_in]
        if callers:
            p = min(callers, key=lambda p: p.rate)
            s = max(w[0], p.avail[d][0], hh - 1)
            t = min(w[1], p.avail[d][1], s + 6)
            put(p.idx, d, s, t)
            called_in.add(p.idx)
            continue
        need[d, h] = False
        req = req.copy()
        req[d, h] = sched[d, h]  # nobody left to call: the hour stays short
    assign = pd.DataFrame([(e, d, s, t) for (e, d), (s, t) in shifts.items()], columns=["e", "d", "start", "end"])
    return RotaResult(assign, "Static baseline", time.perf_counter() - t0)
