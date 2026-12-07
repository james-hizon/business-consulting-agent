"""Deterministic staff scheduling optimizer.

Algorithm:
- Day classification: slow / normal / peak based on profile slow_days / peak_days
- Staff count per day: proportional to expected revenue weight
  - Slow: max(2, ceil(total_staff * 0.4))
  - Normal: max(2, ceil(total_staff * 0.65))
  - Peak: total_staff
- Shift hours:
  - Slow: open_hour to (open_hour + 6), e.g. 4pm-10pm
  - Normal: open_hour to (open_hour + 7)
  - Peak: open_hour to (open_hour + 9) — covers peak rush window
- Staff assignment: round-robin by role priority (manager > bartender/trainer > floor)
  ensuring senior staff covers all peak days, distributed fairly across slow/normal
- Cost: staff_count x shift_hours x avg_hourly_rate per day
- Savings: (current_weekly_cost or naive_cost) - optimized_weekly_cost
"""

from __future__ import annotations
import math
from dataclasses import dataclass, field


ALL_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# Default revenue weight distribution for LBE / fitness venues
_DEFAULT_WEIGHTS = {
    "Monday": 0.05, "Tuesday": 0.05, "Wednesday": 0.10,
    "Thursday": 0.15, "Friday": 0.25, "Saturday": 0.30, "Sunday": 0.10,
}

_ROLE_PRIORITY = {
    "manager": 0, "owner": 0,
    "bartender": 1, "trainer": 1, "instructor": 1,
    "floor": 2, "server": 2, "staff": 2, "attendant": 2, "coach": 1,
}


@dataclass
class StaffMember:
    name: str
    role: str
    hourly_rate: float
    max_hours_per_week: int = 40


@dataclass
class ScheduleResult:
    table_md: str
    optimized_weekly_cost: float
    current_weekly_cost: float
    monthly_savings: float
    weekly_savings: float


def build_schedule(
    staff: list[StaffMember],
    monthly_revenue: float,
    open_hour: int = 16,           # 4pm default
    close_hour_weekday: int = 22,  # 10pm weekdays
    close_hour_peak: int = 26,     # 2am next day on peaks (26 = 2am)
    slow_days: list[str] | None = None,
    peak_days: list[str] | None = None,
    operating_days: list[str] | None = None,
    current_weekly_hours_per_staff: int | None = None,
) -> ScheduleResult:
    """Build optimized schedule. Returns ScheduleResult with markdown table and cost data."""

    if not staff:
        return ScheduleResult("No staff data provided.", 0, 0, 0, 0)

    slow = set(slow_days or ["Monday", "Tuesday"])
    peak = set(peak_days or ["Friday", "Saturday"])
    ops_days = operating_days or ALL_DAYS

    n = len(staff)
    avg_rate = sum(s.hourly_rate for s in staff) / n

    # Classify each operating day
    def day_type(d: str) -> str:
        if d in peak:
            return "peak"
        if d in slow:
            return "slow"
        return "normal"

    # Staff count per day
    def staff_count(d: str) -> int:
        t = day_type(d)
        if t == "peak":
            return n
        if t == "slow":
            return max(2, math.ceil(n * 0.4))
        return max(2, math.ceil(n * 0.65))

    # Shift hours per day
    def shift_hours(d: str) -> int:
        t = day_type(d)
        if t == "peak":
            return close_hour_peak - open_hour      # e.g. 26-16 = 10hrs
        if t == "slow":
            return close_hour_weekday - open_hour   # e.g. 22-16 = 6hrs
        return (close_hour_weekday + 1) - open_hour  # e.g. 23-16 = 7hrs

    def fmt_hour(h: int) -> str:
        h = h % 24
        suffix = "am" if h < 12 else "pm"
        display = h if h <= 12 else h - 12
        if display == 0:
            display = 12
        return f"{display}{suffix}"

    def shift_str(d: str) -> str:
        close = open_hour + shift_hours(d)
        return f"{fmt_hour(open_hour)}-{fmt_hour(close)}"

    # Sort staff by role priority (senior first)
    sorted_staff = sorted(staff, key=lambda s: _ROLE_PRIORITY.get(s.role.lower(), 2))

    # Assign staff to days: senior staff always on peak, rotate for others
    assignments: dict[str, list[StaffMember]] = {}
    for day in ops_days:
        need = staff_count(day)
        if day_type(day) == "peak":
            assignments[day] = sorted_staff[:need]
        else:
            # Rotate: assign staff who have fewest assigned days so far
            day_counts = {s.name: sum(1 for d in assignments.values() if s in d) for s in staff}
            available = sorted(
                staff,
                key=lambda s: (day_counts.get(s.name, 0), _ROLE_PRIORITY.get(s.role.lower(), 2)),
            )
            assignments[day] = available[:need]

    # Build markdown table: rows = staff, cols = days
    header = "| Staff | Role |" + "".join(f" {d[:3]} |" for d in ops_days)
    sep    = "|-------|------|" + "".join("------|" for _ in ops_days)
    rows = []
    for s in sorted_staff:
        cells = []
        for day in ops_days:
            if s in assignments[day]:
                cells.append(f" {shift_str(day)} ")
            else:
                cells.append(" OFF ")
        rows.append(f"| {s.name} | {s.role.title()} |" + "".join(f"{c}|" for c in cells))

    # Cost summary row
    cost_cells = []
    for day in ops_days:
        cnt = len(assignments[day])
        hrs = shift_hours(day)
        day_cost = cnt * hrs * avg_rate
        cost_cells.append(f" ~${day_cost:,.0f} ")
    cost_row = "| **Est. Cost** | |" + "".join(f"{c}|" for c in cost_cells)

    table_lines = [header, sep] + rows + [sep, cost_row]
    table_md = "\n".join(table_lines)

    # Cost calculations
    optimized_weekly = sum(
        len(assignments[d]) * shift_hours(d) * avg_rate for d in ops_days
    )

    # Current cost: if hours provided use that, else assume all staff work equal hours every open day
    if current_weekly_hours_per_staff:
        current_weekly = n * current_weekly_hours_per_staff * avg_rate
    else:
        # Naive: everyone works every open day, 8hrs
        current_weekly = n * len(ops_days) * 8 * avg_rate

    weekly_savings = current_weekly - optimized_weekly
    monthly_savings = weekly_savings * 4.33

    return ScheduleResult(
        table_md=table_md,
        optimized_weekly_cost=round(optimized_weekly, 0),
        current_weekly_cost=round(current_weekly, 0),
        monthly_savings=round(monthly_savings, 0),
        weekly_savings=round(weekly_savings, 0),
    )
