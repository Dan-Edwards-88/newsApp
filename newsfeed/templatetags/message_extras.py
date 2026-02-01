"""Template filters for styling Django messages with Bootstrap.

Maps Django message levels (info, success, warning, error) to
Bootstrap alert classes and Bootstrap Icons for consistent UI.
"""

from django import template

register = template.Library()

# Mapping of Django message tags to (bootstrap alert level, icon class)
MESSAGE_MAP = {
    'debug': ('info', 'bi-bug-fill'),
    'info': ('info', 'bi-info-circle-fill'),
    'success': ('success', 'bi-check-circle-fill'),
    'warning': ('warning', 'bi-exclamation-triangle-fill'),
    'error': ('danger', 'bi-exclamation-octagon-fill'),
}


@register.filter
def alert_level(message):
    """Return the bootstrap alert level for a message instance or tag string."""
    tag = getattr(message, 'tags', None) or str(message)
    level, _ = MESSAGE_MAP.get(tag, (tag, 'bi-bell-fill'))
    return level


@register.filter
def alert_icon(message):
    """Return the icon class for a message instance or tag string."""
    tag = getattr(message, 'tags', None) or str(message)
    _, icon = MESSAGE_MAP.get(tag, (tag, 'bi-bell-fill'))
    return icon


@register.filter
def is_dismissible(_):
    """Always return True now; placeholder if future logic varies by tag."""
    return True


@register.filter
def alert_classes(message, extra=""):
    """Return composed class attribute string for a message alert."""
    level = alert_level(message)
    base = f"alert alert-{level} alert-dismissible fade show shadow-sm py-2 px-3 small d-flex align-items-center gap-2"
    if extra:
        base += f" {extra}"
    return base
