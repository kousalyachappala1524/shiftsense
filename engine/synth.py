"""Seeded synthetic data for the four demo markets (India / UK x Fashion Retail / GCC Ops).

Everything is invented and deterministic: the same seed always gives the same numbers, so the
optimiser savings quoted in the README can be re-checked. Generation is vectorised with numpy
(about 0.1 s for a market), because the first screen of a cold Streamlit app waits on it.

Upload schemas (the "Download sample template" buttons produce these):

demand.csv  site_id, site_name, timestamp (YYYY-MM-DD HH:00), volume, revenue (optional)
            volume = store visitors (retail) or tickets / cases received (GCC)
staff.csv   staff_id, site_id, name, role, contract_type (FT/PT), contract_hours, max_hours, hourly_rate,
            lead (true/false), opt_out_48h (true/false), gender (optional), avail_mon .. avail_sun ("10-22" or "off")
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from config.markets import DAYS, HISTORY_END, HISTORY_START, Market

RETAIL_WEEKDAY = np.array([0.35, 0.50, 0.75, 0.90, 0.85, 0.80, 0.85, 1.00, 1.25, 1.40, 1.30, 0.90])
RETAIL_WEEKEND = np.array([0.45, 0.70, 0.95, 1.15, 1.20, 1.15, 1.10, 1.15, 1.30, 1.35, 1.15, 0.80])
DOW = {
    "india-retail": np.array([0.82, 0.80, 0.85, 0.90, 1.05, 1.38, 1.45]),
    "uk-retail": np.array([0.80, 0.78, 0.85, 0.95, 1.10, 1.45, 1.15]),
    "gcc": np.array([1.15, 1.05, 1.0, 0.97, 0.90, 0.45, 0.40]),
    "gcc-cx": np.array([1.08, 1.0, 0.97, 0.96, 1.0, 0.85, 0.75]),
}
# GCC intraday shape by clock hour: India pods serve the UK and US (afternoon / evening IST peaks)
GCC_HOURLY = {
    "india": {7: 0.45, 8: 0.6, 9: 0.75, 10: 0.9, 11: 0.95, 12: 0.95, 13: 1.05, 14: 1.25, 15: 1.35, 16: 1.35,
              17: 1.3, 18: 1.2, 19: 1.15, 20: 1.05, 21: 0.85, 22: 0.6},
    "uk": {8: 0.6, 9: 1.1, 10: 1.3, 11: 1.3, 12: 1.05, 13: 1.0, 14: 1.2, 15: 1.25, 16: 1.1, 17: 0.85, 18: 0.55,
           19: 0.4},
}

NAMES = {
    "india": ["Aarav", "Priya", "Rohan", "Ananya", "Vikram", "Sneha", "Arjun", "Kavya", "Rahul", "Meera",
              "Karthik", "Divya", "Siddharth", "Pooja", "Nikhil", "Lakshmi", "Aditya", "Nandini", "Varun", "Ishita",
              "Harsha", "Swathi", "Manish", "Riya", "Tarun", "Shreya", "Akhil", "Deepika", "Sameer", "Tanvi",
              "Pranav", "Aisha", "Gaurav", "Neha", "Kiran", "Bhavya", "Suresh", "Farah", "Yash", "Sana",
              "Ravi", "Pallavi", "Imran", "Keerthi", "Dev", "Anjali", "Rakesh", "Sowmya", "Omkar", "Zoya"],
    "uk": ["Oliver", "Amelia", "Harry", "Isla", "Jack", "Ava", "Charlie", "Mia", "Thomas", "Grace",
           "Jacob", "Sophia", "Oscar", "Lily", "James", "Freya", "William", "Emily", "Noah", "Ivy",
           "Leo", "Ella", "Arthur", "Rosie", "Henry", "Evie", "Alfie", "Poppy", "Theo", "Florence",
           "Archie", "Willow", "Joshua", "Phoebe", "Isaac", "Sienna", "Mohammed", "Aisha", "Ethan", "Zara",
           "Daniel", "Chloe", "Samuel", "Hannah", "Adam", "Priya", "Ryan", "Megan", "Kofi", "Niamh"],
}
INITIALS = list("ABCDEGHJKLMNPRSTVWY")

DEMAND_COLS = ["site_id", "timestamp", "volume"]
STAFF_COLS = ["staff_id", "site_id", "name", "role", "contract_type", "contract_hours", "max_hours",
              "hourly_rate", "lead"] + [f"avail_{d}" for d in DAYS]


def _shape(values: np.ndarray, n: int) -> np.ndarray:
    s = values if n == len(values) else np.interp(np.linspace(0, len(values) - 1, n), np.arange(len(values)), values)
    return s / s.mean()


def _hour_shape(m: Market, site, dow: int, o: int, c: int) -> np.ndarray:
    n = c - o
    if m.industry.code == "retail":
        return _shape(RETAIL_WEEKEND if dow >= 5 else RETAIL_WEEKDAY, n)
    table = GCC_HOURLY[m.region.code]
    lo, hi = min(table), max(table)
    vals = np.array([table[min(max(h, lo), hi)] for h in range(o, c)])
    return vals / vals.mean()


def _dow_factor(m: Market, site) -> np.ndarray:
    if m.industry.code == "retail":
        return DOW[m.key]
    return DOW["gcc-cx"] if site.site_id.endswith("CX") else DOW["gcc"]


def site_events(m: Market, site) -> pd.DataFrame:
    """Events that move this site's volume, with their factors. First listed wins on overlapping days."""
    rows = []
    for name, s, e, ff, conv, atv in m.events:
        if m.industry.code == "gcc":
            if name not in site.sensitivity:
                continue
            ff, conv, atv = site.sensitivity[name], 1.0, 1.0
        rows.append((name, pd.Timestamp(s), pd.Timestamp(e), ff, conv, atv))
    return pd.DataFrame(rows, columns=["event", "start_date", "end_date", "ff", "conv", "atv"])


def event_by_date(events: pd.DataFrame, dates: pd.DatetimeIndex) -> tuple[np.ndarray, np.ndarray]:
    """Per date: index into `events` (or -1) using first-listed-wins, plus the event names."""
    idx = np.full(len(dates), -1)
    d64 = dates.values
    for i, ev in enumerate(events.itertuples(index=False)):
        hit = (d64 >= np.datetime64(ev.start_date)) & (d64 <= np.datetime64(ev.end_date)) & (idx < 0)
        idx[hit] = i
    names = np.where(idx >= 0, events["event"].to_numpy()[np.clip(idx, 0, None)] if len(events) else "", "")
    return idx, names


def generate_history(m: Market, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.date_range(HISTORY_START, HISTORY_END, freq="D")
    closed = np.isin(dates.values, pd.to_datetime(list(m.closures)).values) if m.closures else np.zeros(len(dates), bool)
    frames = []
    for site in m.sites:
        ev = site_events(m, site)
        idx, _ = event_by_date(ev, dates)
        f_ff = np.where(idx >= 0, ev["ff"].to_numpy()[np.clip(idx, 0, None)] if len(ev) else 1.0, 1.0)
        f_conv = np.where(idx >= 0, ev["conv"].to_numpy()[np.clip(idx, 0, None)] if len(ev) else 1.0, 1.0)
        f_atv = np.where(idx >= 0, ev["atv"].to_numpy()[np.clip(idx, 0, None)] if len(ev) else 1.0, 1.0)
        trend = 1 + 0.08 * (dates - HISTORY_START).days.to_numpy() / 365
        day_noise = rng.lognormal(0, 0.05, len(dates))
        dowf = _dow_factor(m, site)
        parts = []
        for dow in range(7):
            w = site.windows[dow]
            sel = np.where((dates.day_of_week == dow) & ~closed)[0]
            if w is None or not len(sel):
                continue
            o, c = w
            shape = _hour_shape(m, site, dow, o, c)
            n_h = c - o
            di = np.repeat(sel, n_h)
            hours = np.tile(np.arange(o, c), len(sel))
            mean = (site.base * dowf[dow] * np.tile(shape, len(sel)) * (trend * f_ff * day_noise)[di]
                    * rng.lognormal(0, 0.12, len(di)))
            parts.append((di, hours, mean))
        di = np.concatenate([p[0] for p in parts])
        hours = np.concatenate([p[1] for p in parts])
        mean = np.concatenate([p[2] for p in parts])
        order = np.lexsort((hours, di))
        di, hours, mean = di[order], hours[order], mean[order]
        volume = rng.poisson(mean)
        if m.industry.code == "retail":
            weekend = dates.day_of_week.to_numpy()[di] >= 5
            conv = np.clip(site.conv * np.where(weekend, 1.06, 1.0) * f_conv[di], 0.02, 0.6)
            txn = rng.binomial(volume, conv)
            revenue = np.round(txn * site.atv * f_atv[di] * rng.lognormal(0, 0.10, len(di)), 0 if m.region.code == "india" else 2)
        else:
            txn = volume
            revenue = np.round(volume * site.aht_min / 60 * site.bill_rate, 2)
        frames.append(pd.DataFrame({
            "site_id": site.site_id, "site_name": site.name,
            "timestamp": dates.values[di] + hours.astype("timedelta64[h]"),
            "volume": volume.astype(int), "transactions": txn.astype(int), "revenue": revenue.astype(float)}))
    return pd.concat(frames, ignore_index=True)


def generate_staff(m: Market, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    names = NAMES[m.region.code]
    order = rng.permutation(len(names))
    rows, n = [], 0
    for site in m.sites:
        i = 0
        for role, ctype, count in site.team:
            r = m.roles[role]
            contract, max_h, _ = m.contracts[ctype]
            for _ in range(count):
                k = order[n % len(names)]
                first = names[k]
                gender = "F" if k % 2 else "M"  # name lists alternate male / female
                name = f"{first} {INITIALS[(n * 7) % len(INITIALS)]}."
                n += 1
                i += 1
                avail = {d: (f"{w[0]}-{w[1]}" if w else "off") for d, w in zip(DAYS, site.windows)}
                if ctype == "FT" and not r.lead and i % 5 == 4:  # some full-timers can't do late finishes twice a week
                    for d in rng.choice([d for d, w in zip(DAYS[:5], site.windows[:5]) if w], 2, replace=False):
                        o, c = site.windows[DAYS.index(d)]
                        avail[d] = f"{o}-{min(c, o + 10)}"
                if ctype == "PT":  # students / second jobs: evenings and weekends
                    for di, d in enumerate(DAYS[:5]):
                        w = site.windows[di]
                        if w:
                            avail[d] = f"{max(w[0], w[1] - 6)}-{w[1]}"
                    if rng.random() < 0.5:
                        avail[DAYS[int(rng.integers(0, 5))]] = "off"
                opt_out = m.region.opt_out_allowed and role in ("Store Manager", "Assistant Manager") and ctype == "FT"
                rate = r.rate * rng.uniform(0.95, 1.05)
                rows.append({
                    "staff_id": f"{site.site_id}-{i:02d}", "site_id": site.site_id, "name": name, "gender": gender,
                    "role": role, "contract_type": ctype, "contract_hours": contract,
                    "max_hours": m.region.opt_out_cap if opt_out else max_h,
                    "hourly_rate": round(rate) if m.region.code == "india" else round(rate, 2),
                    "lead": r.lead, "opt_out_48h": opt_out, **{f"avail_{d}": avail[d] for d in DAYS},
                })
    return pd.DataFrame(rows)


def demand_template(m: Market, history: pd.DataFrame, weeks: int = 8) -> pd.DataFrame:
    """A small, valid demand.csv: the last `weeks` of the first site, in the upload schema."""
    s = history[history["site_id"] == m.sites[0].site_id]
    s = s[s["timestamp"] >= s["timestamp"].max().normalize() - pd.Timedelta(weeks=weeks) + pd.Timedelta(days=1)]
    out = s[["site_id", "site_name", "timestamp", "volume", "revenue"]].copy()
    out["timestamp"] = out["timestamp"].dt.strftime("%Y-%m-%d %H:00")
    return out


# ---------------------------------------------------------------- uploads


class UploadError(ValueError):
    """Plain-English problem with an uploaded file."""


def clean_demand(df: pd.DataFrame, m: Market) -> pd.DataFrame:
    df = df.rename(columns={c: c.strip().lower() for c in df.columns})
    missing = [c for c in DEMAND_COLS if c not in df.columns]
    if missing:
        raise UploadError(f"The demand file is missing these columns: {', '.join(missing)}. "
                          "Download the sample template to see the expected layout.")
    df = df.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    bad = int(df["timestamp"].isna().sum())
    df = df.dropna(subset=["timestamp"])
    if df.empty:
        raise UploadError("No readable timestamps. Use the format YYYY-MM-DD HH:00, one row per site per hour.")
    df["site_id"] = df["site_id"].astype(str).str.strip()
    if "site_name" not in df.columns:
        df["site_name"] = df["site_id"]
    df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0).clip(lower=0)
    if "revenue" not in df.columns or m.industry.code == "gcc":
        df["revenue"] = 0.0 if "revenue" not in df.columns else pd.to_numeric(df["revenue"], errors="coerce").fillna(0)
    df["revenue"] = pd.to_numeric(df["revenue"], errors="coerce").fillna(0)
    df["transactions"] = df["volume"]
    df["timestamp"] = df["timestamp"].dt.floor("h")
    df = df.groupby(["site_id", "site_name", "timestamp"], as_index=False)[["volume", "transactions", "revenue"]].sum()
    span = (df["timestamp"].max() - df["timestamp"].min()).days
    if span < 27:
        raise UploadError(f"The demand file covers {span + 1} days. ShiftSense needs at least 4 weeks of hourly history "
                          "to learn the weekly pattern.")
    if df["site_id"].nunique() > 10:
        raise UploadError("Up to 10 sites per file in this demo.")
    df.attrs["dropped_rows"] = bad
    return df.sort_values(["site_id", "timestamp"]).reset_index(drop=True)


def clean_staff(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns={c: c.strip().lower() for c in df.columns})
    missing = [c for c in STAFF_COLS if c not in df.columns]
    if missing:
        raise UploadError(f"The staff file is missing these columns: {', '.join(missing)}.")
    df = df.copy()
    for c in ("lead", "opt_out_48h"):
        df[c] = df.get(c, False)
        df[c] = df[c].astype(str).str.strip().str.lower().isin(["true", "1", "yes", "y"])
    for c in ("contract_hours", "max_hours", "hourly_rate"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    if df[["contract_hours", "max_hours", "hourly_rate"]].isna().any().any():
        raise UploadError("contract_hours, max_hours and hourly_rate must be numbers on every row.")
    df["contract_type"] = df["contract_type"].astype(str).str.upper().str.strip().where(
        lambda s: s.isin(["FT", "PT"]), "FT")
    if "gender" not in df.columns:
        df["gender"] = ""
    df["site_id"] = df["site_id"].astype(str).str.strip()
    for d in DAYS:
        ok = df[f"avail_{d}"].astype(str).str.strip().str.lower().map(_valid_window)
        if not ok.all():
            raise UploadError(f"avail_{d} must look like 10-22 or off (row {int((~ok).idxmax()) + 2}).")
    return df


def _valid_window(v: str) -> bool:
    if v in ("", "off", "nan", "none", "-"):
        return True
    try:
        a, b = (int(x) for x in v.split("-"))
        return 0 <= a < b <= 24
    except ValueError:
        return False


def parse_window(value) -> tuple[int, int] | None:
    v = str(value).strip().lower()
    if v in ("", "off", "nan", "none", "-"):
        return None
    a, b = v.split("-")
    return int(a), int(b)
