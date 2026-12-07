"""Region and industry presets for the planner: India or UK, Fashion Retail or GCC / Shared Services.

Everything the planner needs to switch markets lives here: currency, sites, trading or service
windows, peaks and closures, pay rates, overtime bands and the working-time rules the optimiser
and the compliance audit enforce. All demo businesses are fictional.

Rule sources (planning defaults, not legal advice; every limit is shown in the app):
  UK  - Working Time Regulations 1998: 48-hour average week unless the worker opts out (reg. 4-5),
        11 consecutive hours' daily rest (reg. 10), 24 hours' weekly rest (reg. 11), 20-minute break
        after 6 hours (reg. 12). UK law sets no overtime premium: 1.5x / 2x are company policy.
        Sunday Trading Act 1994: large shops open at most 6 hours on Sunday, between 10:00 and 18:00.
  India - Labour Codes (in force 21 Nov 2025): 8-9 working hours a day by state, 48 a week, overtime
        only with consent and paid at twice the ordinary rate, a rest interval within the first
        5 hours, one day off in seven. Spread-over: 10.5 hours is the common Shops & Establishments
        limit (draft OSH rules allow up to 12). The 11-hour rest gap is adopted as good practice.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

HISTORY_START = pd.Timestamp("2025-09-29")  # Monday
HISTORY_END = pd.Timestamp("2026-12-06")  # Sunday: last day of actuals
HORIZON_WEEKS = 4  # planning weeks start Monday 7 Dec 2026
DAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


@dataclass(frozen=True)
class Region:
    code: str
    label: str
    currency: str
    symbol: str
    timezone: str
    law_name: str
    weekly_cap: float  # paid hours a week the optimiser never exceeds (unless opted out, UK)
    opt_out_allowed: bool
    opt_out_cap: float  # planning cap for staff who signed the 48-hour opt-out (UK)
    spread_over_cap: float  # first start to last finish in a day
    min_rest: float  # hours between finishing one day and starting the next
    daily_limit: float  # paid hours a day above which double time is triggered
    break_after: float  # shifts longer than this include an unpaid break
    break_hours: float
    ot_threshold: float  # weekly paid hours above which the overtime premium applies
    ot_multiplier: float  # premium for hours between ot_threshold and the 48-hour mark
    double_time_after: float  # weekly paid hours above which double time applies
    min_days_off: int
    cap_basis: str
    spread_basis: str
    rest_basis: str
    double_basis: str
    day_off_basis: str
    break_basis: str
    sunday_note: str = ""

    def fmt(self, x: float, decimals: int = 0) -> str:
        return money(x, self, decimals)


INDIA = Region(
    code="india", label="India", currency="INR", symbol="₹", timezone="Asia/Kolkata",
    law_name="India Labour Codes (2025)",
    weekly_cap=48, opt_out_allowed=False, opt_out_cap=48, spread_over_cap=10.5, min_rest=11,
    daily_limit=9, break_after=5, break_hours=1.0, ot_threshold=48, ot_multiplier=2.0, double_time_after=48,
    min_days_off=1,
    cap_basis="48 working hours a week (OSH Code)",
    spread_basis="10.5h spread-over (common Shops & Establishments limit)",
    rest_basis="11h between shifts (good practice; WTR standard)",
    double_basis="Statutory: work beyond the daily limit or 48h a week is overtime at 2× wages",
    day_off_basis="One day off in seven",
    break_basis="1-hour rest interval within the first 5 hours",
)

UK = Region(
    code="uk", label="UK", currency="GBP", symbol="£", timezone="Europe/London",
    law_name="Working Time Regulations 1998",
    weekly_cap=48, opt_out_allowed=True, opt_out_cap=55, spread_over_cap=13, min_rest=11,
    daily_limit=12, break_after=6, break_hours=0.5, ot_threshold=37.5, ot_multiplier=1.5, double_time_after=48,
    min_days_off=1,
    cap_basis="48h a week unless the 48-hour opt-out is signed (reg. 4)",
    spread_basis="13h spread-over (implied by 11h daily rest, reg. 10)",
    rest_basis="11 consecutive hours' daily rest (reg. 10)",
    double_basis="Company policy: hours above 48 a week (opted-out staff) at 2×; UK law sets no premium",
    day_off_basis="24h uninterrupted weekly rest (reg. 11)",
    break_basis="20-minute break after 6 hours (30 minutes unpaid used)",
    sunday_note="Large shops open 6 hours on Sunday (Sunday Trading Act 1994).",
)

REGIONS = {"india": INDIA, "uk": UK}


@dataclass(frozen=True)
class Industry:
    code: str
    label: str
    short: str
    unit: str  # what the volume column counts
    unit_short: str
    site_word: str
    revenue_label: str
    peak_hire_word: str  # "part-timers" / "temp contractors"


RETAIL = Industry("retail", "Fashion Retail", "Retail", "visitors", "visitors", "store", "Sales",
                  "part-timers")
GCC = Industry("gcc", "GCC / Shared Services Ops", "GCC Ops", "tickets", "tickets", "pod", "Billable value",
               "temp contractors")
INDUSTRIES = {"retail": RETAIL, "gcc": GCC}


@dataclass(frozen=True)
class Site:
    site_id: str
    name: str
    city: str
    windows: tuple  # 7 x (open, close) hours or None when closed that weekday
    base: float  # mean volume per open hour on a normal Monday-Friday
    conv: float = 0.0  # retail: share of visitors who buy
    atv: float = 0.0  # retail: average basket
    aht_min: float = 0.0  # GCC: average handle time per ticket, minutes
    sla_pct: float = 0.0  # GCC: target share picked up within sla_minutes
    sla_minutes: float = 0.0
    bill_rate: float = 0.0  # GCC: internal chargeback per productive hour
    team: tuple = ()  # (role, contract_type, count)
    sensitivity: dict = field(default_factory=dict)  # GCC: event name -> volume factor


@dataclass(frozen=True)
class Role:
    rate: float  # hourly cost
    lead: bool  # key-holder (retail) or shift lead (GCC) who can open and close


@dataclass(frozen=True)
class Market:
    region: Region
    industry: Industry
    brand: str
    sites: tuple
    roles: dict
    contracts: dict  # contract type -> (contract hours, max hours, shift spans allowed)
    events: tuple  # (name, start, end, volume, conversion, basket)
    closures: tuple  # dates every site is closed
    differentials: tuple  # (weekdays, start_hour, end_hour, premium) paid on top of the hourly rate
    flex_rate: float  # temp / agency cost per hour
    hire_cost: float  # one-off recruitment + training per new hire
    labour_target_pct: float  # labour budget as % of sales (retail) or billable value (GCC)
    peak_event: str  # the peak the "hire or overtime" question is about
    peak_label: str
    min_staff: int  # floor team per open hour
    productivity: float = 0.0  # retail: visitors per staff-hour
    shrinkage: float = 0.0  # GCC: share of scheduled time not available for tickets

    @property
    def key(self) -> str:
        return f"{self.region.code}-{self.industry.code}"


def money(x: float, region: Region, decimals: int = 0) -> str:
    """₹ in Indian style (L = lakh, Cr = crore) or £ with thousands separators."""
    x = float(x)
    sign = "-" if x < 0 else ""
    a = abs(x)
    if region.code == "uk":
        return f"{sign}£{a:,.{decimals}f}"
    if a >= 1e7:
        return f"{sign}₹{a / 1e7:.2f} Cr"
    if a >= 1e5:
        return f"{sign}₹{a / 1e5:.2f} L"
    digits = f"{a:.{decimals}f}"
    whole, _, frac = digits.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return f"{sign}₹{whole}" + (f".{frac}" if frac else "")


def _weekly(o: int, c: int, sat="same", sun="same") -> tuple:
    """Mon-Fri open o-c; Saturday / Sunday the same unless given ((open, close) or None = closed)."""
    return tuple([(o, c)] * 5 + [(o, c) if sat == "same" else sat, (o, c) if sun == "same" else sun])


def _monthly(name: str, first_day: int, last_day: int, start="2025-09-01", end="2027-01-31", wrap=False):
    """One event per month: days first_day..last_day, or (wrap) last N days of the month to day last_day of the next."""
    out = []
    for m in pd.date_range(start, end, freq="MS"):
        if wrap:
            s = m + pd.offsets.MonthEnd(0) - pd.Timedelta(days=first_day - 1)
            e = m + pd.offsets.MonthBegin(1) + pd.Timedelta(days=last_day - 1)
        else:
            s, e = m + pd.Timedelta(days=first_day - 1), m + pd.Timedelta(days=last_day - 1)
        out.append((name, f"{s:%Y-%m-%d}", f"{e:%Y-%m-%d}", 1.0, 1.0, 1.0))
    return out


def _payday_weekends():
    out = []
    for m in pd.date_range("2025-09-01", "2027-01-31", freq="MS"):
        last = m + pd.offsets.MonthEnd(0)
        fri = last - pd.Timedelta(days=(last.day_of_week - 4) % 7)
        out.append(("Payday weekend", f"{fri:%Y-%m-%d}", f"{fri + pd.Timedelta(days=2):%Y-%m-%d}", 1.08, 1.03, 1.02))
    return out


# ------------------------------------------------------------------ India · Fashion Retail

_IN_RETAIL_ROLES = {
    "Store Manager": Role(520, True), "Assistant Manager": Role(380, True), "Shift Lead": Role(265, True),
    "Senior Stylist": Role(230, False), "Stylist": Role(180, False), "Cashier": Role(170, False),
    "Visual Merchandiser": Role(210, False), "Stockroom Associate": Role(155, False),
    "Weekend Stylist": Role(165, False),
}
_IN_RETAIL_TEAM = (("Store Manager", "FT", 1), ("Assistant Manager", "FT", 1), ("Shift Lead", "FT", 2),
                   ("Senior Stylist", "FT", 2), ("Stylist", "FT", 3), ("Cashier", "FT", 1),
                   ("Weekend Stylist", "PT", 4))

INDIA_RETAIL = Market(
    region=INDIA, industry=RETAIL, brand="Loom & Lane",
    sites=(
        Site("HYD01", "Hyderabad – Jubilee Hills", "Hyderabad", _weekly(10, 22), 47, 0.16, 1900, team=_IN_RETAIL_TEAM),
        Site("BLR01", "Bengaluru – Indiranagar", "Bengaluru", _weekly(10, 22), 54, 0.15, 2000,
             team=_IN_RETAIL_TEAM[:5] + (("Stylist", "FT", 4),) + _IN_RETAIL_TEAM[6:]),
        Site("MUM01", "Mumbai – Bandra West", "Mumbai", _weekly(11, 23), 60, 0.16, 2100,
             team=_IN_RETAIL_TEAM[:4] + (("Senior Stylist", "FT", 2), ("Stylist", "FT", 4), ("Cashier", "FT", 2),
                                         ("Weekend Stylist", "PT", 5))),
    ),
    roles=_IN_RETAIL_ROLES,
    contracts={"FT": (48, 48, (9, 10)), "PT": (24, 36, (4, 5))},
    events=(
        ("Diwali festive week", "2025-10-14", "2025-10-21", 1.45, 1.05, 1.25),
        ("Black Friday weekend", "2025-11-28", "2025-11-30", 1.30, 1.15, 0.92),
        ("Winter end-of-season sale", "2025-12-19", "2026-01-11", 1.30, 1.20, 0.80),
        ("Republic Day sale", "2026-01-23", "2026-01-26", 1.20, 1.10, 0.90),
        ("Summer end-of-season sale", "2026-06-19", "2026-07-12", 1.30, 1.20, 0.80),
        ("Independence Day sale", "2026-08-14", "2026-08-16", 1.20, 1.10, 0.90),
        ("Diwali festive week", "2026-11-02", "2026-11-08", 1.45, 1.05, 1.25),
        ("Black Friday weekend", "2026-11-27", "2026-11-29", 1.30, 1.15, 0.92),
        ("Winter end-of-season sale", "2026-12-18", "2027-01-10", 1.30, 1.20, 0.80),
    ) + tuple((n, s, e, 1.10, 1.05, 1.0) for n, s, e, *_ in _monthly("Salary-day boost", 1, 3)),
    closures=(),
    differentials=(),
    flex_rate=240, hire_cost=7500, labour_target_pct=8.5,
    peak_event="Diwali festive week", peak_label="Diwali",
    min_staff=3, productivity=10.0,
)

# ------------------------------------------------------------------ UK · Fashion Retail

_UK_RETAIL_ROLES = {
    "Store Manager": Role(21.50, True), "Assistant Manager": Role(16.80, True), "Supervisor": Role(14.30, True),
    "Senior Sales Advisor": Role(13.40, False), "Sales Advisor": Role(12.71, False),
    "Stock Associate": Role(12.71, False), "Weekend Sales Advisor": Role(12.71, False),
}
_UK_RETAIL_TEAM = (("Store Manager", "FT", 1), ("Assistant Manager", "FT", 1), ("Supervisor", "FT", 2),
                   ("Senior Sales Advisor", "FT", 2), ("Sales Advisor", "FT", 3), ("Stock Associate", "FT", 1),
                   ("Weekend Sales Advisor", "PT", 5))

UK_RETAIL = Market(
    region=UK, industry=RETAIL, brand="Loom & Lane UK",
    sites=(
        Site("LDN01", "London – Covent Garden", "London", _weekly(9, 21, sun=(12, 18)), 66, 0.17, 62.0,
             team=_UK_RETAIL_TEAM[:4] + (("Sales Advisor", "FT", 4),) + _UK_RETAIL_TEAM[5:6] +
             (("Weekend Sales Advisor", "PT", 7),)),
        Site("LDN02", "London – Shoreditch", "London", _weekly(10, 20, sun=(11, 17)), 58, 0.18, 55.0, team=_UK_RETAIL_TEAM),
        Site("CRO01", "Croydon – Whitgift", "Croydon", _weekly(9, 19, sun=(11, 17)), 52, 0.19, 46.0,
             team=_UK_RETAIL_TEAM[:4] + (("Sales Advisor", "FT", 2),) + _UK_RETAIL_TEAM[5:]),
    ),
    roles=_UK_RETAIL_ROLES,
    contracts={"FT": (37.5, 48, (8, 9)), "PT": (16, 30, (4, 5, 6))},
    events=(
        ("Black Friday weekend", "2025-11-28", "2025-11-30", 1.45, 1.10, 0.90),
        ("Christmas peak", "2025-12-13", "2025-12-24", 1.30, 1.10, 1.15),
        ("Boxing Day sales", "2025-12-26", "2025-12-31", 1.50, 1.15, 0.80),
        ("January sales", "2026-01-01", "2026-01-11", 1.20, 1.10, 0.85),
        ("Easter weekend", "2026-04-03", "2026-04-06", 1.15, 1.05, 1.0),
        ("Bank holiday weekend", "2026-05-02", "2026-05-04", 1.10, 1.0, 1.0),
        ("Bank holiday weekend", "2026-05-23", "2026-05-25", 1.10, 1.0, 1.0),
        ("Summer sale", "2026-06-26", "2026-07-12", 1.20, 1.15, 0.85),
        ("Bank holiday weekend", "2026-08-29", "2026-08-31", 1.10, 1.0, 1.0),
        ("Black Friday weekend", "2026-11-27", "2026-11-29", 1.45, 1.10, 0.90),
        ("Christmas peak", "2026-12-12", "2026-12-24", 1.30, 1.10, 1.15),
        ("Boxing Day sales", "2026-12-26", "2026-12-31", 1.50, 1.15, 0.80),
        ("January sales", "2027-01-01", "2027-01-10", 1.20, 1.10, 0.85),
    ) + tuple(_payday_weekends()),
    closures=("2025-12-25", "2026-04-05", "2026-12-25"),
    differentials=(),
    flex_rate=19.50, hire_cost=650, labour_target_pct=13.0,
    peak_event="Boxing Day sales", peak_label="Boxing Day",
    min_staff=3, productivity=12.0,
)

# ------------------------------------------------------------------ GCC / Shared Services (both regions)

_GCC_EVENTS = (
    ("Year-end close", "2025-12-29", "2026-01-09", 1.0, 1.0, 1.0),
    ("Year-end close", "2026-12-28", "2027-01-08", 1.0, 1.0, 1.0),
    ("Black Friday weekend", "2025-11-28", "2025-12-01", 1.0, 1.0, 1.0),
    ("Black Friday weekend", "2026-11-27", "2026-11-30", 1.0, 1.0, 1.0),
    ("Christmas peak", "2025-12-15", "2025-12-24", 1.0, 1.0, 1.0),
    ("Christmas peak", "2026-12-14", "2026-12-24", 1.0, 1.0, 1.0),
    ("Boxing Day sales", "2025-12-26", "2025-12-31", 1.0, 1.0, 1.0),
    ("Boxing Day sales", "2026-12-26", "2026-12-31", 1.0, 1.0, 1.0),
) + tuple(_monthly("Month-end close", 3, 3, wrap=True)) + tuple(_monthly("Payroll cutover", 20, 25))

_FIN = {"Year-end close": 1.55, "Month-end close": 1.35}
_HR = {"Year-end close": 1.20, "Payroll cutover": 1.40}
_CX = {"Black Friday weekend": 1.60, "Christmas peak": 1.35, "Boxing Day sales": 1.45}

_IN_GCC_ROLES = {"Team Lead": Role(760, True), "Senior Analyst": Role(520, False), "Analyst": Role(385, False),
                 "Associate (part-time)": Role(330, False)}
_UK_GCC_ROLES = {"Team Leader": Role(21.00, True), "Senior Analyst": Role(17.40, False), "Analyst": Role(14.20, False),
                 "Advisor (part-time)": Role(13.10, False)}

INDIA_GCC = Market(
    region=INDIA, industry=GCC, brand="Loom & Lane Global Capability Centre",
    sites=(
        Site("HYD-FIN", "Hyderabad – Finance Ops (P2P & R2R)", "Hyderabad", _weekly(7, 23, sat=(9, 18), sun=None), 30,
             aht_min=14, sla_pct=85, sla_minutes=60, bill_rate=1500,
             team=(("Team Lead", "FT", 4), ("Senior Analyst", "FT", 5), ("Analyst", "FT", 13)), sensitivity=_FIN),
        Site("BLR-HR", "Bengaluru – HR Ops & Payroll", "Bengaluru", _weekly(8, 22, sat=(9, 15), sun=None), 28,
             aht_min=11, sla_pct=80, sla_minutes=30, bill_rate=1400,
             team=(("Team Lead", "FT", 4), ("Senior Analyst", "FT", 4), ("Analyst", "FT", 8)), sensitivity=_HR),
        Site("CHN-CX", "Chennai – Customer Care", "Chennai", _weekly(8, 23, sat=(8, 23), sun=(10, 19)), 62,
             aht_min=8, sla_pct=80, sla_minutes=5, bill_rate=1200,
             team=(("Team Lead", "FT", 5), ("Senior Analyst", "FT", 5), ("Analyst", "FT", 18),
                   ("Associate (part-time)", "PT", 6)), sensitivity=_CX),
    ),
    roles=_IN_GCC_ROLES,
    contracts={"FT": (45, 48, (9, 10)), "PT": (24, 36, (4, 5))},
    events=_GCC_EVENTS,
    closures=("2025-10-02", "2025-10-21", "2025-12-25", "2026-01-26", "2026-10-02", "2026-11-09", "2026-12-25"),
    differentials=(((0, 1, 2, 3, 4, 5, 6), 20, 24, 0.15), ((5, 6), 0, 24, 0.10)),
    flex_rate=620, hire_cost=9000, labour_target_pct=50.0,
    peak_event="Year-end close", peak_label="year-end close",
    min_staff=2, shrinkage=0.15,
)

UK_GCC = Market(
    region=UK, industry=GCC, brand="Loom & Lane Shared Services",
    sites=(
        Site("GLA-FIN", "Glasgow – Finance Ops", "Glasgow", _weekly(8, 20, sat=(9, 14), sun=None), 26,
             aht_min=14, sla_pct=85, sla_minutes=60, bill_rate=38.0,
             team=(("Team Leader", "FT", 4), ("Senior Analyst", "FT", 4), ("Analyst", "FT", 11)), sensitivity=_FIN),
        Site("LDS-HR", "Leeds – HR & Payroll", "Leeds", _weekly(8, 18, sat=None, sun=None), 25,
             aht_min=11, sla_pct=80, sla_minutes=30, bill_rate=36.0,
             team=(("Team Leader", "FT", 3), ("Senior Analyst", "FT", 3), ("Analyst", "FT", 7)), sensitivity=_HR),
        Site("BFS-CX", "Belfast – Customer Care", "Belfast", _weekly(8, 20, sat=(9, 17), sun=(10, 16)), 55,
             aht_min=8, sla_pct=80, sla_minutes=5, bill_rate=32.0,
             team=(("Team Leader", "FT", 5), ("Senior Analyst", "FT", 4), ("Analyst", "FT", 13),
                   ("Advisor (part-time)", "PT", 6)), sensitivity=_CX),
    ),
    roles=_UK_GCC_ROLES,
    contracts={"FT": (37.5, 48, (8, 9)), "PT": (20, 30, (4, 5, 6))},
    events=_GCC_EVENTS,
    closures=("2025-12-25", "2025-12-26", "2026-01-01", "2026-04-03", "2026-04-06", "2026-05-04", "2026-05-25",
              "2026-08-31", "2026-12-25", "2026-12-28", "2027-01-01"),
    differentials=(((0, 1, 2, 3, 4), 18, 24, 0.10), ((5, 6), 0, 24, 0.25)),
    flex_rate=24.0, hire_cost=900, labour_target_pct=70.0,
    peak_event="Year-end close", peak_label="year-end close",
    min_staff=2, shrinkage=0.15,
)

MARKETS = {m.key: m for m in (INDIA_RETAIL, UK_RETAIL, INDIA_GCC, UK_GCC)}


def market(region: str, industry: str) -> Market:
    return MARKETS[f"{region}-{industry}"]
