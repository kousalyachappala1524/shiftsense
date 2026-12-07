# ShiftSense Engineering Rules (CLAUDE.md)

## Non-negotiable architecture rules
1. **Zero LLM maths.** Never ask the Claude API to calculate wages, Employer NI, holiday accrual, overtime,
   rest gaps or totals. All calculations live in deterministic Python modules under `engine/`, with the
   statutory numbers and the four demo views in `config/`, and are covered by `pytest`. Claude receives only
   compact JSON from `engine/claude_brief.py` (`build_verified_payload` for the UK brief, `analyst_payload`
   for the AI Analyst: exactly the figures in the answer's Data Trace) and is told never to calculate or
   invent figures. `tests/test_analyst.py` checks every figure in an offline answer appears in its trace.
2. **UI isolation.** `app.py` is only the shell (page setup, region/industry switches synced with the URL,
   lazy tabs, footer). Screens live in `ui/` and do presentation and state management only. Anything slow
   goes through `ui/data.py`, wrapped in `st.cache_data(show_spinner=False)` and keyed by short strings.
3. **Fast first screen.** Nothing heavy at import time or on page load: tabs are lazy
   (`st.tabs(on_change="rerun")`, only the open tab runs), `anthropic` is imported only inside the call,
   and the demo rotas come from `sample_data/precomputed_rotas.json`.
4. **Precomputed rotas.** Stored rotas are keyed by the SHA-256 of every solver input (`engine/planner.solve_key`)
   plus `MODEL_VERSION`. After changing `engine/rota.py`, bump `MODEL_VERSION`; after changing the solver,
   requirement, demo data or rule defaults, run `python scripts/precompute_rotas.py` (10-20 min) and commit the
   JSON. `tests/test_planner.py::test_stored_rotas_match_todays_inputs` fails until you do.
5. **API security and cost control.** Read `ANTHROPIC_API_KEY` only from `st.secrets` or `os.environ`
   (`engine/claude_brief.get_api_key`). Never log or display keys. Never call Claude on page load or widget
   change: only on an explicit button click, through `ui/ai_panel.generate`, which caches by the SHA-256 of
   the payload and enforces `AI_CALLS_PER_SESSION` (default 5). Models: `claude-sonnet-5-5` with
   `claude-haiku-5-5` fallback (`CLAUDE_MODEL` / `CLAUDE_FALLBACK_MODEL` secrets override).
6. **Time zones and overnight shifts.** All shift timestamps are timezone-aware (`Europe/London` for UK,
   `Asia/Kolkata` for India). If an end time is at or before its start time, the shift ends the next day.
   Durations and rest gaps are measured in real elapsed time. Always sort shifts per `employee_id` across ALL
   sites before checking rest gaps.
7. **Graceful errors.** Never show a raw traceback in Streamlit. Ingestion problems become
   `IngestionError` (whole file) or rows in the issues table (single rows); API problems become `AIError`;
   solver problems fall back to a relaxed MILP, then the greedy builder. All carry plain-English messages.
8. **Fairness.** The UK quick-win optimiser moves only overtime hours, never takes anyone below their
   contract, and never uses age, NI status or other protected characteristics to choose who gets hours
   (`tests/test_optimizer.py::test_age_is_never_used_to_choose_recipients`).
9. **Python 3.11 compatible.** Streamlit Community Cloud may run 3.11: no PEP 701 f-strings (no reused
   quotes or backslashes inside `{}`).
10. **Testing gate.** After any change to `engine/`, `config/` or `ui/`, run `pytest -q` and confirm 100% pass
    before finishing. Lint with `python -m pyflakes app.py ui engine config tests scripts` (zero warnings).

## Saved AI examples (free public demo)
`sample_data/saved_ai_examples.json` holds the Claude-written UK brief keyed by the SHA-256 of the UK demo
payload. If a change alters that payload, `tests/test_saved_examples.py` fails: rewrite the example from the
new payload (only figures present in it) and update the hash. Never present a saved example as live output.

## Updating statutory rates
- UK: add a new `UKRates` instance in `config/uk_rates.py` (minimum wage changes 1 April, NI/SSP 6 April),
  add it to `RATE_TABLES`, cite the GOV.UK source in the module docstring, and add boundary tests.
- India: edit `config/india_rates.py` presets; keep the `note` honest about how sure we are.
- Planner rules per region/industry (weekly cap, rest, overtime premium, differentials, flex rate) live in
  `config/markets.py`; re-run the precompute afterwards.

## Layout
- `config/` statutory constants and the four demo views · `engine/` all maths · `ui/` screens ·
  `scripts/` precompute and keep-awake · `sample_data/` precomputed rotas, saved UK example, UK demo rota
  (regenerate with `python -m engine.uk_demo`) · `tests/` pytest suite.
