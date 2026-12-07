"""Planner screens (India / UK x Fashion Retail / GCC Ops). Presentation and state only: all maths is in engine/."""

from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st

from engine import analyst, exec_brief, planner, whatif
from engine import claude_brief as cb
from engine.evaluate import RULES
from engine.synth import UploadError

from . import ai_panel, charts, data
from .common import FILL_HELP, FILL_RATE_MIN, badges, impact_banner



# ------------------------------------------------------------------ sidebar: data, site, week, rules

def sidebar(mkey: str) -> dict:
    demo = data.demo_dataset(mkey)
    m = demo.market
    ds = demo
    with st.sidebar:
        with st.expander("Your data (CSV)", expanded=False):
            st.caption("Hourly demand per site, and optionally your staff list. Processed in memory for this "
                       "session only.")
            st.download_button("Download Sample Template CSV", data.demand_template_csv(demo),
                               file_name=f"shiftsense_{mkey}_demand_template.csv", mime="text/csv",
                               key=f"tpl_dem_{mkey}", width="stretch", icon=":material/download:")
            st.download_button("Staff template CSV", data.staff_template_csv(demo),
                               file_name=f"shiftsense_{mkey}_staff_template.csv", mime="text/csv",
                               key=f"tpl_staff_{mkey}", width="stretch")
            dem = st.file_uploader("Demand CSV", type=["csv"], key=f"up_dem_{mkey}")
            stf = st.file_uploader("Staff CSV (optional)", type=["csv"], key=f"up_staff_{mkey}")
            if dem is not None:
                try:
                    ds = data.uploaded_dataset(mkey, dem.getvalue(), stf.getvalue() if stf is not None else None)
                    st.success(f"Using your data: {len(ds.market.sites)} site(s).")
                    if ds.note:
                        st.caption(ds.note)
                except UploadError as e:
                    st.error(str(e))
                except Exception:  # noqa: BLE001 - a malformed CSV must never show a traceback
                    st.error("That file couldn't be read as CSV. Download the sample template to see the layout.")
        sites = [s.site_id for s in ds.market.sites]
        names = {s.site_id: s.name for s in ds.market.sites}
        site_id = st.selectbox(m.industry.site_word.capitalize(), sites, format_func=names.get,
                               key=f"site_{mkey}_{ds.data_id}")
    site = data.site_of(ds, site_id)
    fcst = data.forecast(ds, site_id)
    weeks = planner.week_starts(fcst)
    defaults = planner.default_rules(ds.market, site)
    with st.sidebar:
        week = st.selectbox("Week", weeks, format_func=lambda w: f"w/c {w:%a %d %b %Y}", key=f"week_{mkey}_{ds.data_id}")
        with st.expander("Planning rules", expanded=False):
            rules = dict(defaults)
            if m.industry.code == "retail":
                rules["productivity"] = st.slider("Visitors one person serves per hour", 4.0, 20.0,
                                                  float(defaults["productivity"]), 0.5, key=f"prod_{mkey}")
            else:
                rules["sla_pct"] = float(st.slider("Service level target (% of tickets picked up in time)", 60, 95,
                                                   int(defaults["sla_pct"]), 5, key=f"sla_{mkey}_{site_id}"))
                rules["shrinkage"] = st.slider("Shrinkage (breaks, coaching, meetings) %", 0, 35,
                                               int(round(defaults["shrinkage"] * 100)), 5, key=f"shr_{mkey}") / 100
            rules["min_staff"] = st.slider("Minimum staff every open hour", 1, 5, int(defaults["min_staff"]),
                                           key=f"min_{mkey}")
            rules["labour_target_pct"] = float(st.slider(f"Labour budget (% of {m.industry.revenue_label.lower()})",
                                                         2.0, 90.0, float(defaults["labour_target_pct"]), 0.5,
                                                         key=f"lt_{mkey}"))
            use_flex = st.toggle("Allow agency / flex cover", True, key=f"flex_{mkey}",
                                 help=f"Agency staff at {m.region.fmt(m.flex_rate, 2)}/h, booked in 4-6 hour shifts, "
                                      "when your own team can't legally cover a peak.")
            lim = defaults["daily_limit"]
            st.caption(f"Daily limit {lim:g} paid hours ({planner.state_for(site) + ' preset' if m.region.code == 'india' else 'policy'}); "
                       f"weekly cap {m.region.weekly_cap:g}h; {m.region.min_rest:g}h rest between shifts.")
        st.caption("Rules at their defaults open a pre-solved rota instantly; any change re-solves live (about 4 s).")
    return {"ds": ds, "site": site, "site_id": site_id, "fcst": fcst, "week": week, "rules": rules,
            "use_flex": use_flex}


def load_plan(ctx: dict) -> dict:
    with st.spinner("Optimising the rota (mixed-integer programme, up to 4 seconds)…"):
        return data.plan(ctx["ds"], ctx["site_id"], ctx["week"], ctx["rules"], ctx["use_flex"])


def context_bar(p: dict) -> None:
    m = p["market"]
    res = p["opt"]["result"]
    badges([f"{m.region.label} · {m.region.law_name}", m.industry.label, p["site"].name,
            f"w/c {p['week_start']:%d %b %Y}", f"Rota: {res.method}"])


# ------------------------------------------------------------------ Overview

def overview(p: dict, fcst: dict) -> None:
    m, k = p["market"], p["opt"]["kpis"]
    fmt = m.region.fmt
    context_bar(p)
    if m.region.code == "uk":
        st.info("Looking for the **UK rota checker** (upload a Deputy / Planday rota, check Working Time and "
                "Employer NI)? It's in the **UK Rota Checker** tab.", icon=":material/fact_check:")
    impact_banner(p["impact"], m.region)
    c = st.columns(4)
    c[0].metric("Labour cost this week", fmt(k["labour_cost"]),
                f"{fmt(k['budget_variance'])} vs budget", delta_color="inverse")
    c[1].metric(f"Labour % of {m.industry.revenue_label.lower()}", f"{k['labour_pct']:.1f}%",
                f"target {p['rules']['labour_target_pct']:.1f}%", delta_color="off", delta_arrow="off")
    if m.industry.code == "gcc":
        c[2].metric("SLA attained", f"{k['sla_attained_pct']:.1f}%", f"target {p['rules']['sla_pct']:.0f}%",
                    delta_color="off", delta_arrow="off")
    else:
        c[2].metric("Shift fill rate", f"{k['coverage_pct']:.1f}%",
                    f"{k['understaffed_hours']:.0f} staff-hours short", delta_color="off", delta_arrow="off",
                    help=FILL_HELP)
    bt = fcst["backtest"]["daily_volume"]
    c[3].metric("Forecast error (WAPE)", f"{bt['wape']:.1f}%", f"bias {bt['bias']:+.1f}%", delta_color="off", delta_arrow="off")
    left, right = st.columns([3, 2])
    with left:
        st.markdown("**Labour cost vs budget by day** (optimised rota)")
        st.plotly_chart(charts.daily_cost_chart(p["opt"]["daily"], m.region), width="stretch", key="ov_daily")
    with right:
        res = p["opt"]["result"]
        st.markdown("**How this rota was built**")
        st.markdown(
            f"- {k['headcount']} people, {k['paid_hours']:.0f} paid hours for {k['required_hours']:.0f} required "
            f"staff-hours ({m.industry.unit} forecast → {'Erlang C' if m.industry.code == 'gcc' else 'staffing standard'}"
            " → hourly need).\n"
            f"- Optimiser: {solver_line(res)}\n"
            f"- Hard rules: at least {FILL_RATE_MIN:.0%} shift fill rate, floor team every hour, key-holder at open "
            f"and close, {m.region.weekly_cap:g}h weekly cap"
            f"{' (opt-out staff to ' + format(m.region.opt_out_cap, 'g') + 'h)' if m.region.opt_out_allowed else ''}, "
            f"{m.region.min_rest:g}h rest, shift lengths and availability.\n"
            + (f"- Agency / flex: {k['flex_hours']:.0f} h ({fmt(k['flex_cost'])}).\n" if k.get("flex_hours") else "")
            + (f"- {res.note}" if res.note else ""))
        st.markdown("**Downloads**")
        st.download_button("Rota (CSV)", data.rota_csv(p), file_name=f"rota_{p['site'].site_id}_{p['week_start']:%Y%m%d}.csv",
                           mime="text/csv", key="dl_rota_ov", icon=":material/table_view:", width="stretch")
        st.download_button("Executive Weekly Brief (HTML)", brief_html(p, fcst),
                           file_name=f"executive_brief_{p['site'].site_id}_{p['week_start']:%Y%m%d}.html",
                           mime="text/html", key="dl_brief_ov", icon=":material/description:", width="stretch")


def solver_line(res) -> str:
    """How the rota was solved. The MIP gap is measured on the controllable cost the model minimises
    (overtime, premiums, agency, cover penalties), not on the whole pay bill, so it reads larger than the
    money actually at stake: say so rather than show a bare percentage."""
    s = f"**{res.method}** in {res.solve_s:.1f} s"
    if res.gap is None:
        return s + "."
    if res.method == "MILP (optimal)":
        return s + f": proven within {max(100 * res.gap, 0):.1f}% of the lowest controllable cost."
    return (s + f": a legal rota, stopped at the time limit. Its {100 * res.gap:.0f}% solver gap is measured on "
            "controllable cost only (overtime, premiums, agency, cover penalties), not the total pay bill.")


def brief_html(p: dict, fcst: dict) -> bytes:
    summary = analyst.answer("cfo", p, fcst).text
    keep = [ln for ln in summary.splitlines() if ln.startswith("- ")]
    return exec_brief.build(p, fcst, "\n".join(keep),
                            generated=f"Generated by ShiftSense for week commencing {p['week_start']:%d %b %Y}.").encode("utf-8")


# ------------------------------------------------------------------ Forecast

def forecast_tab(p: dict, fcst: dict) -> None:
    m = p["market"]
    unit = m.industry.unit
    bt = fcst["backtest"]
    d, h = bt["daily_volume"], bt["hourly_volume"]
    st.markdown(f"#### {unit.capitalize()} forecast · {p['site'].name}")
    st.caption(f"Back-test: the last 4 weeks of actuals ({bt['start']:%d %b} – {bt['end']:%d %b %Y}) were hidden, "
               "forecast, and compared.")
    c = st.columns(4)
    c[0].metric("MAPE (daily)", f"{d['mape']:.1f}%")
    c[1].metric("WAPE (daily)", f"{d['wape']:.1f}%")
    c[2].metric("Forecast bias", f"{d['bias']:+.1f}%", "over-forecast" if d["bias"] > 0 else "under-forecast",
                delta_color="off", delta_arrow="off")
    c[3].metric("WAPE (hourly)", f"{h['wape']:.1f}%")
    st.info("**Why WAPE and bias matter more than MAPE for staffing.** MAPE averages percentage errors, so a quiet "
            "day that's 20% out counts as much as a peak day that's 20% out, though the peak day costs far more "
            "hours. WAPE weights every error by volume: it's the share of the week's staff-hours you'd plan wrong. "
            "Bias shows the direction: a forecast that is always a little high quietly over-staffs every week "
            "(cost); always low, it under-staffs (service). A small WAPE with near-zero bias is what a labour "
            "budget needs.", icon=":material/lightbulb:")
    st.plotly_chart(charts.forecast_chart(fcst["history"], fcst["forecast"], bt["daily"], fcst["events"],
                                          p["week_start"], unit), width="stretch", key="fc_chart")
    left, right = st.columns([3, 2])
    with left:
        st.markdown(f"**Planned week: forecast {unit} by hour**")
        st.plotly_chart(charts.hourly_heatmap(p["vol"], p["week"].mask, p["week"].h0, unit), width="stretch",
                        key="fc_heat")
    with right:
        st.markdown("**Event uplifts learned from history**")
        up = fcst["model"]["uplifts"]
        if up:
            st.dataframe(pd.DataFrame([{"Event": e, f"{unit.capitalize()} ×": round(v["volume"], 2),
                                        "Days seen": v["days_seen"]} for e, v in up.items()])
                         .sort_values(f"{unit.capitalize()} ×", ascending=False),
                         hide_index=True, width="stretch")
        else:
            st.caption("No events in the history.")
        ev = fcst["events"]
        nxt = ev[(ev["end_date"] >= fcst["start"]) & (ev["start_date"] <= fcst["start"] + pd.Timedelta(weeks=4))]
        if len(nxt):
            st.markdown("**Events in the planning horizon**")
            st.dataframe(nxt.assign(start=nxt["start_date"].dt.strftime("%d %b"), end=nxt["end_date"].dt.strftime("%d %b"))
                         [["event", "start", "end"]].rename(columns=str.capitalize), hide_index=True, width="stretch")


# ------------------------------------------------------------------ Rota

def rota_tab(p: dict) -> None:
    m = p["market"]
    res = p["opt"]["result"]
    impact_banner(p["impact"], m.region)
    badges([f"Method: {res.method}", f"Solve time {res.solve_s:.1f} s",
            f"Solver gap {100 * res.gap:.1f}% (controllable cost)" if res.gap is not None else "",
            f"{p['opt']['kpis']['flex_hours']:.0f} agency hours" if p["opt"]["kpis"].get("flex_hours") else ""])
    if res.note:
        st.caption(res.note)
    st.markdown("**Hour-by-hour cover: scheduled / required** (red = short, blue = over)")
    st.plotly_chart(charts.gap_heatmap(p["req"], p["opt"]["sched"], p["week"].mask, p["week"].h0), width="stretch",
                    key="rota_heat")
    open_days = [d for d in range(7) if p["week"].windows[d]]
    labels = {d: f"{p['week'].dates[d]:%a %d %b}" for d in open_days}
    day = st.segmented_control("Day", open_days, format_func=labels.get, default=open_days[0], key="rota_day")
    day = open_days[0] if day is None else day
    st.plotly_chart(charts.rota_timeline(p["opt"]["shifts"], res.flex, day, p["week"].windows[day]), width="stretch",
                    key="rota_tl")
    st.markdown("**The week at a glance**")
    st.dataframe(data.rota_grid(p), hide_index=True, width="stretch")
    st.download_button("Download rota (CSV)", data.rota_csv(p),
                       file_name=f"rota_{p['site'].site_id}_{p['week_start']:%Y%m%d}.csv", mime="text/csv",
                       key="dl_rota_tab", icon=":material/download:")
    with st.expander("Compare: the static copied-forward rota"):
        st.caption("Every person on a fixed early/late pattern at contract hours, ignoring the forecast; peak gaps "
                   "patched with overtime and call-ins without checking the rules. Scored by the same engine.")
        st.plotly_chart(charts.gap_heatmap(p["req"], p["base"]["sched"], p["week"].mask, p["week"].h0), width="stretch",
                        key="rota_heat_base")


# ------------------------------------------------------------------ KPIs

def kpi_tab(p: dict) -> None:
    m = p["market"]
    fmt = m.region.fmt
    o, b = p["opt"]["kpis"], p["base"]["kpis"]
    impact_banner(p["impact"], m.region)
    rows = [("Labour cost", fmt(b["labour_cost"]), fmt(o["labour_cost"])),
            ("Budget variance", fmt(b["budget_variance"]), fmt(o["budget_variance"])),
            (f"Labour % of {m.industry.revenue_label.lower()}", f"{b['labour_pct']:.1f}%", f"{o['labour_pct']:.1f}%"),
            ("Paid hours", f"{b['paid_hours']:.0f}", f"{o['paid_hours']:.0f}"),
            ("Overtime hours", f"{b['ot_hours']:.0f}", f"{o['ot_hours']:.0f}"),
            ("Overtime premium pay", fmt(b["premium_pay"]), fmt(o["premium_pay"])),
            ("Agency / flex cost", fmt(b.get("flex_cost", 0)), fmt(o.get("flex_cost", 0))),
            ("Shift fill rate (required staff-hours covered)", f"{b['coverage_pct']:.1f}%", f"{o['coverage_pct']:.1f}%"),
            ("Understaffed staff-hours", f"{b['understaffed_hours']:.0f}", f"{o['understaffed_hours']:.0f}"),
            ("…of which in peak hours", f"{b['understaffed_peak_hours']:.0f}", f"{o['understaffed_peak_hours']:.0f}"),
            ("Contract utilisation", f"{b['utilisation_pct']:.0f}%", f"{o['utilisation_pct']:.0f}%"),
            ("Most weekend shifts for one person", f"{b['weekend_max']}", f"{o['weekend_max']}"),
            ("Rule failures (compliance)", f"{b['violations']}", f"{o['violations']}")]
    if m.industry.code == "gcc":
        rows += [("SLA attained", f"{b['sla_attained_pct']:.1f}%", f"{o['sla_attained_pct']:.1f}%"),
                 ("Billable utilisation", f"{b['billable_util_pct']:.1f}%", f"{o['billable_util_pct']:.1f}%"),
                 ("Cost per ticket", fmt(b["cost_per_unit"], 2), fmt(o["cost_per_unit"], 2))]
    else:
        rows += [("Sales per paid hour", fmt(b["revenue_per_paid_hour"]), fmt(o["revenue_per_paid_hour"]))]
    left, right = st.columns([2, 3])
    with left:
        st.markdown("**Static rota vs optimised rota**")
        st.dataframe(pd.DataFrame(rows, columns=["KPI", "Static (copied forward)", "Optimised"]), hide_index=True,
                     width="stretch", height=38 * len(rows) + 40)
    with right:
        st.markdown("**Labour cost vs budget by day** (optimised)")
        st.plotly_chart(charts.daily_cost_chart(p["opt"]["daily"], m.region), width="stretch", key="kpi_daily")
    st.markdown("**Daily detail** (optimised rota)")
    daily = p["opt"]["daily"].copy()
    for c in ("Revenue", "Labour cost", "Budget", "Variance"):
        daily[c] = daily[c].map(lambda v: fmt(v))
    daily = daily.rename(columns={"Volume": m.industry.unit.capitalize(), "Revenue": m.industry.revenue_label})
    st.dataframe(daily, hide_index=True, width="stretch")


# ------------------------------------------------------------------ Compliance

def compliance_tab(p: dict) -> None:
    m = p["market"]
    reg = m.region
    st.markdown(f"#### Compliance Audit Card · {reg.law_name}")
    st.caption("Illustrative workforce compliance check — not legal advice.")
    which = st.segmented_control("Audit", ["Optimised rota", "Static rota"], default="Optimised rota", key="comp_which")
    ev = p["base"] if which == "Static rota" else p["opt"]
    pt = ev["people"]
    fails = int((~pt[RULES]).sum().sum())
    people_failing = int((~pt[RULES]).any(axis=1).sum())
    c = st.columns(3)
    c[0].metric("People audited", f"{len(pt)}")
    c[1].metric("People with a failure", f"{people_failing}")
    c[2].metric("Rule failures", f"{fails}")
    limits = {"Weekly hours cap": (f"{reg.weekly_cap:g}h" + (f" ({reg.opt_out_cap:g}h opted out)" if reg.opt_out_allowed else ""),
                                   reg.cap_basis),
              "Daily spread-over": (f"{reg.spread_over_cap:g}h first start to last finish", reg.spread_basis),
              "Rest between shifts": (f"{reg.min_rest:g}h", reg.rest_basis),
              "2× overtime trigger": ("no hours at 2×" if reg.code == "india" else "no hours above 48 (2× policy)",
                                      reg.double_basis),
              "Day off in 7": (f"{reg.min_days_off} day off", reg.day_off_basis)}
    summary = pd.DataFrame([{"Rule": r, "Limit": limits[r][0], "Static rota: failing": int((~p["base"]["people"][r]).sum()),
                             "Optimised: failing": int((~p["opt"]["people"][r]).sum()), "Basis": limits[r][1]}
                            for r in RULES])
    st.dataframe(summary, hide_index=True, width="stretch")
    st.markdown(f"**Per-employee pass / fail** ({which.lower()})")
    show = pt[["name", "role", "contract_type", "paid_hours", "cap_limit", "max_span", "min_rest", "double_hours"] + RULES].copy()
    show["min_rest"] = show["min_rest"].replace(np.inf, np.nan)
    for r in RULES:
        show[r] = np.where(show[r], "✅ pass", "❌ fail")
    show = show.rename(columns={"name": "Name", "role": "Role", "contract_type": "Contract", "paid_hours": "Paid h",
                                "cap_limit": "Cap h", "max_span": "Longest day h", "min_rest": "Shortest rest h",
                                "double_hours": "Hours at 2×"})
    show = show.sort_values(by=RULES, key=lambda s: s.str.startswith("✅"), kind="stable")
    st.dataframe(show, hide_index=True, width="stretch",
                 column_config={"Paid h": st.column_config.NumberColumn(format="%.1f"),
                                "Shortest rest h": st.column_config.NumberColumn(format="%.0f"),
                                "Hours at 2×": st.column_config.NumberColumn(format="%.1f")})
    if reg.code == "india":
        late = int(p["opt"]["people"]["late_shifts_women"].sum())
        if late:
            st.warning(f"{late} late shifts (ending after 19:00) are worked by women in the optimised rota. State Shops & "
                       "Establishments rules generally require written consent and safe transport for these.",
                       icon=":material/warning:")
    st.caption("Illustrative workforce compliance check — not legal advice. Limits are planning defaults; "
               "confirm with your employment adviser.")


# ------------------------------------------------------------------ What-If

def whatif_tab(p: dict) -> None:
    m = p["market"]
    fmt = m.region.fmt
    st.markdown("#### What-If: demand, absence and the flex rate")
    st.caption("The optimised rota stays as published; ShiftSense prices the cheapest legal way to fill the gap "
               "each scenario opens.")
    c = st.columns(3)
    uplift = c[0].slider("Demand uplift %", -20, 40, 10, 5, key="wi_uplift")
    absence = c[1].slider("Unplanned absence %", 0, 15, 5, 1, key="wi_abs")
    flex = c[2].slider(f"Temp / flex rate ({m.region.symbol}/h)", float(round(m.flex_rate * 0.4, 2)),
                       float(round(m.flex_rate * 2, 2)), float(m.flex_rate),
                       0.5 if m.region.code == "uk" else 10.0, key=f"wi_flex_{m.key}")
    sc = whatif.scenario(p, uplift, absence, flex)
    rec = whatif.recommendation(sc, m.region)
    (st.success if sc["gap_hours"] > 0 else st.info)(rec, icon=":material/insights:")
    t = st.columns(4)
    t[0].metric("Staff-hours to fill", f"{sc['gap_hours']:.0f}", f"{sc['absent_hours']:.0f} lost to absence",
                delta_color="off", delta_arrow="off")
    t[1].metric("Breakeven flex rate", f"{fmt(sc['breakeven_flex_rate'], 2)}/h" if sc["gap_hours"] > 0 else "—",
                help="Overtime cost of the gap ÷ the agency hours you'd have to book (4-hour minimum shifts).")
    t[2].metric("Week cost with best option", fmt(sc["scenario_cost"]), f"{fmt(sc['scenario_cost'] - sc['base_cost'])} vs plan",
                delta_color="inverse")
    t[3].metric("Legal overtime headroom", f"{sc['plain_capacity'] + sc['premium_capacity']:.0f} h",
                "inside weekly caps", delta_color="off", delta_arrow="off")
    if sc["gap_hours"] > 0:
        left, right = st.columns([3, 2])
        with left:
            st.plotly_chart(charts.option_bars(sc["options"], m.region, "Cost to fill the gap, by option"),
                            width="stretch", key="wi_bars")
        with right:
            st.dataframe(pd.DataFrame([
                ("Overtime at plain time", f"{sc['ot_plain_hours']:.0f} h"),
                (f"Overtime at {sc['ot_multiplier']:g}×", f"{sc['ot_premium_hours']:.0f} h"),
                ("Beyond legal weekly caps", f"{sc['ot_beyond_cap_hours']:.0f} h"),
                ("Agency hours to book (4h minimum)", f"{sc['flex_hours']:.0f} h"),
                ("Required staff-hours (scenario)", f"{sc['required_hours']:.0f}"),
                ("Spare cover (scenario)", f"{sc['surplus_hours']:.0f} h")], columns=["Detail", "Value"]),
                hide_index=True, width="stretch")
    st.caption(f"Overtime is priced at each person's rate: plain time up to "
               f"{'the 48-hour / daily limit' if m.region.code == 'india' else 'their contract or 37.5h'}, then "
               f"{m.region.ot_multiplier:g}× ({'statutory' if m.region.code == 'india' else 'company policy'}). "
               "Agency hours are booked in blocks of at least 4 hours.")


# ------------------------------------------------------------------ AI Analyst

def analyst_tab(p: dict, fcst: dict) -> None:
    m = p["market"]
    st.markdown("#### AI Analyst")
    key = cb.get_api_key()
    if key:
        st.markdown(f"<span class='ss-ai-badge'>Live Claude API mode · {cb.model_id()} "
                    f"(fallback {cb.fallback_model_id()})</span>", unsafe_allow_html=True)
    else:
        st.markdown("<span class='ss-ai-badge'>Offline analyst: answers computed from the live plan · "
                    "Live Claude API mode available via API key.</span>", unsafe_allow_html=True)
    st.caption("One click: the answer is built from the figures on the other tabs, and every figure it quotes is "
               "listed in the Data Trace.")
    qs = analyst.questions(m)
    cols = st.columns(2)
    for i, (qk, q) in enumerate(qs):
        if cols[i % 2].button(q, key=f"aq_{qk}", width="stretch"):
            st.session_state["analyst_q"] = qk
    qk = st.session_state.get("analyst_q")
    if not qk:
        st.info("Pick a question above.", icon=":material/touch_app:")
        return
    ans = analyst.answer(qk, p, fcst)
    st.markdown(f"##### {ans.question}")
    payload = cb.analyst_payload(ans.question, ans.trace, analyst.context(p))
    live_key = f"ai_live_{qk}_{cb.payload_hash(payload)[:16]}"
    if key and st.button("Ask Claude to answer from these figures (live)", key=f"ask_{qk}", type="primary",
                         icon=":material/auto_awesome:"):
        text, src, err = ai_panel.generate("analyst", payload, cb.analyst_answer, payload)
        if text:
            st.session_state[live_key] = text
        elif err:
            st.warning(err + " The offline answer is shown.", icon=":material/info:")
    live = st.session_state.get(live_key)
    if live:
        st.caption(ai_panel.LIVE_CAPTION)
        st.markdown(live)
        with st.expander("Offline answer (same figures)"):
            st.markdown(ans.text)
    else:
        st.markdown(ans.text)
    with st.expander("Data Trace (Exact Figures Used)", expanded=False):
        st.dataframe(ans.trace_df(), hide_index=True, width="stretch")
        st.caption(f"These {len(ans.trace)} figures are the only data sent to Claude in live mode "
                   f"(about {cb.approx_tokens(payload)} tokens).")
