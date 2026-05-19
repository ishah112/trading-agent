"""FRED macro data — gives Claude economic context for trade decisions."""

from fredapi import Fred

MACRO_SERIES = {
    "Fed Funds Rate": "DFF",
    "CPI (Inflation)": "CPIAUCSL",
    "Core PCE": "PCEPILFE",
    "Unemployment": "UNRATE",
    "GDP Growth %": "A191RL1Q225SBEA",
    "10Y Treasury": "DGS10",
    "2Y Treasury": "DGS2",
    "Yield Curve (10Y-2Y)": "T10Y2Y",
    "VIX": "VIXCLS",
    "Consumer Sentiment": "UMCSENT",
    "Initial Jobless Claims": "ICSA",
    "Financial Conditions (NFCI)": "NFCI",
    "10Y Breakeven Inflation": "T10YIE",
}

INTERPRETATIONS = {
    "Yield Curve (10Y-2Y)": lambda v: "INVERTED (recession signal)" if v < 0 else "normal",
    "VIX": lambda v: "low vol (complacent)" if v < 15 else "elevated fear" if v > 25 else "moderate",
    "Financial Conditions (NFCI)": lambda v: "loose (risk-on)" if v < 0 else "tight (risk-off)",
    "Unemployment": lambda v: "strong labor" if v < 4.5 else "weakening labor" if v < 6 else "high unemployment",
}


def get_macro_snapshot(api_key: str) -> str:
    if not api_key:
        return "### Macro Data\n  FRED_API_KEY not set — skipping macro data\n"

    fred = Fred(api_key=api_key)
    lines = ["### Macro Environment\n"]

    for name, series_id in MACRO_SERIES.items():
        try:
            series = fred.get_series(series_id)
            value = float(series.dropna().iloc[-1])
            as_of = series.dropna().index[-1].strftime("%Y-%m-%d")

            interp = ""
            if name in INTERPRETATIONS:
                interp = f" — {INTERPRETATIONS[name](value)}"

            if name == "Initial Jobless Claims":
                lines.append(f"  {name}: {value:,.0f} (as of {as_of}){interp}")
            elif "%" in name or name in ("Fed Funds Rate", "10Y Treasury", "2Y Treasury",
                                          "Unemployment", "VIX", "Consumer Sentiment"):
                lines.append(f"  {name}: {value:.2f} (as of {as_of}){interp}")
            else:
                lines.append(f"  {name}: {value:.2f} (as of {as_of}){interp}")
        except Exception as e:
            lines.append(f"  {name}: unavailable ({e})")

    return "\n".join(lines)
