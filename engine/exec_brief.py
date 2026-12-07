"""Executive Weekly Brief: one standalone, styled HTML file (no scripts, no external assets).

Every figure comes from the plan the app already computed; every string is HTML-escaped.
Opens in any browser, prints to PDF cleanly, and can be attached to an email as it is.
"""

from __future__ import annotations

import html
import re

import pandas as pd

from config.markets import DAY_LABELS

DISCLAIMER = "Illustrative workforce compliance check — not legal advice."

CSS = """
*{box-sizing:border-box}body{font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#111827;
margin:0;background:#F5F7FA}main{max-width:900px;margin:24px auto;background:#fff;border:1px solid #E5E7EB;
border-radius:14px;padding:32px 36px}h1{font-size:24px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 10px;
color:#1D4ED8;text-transform:uppercase;letter-spacing:.04em}.sub{color:#4B5563;font-size:14px;margin:0}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:18px}.tile{border:1px solid #E5E7EB;
border-radius:10px;padding:12px}.tile .l{font-size:12px;color:#4B5563}.tile .v{font-size:20px;font-weight:650;
font-variant-numeric:tabular-nums;margin-top:4px}.impact{background:#ECFDF5;border:1px solid #A7F3D0;
border-radius:12px;padding:14px 16px;margin-top:18px}.impact b{color:#047857}table{width:100%;
border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}th,td{padding:6px 8px;
border-bottom:1px solid #E5E7EB;text-align:right}th:first-child,td:first-child,th:nth-child(2),
td:nth-child(2){text-align:left}th{color:#4B5563;font-weight:600;background:#F9FAFB}.bad{color:#B91C1C;
font-weight:600}.ok{color:#047857;font-weight:600}ul{padding-left:20px}li{margin:4px 0}.foot{margin-top:28px;
font-size:12px;color:#4B5563;border-top:1px solid #E5E7EB;padding-top:12px}
@media(max-width:700px){main{padding:20px}.grid{grid-template-columns:repeat(2,1fr)}}
@media print{body{background:#fff}main{border:0;margin:0}}
"""


def _e(x) -> str:
    return html.escape(str(x), quote=True)


def _md_inline(text: str) -> str:
    """Escape, then allow **bold** and _italic_ from the analyst's Markdown."""
    s = _e(text)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"<i>\1</i>", s)


def build(plan: dict, fcst: dict, actions_md: str | None = None, generated: str | None = None) -> str:
    m, site = plan["market"], plan["site"]
    reg, ind = m.region, m.industry
    fmt = reg.fmt
    k, imp = plan["opt"]["kpis"], plan["impact"]
    bt = fcst["backtest"]["daily_volume"]
    wk = f"{plan['week_start']:%d %b %Y}"
    tiles = [("Labour cost", fmt(k["labour_cost"])),
             ("vs budget", ("+" if k["budget_variance"] > 0 else "") + fmt(k["budget_variance"])),
             (f"Labour % of {ind.revenue_label.lower()}", f"{k['labour_pct']:.1f}%"),
             ("Coverage of need", f"{k['coverage_pct']:.1f}%")]
    if ind.code == "gcc":
        tiles[3] = ("SLA attained", f"{k['sla_attained_pct']:.1f}%")
    tiles += [("Overtime hours", f"{k['ot_hours']:.0f} h"), ("Rule failures", f"{k['violations']}"),
              ("Forecast WAPE", f"{bt['wape']:.1f}%"), ("Forecast bias", f"{bt['bias']:+.1f}%")]
    tile_html = "".join(f"<div class='tile'><div class='l'>{_e(a)}</div><div class='v'>{_e(b)}</div></div>"
                        for a, b in tiles)
    impact = (f"<div class='impact'>Optimised rota vs copying last week's rota forward: <b>{_e(fmt(imp['saved_week']))} "
              f"saved this week</b> ({_e(fmt(imp['saved_year']))} a year at this run-rate) · "
              f"<b>{imp['ot_hours_eliminated']:.0f} overtime hours</b> removed · peak hours short "
              f"{imp['peak_short_base']:.0f} → {imp['peak_short_opt']:.0f} · rule failures "
              f"{imp['violations_base']} → {imp['violations_opt']}.</div>")
    daily = plan["opt"]["daily"]
    cols = ["Day", "Event", "Volume", "Required hrs", "Scheduled hrs", "Short hrs", "Labour cost", "Budget", "Variance",
            "Labour %"] + (["SLA %"] if "SLA %" in daily.columns else [])
    head = "".join(f"<th>{_e('Tickets' if c == 'Volume' and ind.code == 'gcc' else ('Visitors' if c == 'Volume' else c))}</th>"
                   for c in cols)
    body = []
    for _, r in daily.iterrows():
        cells = []
        for c in cols:
            v = r[c]
            if c in ("Labour cost", "Budget"):
                cells.append(f"<td>{_e(fmt(v))}</td>")
            elif c == "Variance":
                cells.append(f"<td class='{'bad' if v > 0 else 'ok'}'>{_e(fmt(v))}</td>")
            elif c in ("Labour %", "SLA %"):
                cells.append(f"<td>{'' if pd.isna(v) else _e(f'{v:.1f}%')}</td>")
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                cells.append(f"<td>{_e(f'{v:,.0f}')}</td>")
            else:
                cells.append(f"<td>{_e(v)}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    pt = plan["opt"]["people"]
    from .evaluate import RULES

    fails = int((~pt[RULES]).sum().sum())
    base_pt = plan["base"]["people"]
    rule_rows = "".join(
        f"<tr><td>{_e(r)}</td><td></td><td>{int((~base_pt[r]).sum())}</td><td>{int((~pt[r]).sum())}</td></tr>"
        for r in RULES)
    comp = (f"<p>{_e(reg.law_name)} planning checks for {len(pt)} people. Optimised rota: "
            f"<span class='{'bad' if fails else 'ok'}'>{fails} rule failures</span>.</p>"
            f"<table><tr><th>Rule</th><th></th><th>Static rota (people failing)</th><th>Optimised rota</th></tr>"
            f"{rule_rows}</table>")
    acts = ""
    if actions_md:
        items = [ln.strip()[2:].strip() if ln.strip()[:2] in ("- ", "* ") else re.sub(r"^\d+\.\s*", "", ln.strip())
                 for ln in actions_md.splitlines() if ln.strip()]
        acts = "<h2>Summary</h2><ul>" + "".join(f"<li>{_md_inline(i)}</li>" for i in items) + "</ul>"
    open_days = ", ".join(DAY_LABELS[d] for d in range(7) if plan["week"].windows[d])
    method = plan["opt"]["result"].method
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_e(f'ShiftSense Executive Weekly Brief · {site.name} · {wk}')}</title><style>{CSS}</style></head>
<body><main>
<h1>Executive Weekly Brief</h1>
<p class="sub">{_e(m.brand)} · {_e(site.name)} · week commencing {_e(wk)} · {_e(reg.label)} · {_e(ind.label)}</p>
<p class="sub">Open {_e(open_days)} · rota built by {_e(method)} · rules: {_e(reg.law_name)}</p>
<div class="grid">{tile_html}</div>
{impact}
{acts}
<h2>Day by day</h2>
<table><tr>{head}</tr>{''.join(body)}</table>
<h2>Compliance audit</h2>
{comp}
<p class="foot"><b>{_e(DISCLAIMER)}</b> Figures are computed by ShiftSense's tested Python engine from a
synthetic demo business (or the data you uploaded); currency {_e(reg.currency)}.
{_e(generated or '')} Built by Kousalya Chappala · ShiftSense.</p>
</main></body></html>"""
