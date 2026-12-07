"""Cached data for the planner screens: demo or uploaded data -> forecast -> plan.

Everything slow is wrapped in st.cache_data(show_spinner=False), keyed by short strings (market key,
site id, data id, week, rules), so a cold visitor waits only for the site and week they open and every
later click is served from cache. Big objects go in through underscore-prefixed arguments, which
Streamlit doesn't hash.

st.cache_data keys on a cached function's own source and arguments, not on the code it calls, so every
cached function here also takes CODE_VERSION, a hash of the engine, config and stored rotas. A push that
changes any of them then builds fresh plans at once instead of serving ones made by the old code until
the app restarts (the keep-awake job means it rarely does).
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

from config.markets import DAYS, MARKETS, Market
from engine import planner, synth


def _code_version(root: Path = Path(__file__).resolve().parent.parent) -> str:
    files = sorted([*root.glob("engine/*.py"), *root.glob("config/*.py"),
                    *root.glob(f"sample_data/{planner.CACHE_FILE.name}")])
    h = hashlib.sha256()
    for f in files:
        if f.is_file():
            h.update(f.name.encode() + b"|" + f.read_bytes())
    return h.hexdigest()[:12]


CODE_VERSION = _code_version()


@dataclasses.dataclass
class Dataset:
    data_id: str  # "demo" or a hash of the uploaded files
    market: Market
    history: pd.DataFrame
    staff: pd.DataFrame
    note: str = ""


@st.cache_data(show_spinner=False, max_entries=8)
def _demo(mkey: str, ver: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    m = MARKETS[mkey]
    return synth.generate_history(m), synth.generate_staff(m)


def demo_dataset(mkey: str) -> Dataset:
    hist, staff = _demo(mkey, CODE_VERSION)
    return Dataset("demo", MARKETS[mkey], hist, staff)


def _infer_windows(df: pd.DataFrame) -> tuple:
    ts = df.loc[df["volume"] > 0, "timestamp"]
    out = []
    for dow in range(7):
        hrs = ts[ts.dt.day_of_week == dow].dt.hour
        if len(hrs) < 4:
            out.append(None)
            continue
        counts = hrs.value_counts()
        busy = counts[counts >= max(2, counts.max() * 0.25)].index
        out.append((int(busy.min()), int(busy.max()) + 1))
    if not any(out):
        raise synth.UploadError("No trading hours with volume were found in the demand file.")
    return tuple(out)


@st.cache_data(show_spinner=False, max_entries=6)
def _uploaded(mkey: str, demand_hash: str, staff_hash: str, ver: str, _demand: bytes, _staff: bytes | None):
    m = MARKETS[mkey]
    demand = synth.clean_demand(pd.read_csv(io.BytesIO(_demand)), m)
    sites, notes = [], []
    by_id = {s.site_id: s for s in m.sites}
    for sid, part in demand.groupby("site_id", sort=True):
        template = by_id.get(sid, m.sites[0])
        name = str(part["site_name"].iloc[0])
        sites.append(dataclasses.replace(template, site_id=sid, name=name, windows=_infer_windows(part)))
    m2 = dataclasses.replace(m, sites=tuple(sites))
    demo_staff = synth.generate_staff(m2)
    if _staff is not None:
        staff = synth.clean_staff(pd.read_csv(io.BytesIO(_staff)))
        missing = [s.site_id for s in sites if s.site_id not in set(staff["site_id"])]
        if missing:
            staff = pd.concat([staff, demo_staff[demo_staff["site_id"].isin(missing)]], ignore_index=True)
            notes.append(f"No staff rows for {', '.join(missing)}: a demo team was used there.")
        staff = staff[staff["site_id"].isin([s.site_id for s in sites])]
    else:
        staff = demo_staff
        notes.append("No staff file uploaded: a demo team sized for this industry is used for each site.")
    if m.industry.code == "retail" and float(demand["revenue"].sum()) == 0:
        notes.append("No revenue column: budgets and labour % show as zero.")
    if demand.attrs.get("dropped_rows"):
        notes.append(f"{demand.attrs['dropped_rows']} rows with unreadable timestamps were skipped.")
    return m2, demand, staff.reset_index(drop=True), " ".join(notes)


def uploaded_dataset(mkey: str, demand: bytes, staff: bytes | None) -> Dataset:
    dh = hashlib.sha256(demand).hexdigest()[:16]
    sh = hashlib.sha256(staff).hexdigest()[:16] if staff else "none"
    m2, hist, st_df, note = _uploaded(mkey, dh, sh, CODE_VERSION, demand, staff)
    return Dataset(f"up-{dh}-{sh}", m2, hist, st_df, note)


def site_of(ds: Dataset, site_id: str):
    return next(s for s in ds.market.sites if s.site_id == site_id)


def site_staff(ds: Dataset, site_id: str) -> pd.DataFrame:
    return ds.staff[ds.staff["site_id"] == site_id].reset_index(drop=True)


@st.cache_data(show_spinner=False, max_entries=48)
def _forecast(mkey: str, data_id: str, site_id: str, ver: str, _ds: Dataset) -> dict:
    return planner.forecast_site(_ds.history, _ds.market, site_of(_ds, site_id))


def forecast(ds: Dataset, site_id: str) -> dict:
    return _forecast(ds.market.key, ds.data_id, site_id, CODE_VERSION, ds)


@st.cache_data(show_spinner=False, max_entries=64)
def _plan(mkey: str, data_id: str, site_id: str, week: str, rules_t: tuple, use_flex: bool, ver: str,
          _ds: Dataset) -> dict:
    site = site_of(_ds, site_id)
    fcst = _forecast(mkey, data_id, site_id, ver, _ds)
    return planner.plan_week(_ds.market, site, fcst, site_staff(_ds, site_id), pd.Timestamp(week), dict(rules_t),
                             use_flex=use_flex)


def plan(ds: Dataset, site_id: str, week: pd.Timestamp, rules: dict, use_flex: bool) -> dict:
    return _plan(ds.market.key, ds.data_id, site_id, f"{week:%Y-%m-%d}", tuple(sorted(rules.items())), use_flex,
                 CODE_VERSION, ds)


# ------------------------------------------------------------------ downloads

def demand_template_csv(ds: Dataset) -> bytes:
    return synth.demand_template(ds.market, ds.history).to_csv(index=False).encode("utf-8")


def staff_template_csv(ds: Dataset) -> bytes:
    first = ds.market.sites[0].site_id
    cols = ["staff_id", "site_id", "name", "role", "contract_type", "contract_hours", "max_hours", "hourly_rate", "lead",
            "opt_out_48h", "gender"] + [f"avail_{d}" for d in DAYS]
    return ds.staff.loc[ds.staff["site_id"] == first, cols].to_csv(index=False).encode("utf-8")


def rota_csv(p: dict) -> bytes:
    sh = p["opt"]["shifts"]
    reg = p["market"].region
    rows = [{"date": f"{r.date:%Y-%m-%d}", "day": r.day, "staff_id": r.staff_id, "name": r.name, "role": r.role,
             "contract_type": r.contract_type, "start": f"{r.start:02d}:00", "end": f"{r.end:02d}:00",
             "paid_hours": r.paid, "unpaid_break_hours": r.break_h, "lead": r.lead}
            for r in sh.itertuples(index=False)]
    flex = p["opt"]["result"].flex
    for r in flex.itertuples(index=False):
        for i in range(int(r.count)):
            d = p["week"].dates[int(r.d)]
            rows.append({"date": f"{d:%Y-%m-%d}", "day": f"{d:%a}", "staff_id": "AGENCY", "name": f"Agency / flex {i + 1}",
                         "role": "Agency / flex", "contract_type": "Agency", "start": f"{int(r.start):02d}:00",
                         "end": f"{int(r.end):02d}:00", "paid_hours": float(r.end - r.start), "unpaid_break_hours": 0.0,
                         "lead": False})
    out = pd.DataFrame(rows).sort_values(["date", "start", "name"])
    out.insert(0, "site", p["site"].name)
    out["currency"] = reg.currency
    return out.to_csv(index=False).encode("utf-8")


def rota_grid(p: dict) -> pd.DataFrame:
    """Person x day view of the optimised rota ("10–19"), plus weekly paid hours."""
    sh = p["opt"]["shifts"]
    pt = p["opt"]["people"]
    labels = [f"{d:%a %d}" for d in p["week"].dates]
    g = pd.DataFrame("", index=pt["name"], columns=labels)
    for r in sh.itertuples(index=False):
        g.at[r.name, labels[r.day_idx]] = f"{r.start:02d}–{r.end:02d}"
    g.insert(0, "Role", pt["role"].to_numpy())
    g["Paid h"] = np.round(pt["paid_hours"].to_numpy(), 1)
    g["Contract h"] = pt["contract_hours"].to_numpy()
    return g.reset_index().rename(columns={"name": "Name"})
