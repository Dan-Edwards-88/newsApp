"""Template tags and filters for working with comments.

Provides helper filters for accessing dictionary items in templates,
useful when rendering nested comment data structures.
"""

from django import template

register = template.Library()


@register.filter
def get_item(d, key):
    """Get an item from a dictionary by key."""
    try:
        return d.get(key)
    except Exception:
        return None
