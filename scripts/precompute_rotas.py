"""Solve the 48 demo site-weeks offline and store them in sample_data/precomputed_rotas.json.

    python scripts/precompute_rotas.py            # all markets (about 10-20 minutes)
    python scripts/precompute_rotas.py uk-retail  # one market

Run it after changing the demo data, the default rules or the MILP (bump planner.MODEL_VERSION).
The app looks rotas up by the SHA-256 of their exact inputs, so a stale entry is never used.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.markets import MARKETS  # noqa: E402
from engine import planner, rota, synth  # noqa: E402


def main(only: list[str]) -> None:
    out = {"model_version": planner.MODEL_VERSION, "plans": {}}
    if planner.CACHE_FILE.exists():
        old = json.loads(planner.CACHE_FILE.read_text(encoding="utf-8"))
        if old.get("model_version") == planner.MODEL_VERSION:
            out = old
    for key, m in MARKETS.items():
        if only and key not in only:
            continue
        hist, staff = synth.generate_history(m), synth.generate_staff(m)
        for site in m.sites:
            fcst = planner.forecast_site(hist, m, site)
            site_staff = staff[staff["site_id"] == site.site_id].reset_index(drop=True)
            rules = planner.default_rules(m, site)
            for ws in planner.week_starts(fcst):
                p = planner.prepare(m, site, fcst, site_staff, ws, rules)
                k = planner.solve_key(m, site, ws, p["req"], p["floor"], site_staff, rules, m.flex_rate)
                label = f"{key} {site.site_id} {ws:%Y-%m-%d}"
                if k in out["plans"]:
                    print("have", label, flush=True)
                    continue
                t = time.perf_counter()
                res = rota.optimise(p["req"], p["floor"], p["week"], p["people"], m, rules["daily_limit"],
                                    time_limit=planner.OFFLINE_TIME_LIMIT, flex_rate=m.flex_rate)
                out["plans"][k] = planner.to_stored(res, label)
                planner.CACHE_FILE.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
                print(f"{label}: {res.method} in {time.perf_counter() - t:.1f}s", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
