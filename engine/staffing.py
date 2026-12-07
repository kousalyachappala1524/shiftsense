"""Hourly staffing requirement for one site-week.

Retail:  required = max(floor team, ceil(forecast visitors / visitors per staff-hour))
GCC:     Erlang C. For each hour, the fewest agents whose service level meets the target
         ("80% of tickets picked up within 5 minutes"), at no more than 90% occupancy, then
         grossed up for shrinkage (breaks, coaching, meetings): scheduled = agents / (1 - shrinkage).

The grid is 7 days x the site's widest trading window; hours a site is closed are 0 and masked.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

MAX_OCCUPANCY = 0.90


@dataclass(frozen=True)
class Week:
    dates: tuple  # 7 Timestamps, Monday first
    windows: tuple  # 7 x (open, close) or None
    h0: int  # first clock hour of the grid
    H: int  # grid width in hours

    @property
    def mask(self) -> np.ndarray:
        m = np.zeros((7, self.H), bool)
        for d, w in enumerate(self.windows):
            if w:
                m[d, w[0] - self.h0:w[1] - self.h0] = True
        return m

    def hours(self) -> list[str]:
        return [f"{self.h0 + h:02d}:00" for h in range(self.H)]


def make_week(week_start: pd.Timestamp, site_windows: tuple, closures=()) -> Week:
    dates = tuple(pd.Timestamp(week_start) + pd.Timedelta(days=i) for i in range(7))
    shut = {pd.Timestamp(c) for c in closures}
    windows = tuple(None if d in shut else site_windows[i] for i, d in enumerate(dates))
    opened = [w for w in site_windows if w]
    h0, h1 = min(w[0] for w in opened), max(w[1] for w in opened)
    return Week(dates, windows, h0, h1 - h0)


def volume_grid(week_fc: pd.DataFrame, week: Week) -> np.ndarray:
    g = np.zeros((7, week.H))
    if week_fc.empty:
        return g
    d = (week_fc["date"] - week.dates[0]).dt.days.to_numpy()
    h = week_fc["hour"].to_numpy() - week.h0
    ok = (d >= 0) & (d < 7) & (h >= 0) & (h < week.H)
    np.add.at(g, (d[ok], h[ok]), week_fc["volume"].to_numpy()[ok])
    return g * week.mask


# ------------------------------------------------------------------ Erlang C

def erlang_c(n: np.ndarray, a: np.ndarray) -> np.ndarray:
    """Probability a ticket has to wait (Erlang C), for n agents and a Erlangs of traffic. 1.0 where n <= a."""
    n = np.asarray(n, int)
    a = np.asarray(a, float)
    out = np.ones(np.broadcast(n, a).shape)
    nb, ab = np.broadcast_arrays(n, a)
    b = np.ones(out.shape)  # Erlang B recursion: B(0) = 1
    for k in range(1, int(nb.max(initial=0)) + 1):
        upd = k <= nb
        b = np.where(upd, ab * b / (k + ab * b), b)
    ok = nb > ab
    c = np.where(ok, nb * b / np.where(ok, nb - ab * (1 - b), 1), 1.0)
    out[...] = np.clip(c, 0, 1)
    out[ab <= 0] = 0.0
    return out


def service_level(n, a, aht_s: float, t_s: float) -> np.ndarray:
    n = np.asarray(n, float)
    a = np.asarray(a, float)
    sl = 1 - erlang_c(n.astype(int), a) * np.exp(-np.clip(n - a, 0, None) * t_s / aht_s)
    sl = np.where(n > a, sl, 0.0)
    return np.where(a <= 0, 1.0, sl)


def agents_needed(volume: np.ndarray, aht_s: float, target: float, t_s: float) -> np.ndarray:
    """Fewest agents per cell meeting the service-level target at <= 90% occupancy."""
    a = np.asarray(volume, float) * aht_s / 3600
    n = np.maximum(np.ceil(a / MAX_OCCUPANCY), np.where(a > 0, 1, 0)).astype(int)
    for _ in range(200):
        short = (a > 0) & (service_level(n, a, aht_s, t_s) < target)
        if not short.any():
            break
        n = n + short
    return n


# ------------------------------------------------------------------ requirement

def requirement(vol: np.ndarray, week: Week, market, site, rules: dict) -> np.ndarray:
    mask = week.mask
    if market.industry.code == "retail":
        req = np.ceil(vol / max(rules["productivity"], 0.1))
    else:
        agents = agents_needed(vol, site.aht_min * 60, rules["sla_pct"] / 100, site.sla_minutes * 60)
        req = np.ceil(agents / max(1 - rules["shrinkage"], 0.05) - 1e-9)
    req = np.maximum(req, rules["min_staff"])
    return np.where(mask, req, 0).astype(int)


def achieved_service(vol: np.ndarray, staffed: np.ndarray, site, shrinkage: float) -> np.ndarray:
    """GCC: service level each hour with the staff actually scheduled."""
    agents = np.floor(staffed * (1 - shrinkage) + 1e-9)
    return service_level(agents, vol * site.aht_min * 60 / 3600, site.aht_min * 60, site.sla_minutes * 60)
