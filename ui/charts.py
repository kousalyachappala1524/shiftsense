"""Plotly figures. Presentation only: every number comes from engine/.

Colours: categorical slots in fixed order (blue, orange, aqua), validated for colour-blind separation
with the dataviz palette checker; a red-grey-blue diverging scale for short vs over-staffed hours.
Every chart has a hover layer and a table view elsewhere on the page.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from config.markets import DAY_LABELS

from .common import AMBER, COBALT, INK, RED, SLATE

S1, S2, S3 = "#257de0", "#f47230", "#00b894"  # categorical slots 1-3
DIV_NEG, DIV_MID, DIV_POS = "#ec4647", "#F3F4F6", "#257de0"
GRID = "#E5E7EB"


def _layout(fig: go.Figure, height: int, **kw) -> go.Figure:
    fig.update_layout(height=height, template="simple_white", margin=dict(l=10, r=10, t=36, b=10),
                      font=dict(color=INK, size=12), hoverlabel=dict(bgcolor="white", font_size=12),
                      legend=dict(orientation="h", y=1.12, x=0), **kw)
    fig.update_xaxes(showgrid=False, linecolor=GRID, tickfont=dict(color=SLATE))
    fig.update_yaxes(gridcolor=GRID, showgrid=True, linecolor=GRID, tickfont=dict(color=SLATE), zeroline=False)
    return fig


def forecast_chart(history: pd.DataFrame, pred: pd.DataFrame, backtest_daily: pd.DataFrame,
                   events: pd.DataFrame, week_start: pd.Timestamp, unit: str) -> go.Figure:
    hd = history.assign(date=history["timestamp"].dt.normalize()).groupby("date")["volume"].sum()
    hd = hd[hd.index >= hd.index.max() - pd.Timedelta(weeks=10)]
    pdly = pred.groupby("date")["volume"].sum()
    fig = go.Figure()
    fig.add_scatter(x=hd.index, y=hd.values, name="Actual", line=dict(color=S1, width=2),
                    hovertemplate="%{x|%a %d %b}<br>Actual: %{y:,.0f}<extra></extra>")
    fig.add_scatter(x=backtest_daily["date"], y=backtest_daily["volume_fc"], name="Back-test forecast",
                    line=dict(color=S3, width=2, dash="dot"),
                    hovertemplate="%{x|%a %d %b}<br>Back-test: %{y:,.0f}<extra></extra>")
    fig.add_scatter(x=pdly.index, y=pdly.values, name="Forecast", line=dict(color=S2, width=2, dash="dash"),
                    hovertemplate="%{x|%a %d %b}<br>Forecast: %{y:,.0f}<extra></extra>")
    lo, hi = hd.index.min(), pdly.index.max()
    ev = events[(events["end_date"] >= lo) & (events["start_date"] <= hi)]
    for _, e in ev.iterrows():
        minor = any(w in e["event"].lower() for w in ("salary", "payday", "month-end", "payroll"))
        label = {} if minor else dict(annotation_text=e["event"], annotation_position="top left",
                                      annotation_font_size=10, annotation_font_color=SLATE)
        fig.add_vrect(x0=e["start_date"], x1=e["end_date"] + pd.Timedelta(hours=23), fillcolor=SLATE,
                      opacity=0.04 if minor else 0.09, line_width=0, **label)
    fig.add_vrect(x0=week_start, x1=week_start + pd.Timedelta(days=7), fillcolor=AMBER, opacity=0.10, line_width=0,
                  annotation_text="Planned week", annotation_position="bottom left", annotation_font_size=10,
                  annotation_font_color=SLATE)
    _layout(fig, 380, hovermode="x unified")
    fig.update_yaxes(title=f"{unit.capitalize()} per day", rangemode="tozero")
    return fig


def gap_heatmap(req: np.ndarray, sch: np.ndarray, mask: np.ndarray, h0: int, height: int = 330) -> go.Figure:
    gap = np.where(mask, sch - req, np.nan)
    hours = [f"{h0 + h:02d}:00" for h in range(req.shape[1])]
    text = [[f"{sch[d, h]}/{req[d, h]}" if mask[d, h] else "" for h in range(req.shape[1])] for d in range(7)]
    zmax = max(3, int(np.nanmax(np.abs(gap))) if np.isfinite(gap).any() else 3)
    fig = go.Figure(go.Heatmap(
        z=gap, x=hours, y=DAY_LABELS, text=text, texttemplate="%{text}", textfont={"size": 10, "color": INK},
        zmin=-zmax, zmax=zmax, xgap=2, ygap=2, hoverongaps=False,
        colorscale=[[0, DIV_NEG], [0.5, DIV_MID], [1, DIV_POS]],
        colorbar={"title": {"text": "staff vs need", "side": "right"}, "thickness": 10,
                  "tickvals": [-zmax, 0, zmax], "ticktext": ["short", "on target", "over"]},
        hovertemplate="%{y} %{x}<br>scheduled / required: %{text}<br>gap: %{z:+.0f}<extra></extra>"))
    fig.update_yaxes(autorange="reversed", showgrid=False)
    _layout(fig, height)
    fig.update_yaxes(showgrid=False)
    fig.update_layout(margin=dict(l=10, r=10, t=10, b=10))
    return fig


def daily_cost_chart(daily: pd.DataFrame, region) -> go.Figure:
    sym = region.symbol
    fig = go.Figure()
    fig.add_bar(x=daily["Day"], y=daily["Labour cost"], name="Labour cost", marker_color=S1,
                marker_line_width=0, customdata=daily["Variance"],
                hovertemplate="%{x}<br>Labour cost: " + sym + "%{y:,.0f}<br>vs budget: " + sym +
                              "%{customdata:+,.0f}<extra></extra>")
    fig.add_scatter(x=daily["Day"], y=daily["Budget"], name="Budget", mode="markers",
                    marker=dict(symbol="line-ew", size=34, line=dict(width=3, color=INK)),
                    hovertemplate="%{x}<br>Budget: " + sym + "%{y:,.0f}<extra></extra>")
    _layout(fig, 300, bargap=0.35)
    fig.update_yaxes(title=f"{sym} per day", rangemode="tozero")
    return fig


def rota_timeline(shifts: pd.DataFrame, flex: pd.DataFrame, day: int, window: tuple) -> go.Figure:
    sh = shifts[shifts["day_idx"] == day].sort_values(["start", "name"])
    fx = flex[flex["d"] == day] if len(flex) else flex
    rows = [(f"{r.name} · {r.role}", r.start, r.end, "Lead / key-holder" if r.lead else "Team member")
            for r in sh.itertuples(index=False)]
    k = 0
    for r in fx.itertuples(index=False):
        for _ in range(int(r.count)):
            k += 1
            rows.append((f"Agency / flex #{k}", int(r.start), int(r.end), "Agency / flex"))
    df = pd.DataFrame(rows, columns=["who", "start", "end", "kind"])
    fig = go.Figure()
    for kind, col in (("Lead / key-holder", S1), ("Team member", S3), ("Agency / flex", S2)):
        part = df[df["kind"] == kind]
        if part.empty:
            continue
        fig.add_bar(y=part["who"], x=part["end"] - part["start"], base=part["start"], orientation="h", name=kind,
                    marker_color=col, marker_line_width=0,
                    text=[f"{s:02d}:00–{e:02d}:00" for s, e in zip(part["start"], part["end"])],
                    textposition="inside", insidetextfont={"color": "white", "size": 11},
                    hovertemplate="%{y}<br>%{text}<extra></extra>")
    fig.update_yaxes(autorange="reversed", categoryorder="array", categoryarray=list(df["who"]), showgrid=False)
    lo, hi = (window if window else (int(df["start"].min()), int(df["end"].max())))
    _layout(fig, 28 * max(len(df), 3) + 110, barmode="overlay")
    fig.update_xaxes(range=[lo, hi], dtick=1, title="Hour of day", showgrid=True, gridcolor=GRID)
    fig.update_yaxes(showgrid=False)
    return fig


def option_bars(options: dict, region, title: str) -> go.Figure:
    names = list(options)
    vals = [options[n] for n in names]
    fig = go.Figure(go.Bar(y=names, x=vals, orientation="h", marker_color=S1, marker_line_width=0,
                           text=[region.fmt(v) for v in vals], textposition="outside", cliponaxis=False,
                           hovertemplate="%{y}: %{text}<extra></extra>"))
    _layout(fig, 70 + 48 * len(names), title=dict(text=title, font=dict(size=13, color=SLATE)), showlegend=False)
    fig.update_yaxes(autorange="reversed", showgrid=False)
    fig.update_xaxes(showgrid=True, gridcolor=GRID, rangemode="tozero", title=f"{region.symbol} this week")
    fig.update_layout(margin=dict(l=10, r=60, t=36, b=10))
    return fig


def hourly_heatmap(vol: np.ndarray, mask: np.ndarray, h0: int, unit: str) -> go.Figure:
    z = np.where(mask, vol, np.nan)
    fig = go.Figure(go.Heatmap(z=z, x=[f"{h0 + h:02d}:00" for h in range(vol.shape[1])], y=DAY_LABELS,
                               colorscale=[[0, "#EFF6FF"], [1, "#1E40AF"]], xgap=2, ygap=2, hoverongaps=False,
                               hovertemplate="%{y} %{x}: %{z:.0f} " + unit + "<extra></extra>",
                               colorbar={"thickness": 10, "title": {"text": unit, "side": "right"}}))
    fig.update_yaxes(autorange="reversed")
    _layout(fig, 300)
    fig.update_yaxes(showgrid=False)
    fig.update_layout(margin=dict(l=10, r=10, t=10, b=10))
    return fig


# ------------------------------------------------------------------ UK rota checker (kept as before)

def uk_timeline(day_shifts: pd.DataFrame, status: pd.Series) -> go.Figure:
    """Shifts for one day; colour by worst finding (red breach, amber warning, blue info, grey ok)."""
    colour = {"breach": RED, "warning": AMBER, "info": COBALT, "": "#94A3B8"}
    d0 = day_shifts["start"].dt.normalize()
    start_h = (day_shifts["start"] - d0).dt.total_seconds() / 3600
    end_h = (day_shifts["end"] - d0).dt.total_seconds() / 3600
    labels = day_shifts["employee_name"] + " · " + day_shifts["site"]
    fig = go.Figure(go.Bar(
        y=labels, x=end_h - start_h, base=start_h, orientation="h",
        marker_color=[colour.get(s, "#94A3B8") for s in status],
        text=[f"{a:%H:%M}–{b:%H:%M}" for a, b in zip(day_shifts["start"], day_shifts["end"])],
        textposition="inside", insidetextfont={"color": "white", "size": 11},
        hovertemplate="%{y}<br>%{text}<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    lo = max(0, int(start_h.min()) - 1)
    hi = min(32, int(np.ceil(end_h.max())) + 1)
    fig.update_xaxes(range=[lo, hi], dtick=1, title="Hour of day (past 24 = next morning)")
    fig.update_layout(height=30 * len(day_shifts) + 90, template="simple_white", margin=dict(l=10, r=10, t=10, b=10))
    return fig


def site_cost_bars(sites: pd.DataFrame) -> go.Figure:
    fig = go.Figure()
    base = sites["gross_pay"] - sites["holiday_pay"]
    for name, vals, col in (("Pay (incl. overtime premium)", base, "#93C5FD"), ("Holiday accrual", sites["holiday_pay"], "#C4B5FD"),
                            ("Employer NI", sites["employer_ni"], COBALT)):
        fig.add_bar(name=name, x=sites["site"], y=vals, marker_color=col,
                    hovertemplate="%{x}<br>" + name + ": £%{y:,.2f}<extra></extra>")
    fig.update_layout(barmode="stack", height=300, template="simple_white", margin=dict(l=10, r=10, t=30, b=10),
                      legend=dict(orientation="h", y=1.12), yaxis_title="£ this week")
    return fig
