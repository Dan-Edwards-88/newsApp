"""Publisher-facing views: public page and editor dashboard sections.

These views cover the publisher homepage, subscription toggles, and
the per-publisher dashboard (overview, editors, journalists, articles,
readers).

Guidelines followed here:
- Scope all management actions to the current publisher.
- Gate admin-only actions behind `is_publisher_admin` (or superuser).
- Use messages + reverse() for feedback and navigation.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from typing import Any, Tuple, Optional

from django.contrib import messages
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseForbidden,
    HttpResponseRedirect,
)
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (
    EditorInviteForm,
    PublisherCreateForm,
    PublisherSettingsForm,
    TransferAdminForm,
    JournalistInviteForm,
)
from .models import (
    Article,
    Editor,
    Journalist,
    Publisher,
    PublisherInvite,
    PublisherJournalistApplication,
    Reader,
    PublisherJournalistMembership,
)


def _pkce_verifier() -> str:
    return secrets.token_urlsafe(64)


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).decode("utf-8").rstrip("=")


def _x_oauth_enabled() -> bool:
    return bool(
        getattr(settings, "X_CLIENT_ID", "")
        and getattr(settings, "X_REDIRECT_URI", "")
    )


@login_required
def create_publisher_view(request: HttpRequest) -> HttpResponse:
    """Create a Publisher and grant the creator admin editor rights.

    :param request: HTTP request object.
    :type request: HttpRequest
    :return: Rendered create form or redirect to dashboard.
    :rtype: HttpResponse

    If the user already has an editor role for the new publisher,
    promote to ``is_publisher_admin=True``; otherwise create a new
    Editor role.
    """
    # Pylance sometimes treats request.user as AnonymousUser; using a
    # local Any keeps type-checkers quiet
    user: Any = request.user
    if request.method == "POST":
        form = PublisherCreateForm(request.POST)
        if form.is_valid():
            publisher = form.save()
            # Auto create or update editor profile for user as admin
            # Create or promote an editor role for this publisher
            roles = getattr(user, "editor_roles", None)
            existing_role = None
            if roles:
                existing_role = roles.filter(publisher=publisher).first()
            if existing_role:
                if not existing_role.is_publisher_admin:
                    existing_role.is_publisher_admin = True
                    existing_role.save(update_fields=["is_publisher_admin"])
            else:
                Editor.objects.create(
                    user=user,
                    publisher=publisher,
                    is_publisher_admin=True,
                )
            User = get_user_model()
            if hasattr(User, "Role") and getattr(user, "role", None) != User.Role.EDITOR:
                user.role = User.Role.EDITOR
                user.save(update_fields=["role"])
            messages.success(
                request, "Publisher created and you are now its admin editor."
            )
            return HttpResponseRedirect(
                reverse("newsfeed:publisher_dashboard", args=[publisher.slug])
            )
    else:
        form = PublisherCreateForm()
    return render(request, "newsfeed/create_publisher.html", {"form": form})


def publisher_view(request: HttpRequest, slug: str) -> HttpResponse:
    """Public homepage: hero/featured/stream sections.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Publisher slug.
    :type slug: str
    :return: Rendered publisher homepage.
    :rtype: HttpResponse

    Also computes whether the current user is a contributor (editor or
    active journalist membership) and subscription state/counters.
    """
    publisher = Publisher.objects.filter(slug=slug).first()
    if not publisher:
        messages.error(request, f"Publisher '{slug}' not found.")
        return HttpResponseRedirect(reverse("newsfeed:home"))
    q = request.GET.get("q", "")
    articles = Article.objects.filter(approved=True, publisher=publisher)
    if q:
        articles = articles.filter(
            Q(title__icontains=q)
            | Q(summary__icontains=q)
            | Q(content__icontains=q)
        )
    articles = articles.select_related("publisher", "author").order_by(
        "-published_date"
    )
    # Capability and stats
    can_submit = False
    is_contributor = False
    is_subscribed = False
    subscriber_count = 0
    if request.user.is_authenticated:
        roles = getattr(request.user, "editor_roles", None)
        if roles and roles.filter(publisher=publisher).exists():
            is_contributor = True
        has_active_membership = PublisherJournalistMembership.objects.filter(
            user=request.user, publisher=publisher, is_active=True
        ).exists()
        can_submit = bool(has_active_membership)
        is_contributor = bool(is_contributor or can_submit)
        rp = getattr(request.user, "reader_profile", None)
        if rp:
            is_subscribed = rp.subscriptions.filter(pk=publisher.pk).exists()
    subscriber_count = Reader.objects.filter(subscriptions=publisher).count()

    art_list = list(articles)
    hero = art_list[0] if len(art_list) > 0 else None
    featured = art_list[1:5] if len(art_list) > 1 else []
    grid_items = art_list[5:] if len(art_list) > 5 else []
    just_in = art_list[:8]

    from django.utils.text import slugify as _slug

    def _ensure_meta(_a):
        label = None
        pill_class = ""
        tags_val = getattr(_a, "tags", None) or ""
        tags_list = [t.strip() for t in tags_val.split(",") if t and t.strip()]
        if tags_list:
            label = tags_list[0]
            pill_class = f"topic-{_slug(label)}"
        if not label:
            author = getattr(_a, "author", None)
            label = getattr(author, "public_name", None) or "News"
            pill_class = "topic-author"
        setattr(_a, "pill_label", label)
        setattr(_a, "pill_class", pill_class)
        setattr(_a, "tags_list", tags_list)

    for _a in art_list:
        _ensure_meta(_a)

    ctx = {
        "view": "publisher",
        "publisher": publisher,
        "q": q,
        "can_submit": can_submit,
        "is_contributor": is_contributor,
        "is_subscribed": is_subscribed,
        "subscriber_count": subscriber_count,
        "hero": hero,
        "featured": featured,
        "grid_items": grid_items,
        "just_in": just_in,
        "stream": art_list,
        "articles": articles,
    }
    return render(request, "newsfeed/publisher_home.html", ctx)


@login_required
@require_POST
def subscribe_publisher_view(request: HttpRequest, slug: str) -> HttpResponse:
    """Subscribe the current user (Reader) to a publisher.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Publisher slug.
    :type slug: str
    :return: JSON for XHR or redirect response.
    :rtype: HttpResponse

    Creates a minimal Reader profile first if the user doesn't have one
    yet. Returns JSON for XHR; otherwise flashes a message and redirects.
    """
    publisher = get_object_or_404(Publisher, slug=slug)
    # Local alias to appease static analyzers about AnonymousUser
    user: Any = request.user
    reader = getattr(user, "reader_profile", None)
    if not reader:
        reader, _ = Reader.objects.get_or_create(user=user)
    reader.subscriptions.add(publisher)
    count = Reader.objects.filter(subscriptions=publisher).count()
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        from django.http import JsonResponse

        return JsonResponse({"ok": True, "subscribed": True, "count": count})
    messages.success(request, f"Subscribed to {publisher.name}.")
    return HttpResponseRedirect(
        reverse("newsfeed:publisher", args=[publisher.slug])
    )


@login_required
@require_POST
def unsubscribe_publisher_view(
    request: HttpRequest, slug: str
) -> HttpResponse:
    """Unsubscribe the current user (Reader) from a publisher.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Publisher slug.
    :type slug: str
    :return: JSON for XHR or redirect response.
    :rtype: HttpResponse
    """
    publisher = get_object_or_404(Publisher, slug=slug)
    reader = getattr(request.user, "reader_profile", None)
    if reader:
        reader.subscriptions.remove(publisher)
    count = Reader.objects.filter(subscriptions=publisher).count()
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        from django.http import JsonResponse

        return JsonResponse({"ok": True, "subscribed": False, "count": count})
    messages.info(request, f"Unsubscribed from {publisher.name}.")
    return HttpResponseRedirect(
        reverse("newsfeed:publisher", args=[publisher.slug])
    )


def _dashboard_common(
    request: HttpRequest, slug: str
) -> Tuple[Publisher, Any, Any, bool, bool, Optional[HttpResponse]]:
    """Fetch publisher and evaluate the current user's editor role.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Publisher slug.
    :type slug: str
    :return: Tuple of (publisher, roles_qs, role_for_pub, has_role,
        has_admin, denied).
    :rtype: tuple

    If access is denied, ``denied`` holds an ``HttpResponseForbidden``
    instance to return.
    """
    publisher = get_object_or_404(Publisher, slug=slug)
    roles = getattr(request.user, "editor_roles", None)
    has_admin = False
    has_role = False
    role_for_pub = None
    if roles:
        role_for_pub = roles.filter(publisher=publisher).first()
        if role_for_pub:
            has_role = True
            has_admin = role_for_pub.is_publisher_admin
    if not (request.user.is_superuser or has_role):
        return (
            publisher,
            roles,
            role_for_pub,
            has_role,
            has_admin,
            HttpResponseForbidden(
                "You are not allowed to access this dashboard."
            ),
        )
    return publisher, roles, role_for_pub, has_role, has_admin, None


@login_required
def publisher_dashboard_overview_view(
    request: HttpRequest, slug: str
) -> HttpResponse:
    """Overview section: basic settings and admin transfer.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Publisher slug.
    :type slug: str
    :return: Rendered dashboard section or redirect.
    :rtype: HttpResponse

    Non-admin editors are redirected to the Articles section for a
    narrower view.
    """
    publisher, roles, role_for_pub, has_role, has_admin, denied = (
        _dashboard_common(request, slug)
    )
    if denied:
        return denied
    if not (has_admin or request.user.is_superuser):
        return HttpResponseRedirect(
            reverse(
                "newsfeed:publisher_dashboard_articles", args=[publisher.slug]
            )
        )
    settings_form = PublisherSettingsForm(instance=publisher)
    transfer_form = TransferAdminForm(publisher=publisher)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "update_settings":
            if has_admin or request.user.is_superuser:
                settings_form = PublisherSettingsForm(
                    request.POST, instance=publisher
                )
                if settings_form.is_valid():
                    settings_form.save()
                    messages.success(request, "Settings updated.")
                return HttpResponseRedirect(
                    reverse(
                        "newsfeed:publisher_dashboard", args=[publisher.slug]
                    )
                )
            messages.error(request, "You are not allowed to update settings.")
        elif action == "transfer_admin":
            if has_admin or request.user.is_superuser:
                transfer_form = TransferAdminForm(
                    request.POST, publisher=publisher
                )
                if transfer_form.is_valid():
                    new_admin_user_id = transfer_form.cleaned_data.get(
                        "new_admin"
                    )
                    new_admin_user = get_object_or_404(
                        Editor, publisher=publisher, user_id=new_admin_user_id
                    )
                    Editor.objects.filter(
                        publisher=publisher, is_publisher_admin=True
                    ).update(is_publisher_admin=False)
                    new_admin_user.is_publisher_admin = True
                    new_admin_user.save(update_fields=["is_publisher_admin"])
                    messages.success(request, "Master admin transferred.")
                return HttpResponseRedirect(
                    reverse(
                        "newsfeed:publisher_dashboard", args=[publisher.slug]
                    )
                )
            messages.error(request, "You are not allowed to transfer admin.")
    pending_articles_count = Article.objects.filter(
        publisher=publisher, approved=False, requires_review=True
    ).count()
    ctx = {
        "publisher": publisher,
        "active_section": "overview",
        "section_title": "Overview",
        "settings_form": settings_form,
        "transfer_form": transfer_form,
        "can_admin": bool(has_admin or request.user.is_superuser),
        "pending_articles_count": pending_articles_count,
        "x_oauth_enabled": _x_oauth_enabled(),
        "x_connected": bool(getattr(publisher, "x_access_token", "")),
        "x_handle": getattr(publisher, "x_handle", ""),
    }
    return render(request, "newsfeed/dashboard/overview.html", ctx)


@login_required
def publisher_x_connect_view(request: HttpRequest, slug: str) -> HttpResponse:
    publisher, _roles, role_for_pub, _has_role, has_admin, denied = (
        _dashboard_common(request, slug)
    )
    if denied:
        return denied
    if not (has_admin or request.user.is_superuser):
        return HttpResponseForbidden("Only publisher admins can connect X.")
    if not _x_oauth_enabled():
        messages.error(request, "X OAuth is not configured.")
        return HttpResponseRedirect(
            reverse("newsfeed:publisher_dashboard", args=[publisher.slug])
        )
    state = secrets.token_urlsafe(32)
    verifier = _pkce_verifier()
    challenge = _pkce_challenge(verifier)
    state_map = request.session.get("x_oauth_pub_state_map", {})
    verifier_map = request.session.get("x_oauth_pub_verifier_map", {})
    state_map[state] = publisher.pk
    verifier_map[state] = verifier
    request.session["x_oauth_pub_state_map"] = state_map
    request.session["x_oauth_pub_verifier_map"] = verifier_map
    scopes = getattr(settings, "X_OAUTH_SCOPES", "")
    params = {
        "response_type": "code",
        "client_id": settings.X_CLIENT_ID,
        "redirect_uri": settings.X_REDIRECT_URI,
        "scope": scopes,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    from urllib.parse import urlencode

    url = f"{settings.X_OAUTH_AUTHORIZE_URL}?{urlencode(params)}"
    return HttpResponseRedirect(url)


@login_required
def publisher_x_callback_view(request: HttpRequest) -> HttpResponse:
    if not _x_oauth_enabled():
        messages.error(request, "X OAuth is not configured.")
        return HttpResponseRedirect(
            reverse("newsfeed:home")
        )
    code = request.GET.get("code")
    state = request.GET.get("state")
    state_map = request.session.get("x_oauth_pub_state_map", {})
    verifier_map = request.session.get("x_oauth_pub_verifier_map", {})
    publisher_id = state_map.pop(state, None) if state else None
    verifier = verifier_map.pop(state, None) if state else None
    request.session["x_oauth_pub_state_map"] = state_map
    request.session["x_oauth_pub_verifier_map"] = verifier_map
    if not code or not state or not publisher_id or not verifier:
        messages.error(request, "Invalid X OAuth response.")
        return HttpResponseRedirect(reverse("newsfeed:home"))

    publisher = Publisher.objects.filter(pk=publisher_id).first()
    if not publisher:
        messages.error(request, "Publisher not found.")
        return HttpResponseRedirect(reverse("newsfeed:home"))

    is_admin = bool(request.user.is_superuser)
    if not is_admin:
        is_admin = Editor.objects.filter(
            user=request.user,
            publisher=publisher,
            is_publisher_admin=True,
        ).exists()
    if not is_admin:
        return HttpResponseForbidden("Only publisher admins can connect X.")

    try:
        import requests

        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings.X_REDIRECT_URI,
            "client_id": settings.X_CLIENT_ID,
            "code_verifier": verifier,
        }
        auth = None
        if getattr(settings, "X_CLIENT_SECRET", ""):
            auth = (settings.X_CLIENT_ID, settings.X_CLIENT_SECRET)
        resp = requests.post(
            settings.X_OAUTH_TOKEN_URL,
            data=data,
            auth=auth,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=15,
        )
        resp.raise_for_status()
        payload = resp.json()
        access_token = payload.get("access_token", "")
        refresh_token = payload.get("refresh_token", "")
        expires_in = payload.get("expires_in")
        scope = payload.get("scope", "")
        if access_token:
            publisher.x_access_token = access_token
            publisher.x_refresh_token = refresh_token or ""
            publisher.x_token_scopes = scope or ""
            if expires_in:
                publisher.x_token_expires_at = timezone.now() + timezone.timedelta(
                    seconds=int(expires_in)
                )
            # Fetch X username for display
            try:
                me_resp = requests.get(
                    f"{settings.X_API_BASE_URL}/users/me",
                    headers={"Authorization": f"Bearer {access_token}"},
                    timeout=10,
                )
                me_resp.raise_for_status()
                me_data = me_resp.json().get("data", {})
                username = (me_data.get("username") or "").lstrip("@")
                if username:
                    publisher.x_handle = username
            except Exception:
                pass
            publisher.save(
                update_fields=[
                    "x_access_token",
                    "x_refresh_token",
                    "x_token_expires_at",
                    "x_token_scopes",
                    "x_handle",
                ]
            )
            messages.success(request, "Publisher X account connected.")
        else:
            messages.error(request, "X did not return an access token.")
    except Exception:
        messages.error(request, "X OAuth failed. Please try again.")
    return HttpResponseRedirect(
        reverse("newsfeed:publisher_dashboard", args=[publisher.slug])
    )


@login_required
def publisher_x_disconnect_view(
    request: HttpRequest, slug: str
) -> HttpResponse:
    publisher, _roles, role_for_pub, _has_role, has_admin, denied = (
        _dashboard_common(request, slug)
    )
    if denied:
        return denied
    if not (has_admin or request.user.is_superuser):
        return HttpResponseForbidden("Only publisher admins can disconnect X.")
    publisher.x_access_token = ""
    publisher.x_refresh_token = ""
    publisher.x_token_scopes = ""
    publisher.x_token_expires_at = None
    publisher.x_handle = ""
    publisher.save(
        update_fields=[
            "x_access_token",
            "x_refresh_token",
            "x_token_scopes",
            "x_token_expires_at",
            "x_handle",
        ]
    )
    messages.info(request, "Publisher X account disconnected.")
    return HttpResponseRedirect(
        reverse("newsfeed:publisher_dashboard", args=[publisher.slug])
    )


@login_required
def publisher_dashboard_editors_view(
    request: HttpRequest, slug: str
) -> HttpResponse:
    """Manage editors: invite, cancel invites, and remove non-admins.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Publisher slug.
    :type slug: str
    :return: Rendered dashboard section or redirect.
    :rtype: HttpResponse
    """
    publisher, roles, role_for_pub, has_role, has_admin, denied = (
        _dashboard_common(request, slug)
    )
    if denied:
        return denied
    if not (has_admin or request.user.is_superuser):
        return HttpResponseForbidden(
            "Only the master editor can manage editors."
        )
    editor_invite_form = EditorInviteForm()
    pending_invites = PublisherInvite.objects.filter(
        publisher=publisher,
        role_type=PublisherInvite.RoleType.EDITOR,
        status=PublisherInvite.Status.PENDING,
    ).select_related("invited_user")
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "invite_editor":
            if not (has_admin or request.user.is_superuser):
                messages.error(
                    request, "You are not allowed to invite editors."
                )
                return HttpResponseRedirect(
                    reverse(
                        "newsfeed:publisher_dashboard_editors",
                        args=[publisher.slug],
                    )
                )
            editor_invite_form = EditorInviteForm(request.POST)
            if editor_invite_form.is_valid():
                user = editor_invite_form.find_user()
                if editor_invite_form.already_editor(publisher):
                    messages.error(
                        request,
                        "User is already an editor for this publisher.",
                    )
                    return HttpResponseRedirect(
                        reverse(
                            "newsfeed:publisher_dashboard_editors",
                            args=[publisher.slug],
                        )
                    )
                if not user:
                    messages.error(
                        request, "User not found by that username/email."
                    )
                else:
                    inv, created = PublisherInvite.objects.get_or_create(
                        publisher=publisher,
                        invited_user=user,
                        role_type=PublisherInvite.RoleType.EDITOR,
                    )
                    if not created:
                        if inv.status != PublisherInvite.Status.PENDING:
                            inv.reset_pending()
                            messages.info(request, "Editor invite re-sent.")
                            inv.queue_email()
                        else:
                            messages.info(request, "Invite already pending.")
                    else:
                        messages.success(request, "Editor invite sent.")
                        inv.queue_email()
            return HttpResponseRedirect(
                reverse(
                    "newsfeed:publisher_dashboard_editors",
                    args=[publisher.slug],
                )
            )
        elif action == "cancel_invite":
            if not (has_admin or request.user.is_superuser):
                messages.error(
                    request, "You are not allowed to cancel invites."
                )
                return HttpResponseRedirect(
                    reverse(
                        "newsfeed:publisher_dashboard_editors",
                        args=[publisher.slug],
                    )
                )
            invite_id = request.POST.get("invite_id")
            inv = PublisherInvite.objects.filter(
                pk=invite_id,
                publisher=publisher,
                role_type=PublisherInvite.RoleType.EDITOR,
                status=PublisherInvite.Status.PENDING,
            ).first()
            if inv:
                inv.mark_status(PublisherInvite.Status.CANCELED)
                messages.success(request, "Invite canceled.")
            return HttpResponseRedirect(
                reverse(
                    "newsfeed:publisher_dashboard_editors",
                    args=[publisher.slug],
                )
            )
        elif action == "remove_editor":
            if not (has_admin or request.user.is_superuser):
                messages.error(
                    request, "You are not allowed to remove editors."
                )
                return HttpResponseRedirect(
                    reverse(
                        "newsfeed:publisher_dashboard_editors",
                        args=[publisher.slug],
                    )
                )
            editor_id = request.POST.get("editor_id")
            if editor_id:
                editor = Editor.objects.filter(
                    pk=editor_id, publisher=publisher
                ).first()
                if editor:
                    if editor.is_publisher_admin:
                        messages.error(
                            request,
                            "Cannot remove the master admin; transfer admin role first.",
                        )
                    else:
                        editor.delete()
                        messages.success(request, "Editor removed.")
            return HttpResponseRedirect(
                reverse(
                    "newsfeed:publisher_dashboard_editors",
                    args=[publisher.slug],
                )
            )
    editors = Editor.objects.filter(publisher=publisher).select_related("user")
    pending_articles_count = Article.objects.filter(
        publisher=publisher, approved=False, requires_review=True
    ).count()
    ctx = {
        "publisher": publisher,
        "active_section": "editors",
        "section_title": "Editors",
        "editors": editors,
        "editor_invite_form": editor_invite_form,
        "pending_editor_invites": pending_invites,
        "can_admin": bool(has_admin or request.user.is_superuser),
        "pending_articles_count": pending_articles_count,
    }
    return render(request, "newsfeed/dashboard/editors.html", ctx)


@login_required
def publisher_dashboard_journalists_view(
    request: HttpRequest, slug: str
) -> HttpResponse:
    """Manage journalists: decide on applications and invites.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Publisher slug.
    :type slug: str
    :return: Rendered dashboard section or redirect.
    :rtype: HttpResponse

    Admins can approve or reject applications. Both admins and editors
    can invite.
    """
    publisher, roles, role_for_pub, has_role, has_admin, denied = (
        _dashboard_common(request, slug)
    )
    if denied:
        return denied
    journalist_invite_form = JournalistInviteForm()
    pending_invites = PublisherInvite.objects.filter(
        publisher=publisher,
        role_type=PublisherInvite.RoleType.JOURNALIST,
        status=PublisherInvite.Status.PENDING,
    ).select_related("invited_user")
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "self_add":
            if not (has_admin or request.user.is_superuser):
                messages.error(
                    request, "You are not allowed to add yourself."
                )
                return HttpResponseRedirect(
                    reverse(
                        "newsfeed:publisher_dashboard_journalists",
                        args=[publisher.slug],
                    )
                )
            # Ensure journalist profile exists
            jp = getattr(request.user, "journalist_profile", None)
            if not jp:
                jp = Journalist.objects.create(user=request.user, bio="")
            # Ensure approved application exists for display
            app = PublisherJournalistApplication.objects.filter(
                journalist=jp, publisher=publisher
            ).first()
            if not app:
                app = PublisherJournalistApplication.objects.create(
                    journalist=jp,
                    publisher=publisher,
                    status=PublisherJournalistApplication.Status.APPROVED,
                    decided_at=timezone.now(),
                )
            elif app.status != PublisherJournalistApplication.Status.APPROVED:
                app.status = PublisherJournalistApplication.Status.APPROVED
                app.decided_at = timezone.now()
                app.save(update_fields=["status", "decided_at", "updated_at"])
            # Ensure membership exists and is active
            mem, created = PublisherJournalistMembership.objects.get_or_create(
                user=request.user,
                publisher=publisher,
                defaults={
                    "is_active": True,
                    "source": PublisherJournalistMembership.Source.SELF_ADD,
                },
            )
            if not created and not mem.is_active:
                mem.activate(source=PublisherJournalistMembership.Source.SELF_ADD)
            # Create/accept invite for visibility
            inv, inv_created = PublisherInvite.objects.get_or_create(
                publisher=publisher,
                invited_user=request.user,
                role_type=PublisherInvite.RoleType.JOURNALIST,
            )
            if inv.status != PublisherInvite.Status.ACCEPTED:
                inv.mark_status(PublisherInvite.Status.ACCEPTED)
            messages.success(
                request, "You are now a journalist for this publisher."
            )
            return HttpResponseRedirect(
                reverse(
                    "newsfeed:publisher_dashboard_journalists",
                    args=[publisher.slug],
                )
            )
        if action in {"approve", "reject"}:
            if not (has_admin or request.user.is_superuser):
                messages.error(
                    request, "You are not allowed to decide on applications."
                )
                return HttpResponseRedirect(
                    reverse(
                        "newsfeed:publisher_dashboard_journalists",
                        args=[publisher.slug],
                    )
                )
            app_id = request.POST.get("application_id")
            if app_id:
                app = get_object_or_404(
                    PublisherJournalistApplication,
                    pk=app_id,
                    publisher=publisher,
                )
                if app.status == app.Status.PENDING:
                    if action == "approve":
                        app.status = app.Status.APPROVED_AWAITING_ACCEPT
                        app.decided_at = timezone.now()
                        app.save(
                            update_fields=[
                                "status",
                                "decided_at",
                                "updated_at",
                            ]
                        )
                        target_user = getattr(
                            getattr(app, "journalist", None), "user", None
                        )
                        inv, created = PublisherInvite.objects.get_or_create(
                            publisher=publisher,
                            invited_user=target_user,
                            role_type=PublisherInvite.RoleType.JOURNALIST,
                            defaults={
                                "originating_application": app,
                                "initiated_by_user": True,
                            },
                        )
                        if (
                            not created
                            and inv.status != PublisherInvite.Status.PENDING
                        ):
                            PublisherInvite.objects.filter(pk=inv.pk).update(
                                status=PublisherInvite.Status.PENDING,
                                originating_application=app,
                                initiated_by_user=True,
                            )
                            inv.refresh_from_db()
                            messages.info(
                                request, "Previous invite re-opened."
                            )
                        else:
                            if created:
                                messages.info(
                                    request,
                                    "Invite created awaiting acceptance.",
                                )
                    else:  # reject
                        decline_reason = request.POST.get(
                            "decline_reason", ""
                        ).strip()
                        app.status = app.Status.REJECTED
                        app.decided_at = timezone.now()
                        if decline_reason:
                            app.decline_reason = decline_reason
                            app.save(
                                update_fields=[
                                    "status",
                                    "decided_at",
                                    "updated_at",
                                    "decline_reason",
                                ]
                            )
                        else:
                            app.save(
                                update_fields=[
                                    "status",
                                    "decided_at",
                                    "updated_at",
                                ]
                            )
                        messages.info(request, "Application rejected.")
            return HttpResponseRedirect(
                reverse(
                    "newsfeed:publisher_dashboard_journalists",
                    args=[publisher.slug],
                )
            )
        elif action == "invite_journalist":
            if not (has_role or request.user.is_superuser):
                messages.error(
                    request, "You are not allowed to invite journalists."
                )
                return HttpResponseRedirect(
                    reverse(
                        "newsfeed:publisher_dashboard_journalists",
                        args=[publisher.slug],
                    )
                )
            journalist_invite_form = JournalistInviteForm(request.POST)
            if journalist_invite_form.is_valid():
                user = journalist_invite_form.find_user()
                # Prevent self-invite by non-admins
                if user == request.user and not (
                    has_admin or request.user.is_superuser
                ):
                    messages.error(
                        request,
                        "You cannot invite yourself as a journalist.",
                    )
                    return HttpResponseRedirect(
                        reverse(
                            "newsfeed:publisher_dashboard_journalists",
                            args=[publisher.slug],
                        )
                    )
                if not user:
                    messages.error(
                        request, "User not found by that username/email."
                    )
                else:
                    inv, created = PublisherInvite.objects.get_or_create(
                        publisher=publisher,
                        invited_user=user,
                        role_type=PublisherInvite.RoleType.JOURNALIST,
                    )
                    if created:
                        messages.success(request, "Journalist invite sent.")
                        inv.queue_email()
                    elif inv.status != PublisherInvite.Status.PENDING:
                        inv.reset_pending()
                        messages.info(request, "Previous invite re-sent.")
                        inv.queue_email()
                    else:
                        messages.info(
                            request, "Invite already pending or exists."
                        )
            return HttpResponseRedirect(
                reverse(
                    "newsfeed:publisher_dashboard_journalists",
                    args=[publisher.slug],
                )
            )
        elif action == "cancel_invite":
            if not (has_admin or request.user.is_superuser):
                messages.error(
                    request, "You are not allowed to cancel invites."
                )
                return HttpResponseRedirect(
                    reverse(
                        "newsfeed:publisher_dashboard_journalists",
                        args=[publisher.slug],
                    )
                )
            invite_id = request.POST.get("invite_id")
            inv = PublisherInvite.objects.filter(
                pk=invite_id,
                publisher=publisher,
                role_type=PublisherInvite.RoleType.JOURNALIST,
                status=PublisherInvite.Status.PENDING,
            ).first()
            if inv:
                inv.mark_status(PublisherInvite.Status.CANCELED)
                messages.success(request, "Invite canceled.")
            return HttpResponseRedirect(
                reverse(
                    "newsfeed:publisher_dashboard_journalists",
                    args=[publisher.slug],
                )
            )
    pending_apps = PublisherJournalistApplication.objects.filter(
        publisher=publisher,
        status=PublisherJournalistApplication.Status.PENDING,
    ).select_related("journalist", "journalist__user")
    approved_apps = PublisherJournalistApplication.objects.filter(
        publisher=publisher,
        status__in=[
            PublisherJournalistApplication.Status.APPROVED,
            PublisherJournalistApplication.Status.APPROVED_AWAITING_ACCEPT,
        ],
    ).select_related("journalist", "journalist__user")
    # Hide self-add when already a journalist for this publisher
    has_active_membership = PublisherJournalistMembership.objects.filter(
        user=request.user, publisher=publisher, is_active=True
    ).exists()
    has_approved_app = PublisherJournalistApplication.objects.filter(
        journalist__user=request.user,
        publisher=publisher,
        status__in=[
            PublisherJournalistApplication.Status.APPROVED,
            PublisherJournalistApplication.Status.APPROVED_AWAITING_ACCEPT,
        ],
    ).exists()
    has_accepted_invite = PublisherInvite.objects.filter(
        invited_user=request.user,
        publisher=publisher,
        role_type=PublisherInvite.RoleType.JOURNALIST,
        status=PublisherInvite.Status.ACCEPTED,
    ).exists()
    self_add_allowed = bool(
        (has_admin or request.user.is_superuser)
        and not (has_active_membership or has_approved_app or has_accepted_invite)
    )
    pending_articles_count = Article.objects.filter(
        publisher=publisher, approved=False, requires_review=True
    ).count()
    ctx = {
        "publisher": publisher,
        "active_section": "journalists",
        "section_title": "Journalists",
        "pending_apps": pending_apps,
        "approved_apps": approved_apps,
        "journalist_invite_form": journalist_invite_form,
        "pending_journalist_invites": pending_invites,
        "can_admin": bool(has_admin or request.user.is_superuser),
        "self_add_allowed": self_add_allowed,
        "pending_articles_count": pending_articles_count,
    }
    return render(request, "newsfeed/dashboard/journalists.html", ctx)


@login_required
def publisher_dashboard_articles_view(
    request: HttpRequest, slug: str
) -> HttpResponse:
    """Articles section: approve pending and list recent articles.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Publisher slug.
    :type slug: str
    :return: Rendered dashboard section or redirect.
    :rtype: HttpResponse
    """
    publisher, roles, role_for_pub, has_role, has_admin, denied = (
        _dashboard_common(request, slug)
    )
    if denied:
        return denied
    if request.method == "POST":
        if request.POST.get("action") == "approve_article":
            article_id = request.POST.get("article_id")
            if article_id:
                article = get_object_or_404(
                    Article, pk=article_id, publisher=publisher
                )
                if not article.approved:
                    article.approved = True
                    if role_for_pub:
                        article.approved_by = role_for_pub
                    article.save(
                        update_fields=[
                            "approved",
                            "approved_by",
                            "updated_date",
                        ]
                    )
                    messages.success(request, f"Approved: {article.title}")
            return HttpResponseRedirect(
                reverse(
                    "newsfeed:publisher_dashboard_articles",
                    args=[publisher.slug],
                )
            )
    pending_articles = (
        Article.objects.filter(
            publisher=publisher, approved=False, requires_review=True
        )
        .select_related("author")
        .order_by("-published_date")
    )
    recent_articles = (
        Article.objects.filter(publisher=publisher)
        .select_related("author")
        .order_by("-updated_date")[:25]
    )
    pending_articles_count = pending_articles.count()
    ctx = {
        "publisher": publisher,
        "active_section": "articles",
        "section_title": "Articles",
        "pending_articles": pending_articles,
        "recent_articles": recent_articles,
        "can_admin": bool(has_admin or request.user.is_superuser),
        "pending_articles_count": pending_articles_count,
    }
    return render(request, "newsfeed/dashboard/articles.html", ctx)


@login_required
def publisher_dashboard_readers_view(
    request: HttpRequest, slug: str
) -> HttpResponse:
    """Readers section: show subscribers for this publisher.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Publisher slug.
    :type slug: str
    :return: Rendered dashboard section or redirect.
    :rtype: HttpResponse
    """
    publisher, roles, role_for_pub, has_role, has_admin, denied = (
        _dashboard_common(request, slug)
    )
    if denied:
        return denied
    subscribers = Reader.objects.filter(subscriptions=publisher).select_related(
        "user"
    ).order_by("user__first_name", "user__last_name", "user__username")
    pending_articles_count = Article.objects.filter(
        publisher=publisher, approved=False, requires_review=True
    ).count()
    ctx = {
        "publisher": publisher,
        "active_section": "readers",
        "section_title": "Readers",
        "subscribers": subscribers,
        "can_admin": bool(has_admin or request.user.is_superuser),
        "pending_articles_count": pending_articles_count,
    }
    return render(request, "newsfeed/dashboard/readers.html", ctx)
