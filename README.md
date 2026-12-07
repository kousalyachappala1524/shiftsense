# ShiftSense: Workforce Planning Copilot

**ShiftSense forecasts hourly demand, builds the lowest-cost rota that obeys the working-time rules, and shows the CFO what it saves against the rota most teams actually publish: last week's, copied forward and patched with overtime.**

Two regions (India ₹ · Labour Codes 2025, UK £ · Working Time Regulations 1998) × two industries (Fashion Retail · 3 stores, GCC / Shared Services · 3 pods with SLA, AHT, shift differentials and billable utilisation). Built for HR operations and workforce-management teams who still plan in spreadsheets.

![Overview: optimisation impact, KPIs and how the rota was built](docs/screenshots/1-overview.jpg)

> All demo businesses, people and figures are **synthetic**. No real company or employee data is used.
> Illustrative workforce compliance check — not legal advice.

---

## Open a view directly

The region and industry are in the sidebar and in the URL, so a link opens the right view:

| | Fashion Retail | GCC / Shared Services |
|---|---|---|
| **India** | `?mode=india&industry=retail` | `?mode=india&industry=gcc` |
| **UK** | `?mode=uk&industry=retail` | `?mode=uk&industry=gcc` |

`?mode=uk&tab=checker` opens the **UK Rota Checker** (upload a Deputy / Planday export, check Working Time, minimum wage and Employer NI).

## What it saves on the demo data

Optimised rota vs the static copied-forward rota, same week (w/c 7 Dec 2026), same staff, same rules:

| View | Site | Saved / week | Annualised | Overtime removed | Short peak hours | Rule failures | Shift fill rate |
|---|---|---|---|---|---|---|---|
| India · Retail | Hyderabad – Jubilee Hills | ₹12,152 (8.0%) | ₹6.32 L | 28 h | 0 → 0 | 22 → 0 | 99.2% → 100.0% |
| UK · Retail | London – Covent Garden | £1,423 (15.7%) | £73,996 | 54 h | 5 → 3 | 2 → 0 | 96.4% → 99.4% |
| India · GCC | Hyderabad – Finance Ops | ₹41,970 (7.6%) | ₹21.82 L | 32 h | 38 → 3 | 52 → 0 | 94.1% → 99.5% |
| UK · GCC | Glasgow – Finance Ops | £1,866 (13.6%) | £97,020 | 75 h | 12 → 3 | 0 → 0 | 97.0% → 99.4% |

Across all 48 demo site-weeks (4 views × 3 sites × 4 weeks) the average saving is 4.0–11.3% of weekly labour cost by view, 938 rule failures in the static rotas go to 0, and the **shift fill rate** (share of required staff-hours covered) is **95% or more in every site-week, 99%+ on average**, against as low as 80.9% for the static rotas. 95% is a hard rule in the optimiser, not a lucky outcome.

## The tabs

| Tab | What it shows |
|---|---|
| **Overview** | Optimisation Impact Banner (saved per week and ×52, overtime hours eliminated, understaffed peak reduction, compliance violations resolved, shift fill rate), KPIs, cost vs budget by day, downloads |
| **Forecast** | Hourly forecast with learned event uplifts (Diwali, Black Friday, year-end close…), a 4-week back-test with **MAPE, WAPE and bias %**, and a plain-English note on why WAPE and bias matter more than MAPE for staffing |
| **Rota** | Impact banner, scheduled vs required heatmap, a shift timeline per day (own staff and agency), the person × day grid, the static rota for comparison |
| **KPIs** | Static vs optimised side by side; daily cost, budget and labour % |
| **Compliance** | **Compliance Audit Card**: pass/fail per employee on 5 rules (weekly cap, daily spread-over, rest between shifts, 2× overtime trigger, day off in 7), for the optimised or the static rota |
| **What-If** | Demand uplift −20% to +40%, unplanned absence 0–15%, agency/flex rate: prices overtime vs flex vs a legal mix and shows the **OT vs flex breakeven rate** |
| **AI Analyst** | Four one-click questions (Saturday over budget? Hire 2 part-timers or pay overtime for the peak? Biggest compliance risks? Monday's CFO/HRD summary), answered from the live plan with a **Data Trace (Exact Figures Used)** table |
| **UK Rota Checker** (UK only) | The original UK mode: upload a rota export, Working Time breaches with fixes, true cost (NI, holiday accrual, overtime premium), quick wins, audit pack |

Downloads: **Rota (CSV)** including agency rows, **Executive Weekly Brief (HTML)**, a standalone page with KPI tiles, impact, daily table and compliance summary, and **Download Sample Template CSV** / staff template for uploading your own data.

| Rota | Compliance Audit Card |
|---|---|
| ![Rota](docs/screenshots/3-rota.jpg) | ![Compliance](docs/screenshots/5-compliance.jpg) |
| **What-If** | **AI Analyst with Data Trace** |
| ![What-If](docs/screenshots/4-what-if.jpg) | ![AI Analyst](docs/screenshots/9-ai-analyst.jpg) |
| **Forecast accuracy** | **UK Rota Checker** |
| ![Forecast](docs/screenshots/2-forecast.jpg) | ![UK checker](docs/screenshots/6-uk-overview.jpg) |

## How the rota is built

1. **Demand → requirement.** Retail: visitors forecast ÷ visitors one person serves per hour, never below the floor team. GCC: tickets forecast → **Erlang C** for the SLA target (e.g. 85% picked up in time) with AHT and shrinkage.
2. **Mixed-integer optimisation** (SciPy `milp`, HiGHS). One binary per person × day × shift template (start hour, 4–10 h, unpaid break) plus integer agency/flex shifts (4, 5 or 6 h, up to 2 per slot).
   - **Hard:** a **shift fill rate of at least 95%** (no more than 5% of the week's required staff-hours uncovered, counting own staff and agency), floor team every open hour, key-holder at open and close, weekly cap (UK 48 h, 55 h for opted-out staff; India 48 h), daily limit by state (India) or policy (UK), 11 h rest, one day off in 7, availability, one shift a day.
   - **Soft (priced):** demand above the floor team (3× the average rate per short staff-hour), overtime and its premium (UK policy 1.5×, India statutory 2×), GCC shift differentials (evening and weekend premiums), idle cover, keeping contracted staff near their hours, a second weekend day for the same person.
   - **Fallbacks:** if the hard rules can't all be met (say too few people and agency switched off), the fill-rate, floor and key-holder rules are softened ("MILP (relaxed)") and the page says so; if the solver fails, a greedy builder runs. The page never shows a traceback.
3. **Baseline.** The static rota: each person on a fixed early/late pattern at contract hours, ignoring the forecast, with gaps patched by overtime. Both rotas go through the same cost and compliance evaluation (`engine/evaluate.py`), so the banner compares like with like.

## Architecture

```mermaid
flowchart LR
    D[Demo data engine/synth.py<br/>or your CSVs] --> FC[engine/forecaster.py<br/>forecast + back-test]
    FC --> RQ[engine/staffing.py<br/>staffing standard / Erlang C]
    RQ --> PL[engine/planner.py]
    PC[(sample_data/<br/>precomputed_rotas.json)] -.->|SHA-256 of every<br/>solver input| PL
    PL --> OPT[engine/rota.py<br/>HiGHS MILP + agency,<br/>greedy fallback]
    PL --> BASE[static copied-forward rota]
    OPT & BASE --> EV[engine/evaluate.py<br/>cost, KPIs, 5-rule audit, impact]
    EV --> WI[engine/whatif.py]
    EV --> AN[engine/analyst.py<br/>4 answers + Data Trace]
    EV --> EB[engine/exec_brief.py<br/>HTML brief]
    AN -->|button click + API key only| CL[engine/claude_brief.py<br/>Sonnet 5.5 → Haiku 5.5]
    CFG[(config/markets.py<br/>uk_rates.py, india_rates.py)] -.-> RQ & OPT & EV
    subgraph UI [app.py + ui/: presentation only, cached]
    end
```

```
workforce-copilot/
├── app.py                  shell: region/industry switches (sidebar + URL), lazy tabs, footer
├── config/
│   ├── markets.py          the 4 views: regions, industries, sites, roles, rates, events
│   ├── uk_rates.py         versioned UK rates (NMW, NI, holiday accrual) with sources
│   └── india_rates.py      Labour Codes state presets
├── engine/                 all maths, no Streamlit
│   ├── synth.py            deterministic demo history + staff, CSV cleaning
│   ├── forecaster.py       hourly forecast, event uplifts, back-test (MAPE/WAPE/bias)
│   ├── staffing.py         requirement: staffing standard or Erlang C
│   ├── rota.py             MILP, greedy fallback, static baseline
│   ├── evaluate.py         cost, KPIs, compliance audit, impact vs baseline
│   ├── planner.py          forecast → requirement → rotas → impact; precomputed-rota cache
│   ├── whatif.py           overtime vs flex scenarios and breakeven
│   ├── analyst.py          offline AI Analyst answers + Data Trace
│   ├── exec_brief.py       standalone HTML brief
│   ├── claude_brief.py     Claude calls (model fallback, plain-English errors), UK brief
│   └── ingestion.py, wtr_rules.py, uk_cost.py, optimizer.py, audit.py, uk_demo.py   UK Rota Checker
├── ui/                     data.py (st.cache_data), planner_view.py, uk_view.py, ai_panel.py, charts.py, common.py
├── scripts/
│   ├── precompute_rotas.py solve the 48 demo site-weeks offline (25 s limit each)
│   └── keep_awake.py       wake the public demo and warm all four views
├── sample_data/            precomputed rotas, saved UK AI example, UK demo rota
└── tests/                  142 pytest tests
```

### Why the first screen is fast

The old version hung on a grey skeleton on Streamlit Cloud because everything was computed on page load. Now:

- **Lazy tabs** (`st.tabs(on_change="rerun")`): only the open tab runs.
- **`st.cache_data(show_spinner=False)`** on demo data, forecasts and plans, keyed by short strings (view, site, week, rules).
- **Precomputed rotas:** the 48 demo site-weeks are solved offline with a 25-second limit and stored, keyed by the SHA-256 of every input the solver sees. At default rules the rota loads from the file instantly; change a rule or upload data and it re-solves live with a 4-second limit. `tests/test_planner.py` fails if the stored rotas no longer match the code.
- **Claude is never touched on load:** the `anthropic` package is imported, and the client created, only when someone clicks a live-AI button.
- **Keep-awake:** `.github/workflows/keep-awake.yml` opens the public demo every 6 hours, wakes it if Community Cloud put it to sleep, then opens all four views so their caches are warm.

Measured on a Windows laptop (Python 3.13, Streamlit 1.67), to the impact banner:

| Situation | Time |
|---|---|
| A view someone already opened (cached) | 0.8 s |
| A new view, server already running (the normal case once keep-awake has run) | 1.2–2.0 s |
| Very first visitor after the server process starts (Python, pandas and Streamlit imports ~2 s) | 4.2 s |
| Live re-solve after changing a planning rule | about 4 s |

## Claude (optional)

The **AI Analyst works without any API key**: every answer is computed in Python from the live plan, and the Data Trace lists each figure it used and where it came from. With a key, a **Live Claude** button sends only those traced figures (about 300 tokens) and asks Claude to write the answer without calculating or inventing anything.

- Model: `claude-sonnet-5-5`, with the API's server-side fallback, then a retry on `claude-haiku-5-5` if the model is unavailable, overloaded or times out. Override with the `CLAUDE_MODEL` / `CLAUDE_FALLBACK_MODEL` secrets. (`claude-opus-5-5` also exists if you want the most capable model.)
- Any API problem becomes a plain-English message and the offline answer stays on screen.
- Cost controls: calls only on a button click, identical requests served from cache (SHA-256 of the payload), `AI_CALLS_PER_SESSION` per visitor (default 5). Also set a monthly spend limit in the Anthropic Console.
- Keys are read only from Streamlit secrets or the `ANTHROPIC_API_KEY` environment variable; never shown or logged.

## Run it locally

Requires **Python 3.11 or 3.12** (3.13 also works). From the project folder:

```bash
python -m venv .venv
```

Windows:

```bash
.venv\Scripts\activate
```

macOS / Linux:

```bash
source .venv/bin/activate
```

```bash
pip install -r requirements-dev.txt
```

```bash
streamlit run app.py
```

The app opens at http://localhost:8501.

### Tests and lint

```bash
pytest -q
```

```bash
python -m pyflakes app.py ui engine config tests scripts
```

The 142 tests cover the forecast back-test, Erlang C against a textbook value, every hard rule (including the 95% fill rate) on each view's demo rota, a 40% demand spike still filled to 95%+ with agency cover, that the optimised rota beats the baseline, that stored rotas match a fresh solve's inputs (with a key that is the same on Windows and Linux), that cached plans are rebuilt when the engine code changes, live re-solves and fallbacks, the compliance audit catching a bad rota, zero drift between the AI Analyst text and its Data Trace, the What-If breakeven, HTML brief escaping, all four views × every tab × every analyst button through Streamlit's AppTest, the Claude model fallback, and the UK checker (NI boundaries, minimum-wage bands, overnight and clock-change shifts, imports, optimiser fairness, audit pack).

### After changing the solver, rules or demo data

```bash
python scripts/precompute_rotas.py
```

Re-solves the 48 demo site-weeks (10–20 minutes) and rewrites `sample_data/precomputed_rotas.json`. If you change the MILP itself, bump `MODEL_VERSION` in `engine/planner.py` first so old entries are ignored. Without this the app still works; default views just solve live (about 4 s) instead of loading instantly.

### Use your own data

Open **Your data (CSV)** in the sidebar:
- **Demand CSV** (`site_id, site_name, timestamp, volume, revenue`; hourly): use **Download Sample Template CSV** for the exact format. Trading hours are inferred from the hours with volume.
- **Staff CSV** (optional; **Staff template CSV**): contract type and hours, max hours, hourly rate, key-holder, 48 h opt-out, day availability. Without it, a demo team sized for the industry is used.

Files are processed in memory for the session only.

## Deploy on Streamlit Community Cloud (free)

**Updating the existing app:** Community Cloud redeploys automatically whenever `main` changes on GitHub. Before pushing this version, check the app's Python version (the app's **⋮ → Settings**): the pinned pandas, NumPy and SciPy need **Python 3.11 or newer**. If it shows 3.10 or older, the build will fail: follow the new-app steps below, choosing 3.12, and reuse the same subdomain.

**New app:**

1. Push this folder to a GitHub repository (never `.venv/` or `.streamlit/secrets.toml`; `.gitignore` already excludes them).
2. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub, **Create app** → **Deploy a public app from GitHub**. Repository: yours; branch `main`; main file path `app.py`; app URL: e.g. `shiftsense-demo`.
3. Open **Advanced settings**:
   - **Python version: 3.12** (3.11 also works). It can only be chosen here, at deploy time. To change it later you must **delete the app and deploy it again** (you can reuse the same subdomain once it's deleted).
   - **Secrets** (optional; the app works without any):
     ```toml
     ANTHROPIC_API_KEY = "your-key"
     AI_CALLS_PER_SESSION = "5"
     # CLAUDE_MODEL = "claude-sonnet-5-5"
     # CLAUDE_FALLBACK_MODEL = "claude-haiku-5-5"
     # CONTACT_EMAIL = "you@example.com"   or   WAITLIST_URL = "https://your-form"
     ```
     You can also add or edit secrets later from **⋮ → Settings → Secrets** without redeploying.
4. **Deploy.** The first build takes 2–4 minutes (installing SciPy and pandas).
5. Before an interview or outreach, open each of the four links above in a private window and check the green impact banner appears.

`.github/workflows/keep-awake.yml` runs `scripts/keep_awake.py` every 6 hours (edit the URL in the workflow if your subdomain differs). GitHub pauses scheduled workflows after 60 days without a commit; re-enable it from the repository's **Actions** tab if that happens.

## Statutory sources (checked November 2026)

- UK Working Time Regulations 1998: [gov.uk/maximum-weekly-working-hours](https://www.gov.uk/maximum-weekly-working-hours), [gov.uk/rest-breaks-work](https://www.gov.uk/rest-breaks-work).
- National Minimum Wage / Living Wage: [gov.uk/national-minimum-wage-rates](https://www.gov.uk/national-minimum-wage-rates); April 2027 rates announced 28 Oct 2026.
- Employer NI 2026–27: [gov.uk rates and thresholds for employers](https://www.gov.uk/guidance/rates-and-thresholds-for-employers-2026-to-2027).
- India: Labour Codes in force 21 Nov 2025 (48 h week, overtime at 2× wages); OSH (Central) Rules notified 8 May 2026. Daily-hours presets by state come from published commentary and are editable. Check the current state notification.

## Limitations

- Decision support, not payroll or legal advice. Pension, tax and Employment Allowance are not modelled.
- The UK 48-hour limit is legally a 17-week average; one week is checked as an early warning.
- India's 10.5 h daily spread-over and 11 h rest gap are planning defaults; each state's Shops & Establishments Act sets its own limits. The UK spread-over cap (13 h) follows from the 11 h daily rest.
- A live re-solve stops at 4 seconds and shows the best legal rota found. On the hardest demo pod (Glasgow) that can cost 1–4% more than the 25-second offline solve; the app says when it stopped at the time limit.
- Erlang C assumes tickets arrive at random and nobody abandons; real queues with abandonment need slightly fewer staff.
- Demo data is synthetic and deterministic (fixed seeds), so the figures above are reproducible, not benchmarks.

## Built by

**Kousalya Chappala**, HR Operations & Workforce Planning (ex-REISS and TFG London) · [LinkedIn](https://www.linkedin.com/in/kousalya-chappala-836716263). Built with Python, pandas, SciPy (HiGHS), Plotly, Streamlit and the Claude API, with Claude Code as a coding partner.

---

### Portfolio blurb (copy-paste)

> **ShiftSense** is a live workforce-planning copilot I built in Python (SciPy MILP, Streamlit, Claude API) that forecasts hourly demand and builds the lowest-cost rota that obeys India's Labour Codes or the UK's Working Time Regulations, for fashion stores and GCC shared-services pods. On its synthetic demo data the optimised rota cuts weekly labour cost by 4–11% against the usual copied-forward rota (£1,423 a week, about £74,000 a year, for one London store), keeps a 95%+ shift fill rate (99%+ on average) and takes 938 rule failures across 48 site-weeks down to zero.
