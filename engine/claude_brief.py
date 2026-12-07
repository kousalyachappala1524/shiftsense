"""Claude writes words, Python does the maths.

Claude only ever receives a compact JSON payload of figures that were already computed
and tested in engine/ (target: under 1,500 tokens). It never sees raw rota files and is
told never to calculate or invent numbers. Every call is triggered by an explicit button,
cached by the SHA-256 of the payload (see ui/ai_panel.py), and has a template fallback.

The API key is read only from Streamlit secrets or the ANTHROPIC_API_KEY env var. The anthropic
package is imported only when a button is clicked, so the page never waits on it.

Models: claude-sonnet-5-5 (fast, strong at grounded writing) with the API's server-side fallback,
then one client-side retry on claude-haiku-5-5 if the primary model is unavailable to the key,
overloaded or times out. CLAUDE_MODEL / CLAUDE_FALLBACK_MODEL in secrets override both.
"""

from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache

import numpy as np
import pandas as pd

DEFAULT_MODEL = "claude-sonnet-5-5"
FALLBACK_MODEL = "claude-haiku-5-5"
TOKEN_BUDGET = 1500
TIMEOUT_S = 45.0


class AIError(Exception):
    """User-facing message for any failed Claude call."""


# ------------------------------------------------------------------ settings

def setting(name: str, default: str | None = None) -> str | None:
    """Streamlit secrets first, then environment variables. Never logged."""
    try:
        import streamlit as st

        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:  # no secrets file / not running under Streamlit
        pass
    return os.environ.get(name, default)


def get_api_key() -> str | None:
    return setting("ANTHROPIC_API_KEY") or None


def model_id() -> str:
    return setting("CLAUDE_MODEL", DEFAULT_MODEL) or DEFAULT_MODEL


def fallback_model_id() -> str:
    return setting("CLAUDE_FALLBACK_MODEL", FALLBACK_MODEL) or FALLBACK_MODEL


# ------------------------------------------------------------------ payload helpers

def _json_default(o):
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, pd.Timestamp):
        return o.isoformat()
    return str(o)


def canonical_json(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=_json_default, ensure_ascii=False)


def payload_hash(payload: dict) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


SAVED_EXAMPLES_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                   "sample_data", "saved_ai_examples.json")


@lru_cache(maxsize=1)
def _saved_examples() -> dict:
    try:
        with open(SAVED_EXAMPLES_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return {(e["kind"], e["payload_sha256"], e.get("question")): e["text"] for e in data.get("entries", [])}


def saved_example(kind: str, payload: dict, question: str | None = None) -> str | None:
    """A saved Claude-written example for exactly this payload (demo data), or None."""
    return _saved_examples().get((kind, payload_hash(payload), question))


def saved_questions(kind: str, payload: dict) -> list[str]:
    h = payload_hash(payload)
    return [q for (k, ph, q) in _saved_examples() if k == kind and ph == h and q]


def approx_tokens(payload: dict) -> int:
    """Conservative estimate: about 3.5 characters per token for compact JSON."""
    return int(len(canonical_json(payload)) / 3.5) + 1


def _r(x, nd=2):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return None
    return round(float(x), nd)


# ------------------------------------------------------------------ UK payload

def build_verified_payload(week_start, rates, totals: dict, sites: pd.DataFrame, flags: pd.DataFrame,
                           emp_week: pd.DataFrame, wins: dict, overtime_premium: float) -> dict:
    """Everything the UK brief may say, already computed. Nothing else is sent."""
    order = {"breach": 0, "warning": 1, "info": 2}
    f = flags.sort_values("severity", key=lambda c: c.map(order), kind="stable") if not flags.empty else flags
    issues = [{"who": r["employee_name"], "site": r["site"], "rule": r["rule"], "severity": r["severity"],
               "when": r["when"], "detail": r["detail"]} for _, r in f.head(10).iterrows()]
    nmw = [{"who": r["employee_name"], "paid_rate": _r(r["hourly_rate"]), "minimum": r["min_rate"],
            "band": r["min_rate_name"]} for _, r in emp_week[emp_week["nmw_breach"]].iterrows()]
    return {
        "currency": "GBP",
        "week_commencing": f"{pd.Timestamp(week_start):%d %b %Y}",
        "rate_table": rates.version,
        "overtime_premium_policy": overtime_premium,
        "totals": {k: (_r(v) if isinstance(v, float) else v) for k, v in totals.items()},
        "sites": [{"site": r["site"], "paid_hours": _r(r["paid_hours"], 1), "wage_bill": _r(r["gross_pay"]),
                   "employer_ni": _r(r["employer_ni"]), "loaded_cost": _r(r["loaded_cost"]),
                   "sales": _r(r["sales"]), "labour_cost_pct": _r(r["labour_cost_pct"])} for _, r in sites.iterrows()],
        "compliance": {
            "breaches": int((flags["severity"] == "breach").sum()) if not flags.empty else 0,
            "warnings": int((flags["severity"] == "warning").sum()) if not flags.empty else 0,
            "nmw_breaches": nmw,
            "issues": issues,
        },
        "fixes_before_publishing": [{"who": x["who"], "action": x["action"],
                                     "cost_change_week": x["cost_change_week"]} for x in wins["compliance_fixes"][:8]],
        "top_savings": [{"action": a["detail"], "saving_week": a["saving_week"], "ni_part": a["ni_saving_week"]}
                        for a in wins["cost_actions"][:3]],
        "total_saving_week": wins["weekly_saving"],
        "total_saving_month": wins["monthly_saving"],
    }


UK_SYSTEM = """You write the Weekly Operations & Compliance Brief for a UK retail operations director.
You receive a JSON payload of figures that were calculated and checked by deterministic software.

Hard rules:
- Use ONLY numbers that appear in the JSON, exactly as given. Never calculate, total, round differently,
  convert or estimate any figure. If a figure you'd like isn't in the JSON, leave it out.
- Never invent people, sites, shifts, laws or rates. Name people and shifts exactly as in the JSON.
- Money is GBP (£). Write plainly for a busy operations director; no preamble.

Format (Markdown, max ~350 words), exactly these sections:
#### Executive summary
(3 bullets)
#### Legal & Working Time breaches to fix before publishing the rota
(each breach: who, when, what, and the fix from fixes_before_publishing)
#### Employer NI & margin savings
(the top_savings actions with their £/week, then total_saving_week and total_saving_month)
#### Next week watch-outs
(2-3 bullets drawn only from the data)"""


def uk_brief(api_key: str, payload: dict, client=None) -> str:
    msg = ("Verified payload (JSON):\n<payload>\n" + canonical_json(payload) + "\n</payload>\n\n"
           "Write this week's brief.")
    return call_claude(api_key, UK_SYSTEM, [{"role": "user", "content": msg}], effort="medium", client=client)


def uk_fallback_brief(payload: dict) -> str:
    """Template brief used when no key is configured or the API is unavailable."""
    t, c = payload["totals"], payload["compliance"]

    def gbp(x):
        return "n/a" if x is None else f"£{x:,.2f}"

    def n(count, word, plural=None):
        return f"{count} {word if count == 1 else (plural or word + 's')}"

    lines = ["#### Executive summary",
             f"- Week commencing {payload['week_commencing']}: {t.get('headcount')} staff, "
             f"{t.get('paid_hours')} paid hours, loaded labour cost {gbp(t.get('loaded_cost'))}"
             + (f" ({t['labour_cost_pct']}% of sales)." if t.get("labour_cost_pct") is not None else "."),
             f"- {n(c['breaches'], 'Working Time breach', 'Working Time breaches')} and {n(c['warnings'], 'warning')} "
             "to clear before the rota is published"
             + (f", plus {n(len(c['nmw_breaches']), 'minimum wage breach', 'minimum wage breaches')}."
                if c["nmw_breaches"] else "."),
             f"- Quick wins worth {gbp(payload['total_saving_week'])} a week ({gbp(payload['total_saving_month'])} a month).",
             "", "#### Legal & Working Time breaches to fix before publishing the rota"]
    breaches = [i for i in c["issues"] if i["severity"] == "breach"]
    lines += [f"- **{i['who']}** ({i['site']}, {i['when']}): {i['rule']}. {i['detail']}." for i in breaches] or ["- None found."]
    lines += [f"- Minimum wage: **{n['who']}** is paid £{n['paid_rate']:.2f}; the {n['band']} is £{n['minimum']:.2f}."
              for n in c["nmw_breaches"]]
    if payload["fixes_before_publishing"]:
        lines += ["", "Fixes:"] + [f"{k}. {x['action']}" for k, x in enumerate(payload["fixes_before_publishing"], 1)]
    lines += ["", "#### Employer NI & margin savings"]
    lines += [f"- {a['action']} Saves {gbp(a['saving_week'])} a week (Employer NI part: {gbp(a['ni_part'])})."
              for a in payload["top_savings"]] or ["- No overtime shifts can move without breaking a rule this week."]
    lines += [f"- Total: {gbp(payload['total_saving_week'])} a week, {gbp(payload['total_saving_month'])} a month.",
              "", "#### Next week watch-outs",
              f"- Employer NI this week is {gbp(t.get('employer_ni'))}: keep extra hours with staff who have spare "
              "contracted hours before paying overtime.",
              f"- Day-one SSP exposure if every employee were off sick for a week: {gbp(t.get('ssp_exposure_one_week_all_staff'))}.",
              "", "_Template brief. Add an Anthropic API key for a brief written by Claude._"]
    return "\n".join(lines)


# ------------------------------------------------------------------ AI analyst (planner)

ANALYST_SYSTEM = """You are ShiftSense's workforce analyst for a {industry} business in {region}.
You answer one question for an operations, finance or HR leader, using a JSON payload of figures that
deterministic software already calculated (forecast, optimised rota, static baseline rota, compliance audit).

Hard rules:
- Use ONLY figures that appear in the JSON, exactly as written there (they are already formatted, e.g.
  "₹1.24 L" or "£1,234"). Never calculate, add up, convert or estimate a number. If you need a figure
  that is not in the JSON, say it is not in the data.
- Never invent people, sites, days, events, laws or rates.
- Compliance statements are an illustrative planning check, not legal advice.
- Lead with the answer, then the evidence, then 2-3 specific actions. Markdown, under 220 words,
  no preamble."""


def analyst_payload(question: str, trace: list[dict], context: dict) -> dict:
    """What Claude sees for one analyst question: the context line and the exact figures already used offline."""
    return {"question": question, "context": context,
            "figures": [{"figure": r["Figure"], "value": r["Value"]} for r in trace]}


def analyst_answer(api_key: str, payload: dict, client=None) -> str:
    system = ANALYST_SYSTEM.format(industry=payload["context"].get("industry", "retail"),
                                   region=payload["context"].get("region", "India"))
    msg = ("Verified figures (JSON):\n<payload>\n" + canonical_json(payload) + "\n</payload>\n\n"
           "Answer the question in the payload.")
    return call_claude(api_key, system, [{"role": "user", "content": msg}], effort="low", client=client)


# ------------------------------------------------------------------ API call

def _client(api_key: str):
    import anthropic

    return anthropic.Anthropic(api_key=api_key, max_retries=1, timeout=TIMEOUT_S)


def _text(resp) -> str:
    if resp.stop_reason == "refusal":
        raise AIError("Claude declined this request. Try rephrasing.")
    text = "\n".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
    if resp.stop_reason == "max_tokens":
        text += "\n\n_(Answer was cut short.)_"
    return text or "_No answer returned._"


def call_claude(api_key: str, system: str, messages: list[dict], effort: str = "medium", client=None,
                max_tokens: int = 4000) -> str:
    """One Messages API call. Returns Markdown, or raises AIError with a plain-English message.

    Primary: model_id() with the server-side fallback. If that model can't serve the request (not
    found / no access for this key, overloaded, 5xx, timeout or connection drop), retry once on
    fallback_model_id(). Every other failure becomes a plain-English AIError."""
    try:
        import anthropic
    except ImportError:  # pragma: no cover - the package is in requirements.txt
        raise AIError("The anthropic package is not installed, so the offline answer is shown.")

    try:
        client = client or _client(api_key)
    except Exception:  # noqa: BLE001 - a bad key format or proxy setting must never break the page
        raise AIError("Could not start the Claude client. Check the API key in your app secrets.")

    def primary():
        return client.beta.messages.create(
            model=model_id(), max_tokens=max_tokens,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # if the main model declines, the API retries on a fallback model
            output_config={"effort": effort}, system=system, messages=messages)

    def secondary():
        return client.beta.messages.create(
            model=fallback_model_id(), max_tokens=max_tokens,
            output_config={"effort": effort}, system=system, messages=messages)

    retryable = (anthropic.NotFoundError, anthropic.PermissionDeniedError, anthropic.InternalServerError,
                 anthropic.APITimeoutError, anthropic.APIConnectionError)
    try:
        try:
            resp = primary()
        except retryable as first:
            if isinstance(first, anthropic.PermissionDeniedError) and "model" not in str(first).lower():
                raise
            resp = secondary()
    except anthropic.APITimeoutError:
        raise AIError("Claude took too long to answer, so the offline answer is shown instead. Try again in a minute.")
    except anthropic.AuthenticationError:
        raise AIError("The Anthropic API key was rejected. Check the key in your app secrets.")
    except anthropic.PermissionDeniedError:
        raise AIError("This API key does not have access to the Claude models. Check your Anthropic Console settings.")
    except anthropic.NotFoundError:
        raise AIError(f"Neither '{model_id()}' nor '{fallback_model_id()}' is available to this key. "
                      "Set CLAUDE_MODEL in secrets to a model you can use.")
    except anthropic.RateLimitError:
        raise AIError("Rate limit reached. Wait a minute and try again.")
    except anthropic.BadRequestError as e:
        raise AIError(f"The request was rejected: {getattr(e, 'message', 'bad request')}")
    except anthropic.APIStatusError as e:
        raise AIError(f"Anthropic API error ({e.status_code}). Try again shortly.")
    except anthropic.APIConnectionError:
        raise AIError("Could not reach the Anthropic API. Check the internet connection.")
    except anthropic.AnthropicError:
        raise AIError("The Claude request failed, so the offline answer is shown instead.")
    except Exception:  # noqa: BLE001 - network stacks raise odd things; never show a traceback
        raise AIError("The Claude request failed unexpectedly, so the offline answer is shown instead.")
    return _text(resp)
