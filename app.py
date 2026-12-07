"""ShiftSense: workforce planning copilot (Streamlit entry point).

This file is only the shell: page setup, header, region / industry switches (URL + sidebar), the lazy
tabs and the footer. All maths lives in engine/ (tested with pytest); all screens live in ui/.

URL parameters: ?mode=india|uk (region) and ?industry=retail|gcc, e.g. ?mode=uk&industry=gcc.
Tabs are lazy (st.tabs(on_change="rerun")): only the open tab runs, so the first screen paints fast.
"""

import streamlit as st

from ui import common, planner_view as pv, uk_view

common.setup_page()

MODES = {"india": "India", "uk": "UK"}
INDUSTRIES = {"retail": "Fashion Retail", "gcc": "GCC / Shared Services"}


def _param(name: str, options: dict, default: str) -> str:
    v = str(st.query_params.get(name, default)).lower()
    return v if v in options else default


with st.sidebar:
    st.markdown(f"### {common.APP}")
    mode = st.segmented_control("Region", list(MODES), format_func=MODES.get, key="mode",
                                default=_param("mode", MODES, "india")) or "india"
    industry = st.segmented_control("Industry", list(INDUSTRIES), format_func=INDUSTRIES.get, key="industry",
                                    default=_param("industry", INDUSTRIES, "retail")) or "retail"
for name, value in (("mode", mode), ("industry", industry)):
    if st.query_params.get(name) != value:
        st.query_params[name] = value

common.header()
ctx = pv.sidebar(f"{mode}-{industry}")
labels = ["Overview", "Forecast", "Rota", "KPIs", "Compliance", "What-If", "AI Analyst"]
if mode == "uk":
    labels.append("UK Rota Checker")
wanted = {"checker": "UK Rota Checker"}.get(str(st.query_params.get("tab", "")).lower())
tabs = st.tabs(labels, key=f"tab_{mode}", on_change="rerun", default=wanted if wanted in labels else None)
views = dict(zip(labels, tabs))

needs_plan = any(views[t].open for t in labels if t != "UK Rota Checker")
plan = pv.load_plan(ctx) if needs_plan else None
fcst = ctx["fcst"]
for label, tab in views.items():
    if not tab.open:
        continue
    with tab:
        if label == "Overview":
            pv.overview(plan, fcst)
        elif label == "Forecast":
            pv.forecast_tab(plan, fcst)
        elif label == "Rota":
            pv.rota_tab(plan)
        elif label == "KPIs":
            pv.kpi_tab(plan)
        elif label == "Compliance":
            pv.compliance_tab(plan)
        elif label == "What-If":
            pv.whatif_tab(plan)
        elif label == "AI Analyst":
            pv.analyst_tab(plan, fcst)
        else:
            uk_view.render()

common.footer(mode)
