"""
Solar PV Size Estimator for Pakistan
====================================
A simple Streamlit app that helps Pakistani households and small businesses
estimate what size solar system they need, what it costs, and how much it saves
under NEPRA NET BILLING (self-used units save the full tariff, exported units
earn only the buyback rate).

- All calculations are done in plain Python (see the `calculate()` function).
- Google Gemini (free API) is used ONLY to write a short plain-language summary.
  If the key is missing or the API fails, the app still works fully.
- Every user's inputs live in their own st.session_state, so data never mixes.
"""

import hashlib
import json
import math

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from fpdf import FPDF

# ---------------------------------------------------------------------------
# Page setup
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Solar PV Size Estimator - Pakistan",
    page_icon="☀️",
    layout="centered",  # centered layout reads well on mobile phones
)

# ---------------------------------------------------------------------------
# Constants and built-in assumptions (all editable here in one place)
# ---------------------------------------------------------------------------

# Average peak sun hours per day (yearly average, approximate).
CITY_SUN_HOURS = {
    "Karachi": 5.6,
    "Hyderabad": 5.7,
    "Sukkur": 5.8,
    "Quetta": 6.2,
    "Multan": 5.6,
    "Bahawalpur": 5.7,
    "Faisalabad": 5.4,
    "Lahore": 5.2,
    "Gujranwala": 5.1,
    "Sialkot": 5.0,
    "Islamabad / Rawalpindi": 5.0,
    "Peshawar": 5.1,
}

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

# Seasonal solar pattern for Pakistan (winter lower, summer higher).
# Normalised below so the yearly average stays equal to the city's sun hours.
_SEASON_RAW = [0.80, 0.90, 1.00, 1.10, 1.15, 1.10, 1.00, 1.00, 1.05, 1.00, 0.90, 0.80]
SEASON_FACTOR = [f / (sum(_SEASON_RAW) / 12) for f in _SEASON_RAW]

# NEPRA non-protected domestic slab rates (Rs per unit).
TARIFF_SLABS = [
    (100, 22.44), (200, 28.91), (300, 33.10), (400, 37.99),
    (500, 40.22), (600, 41.62), (700, 42.76), (float("inf"), 47.69),
]

# Shading: share of normal output you still get.
SHADING_FACTOR = {"None": 1.00, "Partial": 0.85, "Heavy": 0.70}

# Roof type: "layout" = extra space per panel for gaps/walkways/tilt rows,
# "structure" = cost multiplier for the mounting structure.
ROOF_TYPES = {
    "RCC (concrete)": {"layout": 1.30, "structure": 1.00},
    "Tin sheet": {"layout": 1.15, "structure": 0.85},
    "Ground mount": {"layout": 1.60, "structure": 1.30},
}

# Roof area unit conversions to square metres (1 marla = 225 sq ft).
AREA_TO_M2 = {"sq ft": 0.092903, "marla": 225 * 0.092903, "m²": 1.0}

STANDARD_INVERTER_KW = [1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 60, 80, 100]
DC_AC_RATIO = 1.1           # panels can be ~10% bigger than the inverter
BATTERY_DOD = 0.80          # usable share of a lithium battery (depth of discharge)
BATTERY_EFFICIENCY = 0.90   # energy lost going in and out of a battery
CO2_KG_PER_KWH = 0.5
CO2_KG_PER_TREE_YEAR = 21   # one mature tree absorbs roughly 21 kg CO2 per year
YEARS = 25

# Appliance helper defaults: name, watts, quantity, hours per day.
DEFAULT_APPLIANCES = [
    ("AC 1.5 ton (inverter)", 1200, 0, 8),
    ("AC 1.5 ton (non-inverter)", 1800, 0, 8),
    ("Refrigerator", 200, 1, 12),
    ("Deep freezer", 250, 0, 12),
    ("Ceiling fan", 80, 4, 12),
    ("Pedestal / bracket fan", 60, 0, 8),
    ("LED light", 15, 8, 6),
    ("Water motor (1 HP)", 750, 1, 1),
    ("TV", 100, 1, 5),
    ("Washing machine", 500, 0, 1),
    ("Iron", 1000, 1, 0.5),
    ("Water dispenser", 500, 0, 4),
    ("Microwave", 1200, 0, 0.3),
    ("Laptop / PC", 100, 1, 6),
    ("Electric geyser", 2000, 0, 2),
]

DISCLAIMER = (
    "This is an estimate only. Prices and NEPRA rules change. "
    "Get a site survey from an AEDB-certified installer before buying."
)


# ---------------------------------------------------------------------------
# Styling: solar colours that work in both light and dark mode
# ---------------------------------------------------------------------------
st.markdown(
    """
    <style>
    .hero {background: linear-gradient(90deg,#FFC107,#FF9800,#66BB6A);
           color:#1b1b1b; padding:18px 20px; border-radius:16px; margin-bottom:12px;}
    .hero h1 {color:#1b1b1b; font-size:1.7rem; margin:0; padding:0;}
    .hero p {margin:4px 0 0 0; font-size:1rem;}
    .cards {display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
            gap:12px; margin:10px 0 18px 0;}
    .card {background:linear-gradient(135deg,rgba(255,193,7,.18),rgba(255,111,0,.10));
           border:1px solid rgba(255,152,0,.45); border-radius:14px; padding:14px 16px;}
    .card.green {background:rgba(67,160,71,.15); border-color:rgba(67,160,71,.55);}
    .card .label {font-size:.85rem; opacity:.8;}
    .card .value {font-size:1.55rem; font-weight:700; line-height:1.25;}
    .card .sub {font-size:.8rem; opacity:.75;}
    div.stButton > button, div.stDownloadButton > button {
        width:100%; min-height:3rem; font-size:1.05rem; font-weight:600; border-radius:10px;}
    button[kind="primary"], button[data-testid="stBaseButton-primary"] {
        background:#FF8F00 !important; border-color:#FF8F00 !important; color:white !important;}
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Small helper functions
# ---------------------------------------------------------------------------
def slab_rate(units: float) -> float:
    """Return the NEPRA slab rate (Rs/unit) for a month's units."""
    for limit, rate in TARIFF_SLABS:
        if units <= limit:
            return rate
    return TARIFF_SLABS[-1][1]


def rs(amount: float) -> str:
    """Format rupees with commas, e.g. Rs 1,250,000."""
    sign = "-" if amount < 0 else ""
    return f"{sign}Rs {abs(amount):,.0f}"


def rs_short(amount: float) -> str:
    """Short rupee format using lakh, e.g. Rs 12.5 lakh."""
    if abs(amount) >= 100_000:
        return f"Rs {amount / 100_000:,.1f} lakh"
    return rs(amount)


def years_months(years: float) -> str:
    """Turn 4.3 years into '4 years 4 months'."""
    if years is None or years <= 0 or math.isinf(years):
        return "Not reached"
    y = int(years)
    m = round((years - y) * 12)
    if m == 12:
        y, m = y + 1, 0
    parts = []
    if y:
        parts.append(f"{y} year{'s' if y != 1 else ''}")
    if m:
        parts.append(f"{m} month{'s' if m != 1 else ''}")
    return " ".join(parts) or "Under 1 month"


def round_up_inverter(kw: float) -> int:
    """Pick the smallest standard inverter size that is at least kw."""
    for size in STANDARD_INVERTER_KW:
        if size >= kw:
            return size
    return math.ceil(kw)


def get_secret(name: str):
    """Read a secret safely; return None if it (or the secrets file) is missing."""
    try:
        return st.secrets[name]
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------
def validate(inp: dict, cfg: dict) -> list:
    """Return a list of friendly error messages (empty list = all good)."""
    errors = []
    if sum(inp["monthly_units"]) <= 0:
        errors.append("Please enter your monthly electricity units (more than 0).")
    elif max(inp["monthly_units"]) > 50_000:
        errors.append("Monthly units above 50,000 look too high for a home or small business. "
                      "Please check your bill.")
    if inp["sanctioned_kw"] <= 0:
        errors.append("Sanctioned load must be more than 0 kW (check your bill).")
    if inp["roof_area"] <= 0:
        errors.append("Please enter your available roof area (more than 0).")
    if not 100 <= cfg["panel_watt"] <= 1000:
        errors.append("Panel wattage should be between 100 W and 1000 W.")
    if not 0.5 <= cfg["panel_m2"] <= 4:
        errors.append("Panel size should be between 0.5 m² and 4 m².")
    if cfg["price_per_watt"] <= 0:
        errors.append("Panel price per watt must be more than 0.")
    if not cfg["auto_tariff"] and cfg["fixed_tariff"] <= 0:
        errors.append("Grid tariff must be more than 0.")
    return errors


# ---------------------------------------------------------------------------
# CORE CALCULATIONS (pure Python, no AI involved)
# ---------------------------------------------------------------------------
def calculate(inp: dict, cfg: dict) -> dict:
    """Do every calculation and return all results in one dictionary."""
    r = {}
    units = inp["monthly_units"]                       # 12 monthly values
    annual_units = sum(units)
    daily_units = annual_units / 365
    day_frac = inp["daytime_pct"] / 100
    psh = CITY_SUN_HOURS[inp["city"]]
    shade = SHADING_FACTOR[inp["shading"]]
    eff = 1 - cfg["losses_pct"] / 100
    roof = ROOF_TYPES[inp["roof_type"]]
    system_type = inp["system_type"]

    # 1) Required system size: daily units / (sun hours x (1 - losses)), shading-adjusted
    required_kw = daily_units / (psh * eff * shade)
    if system_type == "Off-grid":
        # Night energy passes through the battery, which loses ~10%
        required_kw *= day_frac + (1 - day_frac) / BATTERY_EFFICIENCY

    # 2) Panels and roof area
    panel_kw = cfg["panel_watt"] / 1000
    panels_needed = math.ceil(required_kw / panel_kw)
    area_per_panel = cfg["panel_m2"] * roof["layout"]
    roof_m2 = inp["roof_area"] * AREA_TO_M2[inp["roof_unit"]]
    max_panels = math.floor(roof_m2 / area_per_panel)
    roof_limited = panels_needed > max_panels
    panels = min(panels_needed, max_panels)
    system_kw = panels * panel_kw

    r.update(
        annual_units=annual_units, daily_units=daily_units, psh=psh, shade=shade, eff=eff,
        required_kw=required_kw, panel_kw=panel_kw, panels_needed=panels_needed,
        area_per_panel=area_per_panel, roof_m2=roof_m2, max_panels=max_panels,
        roof_limited=roof_limited, panels=panels, system_kw=system_kw,
        area_needed_m2=panels_needed * area_per_panel, area_used_m2=panels * area_per_panel,
        max_kw_on_roof=max_panels * panel_kw,
    )
    if panels <= 0:
        r["error"] = ("Your roof area is too small for even one panel. "
                      "Please check the area and unit you entered.")
        return r

    # 3) Battery (Hybrid / Off-grid only)
    avg_load_kw = daily_units / 24
    night_daily = daily_units * (1 - day_frac)
    if system_type == "Hybrid":
        backup_hours = max(inp["loadshed_hours"], 2)       # at least 2 hours of backup
        battery_kwh = math.ceil(avg_load_kw * backup_hours / BATTERY_DOD)
    elif system_type == "Off-grid":
        battery_kwh = math.ceil(night_daily / BATTERY_DOD)  # cover all night use
    else:
        battery_kwh = 0
    usable_battery_daily = battery_kwh * BATTERY_DOD

    # 4) Inverter size
    inverter_need = system_kw / DC_AC_RATIO
    if system_type != "On-grid":
        # Hybrid / Off-grid inverters also have to run the house directly.
        # Not everything runs together, so 70% of sanctioned load is used.
        inverter_need = max(inverter_need, inp["sanctioned_kw"] * 0.7)
    inverter_kw = round_up_inverter(inverter_need)

    # 5) Cost breakdown
    costs = {
        "Solar panels": system_kw * 1000 * cfg["price_per_watt"],
        "Inverter": inverter_kw * cfg["inverter_per_kw"],
        "Batteries": battery_kwh * cfg["battery_per_kwh"],
        "Structure, wiring & installation": system_kw * cfg["bos_per_kw"] * roof["structure"],
    }
    total_cost = sum(costs.values())

    # 6) Month-by-month generation, self-use, export and bills (net billing)
    buyback = 0 if system_type == "Off-grid" else cfg["buyback"]
    daily_gen_base = system_kw * psh * eff * shade
    rows = []
    for i, month in enumerate(MONTHS):
        days = DAYS_IN_MONTH[i]
        gen = daily_gen_base * SEASON_FACTOR[i] * days
        use = units[i]
        tariff = slab_rate(use) if cfg["auto_tariff"] else cfg["fixed_tariff"]
        day_use = use * day_frac
        night_use = use - day_use

        if system_type == "On-grid":
            self_used = min(gen, day_use)
        elif system_type == "Hybrid":
            shifted = min(night_use, usable_battery_daily * days)  # battery moves solar to night
            self_used = min(gen, day_use + shifted)
        else:  # Off-grid: battery covers the night, nothing is exported
            self_used = min(gen, use)

        exported = 0 if system_type == "Off-grid" else gen - self_used
        wasted = gen - self_used if system_type == "Off-grid" else 0
        from_grid = use - self_used
        bill_before = use * tariff
        savings = self_used * tariff + exported * buyback
        bill_after = bill_before - savings  # negative = credit from the DISCO
        rows.append(dict(
            Month=month, Units=use, Tariff=tariff, Generation=gen, SelfUsed=self_used,
            Exported=exported, Wasted=wasted, FromGrid=from_grid, BillBefore=bill_before,
            BillAfter=bill_after, Savings=savings,
        ))
    monthly = pd.DataFrame(rows)

    annual_gen = monthly["Generation"].sum()
    self_savings = (monthly["SelfUsed"] * monthly["Tariff"]).sum()
    export_savings = (monthly["Exported"] * buyback).sum()
    annual_savings = self_savings + export_savings

    # 7) Payback and 25-year savings (degradation + tariff increase)
    #    Self-used savings grow with the tariff; buyback income stays flat.
    deg = cfg["degradation_pct"] / 100
    inc = cfg["price_increase_pct"] / 100
    yearly, cumulative, total = [], [], 0.0
    for year in range(1, YEARS + 1):
        panel_health = (1 - deg) ** (year - 1)
        price_growth = (1 + inc) ** (year - 1)
        s = self_savings * panel_health * price_growth + export_savings * panel_health
        total += s
        yearly.append(s)
        cumulative.append(total)

    simple_payback = total_cost / annual_savings if annual_savings > 0 else float("inf")
    breakeven = None  # year (with fraction) when cumulative savings pass the cost
    prev = 0.0
    for year, cum in enumerate(cumulative, start=1):
        if cum >= total_cost:
            breakeven = (year - 1) + (total_cost - prev) / (cum - prev)
            break
        prev = cum

    co2_kg = annual_gen * CO2_KG_PER_KWH

    r.update(
        system_type=system_type, battery_kwh=battery_kwh, avg_load_kw=avg_load_kw,
        night_daily=night_daily, inverter_kw=inverter_kw, inverter_need=inverter_need,
        costs=costs, total_cost=total_cost, monthly=monthly, buyback=buyback,
        daily_gen_base=daily_gen_base, annual_gen=annual_gen,
        monthly_gen=annual_gen / 12,
        annual_self=monthly["SelfUsed"].sum(), annual_export=monthly["Exported"].sum(),
        annual_wasted=monthly["Wasted"].sum(),
        self_savings=self_savings, export_savings=export_savings,
        annual_savings=annual_savings, monthly_savings=annual_savings / 12,
        bill_before_avg=monthly["BillBefore"].mean(), bill_after_avg=monthly["BillAfter"].mean(),
        yearly_savings=yearly, cumulative=cumulative, total_25=cumulative[-1],
        simple_payback=simple_payback, breakeven=breakeven,
        co2_tonnes=co2_kg / 1000, trees=co2_kg / CO2_KG_PER_TREE_YEAR,
        coverage_pct=min(100.0, system_kw / required_kw * 100),
        over_sanctioned=(system_type != "Off-grid" and system_kw > inp["sanctioned_kw"]),
    )
    return r


# ---------------------------------------------------------------------------
# AI explanation (Gemini) - text only, numbers come from Python
# ---------------------------------------------------------------------------
def fallback_explanation(r: dict) -> str:
    """Plain summary written by Python, used when the AI is not available."""
    text = (f"A {r['system_kw']:.1f} kW {r['system_type'].lower()} system with "
            f"{r['panels']} panels suits your needs. It should cost about "
            f"{rs_short(r['total_cost'])} and save about {rs(r['monthly_savings'])} per month, "
            f"so it pays for itself in about {years_months(r['simple_payback'])}.")
    if r["roof_limited"]:
        text += (f" Your roof limits the system, so it covers about "
                 f"{r['coverage_pct']:.0f}% of your electricity needs.")
    return text


def ai_explanation(facts: dict):
    """Ask Gemini for a short plain-language summary. Returns None on any problem."""
    key = get_secret("GEMINI_API_KEY")
    if not key:
        return None
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=30_000))
    except Exception:
        return None

    prompt = (
        "You are helping an ordinary Pakistani household understand a solar estimate. "
        "Write 4 to 5 short, friendly sentences in simple English (no jargon, no headings, "
        "no bullet points). Use ONLY the numbers given below and do not change or invent any "
        "numbers. Mention system size, cost, monthly savings and payback. Mention that "
        "Pakistan now uses net billing, so using solar power in the daytime saves more than "
        "exporting it. End by advising a site survey by an AEDB-certified installer.\n\n"
        f"FACTS (already calculated): {json.dumps(facts)}"
    )
    # Try a few model names, newest first. You can force one with GEMINI_MODEL in secrets.
    models = [get_secret("GEMINI_MODEL"), "gemini-3.5-flash", "gemini-3-flash-preview",
              "gemini-2.5-flash"]
    for model in [m for m in models if m]:
        try:
            response = client.models.generate_content(model=model, contents=prompt)
            if response.text:
                return response.text.strip()
        except Exception:
            continue
    return None


# ---------------------------------------------------------------------------
# Downloads: CSV and PDF
# ---------------------------------------------------------------------------
def summary_rows(inp: dict, r: dict) -> list:
    """Key results as (label, value) pairs, shared by CSV and PDF."""
    return [
        ("City", inp["city"]),
        ("System type", r["system_type"]),
        ("Average monthly units", f"{r['annual_units'] / 12:,.0f}"),
        ("System size", f"{r['system_kw']:.2f} kW"),
        ("Panels", f"{r['panels']} x {r['panel_kw'] * 1000:.0f} W"),
        ("Roof area used", f"{r['area_used_m2']:.1f} m2 ({r['area_used_m2'] / AREA_TO_M2['sq ft']:,.0f} sq ft)"),
        ("Inverter", f"{r['inverter_kw']} kW"),
        ("Battery", f"{r['battery_kwh']} kWh" if r["battery_kwh"] else "None"),
        ("Share of needs covered", f"{r['coverage_pct']:.0f}%"),
        ("Yearly solar generation", f"{r['annual_gen']:,.0f} units"),
        ("Self-used units per year", f"{r['annual_self']:,.0f}"),
        ("Exported units per year", f"{r['annual_export']:,.0f}"),
        ("Total cost", rs(r["total_cost"])),
        *[(f"  - {k}", rs(v)) for k, v in r["costs"].items()],
        ("Average monthly bill before solar", rs(r["bill_before_avg"])),
        ("Average monthly bill after solar", rs(r["bill_after_avg"])),
        ("Monthly savings", rs(r["monthly_savings"])),
        ("Simple payback", years_months(r["simple_payback"])),
        ("25-year total savings", rs(r["total_25"])),
        ("CO2 saved per year", f"{r['co2_tonnes']:.2f} tonnes (about {r['trees']:,.0f} trees)"),
    ]


def build_csv(inp: dict, r: dict) -> bytes:
    """Summary followed by the month-by-month table."""
    summary = pd.DataFrame(summary_rows(inp, r), columns=["Item", "Value"])
    monthly = r["monthly"].round(1)
    text = summary.to_csv(index=False) + "\nMonth-by-month\n" + monthly.to_csv(index=False)
    text += f"\nDisclaimer,{DISCLAIMER}\n"
    return text.encode("utf-8-sig")  # utf-8-sig opens cleanly in Excel


def build_pdf(inp: dict, r: dict, explanation: str) -> bytes:
    """One-page PDF summary. Uses built-in fonts, so text is kept to plain Latin."""
    def clean(s):
        return str(s).encode("latin-1", "replace").decode("latin-1")

    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(True, 15)
    pdf.set_font("Helvetica", "B", 18)
    pdf.set_text_color(230, 120, 0)
    pdf.cell(0, 10, "Solar PV Estimate - Pakistan", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(0, 5, clean(explanation), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    for label, value in summary_rows(inp, r):
        pdf.set_font("Helvetica", "B" if not label.startswith("  -") else "", 10)
        pdf.cell(80, 7, clean(label), border="B")
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 7, clean(value), border="B", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font("Helvetica", "I", 9)
    pdf.multi_cell(0, 5, clean(DISCLAIMER + " Bills exclude taxes and fixed charges."),
                   new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


# ---------------------------------------------------------------------------
# Callback for the appliance helper (runs before the page redraws)
# ---------------------------------------------------------------------------
def use_appliance_units():
    st.session_state["monthly_units"] = float(round(st.session_state.get("appliance_daily", 0) * 30))
    st.session_state["sanctioned_kw"] = max(1.0, round(st.session_state.get("appliance_load", 0), 1))


# ===========================================================================
# PAGE: header
# ===========================================================================
st.markdown(
    """<div class="hero"><h1>☀️ Solar PV Size Estimator</h1>
    <p>Find the right solar system for your home or shop in Pakistan, with
    savings worked out under NEPRA <b>net billing</b>.</p></div>""",
    unsafe_allow_html=True,
)
st.warning("⚠️ " + DISCLAIMER)

# ===========================================================================
# PAGE: appliance helper (optional)
# ===========================================================================
with st.expander("🔌 Don't know your units? Estimate from your appliances"):
    st.caption("Set how many of each appliance you have and roughly how many hours a day "
               "it runs. Edit the watts if yours are different.")
    base = pd.DataFrame(DEFAULT_APPLIANCES, columns=["Appliance", "Watts", "Quantity", "Hours/day"])
    edited = st.data_editor(
        base, key="appliance_table", hide_index=True, num_rows="dynamic",
        column_config={
            "Watts": st.column_config.NumberColumn(min_value=0, max_value=10000, step=10),
            "Quantity": st.column_config.NumberColumn(min_value=0, max_value=100, step=1),
            "Hours/day": st.column_config.NumberColumn(min_value=0.0, max_value=24.0, step=0.5),
        },
    )
    edited = edited.fillna(0)
    load_kw = float((edited["Watts"] * edited["Quantity"]).sum() / 1000)
    daily_kwh = float((edited["Watts"] * edited["Quantity"] * edited["Hours/day"]).sum() / 1000)
    st.session_state["appliance_load"] = load_kw
    st.session_state["appliance_daily"] = daily_kwh
    c1, c2, c3 = st.columns(3)
    c1.metric("Total load", f"{load_kw:.1f} kW")
    c2.metric("Daily units", f"{daily_kwh:.1f}")
    c3.metric("Monthly units", f"{daily_kwh * 30:,.0f}")
    st.button("Use these numbers below", on_click=use_appliance_units)

# ===========================================================================
# PAGE: main inputs
# ===========================================================================
st.subheader("1. Your electricity use")
use_12 = st.toggle("I have 12 months of bills (more accurate)", key="use_12")
if use_12:
    st.caption("Enter units (یونٹس) from each month's bill.")
    monthly_units = []
    cols = st.columns(3)
    for i, m in enumerate(MONTHS):
        with cols[i % 3]:
            monthly_units.append(st.number_input(
                f"{m} units", min_value=0.0, max_value=100_000.0, value=300.0,
                step=10.0, key=f"m_{i}"))
else:
    one = st.number_input("Monthly Units (یونٹس)", min_value=0.0, max_value=100_000.0,
                          value=400.0, step=10.0, key="monthly_units",
                          help="Found on your electricity bill as 'Units Consumed'.")
    monthly_units = [one] * 12

c1, c2 = st.columns(2)
sanctioned_kw = c1.number_input("Sanctioned load, kW (منظور شدہ لوڈ)", min_value=0.0,
                                max_value=500.0, value=5.0, step=0.5, key="sanctioned_kw",
                                help="Written on your bill as 'Sanctioned Load'.")
daytime_pct = c2.slider("Daytime use % (دن میں استعمال)", 0, 100, 50, key="daytime_pct",
                        help="How much of your electricity you use between ~9am and 5pm.")

st.subheader("2. Your location and roof")
c1, c2 = st.columns(2)
city = c1.selectbox("City (شہر)", list(CITY_SUN_HOURS), index=7, key="city")
shading = c2.selectbox("Shading on roof (سایہ)", list(SHADING_FACTOR), key="shading",
                       help="Trees, water tanks or tall buildings casting shadow on panels.")
c1, c2, c3 = st.columns([2, 1, 2])
roof_area = c1.number_input("Roof area (چھت کا رقبہ)", min_value=0.0, value=1000.0,
                            step=50.0, key="roof_area")
roof_unit = c2.selectbox("Unit", list(AREA_TO_M2), key="roof_unit")
roof_type = c3.selectbox("Roof type", list(ROOF_TYPES), key="roof_type")

st.subheader("3. System type (سسٹم کی قسم)")
system_type = st.radio(
    "System type", ["On-grid", "Hybrid", "Off-grid"], horizontal=True,
    key="system_type", label_visibility="collapsed",
    help="On-grid: no batteries, works with WAPDA. Hybrid: grid + batteries for "
         "load-shedding. Off-grid: batteries only, no grid.")
loadshed_hours = 0.0
if system_type != "On-grid":
    loadshed_hours = st.slider("Load-shedding hours per day (لوڈشیڈنگ)", 0.0, 16.0, 4.0, 0.5,
                               key="loadshed_hours")

# ===========================================================================
# SIDEBAR: editable settings
# ===========================================================================
with st.sidebar:
    st.header("⚙️ Settings")
    st.caption("Prices change often. These are market estimates; edit them to match "
               "the quotes you get.")
    st.markdown("**Panels**")
    price_per_watt = st.number_input("Panel price (Rs per watt)", 0.0, 500.0, 47.0, 1.0)
    panel_watt = st.number_input("Panel wattage (W)", 0, 1000, 585, 5)
    panel_m2 = st.number_input("Panel size (m²)", 0.0, 5.0, 2.58, 0.01,
                               help="A 585 W panel is about 2.28 m x 1.13 m = 2.58 m².")
    st.markdown("**Other equipment (estimates)**")
    inverter_per_kw = st.number_input("Inverter cost (Rs per kW)", 0, 200_000, 25_000, 1000)
    battery_per_kwh = st.number_input("Lithium battery cost (Rs per kWh)", 0, 300_000, 40_000, 1000)
    bos_per_kw = st.number_input("Structure + wiring + installation (Rs per kW)",
                                 0, 200_000, 25_000, 1000)
    st.markdown("**Electricity prices**")
    avg_units = sum(monthly_units) / 12
    auto_tariff = st.checkbox("Use NEPRA slab rate automatically", value=True,
                              help="Non-protected domestic rates, per month's units.")
    fixed_tariff = slab_rate(avg_units)
    if auto_tariff:
        st.caption(f"Your slab rate: about Rs {fixed_tariff:.2f} per unit "
                   f"({avg_units:,.0f} units/month).")
    else:
        fixed_tariff = st.number_input("Your grid tariff (Rs per unit)", 0.0, 200.0,
                                       float(fixed_tariff), 0.5)
    buyback = st.number_input("Net billing buyback rate (Rs per unit)", 0.0, 100.0, 10.0, 0.5)
    price_increase_pct = st.number_input("Yearly electricity price increase (%)", 0.0, 50.0, 8.0, 0.5)
    st.markdown("**Performance**")
    losses_pct = st.number_input("System losses (%)", 0.0, 50.0, 20.0, 1.0,
                                 help="Heat, dust, wiring and inverter losses.")
    degradation_pct = st.number_input("Panel degradation per year (%)", 0.0, 5.0, 0.5, 0.1)

inp = dict(monthly_units=monthly_units, sanctioned_kw=sanctioned_kw, daytime_pct=daytime_pct,
           city=city, shading=shading, roof_area=roof_area, roof_unit=roof_unit,
           roof_type=roof_type, system_type=system_type, loadshed_hours=loadshed_hours)
cfg = dict(price_per_watt=price_per_watt, panel_watt=panel_watt, panel_m2=panel_m2,
           inverter_per_kw=inverter_per_kw, battery_per_kwh=battery_per_kwh,
           bos_per_kw=bos_per_kw, auto_tariff=auto_tariff, fixed_tariff=fixed_tariff,
           buyback=buyback, price_increase_pct=price_increase_pct, losses_pct=losses_pct,
           degradation_pct=degradation_pct)

st.write("")
if st.button("☀️ Calculate my solar system", type="primary"):
    st.session_state["show_results"] = True  # after the first click, results update live

# ===========================================================================
# RESULTS DASHBOARD
# ===========================================================================
if st.session_state.get("show_results"):
    errors = validate(inp, cfg)
    if errors:
        for e in errors:
            st.error("✋ " + e)
        st.stop()

    r = calculate(inp, cfg)
    if "error" in r:
        st.error("✋ " + r["error"])
        st.stop()

    st.divider()
    st.header("📊 Your results")

    # --- Summary cards -------------------------------------------------------
    payback_txt = years_months(r["simple_payback"])
    cards = [
        ("System Size", f"{r['system_kw']:.1f} kW", f"{r['system_type']}", ""),
        ("Panels", f"{r['panels']}", f"{panel_watt} W each", ""),
        ("Total Cost", rs_short(r["total_cost"]), rs(r["total_cost"]), ""),
        ("Monthly Savings", rs(r["monthly_savings"]), "average per month", "green"),
        ("Payback Period", payback_txt, "simple payback", "green"),
    ]
    html = '<div class="cards">' + "".join(
        f'<div class="card {cls}"><div class="label">{lbl}</div>'
        f'<div class="value">{val}</div><div class="sub">{sub}</div></div>'
        for lbl, val, sub, cls in cards) + "</div>"
    st.markdown(html, unsafe_allow_html=True)

    # --- Warnings -------------------------------------------------------------
    if r["roof_limited"]:
        st.warning(
            f"🏠 Your roof is too small for the full system ({r['panels_needed']} panels, "
            f"{r['area_needed_m2']:.0f} m² needed). The largest system that fits is "
            f"**{r['max_kw_on_roof']:.1f} kW ({r['max_panels']} panels)**, covering about "
            f"**{r['coverage_pct']:.0f}%** of your electricity needs. Results below use this size.")
    if r["over_sanctioned"]:
        st.info(f"ℹ️ The system ({r['system_kw']:.1f} kW) is larger than your sanctioned load "
                f"({sanctioned_kw:.1f} kW). Net billing normally limits system size to your "
                "sanctioned load, so you may need to apply to your DISCO to increase it.")
    if system_type == "Off-grid":
        st.info("ℹ️ Off-grid systems cannot export to the grid. Extra solar on sunny days is "
                f"wasted (about {r['annual_wasted']:,.0f} units/year).")

    # --- AI explanation (cached per session so it is not re-requested every click) ---
    facts = {
        "system_type": r["system_type"], "system_kw": round(r["system_kw"], 1),
        "panels": r["panels"], "panel_watt": panel_watt, "city": city,
        "battery_kwh": r["battery_kwh"], "inverter_kw": r["inverter_kw"],
        "total_cost_rs": round(r["total_cost"]), "monthly_savings_rs": round(r["monthly_savings"]),
        "bill_before_rs": round(r["bill_before_avg"]), "bill_after_rs": round(r["bill_after_avg"]),
        "payback": payback_txt, "savings_25_years_rs": round(r["total_25"]),
        "share_of_needs_covered_pct": round(r["coverage_pct"]),
        "roof_too_small": r["roof_limited"], "daytime_use_pct": daytime_pct,
        "buyback_rs_per_unit": r["buyback"],
    }
    fact_key = hashlib.md5(json.dumps(facts, sort_keys=True).encode()).hexdigest()
    ai_cache = st.session_state.setdefault("ai_cache", {})
    if fact_key not in ai_cache:
        with st.spinner("Writing a simple explanation..."):
            ai_cache[fact_key] = ai_explanation(facts)
    ai_text = ai_cache[fact_key]

    st.subheader("💬 In simple words")
    if ai_text:
        st.success(ai_text)
        st.caption("Explanation written by Google Gemini from the numbers above. "
                   "All numbers are calculated by this app, not the AI.")
    else:
        st.success(fallback_explanation(r))
        st.caption("AI explanation not available right now, so this is a standard summary.")
    explanation = ai_text or fallback_explanation(r)

    # --- System details -------------------------------------------------------
    st.subheader("🔧 System details")
    m = r["monthly"]
    details = pd.DataFrame([
        ("Inverter size", f"{r['inverter_kw']} kW"),
        ("Battery size", f"{r['battery_kwh']} kWh" if r["battery_kwh"] else "Not needed (on-grid)"),
        ("Roof area needed", f"{r['area_used_m2']:.0f} m² (about {r['area_used_m2'] / AREA_TO_M2['sq ft']:,.0f} sq ft "
                             f"/ {r['area_used_m2'] / AREA_TO_M2['marla']:.1f} marla)"),
        ("Solar generation", f"{r['monthly_gen']:,.0f} units/month · {r['annual_gen']:,.0f} units/year"),
        ("Self-used solar units", f"{r['annual_self'] / 12:,.0f} per month (saves full tariff)"),
        ("Exported units", f"{r['annual_export'] / 12:,.0f} per month (paid Rs {r['buyback']:.0f}/unit)"),
        ("Bill before solar", f"{rs(r['bill_before_avg'])} per month (average)"),
        ("Bill after solar", f"{rs(r['bill_after_avg'])} per month (average)"
                             + (" — a credit" if r["bill_after_avg"] < 0 else "")),
        ("25-year savings", rs(r["total_25"])),
        ("CO₂ saved", f"{r['co2_tonnes']:.2f} tonnes/year ≈ {r['trees']:,.0f} trees 🌳"),
    ], columns=["Item", "Value"])
    st.dataframe(details, hide_index=True, width="stretch")

    # --- Chart 1: monthly bill before vs after -------------------------------
    st.subheader("Monthly bill: before vs after solar")
    fig = go.Figure()
    fig.add_bar(x=m["Month"], y=m["BillBefore"], name="Before solar", marker_color="#F57C00")
    fig.add_bar(x=m["Month"], y=m["BillAfter"], name="After solar", marker_color="#43A047")
    fig.update_layout(barmode="group", yaxis_title="Rs per month", height=380,
                      legend=dict(orientation="h", y=1.12), margin=dict(l=10, r=10, t=30, b=10))
    st.plotly_chart(fig, theme="streamlit")
    st.caption("Bars below zero mean the DISCO owes you a credit that month. "
               "Bills exclude taxes and fixed charges.")

    # --- Chart 2: cost breakdown pie -----------------------------------------
    st.subheader("Where the money goes")
    cost_items = {k: v for k, v in r["costs"].items() if v > 0}
    pie = go.Figure(go.Pie(
        labels=list(cost_items), values=list(cost_items.values()), hole=0.45,
        marker=dict(colors=["#FFC107", "#FF9800", "#43A047", "#8D6E63"]),
        hovertemplate="%{label}<br>Rs %{value:,.0f}<br>%{percent}<extra></extra>"))
    pie.update_layout(height=380, margin=dict(l=10, r=10, t=10, b=10),
                      legend=dict(orientation="h", y=-0.1))
    st.plotly_chart(pie, theme="streamlit")

    # --- Chart 3: cumulative savings vs cost ---------------------------------
    st.subheader("25-year savings vs system cost")
    years = list(range(1, YEARS + 1))
    line = go.Figure()
    line.add_scatter(x=years, y=r["cumulative"], mode="lines+markers", name="Total savings",
                     line=dict(color="#43A047", width=3))
    line.add_scatter(x=years, y=[r["total_cost"]] * YEARS, mode="lines", name="System cost",
                     line=dict(color="#F57C00", width=2, dash="dash"))
    if r["breakeven"]:
        line.add_scatter(x=[r["breakeven"]], y=[r["total_cost"]], mode="markers+text",
                         name="Payback point", marker=dict(size=14, color="#FFC107",
                                                           line=dict(width=2, color="#F57C00")),
                         text=[f"Pays back ~{r['breakeven']:.1f} yrs"], textposition="top left")
    line.update_layout(xaxis_title="Year", yaxis_title="Rupees", height=400,
                       legend=dict(orientation="h", y=1.12), margin=dict(l=10, r=10, t=30, b=10))
    st.plotly_chart(line, theme="streamlit")
    st.caption("The payback point here includes yearly tariff increases, so it can come a "
               "little sooner than the simple payback in the card above.")

    # --- Downloads -------------------------------------------------------------
    st.subheader("📥 Download your estimate")
    d1, d2 = st.columns(2)
    d1.download_button("Download PDF", data=build_pdf(inp, r, explanation),
                       file_name="solar_estimate.pdf", mime="application/pdf")
    d2.download_button("Download CSV", data=build_csv(inp, r),
                       file_name="solar_estimate.csv", mime="text/csv")

    # --- How we calculated this -------------------------------------------------
    with st.expander("🧮 How we calculated this"):
        st.markdown(f"""
**1. Daily units** = yearly units ÷ 365 = {r['annual_units']:,.0f} ÷ 365 = **{r['daily_units']:.1f} units/day**

**2. System size** = daily units ÷ (sun hours × (1 − losses) × shading factor)
= {r['daily_units']:.1f} ÷ ({r['psh']} × {r['eff']:.2f} × {r['shade']:.2f}) = **{r['required_kw']:.2f} kW**
{"(Off-grid adds ~10% for battery losses on night-time energy.)" if system_type == "Off-grid" else ""}

**3. Panels** = size ÷ panel kW, rounded up = {r['required_kw']:.2f} ÷ {r['panel_kw']:.3f} = **{r['panels_needed']} panels**.
Each panel takes {cfg['panel_m2']} m² × {ROOF_TYPES[roof_type]['layout']} (spacing for {roof_type}) = {r['area_per_panel']:.2f} m².
Your roof ({r['roof_m2']:.0f} m²) fits up to {r['max_panels']} panels.

**4. Inverter** = system kW ÷ {DC_AC_RATIO} (panels may be ~10% larger than inverter){", or 70% of sanctioned load if bigger" if system_type != "On-grid" else ""}, rounded up to a standard size = **{r['inverter_kw']} kW**

**5. Battery** {"— Hybrid: average load (" + f"{r['avg_load_kw']:.2f} kW) × load-shedding hours (min 2) ÷ {BATTERY_DOD:.0%} usable" if system_type == "Hybrid" else ("— Off-grid: night use (" + f"{r['night_daily']:.1f} units) ÷ {BATTERY_DOD:.0%} usable" if system_type == "Off-grid" else "— not needed for on-grid")} = **{r['battery_kwh']} kWh**

**6. Generation** = kW × sun hours × (1 − losses) × shading × days, with a seasonal pattern
(winter about 20% lower, May–June about 15% higher) = **{r['annual_gen']:,.0f} units/year**

**7. Net billing split (each month)**
- Daytime use = monthly units × {daytime_pct}%. Solar first covers this ("self-used"){"; the battery also shifts some solar to the night" if system_type == "Hybrid" else ""}.
- Anything left over is exported{" (not possible off-grid)" if system_type == "Off-grid" else ""}.
- **Savings = self-used units × grid tariff + exported units × buyback rate (Rs {r['buyback']:.0f})**
- Bill after = bill before − savings. Tariff: {"NEPRA slab rate for each month's units" if auto_tariff else f"your rate of Rs {fixed_tariff:.2f}"}.

**8. Simple payback** = total cost ÷ yearly savings = {rs(r['total_cost'])} ÷ {rs(r['annual_savings'])} = **{payback_txt}**

**9. 25-year savings**: each year, self-use savings × (1 − {degradation_pct}%)^year × (1 + {price_increase_pct}%)^year,
plus export income × (1 − {degradation_pct}%)^year (buyback rate kept flat) = **{rs(r['total_25'])}**

**10. CO₂** = yearly units × {CO2_KG_PER_KWH} kg = {r['co2_tonnes']:.2f} tonnes; one tree absorbs about {CO2_KG_PER_TREE_YEAR} kg/year.

**Assumptions & limits:** sun hours are yearly city averages; bills exclude taxes, fixed charges and
FPA adjustments; the same tariff is used before and after solar; battery and inverter replacement
(often needed after 8–12 years) and maintenance are not included; 1 marla = 225 sq ft.
""")

    st.warning("⚠️ " + DISCLAIMER)
else:
    st.info("👆 Fill in your details and tap **Calculate my solar system**.")
