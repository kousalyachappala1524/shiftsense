"""Explainable hourly demand forecast for one site (store visitors or GCC tickets).

forecast(hour) = recent weekday x hour profile  x  recent level  x  event uplift

* Profile: average of the last 8 normal (non-event) weeks for each weekday / hour.
* Level: how the last 4 normal weeks compare with the last 8 (damped by half).
* Event uplift: learned from the same event in history (e.g. last year's Diwali or Boxing Day
  vs the same weekday in the 8 normal weeks before it). Events never seen get 1.0.

Accuracy is measured by a back-test: hide the last 4 weeks of actuals, forecast them, compare.
MAPE (average daily % error), WAPE (total absolute error / total actuals) and bias
(total forecast - total actuals, as % of actuals) are all reported, because a staffing budget
cares about the hours in total (WAPE) and whether we systematically over- or under-staff (bias).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

PROFILE_WEEKS = 8
LEVEL_WEEKS = 4


def event_days(events: pd.DataFrame) -> pd.DataFrame:
    """date -> event name; the first listed event wins where events overlap."""
    if events is None or events.empty:
        return pd.DataFrame({"date": pd.Series(dtype="datetime64[ns]"), "event": pd.Series(dtype=object)})
    starts = pd.to_datetime(events["start_date"]).to_numpy().astype("datetime64[D]")
    ends = pd.to_datetime(events["end_date"]).to_numpy().astype("datetime64[D]")
    days = [np.arange(s, e + np.timedelta64(1, "D")) for s, e in zip(starts, ends)]
    names = np.repeat(events["event"].to_numpy(), [len(d) for d in days])
    out = pd.DataFrame({"date": np.concatenate(days).astype("datetime64[ns]"), "event": names})
    return out.drop_duplicates("date").reset_index(drop=True)


def _prep(hist: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    h = hist[["timestamp", "volume", "transactions", "revenue"]].copy()
    h["date"] = h["timestamp"].dt.normalize()
    h["dow"] = h["timestamp"].dt.day_of_week
    h["hour"] = h["timestamp"].dt.hour
    return h.merge(event_days(events), on="date", how="left")


def _uplifts(h: pd.DataFrame) -> dict:
    """Per-event ratios vs the same weekday in the 8 normal weeks before each occurrence."""
    daily = h.groupby("date").agg(volume=("volume", "sum"), transactions=("transactions", "sum"),
                                  revenue=("revenue", "sum"), event=("event", "first"))
    normal = daily[daily["event"].isna()]
    ev = daily[daily["event"].notna()]
    if ev.empty:
        return {}
    # Same weekday in each of the 8 weeks before every event day (normal days only), vectorised.
    refs = [normal.reindex(ev.index - pd.Timedelta(weeks=k))[["volume", "transactions", "revenue"]].to_numpy()
            for k in range(1, 9)]
    R = np.stack(refs)  # 8 x event days x 3
    valid = ~np.isnan(R[:, :, 0])
    cnt = valid.sum(0)
    sums = np.where(valid[:, :, None], R, 0).sum(0)
    vol = ev["volume"].to_numpy(float)
    ok = (cnt >= 2) & (sums[:, 0] > 0) & (vol > 0)
    mean_v = np.divide(sums[:, 0], cnt, out=np.zeros_like(vol), where=cnt > 0)
    base_conv = np.divide(sums[:, 1], sums[:, 0], out=np.zeros_like(vol), where=sums[:, 0] > 0)
    base_rpv = np.divide(sums[:, 2], sums[:, 0], out=np.zeros_like(vol), where=sums[:, 0] > 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = pd.DataFrame({
            "event": ev["event"].to_numpy(),
            "volume": vol / mean_v,
            "conversion": np.where(base_conv > 0, ev["transactions"].to_numpy() / vol / base_conv, 1.0),
            "revenue_per_unit": np.where(base_rpv > 0, ev["revenue"].to_numpy() / vol / base_rpv, 1.0),
        })[ok]
    g = r.groupby("event")
    med = g[["volume", "conversion", "revenue_per_unit"]].median()
    seen = g.size()
    return {name: {"volume": float(row["volume"]), "conversion": float(row["conversion"]),
                   "revenue_per_unit": float(row["revenue_per_unit"]), "days_seen": int(seen[name])}
            for name, row in med.iterrows()}


def fit(hist: pd.DataFrame, events: pd.DataFrame) -> dict:
    h = _prep(hist, events)
    last = h["date"].max()
    normal = h[h["event"].isna()]
    recent = normal[normal["date"] > last - pd.Timedelta(weeks=PROFILE_WEEKS)]
    if recent["date"].nunique() < 14:  # not enough normal days: use all normal data
        recent = normal if normal["date"].nunique() >= 7 else h
    g = recent.groupby(["dow", "hour"])
    prof = g.agg(volume=("volume", "mean"), tx=("transactions", "sum"), rev=("revenue", "sum"),
                 vsum=("volume", "sum")).reset_index()
    prof["conv"] = prof["tx"] / prof["vsum"].clip(lower=1)
    prof["rpv"] = prof["rev"] / prof["vsum"].clip(lower=1)
    lvl_recent = recent[recent["date"] > last - pd.Timedelta(weeks=LEVEL_WEEKS)]["volume"].mean()
    lvl_all = recent["volume"].mean()
    level = 1.0 if not lvl_all or np.isnan(lvl_recent) else 1 + 0.5 * (lvl_recent / lvl_all - 1)
    return {"profile": prof[["dow", "hour", "volume", "conv", "rpv"]], "level": float(level),
            "uplifts": _uplifts(h), "last_date": last}


def predict(model: dict, events: pd.DataFrame, start: pd.Timestamp, days: int, closures=()) -> pd.DataFrame:
    dates = pd.date_range(start, periods=days, freq="D")
    grid = pd.DataFrame({"date": dates, "dow": dates.day_of_week})
    out = grid.merge(model["profile"], on="dow", how="inner").merge(event_days(events), on="date", how="left")
    up = model["uplifts"]
    ev = out["event"].where(out["event"].notna(), None)
    f_v = ev.map(lambda e: up.get(e, {}).get("volume", 1.0) if e else 1.0).astype(float)
    f_c = ev.map(lambda e: up.get(e, {}).get("conversion", 1.0) if e else 1.0).astype(float)
    f_r = ev.map(lambda e: up.get(e, {}).get("revenue_per_unit", 1.0) if e else 1.0).astype(float)
    out["volume"] = out["volume"] * model["level"] * f_v
    out["transactions"] = out["volume"] * out["conv"] * f_c
    out["revenue"] = out["volume"] * out["rpv"] * f_r
    if len(closures):
        shut = out["date"].isin(pd.to_datetime(list(closures)))
        out.loc[shut, ["volume", "transactions", "revenue"]] = 0.0
        out.loc[shut, "event"] = "Closed"
    out["timestamp"] = out["date"] + pd.to_timedelta(out["hour"], unit="h")
    return out[["timestamp", "date", "dow", "hour", "volume", "transactions", "revenue", "event"]] \
        .sort_values("timestamp").reset_index(drop=True)


def accuracy(actual, forecast) -> dict:
    """MAPE / WAPE / bias in %, on periods with actuals > 0."""
    a, f = np.asarray(actual, float), np.asarray(forecast, float)
    keep = a > 0
    a, f = a[keep], f[keep]
    if not len(a):
        return {"mape": 0.0, "wape": 0.0, "bias": 0.0}
    return {"mape": float(np.mean(np.abs(f - a) / a) * 100),
            "wape": float(np.abs(f - a).sum() / a.sum() * 100),
            "bias": float((f - a).sum() / a.sum() * 100)}


def backtest(hist: pd.DataFrame, events: pd.DataFrame, days: int = 28, closures=()) -> dict:
    """Hold out the last `days` of actuals, forecast them, and score the result."""
    last = hist["timestamp"].dt.normalize().max()
    cutoff = last - pd.Timedelta(days=days)
    train = hist[hist["timestamp"] < cutoff + pd.Timedelta(days=1)]
    test = hist[hist["timestamp"] >= cutoff + pd.Timedelta(days=1)].copy()
    fc = predict(fit(train, events), events, cutoff + pd.Timedelta(days=1), days, closures)
    test["date"] = test["timestamp"].dt.normalize()
    act_d = test.groupby("date")[["volume", "revenue"]].sum()
    fc_d = fc.groupby("date")[["volume", "revenue"]].sum()
    j = act_d.add_suffix("_act").join(fc_d.add_suffix("_fc"), how="inner")
    hj = test.merge(fc[["timestamp", "volume"]], on="timestamp", suffixes=("_act", "_fc"))
    return {"daily_volume": accuracy(j["volume_act"], j["volume_fc"]),
            "daily_revenue": accuracy(j["revenue_act"], j["revenue_fc"]),
            "hourly_volume": accuracy(hj["volume_act"], hj["volume_fc"]),
            "daily": j.reset_index(), "start": cutoff + pd.Timedelta(days=1), "end": last}
