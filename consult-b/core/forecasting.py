"""Revenue, demand, and churn forecasting using numpy linear regression.

Designed for sparse SMB data (2-6 historical months).
Research verdict (arxiv 2408.04867, ACL 2025): LLMs degrade on real-world
time-series with seasonal + trend components. Use traditional models for charts.
LLaMA stays for conversation only.
"""

from __future__ import annotations

import numpy as np


# Volume unit per vertical/subtype — cosmetic label only, math is identical.
_VOLUME_UNIT_MAP: dict[str, str] = {
    # restaurant (any subtype)
    "restaurant": "orders",
    # entertainment subtypes — matched via substring on business_type.lower()
    "escape room":            "bookings",
    "event venue":            "attendees",
    "axe throwing":           "sessions",
    "performing arts school": "students",
    "bowling":                "visits",
    "arcade":                 "visits",
    # health & wellness subtypes
    "gym":                    "check-ins",
    "yoga":                   "sessions",
    "spa":                    "appointments",
    "personal training":      "sessions",
    "physical therapy":       "appointments",
    "wellness":               "sessions",
    # default entertainment fallback
    "entertainment":          "attendees",
    # default H&W fallback
    "health_wellness":        "sessions",
}


def get_volume_unit(vertical: str, business_type: str = "") -> str:
    """Return the demand volume unit label for this vertical/subtype."""
    bt = business_type.lower()
    for key, unit in _VOLUME_UNIT_MAP.items():
        if key in bt:
            return unit
    return _VOLUME_UNIT_MAP.get(vertical, "visits")


def _add_months(ym: str, n: int) -> str:
    year, month = int(ym[:4]), int(ym[5:7])
    month += n
    while month > 12:
        month -= 12
        year += 1
    return f"{year}-{month:02d}"


def linear_forecast(
    historical_months: list[dict],
    horizon: int = 3,
    field: str = "revenue",
) -> dict | None:
    """Linear trend forecast for any numeric field in historical_months.

    Returns None (cold start) when fewer than 2 non-null data points exist.
    Confidence interval = ±1 std dev of residuals (widens with sparse data).

    field examples: "revenue", "volume", "churn_rate"
    """
    if not historical_months:
        return None

    data = sorted(
        [d for d in historical_months if d.get(field) is not None],
        key=lambda x: x["month"],
    )
    # 1 point: show the dot, skip forecast line — better than cold-start message
    if len(data) == 1:
        return {
            "actuals": [{"month": data[0]["month"], "value": float(data[0][field]), "type": "actual"}],
            "forecast": [],
            "slope": 0.0,
            "trend": "neutral",
            "confidence": "low",
            "data_points": 1,
            "field": field,
        }

    values = np.array([float(d[field]) for d in data])
    x = np.arange(len(values), dtype=float)

    slope, intercept = np.polyfit(x, values, 1)

    predicted = slope * x + intercept
    residuals = values - predicted
    # ponytail: single std for CI; upgrade to prediction interval when n≥6
    std_err = float(np.std(residuals)) if len(residuals) > 2 else float(np.mean(values) * 0.1)

    actuals = [
        {"month": d["month"], "value": float(d[field]), "type": "actual"}
        for d in data
    ]

    last_month = data[-1]["month"]
    forecast = []
    for i in range(1, horizon + 1):
        proj_x = float(len(values) - 1 + i)
        proj_val = max(0.0, slope * proj_x + intercept)
        forecast.append({
            "month": _add_months(last_month, i),
            "value": round(proj_val, 2),
            "value_low": round(max(0.0, proj_val - std_err), 2),
            "value_high": round(proj_val + std_err, 2),
            "type": "forecast",
        })

    n = len(data)
    # slope threshold scales with magnitude — 1% of mean per month = meaningful trend
    mean_val = float(np.mean(values))
    threshold = mean_val * 0.01 if mean_val > 0 else 1.0
    return {
        "actuals": actuals,
        "forecast": forecast,
        "slope": round(float(slope), 2),
        "trend": "up" if slope > threshold else ("down" if slope < -threshold else "neutral"),
        "confidence": "low" if n < 4 else ("medium" if n < 6 else "high"),
        "data_points": n,
        "field": field,
    }