"""Offline AI analyst, What-If and the Executive Weekly Brief."""

import re

import numpy as np
import pytest

from config.markets import MARKETS
from engine import analyst, exec_brief, whatif

MONEY = re.compile(r"-?[₹£][\d,]*\d(?:\.\d+)?(?: L| Cr)?")


@pytest.mark.parametrize("key", list(MARKETS))
@pytest.mark.parametrize("q", analyst.QUESTION_KEYS)
def test_every_amount_in_an_answer_is_in_its_data_trace(plans, key, q):
    p, fcst = plans[key]
    a = analyst.answer(q, p, fcst)
    assert a.text and a.question
    traced = " | ".join(r["Value"] for r in a.trace)
    for amount in MONEY.findall(a.text):
        assert amount.lstrip("-") in traced, f"{amount} in '{a.question}' is not in the Data Trace"
    for pct in re.findall(r"[+-]?\d+(?:\.\d+)?%", a.text):
        assert pct in traced or pct.lstrip("+") in traced, f"{pct} not traced"


def test_questions_follow_region_and_industry():
    assert analyst.questions(MARKETS["india-retail"])[2][1] == "Should we hire 2 part-timers or pay overtime for Diwali peak?"
    assert "Boxing Day" in analyst.questions(MARKETS["uk-retail"])[2][1]
    assert "year-end close" in analyst.questions(MARKETS["uk-gcc"])[2][1]


def test_compliance_answer_carries_the_disclaimer(plans):
    p, fcst = plans["india-gcc"]
    assert "not legal advice" in analyst.answer("compliance", p, fcst).text


def test_flex_booking_respects_minimum_block():
    g = np.zeros((7, 12))
    g[0, 2:4] = 1  # 2-hour gap
    g[1, 0:6] = 1
    g[1, 2:3] = 2
    assert whatif.flex_hours_to_book(g) == 4 + 6 + 4


@pytest.mark.parametrize("key", list(MARKETS))
def test_whatif_scenarios(plans, key):
    p = plans[key][0]
    m = p["market"]
    base = whatif.scenario(p, 0, 0, m.flex_rate)
    worse = whatif.scenario(p, 30, 10, m.flex_rate)
    assert worse["gap_hours"] > base["gap_hours"] and worse["scenario_cost"] >= base["scenario_cost"]
    assert worse["best"] in worse["options"]
    be = worse["breakeven_flex_rate"]
    at_be = whatif.scenario(p, 30, 10, be)
    assert at_be["flex_cost"] == pytest.approx(at_be["ot_cost"], rel=1e-6)  # the breakeven really is the breakeven
    cheap = whatif.scenario(p, 30, 10, be * 0.5)
    assert cheap["best"] != "Overtime (own staff)"
    assert whatif.recommendation(worse, m.region)


def test_peak_hire_vs_overtime_uses_learned_uplift(plans):
    p, fcst = plans["india-retail"]
    a = analyst.peak_analysis(p, fcst)
    assert a["event"] == "Diwali festive week" and a["uplift"] > 1.2 and a["extra_week"] > 0
    assert a["best"] in a["options"] and a["days"] == 7
    # Hours 2 part-timers can't take go to legal cover only: never more overtime than the weekly headroom.
    if a["hire_left"] > 0:
        assert a["hire_left_cover"] in ("overtime", "agency cover", "overtime and agency cover")
        assert a["hire_total"] <= (2 * a["hire_cost_each"] + a["remaining"] * max(a["pt_rate"], a["ot_rate"]) + 1)


@pytest.mark.parametrize("key", list(MARKETS))
def test_executive_brief_is_standalone_and_escaped(plans, key):
    p, fcst = plans[key]
    html = exec_brief.build(p, fcst, "- **Bold** <script>alert(1)</script>")
    assert html.startswith("<!DOCTYPE html>") and "<script" not in html.lower().replace("&lt;script", "")
    assert "&lt;script&gt;" in html and "<b>Bold</b>" in html
    assert exec_brief.DISCLAIMER in html and "http" not in html.split("<body>")[1].split("Built by")[0]
