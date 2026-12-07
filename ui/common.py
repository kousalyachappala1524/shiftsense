"""Shared UI pieces: colours, CSS, header, badges, impact banner, footer."""

from __future__ import annotations

from urllib.parse import quote

import pandas as pd
import streamlit as st

from engine.claude_brief import setting
from engine.rota import FILL_RATE_MIN

FILL_HELP = (f"Share of the week's required staff-hours the rota covers, with own staff plus agency cover. "
             f"The optimiser never plans below {FILL_RATE_MIN:.0%}.")

APP = "ShiftSense"
TAGLINE = ("Forecast demand, build the cheapest legal rota, and show the CFO the savings: "
           "India Labour Codes and UK Working Time rules, for fashion retail stores and GCC / shared-services pods.")
LINKEDIN = "https://www.linkedin.com/in/kousalya-chappala-836716263"
INK, SLATE, LINE, COBALT, RED, AMBER, GREEN = "#111827", "#4B5563", "#E5E7EB", "#1D4ED8", "#B91C1C", "#B45309", "#059669"

CSS = f"""
<style>
  /* Clear Streamlit's fixed top toolbar (~3.75rem) so the page title isn't hidden under it. */
  .block-container {{padding-top: 4rem; max-width: 1280px;}}
  h1, h2, h3 {{color: {INK}; letter-spacing: -0.01em;}}
  [data-testid="stMetric"] {{border: 1px solid {LINE}; border-radius: 10px; padding: 12px 14px; background: #fff;}}
  [data-testid="stMetricLabel"] p {{color: {SLATE}; font-size: 0.82rem;}}
  [data-testid="stMetricValue"] {{font-size: 1.45rem; font-variant-numeric: tabular-nums;}}
  .ss-badge {{display:inline-block; padding:2px 10px; border:1px solid {LINE}; border-radius:999px;
             font-size:0.78rem; color:{SLATE}; margin:0 6px 6px 0; background:#fff;}}
  .ss-note {{color:{SLATE}; font-size:0.85rem;}}
  /* Prefixed with Streamlit's markdown container so these beat its default p styles. */
  [data-testid="stMarkdownContainer"] .ss-title {{font-size:1.9rem; font-weight:700; color:{INK}; margin:0;
                                                 line-height:1.2;}}
  .ss-tag {{color:{SLATE}; font-size:0.95rem; margin:2px 0 4px 0;}}
  .ss-by {{font-size:0.85rem; color:{SLATE};}}
  .ss-by a {{color:{COBALT}; text-decoration:none; font-weight:600;}}
  .ss-impact {{border:1px solid #A7F3D0; background:#ECFDF5; border-radius:12px; padding:14px 18px; margin:6px 0 14px 0;}}
  .ss-impact .h {{font-size:0.8rem; color:#047857; font-weight:700; text-transform:uppercase; letter-spacing:.05em;}}
  .ss-impact .row {{display:grid; grid-template-columns:repeat(auto-fit, minmax(135px, 1fr)); gap:10px 18px;
                   margin-top:6px;}}
  .ss-impact .k {{font-size:0.78rem; color:{SLATE};}}
  .ss-impact .v {{font-size:1.35rem; font-weight:700; color:{INK}; font-variant-numeric:tabular-nums;}}
  .ss-impact .s {{font-size:0.78rem; color:{SLATE};}}
  .ss-impact.neutral {{border-color:{LINE}; background:#F9FAFB;}}
  .ss-impact.neutral .h {{color:{SLATE};}}
  .ss-ai-badge {{display:inline-block; padding:2px 10px; border-radius:999px; font-size:0.75rem;
                background:#EFF6FF; color:{COBALT}; border:1px solid #BFDBFE;}}
  /* Phones: KPI tiles two per row instead of one long column. */
  @media (max-width: 640px) {{
    [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > [data-testid="stElementContainer"] > [data-testid="stMetric"]) {{
      flex-direction: row !important; flex-wrap: wrap !important; gap: 0.6rem !important;}}
    [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > [data-testid="stElementContainer"] > [data-testid="stMetric"]) > [data-testid="stColumn"] {{
      width: calc(50% - 0.3rem) !important; flex: 0 0 calc(50% - 0.3rem) !important; min-width: 0 !important;}}
    [data-testid="stMetric"] {{padding: 10px 12px;}}
    [data-testid="stMetricValue"] {{font-size: 1.2rem;}}
    [data-testid="stMarkdownContainer"] .ss-title {{font-size:1.5rem;}}
    .block-container {{padding-top: 3.5rem;}}
  }}
</style>"""


def setup_page() -> None:
    st.set_page_config(page_title=f"{APP} | Workforce Planning Copilot", page_icon="📅", layout="wide",
                       initial_sidebar_state="auto")  # open on desktop, collapsed on phones
    st.markdown(CSS, unsafe_allow_html=True)


def header() -> None:
    st.markdown(
        f"<p class='ss-title'>📅 {APP}</p><p class='ss-tag'>{TAGLINE}</p>"
        f"<p class='ss-by'>Built by Kousalya Chappala | Ex-REISS &amp; TFG London · "
        f"<a href='{LINKEDIN}' target='_blank' rel='noopener'>LinkedIn ↗</a></p>", unsafe_allow_html=True)
    with st.expander("⏱️ 60-Second Recruiter Walkthrough"):
        st.markdown(
            "ShiftSense forecasts hourly demand, builds the lowest-cost rota that obeys the working-time rules "
            "(a mixed-integer optimiser, not a rule of thumb), and prices it against the rota most teams actually "
            "publish: last week's, copied forward and patched with overtime.\n\n"
            "**Three things to click:**\n"
            "1. **Rota** tab: the green banner shows the money and overtime saved this week vs the copied-forward "
            "rota, then the hour-by-hour cover the optimiser built.\n"
            "2. **Compliance** tab: a pass/fail card for every employee (weekly cap, spread-over, rest gap, "
            "2× overtime trigger, day off). Switch to *Static rota* to see what the optimiser fixed.\n"
            "3. **AI Analyst** tab: click *Should we hire 2 part-timers or pay overtime…?* and open the "
            "*Data Trace* to see every figure the answer used.\n\n"
            "Switch **India ↔ UK** and **Fashion Retail ↔ GCC / Shared Services** in the sidebar (on a phone, tap › at the "
            "top left). Everything is synthetic demo data; upload your own CSVs from the sidebar.")


def badges(items: list[str]) -> None:
    st.markdown(" ".join(f"<span class='ss-badge'>{b}</span>" for b in items if b), unsafe_allow_html=True)


def csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8")


def impact_banner(imp: dict, region, extra: str = "") -> None:
    """Optimisation Impact Banner: optimised rota vs the static copied-forward rota, same week, same rules."""
    fmt = region.fmt
    saved = imp["saved_week"]
    cls = "ss-impact" if saved > 0 else "ss-impact neutral"
    tiles = [
        ("Labour cost saved / week", fmt(saved), f"{fmt(imp['cost_base'])} → {fmt(imp['cost_opt'])}"),
        ("Annualised (×52)", fmt(imp["saved_year"]), "at this week's run-rate"),
        ("Overtime hours eliminated", f"{imp['ot_hours_eliminated']:.0f} h",
         f"{imp['base_ot_hours']:.0f} h → {imp['opt_ot_hours']:.0f} h"),
        ("Understaffed peak hours", f"−{imp['peak_short_reduction_pct']:.0f}%" if imp["peak_short_base"] > 0 else "0 → 0",
         f"{imp['peak_short_base']:.0f} → {imp['peak_short_opt']:.0f} staff-hours"),
        ("Violations resolved", f"{imp['violations_resolved']}",
         f"{imp['violations_base']} → {imp['violations_opt']} rule failures"),
        ("Shift fill rate", f"{imp['coverage_opt']:.1f}%",
         f"{imp['coverage_base']:.1f}% → {imp['coverage_opt']:.1f}% · min {FILL_RATE_MIN:.0%}"),
    ]
    body = "".join(f"<div><div class='k'>{k}</div><div class='v'>{v}</div><div class='s'>{s}</div></div>"
                   for k, v, s in tiles)
    st.markdown(f"<div class='{cls}'><div class='h'>Optimisation impact · vs static copied-forward rota{extra}</div>"
                f"<div class='row'>{body}</div></div>", unsafe_allow_html=True)


def waitlist_url() -> str | None:
    """WAITLIST_URL (a form) or CONTACT_EMAIL (mailto) from secrets/env, so no address lives in the code."""
    if setting("WAITLIST_URL"):
        return setting("WAITLIST_URL")
    email = setting("CONTACT_EMAIL")
    if not email:
        return None
    return ("mailto:" + email + "?subject=" + quote("ShiftSense Multi-site Pro pilot") + "&body=" +
            quote("Hi, I'd like to join the ShiftSense pilot. Company / number of sites: "))


def footer(mode: str) -> None:
    st.divider()
    if mode == "uk":
        url = waitlist_url()
        if url:
            c1, c2 = st.columns([3, 1])
            c1.markdown("**Running several sites?** Multi-site Pro (planned, £79/month) adds saved rota uploads, "
                        "trend reports and Deputy / Planday sync. Join the pilot waitlist and help shape it.")
            c2.link_button("Join the Multi-site Pro waitlist", url, type="secondary", width="stretch")
    st.markdown(
        "<span class='ss-note'><b>Disclaimer:</b> Illustrative workforce compliance check — not legal advice. "
        "ShiftSense models published UK (GOV.UK, Working Time Regulations 1998) and India (Labour Codes, Ministry of "
        "Labour &amp; Employment) rules as planning defaults; confirm payroll and legal decisions with your payroll "
        "provider or employment adviser. Demo businesses and figures are synthetic. "
        "Built by Kousalya Chappala with Python, Streamlit, SciPy (HiGHS MILP) and the Claude API.</span>",
        unsafe_allow_html=True)
