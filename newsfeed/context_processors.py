"""Template context processors for the newsfeed app.

These functions inject common data into every template context, including
auto-generated breadcrumbs based on the current URL, the list of publishers
the user is associated with, and pending invite counts for the notification badge.
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import List, Optional
from django.urls import resolve, Resolver404, reverse
from django.http import HttpRequest
from .models import (
    Article,
    Journalist,
    Publisher,
    Editor,
    PublisherJournalistMembership,
    PublisherInvite,
)


@dataclass
class Crumb:
    name: str
    url: Optional[str] = None

# Map view names to breadcrumb generation strategies.
# Each entry returns a list[Crumb] AFTER the implicit Home crumb.
# Functions receive the request and resolved kwargs (e.g., slug / pk)
# so they can fetch objects lazily only when required.


def _publisher_crumbs(request: HttpRequest, kwargs):
    slug = kwargs.get("slug")
    try:
        pub = Publisher.objects.only("name", "slug").get(slug=slug)
        return [Crumb(pub.name)]
    except Publisher.DoesNotExist:  # pragma: no cover - rare
        return []


def _journalist_crumbs(request: HttpRequest, kwargs):
    slug = kwargs.get("slug")
    try:
        j = Journalist.objects.only("name", "slug").get(slug=slug)
        user = getattr(j, "user", None)
        if user is not None and hasattr(user, "get_full_name"):
            name = user.get_full_name()
        else:
            name = str(j)
        return [Crumb(name)]
    except Journalist.DoesNotExist:  # pragma: no cover
        return []


def _article_detail_crumbs(request: HttpRequest, kwargs):
    pk = kwargs.get("pk")
    try:
        # NOTE: Removed invalid only() field lookups (publisher__slug/name) that prevented
        # breadcrumb generation for article detail pages. Keeping query simple.
        art = (
            Article.objects.select_related("publisher", "author")
            .only("title", "publisher", "author")
            .get(pk=pk)
        )
        pieces: List[Crumb] = []
        if art.publisher:
            pieces.append(Crumb(art.publisher.name, reverse("newsfeed:publisher", args=[art.publisher.slug])))
        pieces.append(Crumb(art.title))
        return pieces
    except Article.DoesNotExist:  # pragma: no cover
        return []


def _publisher_dashboard_crumbs(request: HttpRequest, kwargs):
    slug = kwargs.get("slug")
    try:
        pub = Publisher.objects.only("name", "slug").get(slug=slug)
        return [Crumb(pub.name, reverse("newsfeed:publisher", args=[pub.slug])), Crumb("Dashboard")]
    except Publisher.DoesNotExist:  # pragma: no cover
        return []


def _publisher_dashboard_section_crumbs(section_label: str):
    """Factory returning a builder that appends Dashboard + Section.
    For overview we keep existing two-level (Publisher > Dashboard) to avoid redundant label.
    For sub-sections we want: Home > Publisher (link) > Dashboard (link) > Section.
    """
    def _builder(request: HttpRequest, kwargs):
        slug = kwargs.get("slug")
        try:
            pub = Publisher.objects.only("name", "slug").get(slug=slug)
            return [
                Crumb(pub.name, reverse("newsfeed:publisher", args=[pub.slug])),
                Crumb("Dashboard", reverse("newsfeed:publisher_dashboard", args=[pub.slug])),
                Crumb(section_label),
            ]
        except Publisher.DoesNotExist:  # pragma: no cover
            return []
    return _builder


# Replace simple mappings for sub dashboard pages with section-specific versions
VIEW_CRUMB_BUILDERS = {
    "newsfeed:home": lambda r, k: [],
    "newsfeed:publisher": _publisher_crumbs,
    "newsfeed:journalist": _journalist_crumbs,
    "newsfeed:article_detail": _article_detail_crumbs,
    # User settings (centralized)
    # Home > Settings > Profile
    "newsfeed:user_settings": lambda r, k: [
        Crumb("Settings", reverse("newsfeed:user_settings")),
        Crumb("Profile"),
    ],
    # Home > Settings > Articles
    "newsfeed:user_settings_articles": lambda r, k: [
        Crumb("Settings", reverse("newsfeed:user_settings")),
        Crumb("Your Articles"),
    ],
    # Home > Settings > Subscriptions
    "newsfeed:user_settings_subscriptions": lambda r, k: [
        Crumb("Settings", reverse("newsfeed:user_settings")),
        Crumb("Subscriptions"),
    ],
    # Home > Settings > Jobs
    "newsfeed:user_settings_jobs": lambda r, k: [
        Crumb("Settings", reverse("newsfeed:user_settings")),
        Crumb("Jobs"),
    ],
    # Home > Settings > Display Picture
    "newsfeed:user_settings_photo": lambda r, k: [
        Crumb("Settings", reverse("newsfeed:user_settings")),
        Crumb("Display Picture"),
    ],
    # Overview (no extra section crumb)
    "newsfeed:publisher_dashboard": _publisher_dashboard_crumbs,
    # Section pages (add final crumb)
    "newsfeed:publisher_dashboard_editors": _publisher_dashboard_section_crumbs("Editors"),
    "newsfeed:publisher_dashboard_journalists": _publisher_dashboard_section_crumbs("Journalists"),
    "newsfeed:publisher_dashboard_articles": _publisher_dashboard_section_crumbs("Articles"),
    "newsfeed:publisher_dashboard_readers": _publisher_dashboard_section_crumbs("Readers"),
    "newsfeed:add_article": lambda r, k: [Crumb("New Article")],
    "newsfeed:create_publisher": lambda r, k: [Crumb("Create Publisher")],
    "newsfeed:login": lambda r, k: [Crumb("Login")],
}

HOME_CRUMB = Crumb("Home", url="/")


def auto_breadcrumbs(request: HttpRequest):
    """Context processor: builds breadcrumbs for the current resolved view.

    Exposes 'auto_breadcrumbs' as a list[Crumb].
    If a template already defines a breadcrumbs block it can still use this list.
    """
    try:
        resolver_match = resolve(request.path_info)
    except Resolver404:
        return {"auto_breadcrumbs": [HOME_CRUMB]}

    view_name = resolver_match.view_name or ""
    builder = VIEW_CRUMB_BUILDERS.get(view_name)
    crumbs: List[Crumb] = [HOME_CRUMB]
    if builder:
        try:
            crumbs.extend(builder(request, resolver_match.kwargs))
        except Exception:  # pragma: no cover - fail-safe
            pass
    return {"auto_breadcrumbs": crumbs}


def user_publishers(request: HttpRequest):
    """Provide a list of publishers and posting capability for the current user.

    Returns:
    - user_publishers: list of { name, slug, roles: [friendly], can_submit: bool }
    - user_can_submit_articles: bool, true if user has any active membership (controls independent/new links)
    """
    user = getattr(request, "user", None)
    if not getattr(user, "is_authenticated", False):
        return {"user_publishers": [], "user_can_submit_articles": False}

    pubs = {}
    # Editor roles (no posting right implied)
    for e in Editor.objects.filter(user=user).select_related("publisher"):
        p = e.publisher
        entry = pubs.setdefault(p.slug, {"name": p.name, "slug": p.slug, "roles": set(), "can_submit": False})
        entry["roles"].add("admin" if e.is_publisher_admin else "editor")

    # Active memberships grant posting rights and journalist role
    mem_qs = PublisherJournalistMembership.objects.filter(user=user, is_active=True).select_related("publisher")
    for m in mem_qs:
        p = m.publisher
        entry = pubs.setdefault(p.slug, {"name": p.name, "slug": p.slug, "roles": set(), "can_submit": False})
        entry["roles"].add("journalist")
        entry["can_submit"] = True

    role_label_order = ["admin", "editor", "journalist"]
    role_friendly = {"admin": "Admin", "editor": "Editor", "journalist": "Journalist"}
    output = []
    for slug, data in pubs.items():
        roles = list(data.get("roles", []))
        roles.sort(key=lambda r: role_label_order.index(r))
        output.append({
            "name": data["name"],
            "slug": slug,
            "roles": [role_friendly[r] for r in roles],
            "can_submit": bool(data.get("can_submit")),
        })
    output.sort(key=lambda d: d["name"].lower())
    return {"user_publishers": output, "user_can_submit_articles": mem_qs.exists()}


def pending_invites_count(request: HttpRequest):
    """Expose the count of pending invites for the logged-in user for quick navbar badges."""
    user = getattr(request, "user", None)
    if not getattr(user, "is_authenticated", False):
        return {"pending_invites_count": 0}
    cnt = PublisherInvite.objects.filter(invited_user=user, status=PublisherInvite.Status.PENDING).count()
    return {"pending_invites_count": cnt}
