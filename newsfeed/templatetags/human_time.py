"""Template filter for human-friendly date/time display.

Converts datetime objects to readable strings like 'Today', 'Yesterday',
or formatted dates. Handles timezone-aware and naive datetimes.
"""

from datetime import timezone as dt_timezone

from django import template
from django.utils import timezone
from django.utils.timezone import is_naive, make_aware


register = template.Library()

_DEFAULT_FMT = "%a %b %e, %Y %I:%M %p"


def _ensure_aware(dt):
    """Ensure the datetime is timezone-aware."""
    if dt is None:
        return None
    if is_naive(dt):
        return make_aware(dt, timezone.get_current_timezone())
    return dt


@register.filter
def human_time(dt, key="full"):
    """Friendly date filter.

    Behavior:
      - If dt is today: returns 'Today' (or 'Today, 04:40' if key includes time)
      - If dt is yesterday: returns 'Yesterday' (or 'Yesterday, 04:40')
      - Else: returns formatted date using existing project style.

    key parameter (optional hints):
      'date'  -> just relative word or formatted date (no time)
      'time'  -> only returns time component (HH:MM)
      'full' / anything else -> relative word plus time, or full long date time.
    """
    if not dt:
        return ""

    try:
        aware = _ensure_aware(dt)
    except Exception:
        # Fallback: if not a datetime just return as-is
        return str(dt)

    # We'll keep a local_dt for human friendly textual fallbacks
    now = timezone.localtime(timezone.now())
    local_dt = timezone.localtime(aware)
    # In theory aware is now timezone-aware datetime; guard for safety
    if aware is None:
        return ""
    aware_utc = aware.astimezone(dt_timezone.utc)

    # Minutes-ago shortcut (under 60 minutes & same day)
    delta = now - local_dt
    if (delta.total_seconds() >= 0
            and delta.total_seconds() < 3600
            and now.date() == local_dt.date()):
        mins = int(delta.total_seconds() // 60)
        if mins <= 1:
            return "1 minute ago" if mins == 1 else "Just now"
        return f"{mins} minutes ago"

    date_now = now.date()
    date_dt = local_dt.date()

    delta_days = (date_now - date_dt).days

    show_time = key in {"full", "datetime", "time"}
    time_part = local_dt.strftime("%H:%M") if show_time else ""

    if delta_days == 0:  # today
        if key == "time":
            return time_part
        return f"Today at {time_part}" if (time_part and key != 'date') else "Today"
    if delta_days == 1:  # yesterday
        if key == "time":
            return time_part
        return f"Yesterday at {time_part}" if (time_part and key != 'date') else "Yesterday"

    # Additional keys
    if key == "date":
        return local_dt.strftime("%a %b %d, %Y")
    if key == "time":
        # For pages that only requested a time component, return just hour:minute.
        return local_dt.strftime("%H:%M")
    if key == "iso":  # UTC normalised ISO for client-side re-rendering
        iso_utc = aware_utc.isoformat().replace('+00:00', 'Z')
        return iso_utc
    if key == "epoch":  # milliseconds since epoch UTC
        return str(int(aware_utc.timestamp() * 1000))
    # full default
    return local_dt.strftime("%a %b %d, %Y %H:%M")
