"""Public-facing views for the newsfeed app.

These views cover authentication, user settings, article listing/detail,
and lightweight JSON endpoints for thumbs and comment votes. Conventions
used here include keeping queries lean with ``select_related()``, using
messages with ``reverse()`` instead of hardcoded URLs, and avoiding
manual changes to ``Article.updated_date`` unless content changes.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from io import BytesIO
from typing import Optional, Any

from PIL import Image

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import (
    authenticate,
    get_user_model,
    login,
    logout,
    update_session_auth_hash,
)
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseRedirect,
    HttpResponseForbidden,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from django.core.files.base import ContentFile

from .models import (
    Article,
    Publisher,
    PublisherJournalistApplication,
    Editor,
    Journalist,
    Reader,
    Comments,
    Thumbs,
    PublisherInvite,
    CommentVote,
    PublisherJournalistMembership,
)

from .forms import (
    CommentForm,
    AuthenticationForm,
    ReaderSignupForm,
    ProfileUpdateForm,
    ReaderProfileForm,
    FloatingPasswordChangeForm,
)


logger = logging.getLogger(__name__)

# UI threshold for greying comments when downvotes outweigh upvotes.
COMMENT_GREY_THRESHOLD: int = 3


def _can_moderate_comments(user, article) -> bool:
    """Check if user can moderate comments on an article.

    :param user: User instance to evaluate.
    :type user: Any
    :param article: Article instance.
    :type article: Article
    :return: ``True`` if moderation is allowed.
    :rtype: bool

    Returns True if user is a superuser, or if they are an editor for the
    article's publisher with the ``can_moderate_comment`` permission.
    """
    if getattr(user, "is_superuser", False):
        return True
    if not getattr(user, "is_authenticated", False):
        return False
    if getattr(article, "publisher", None) is None:
        return False
    if not user.has_perm("newsfeed.can_moderate_comment"):
        return False
    editor_roles = getattr(user, "editor_roles", None)
    if editor_roles is None:
        return False
    pub_id = getattr(article, "publisher_id", None)
    return any(
        getattr(r, "publisher_id", None) == pub_id
        for r in editor_roles.all()
    )


def _resample_filter() -> int:
    """Pick the best available Pillow resampling filter.

    :return: Resampling constant compatible with the installed Pillow.
    :rtype: int

    Pillow changed constants across versions; try LANCZOS first, then
    fall back.
    """
    try:
        # Pillow >= 9.1
        resampling_cls = getattr(Image, "Resampling", Image)
        for name in (
            "LANCZOS",
            "ANTIALIAS",
            "BICUBIC",
            "BILINEAR",
            "BOX",
            "NEAREST",
        ):
            f = getattr(resampling_cls, name, None)
            if f is not None:
                return f  # type: ignore[return-value]
    except Exception:
        pass
    # Last-resort numeric constant for NEAREST
    return 1


# Cache the chosen resample filter once per process.
RESAMPLE_FILTER: int = _resample_filter()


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


def _ensure_reader_profile(user) -> Optional[Reader]:
    """Ensure the authenticated user has a Reader profile.

    :param user: User instance to verify.
    :type user: Any
    :return: Reader profile instance, or ``None`` if anonymous.
    :rtype: Optional[Reader]
    """
    if not getattr(user, "is_authenticated", False):
        return None
    existing = getattr(user, "reader_profile", None)
    if existing:
        return existing
    reader, _created = Reader.objects.get_or_create(user=user)
    return reader


def login_view(request: HttpRequest) -> HttpResponse:
    """Log the user in using email + password.

    :param request: HTTP request object.
    :type request: HttpRequest
    :return: Rendered login form or redirect response.
    :rtype: HttpResponse

    The form captures an email; we resolve the corresponding username
    and pass that to Django's ``authenticate()``.
    """
    if request.user.is_authenticated:
        return HttpResponseRedirect(reverse("newsfeed:home"))

    if request.method == "POST":
        form = AuthenticationForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data.get("email")
            password = form.cleaned_data.get("password")
            # Resolve username by email, then authenticate
            User = get_user_model()
            username = (
                User.objects.filter(email__iexact=email)
                .values_list("username", flat=True)
                .first()
            )
            user = (
                authenticate(request, username=username, password=password)
                if username
                else None
            )
            if user is not None:
                login(request, user)
                messages.success(
                    request, f"Welcome back, {user.get_username()}!"
                )
                return HttpResponseRedirect(reverse("newsfeed:home"))
            else:
                messages.error(request, "Invalid email or password.")
    else:
        form = AuthenticationForm()
    return render(request, "newsfeed/auth/login.html", {"form": form})


@login_required
def logout_view(request: HttpRequest) -> HttpResponse:
    """Log the current user out and redirect to the home page.

    :param request: HTTP request object.
    :type request: HttpRequest
    :return: Redirect response to home.
    :rtype: HttpResponse
    """
    logout(request)
    messages.info(request, "You have been signed out.")
    return HttpResponseRedirect(reverse("newsfeed:home"))


def reader_signup_view(request: HttpRequest) -> HttpResponse:
    """Register a new Reader account and log them in.

    :param request: HTTP request object.
    :type request: HttpRequest
    :return: Rendered signup form or redirect response.
    :rtype: HttpResponse

    Creates a Django user + Reader profile from name/email/password, then
    signs the user in and redirects to the home page.
    """
    if request.user.is_authenticated:
        return HttpResponseRedirect(reverse("newsfeed:home"))
    if request.method == "POST":
        form = ReaderSignupForm(request.POST)
        if form.is_valid():
            User = get_user_model()
            email = form.cleaned_data["email"].strip().lower()
            name = form.cleaned_data["name"].strip()
            password = form.cleaned_data["password1"]
            base_username = email[:150] or "user"
            username = base_username
            i = 1
            while User.objects.filter(username=username).exists():
                i += 1
                suffix = f"-{i}"
                username = base_username[: 150 - len(suffix)] + suffix
            # Attempt to split name into first/last
            first_name, last_name = "", ""
            if name:
                parts = name.split()
                first_name = parts[0]
                if len(parts) > 1:
                    last_name = " ".join(parts[1:])
            user = User.objects.create_user(
                username=username,
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
            )
            if hasattr(User, "Role"):
                user.role = User.Role.READER
                user.save(update_fields=["role"])
            # Create Reader profile
            Reader.objects.create(user=user)
            login(request, user)
            messages.success(
                request, "Welcome! Your NewsApp account is ready."
            )
            return HttpResponseRedirect(reverse("newsfeed:home"))
    else:
        form = ReaderSignupForm()
    return render(request, "newsfeed/auth/signup.html", {"form": form})


@login_required
def user_settings_profile_view(request: HttpRequest) -> HttpResponse:
    """Edit profile details and reader avatar in one place.

    :param request: HTTP request object.
    :type request: HttpRequest
    :return: Rendered settings form or redirect response.
    :rtype: HttpResponse

    Three sub-forms are supported via a hidden ``form`` field:
    - ``profile``: first/last name and email
    - ``reader``: avatar upload + optional crop
    - ``password``: change password
    """
    user: Any = request.user
    reader = getattr(user, "reader_profile", None)
    pw_form = FloatingPasswordChangeForm(user)
    if request.method == "POST":
        if request.POST.get("form") == "profile":
            form = ProfileUpdateForm(request.POST)
            if form.is_valid():
                user.first_name = form.cleaned_data.get("first_name", "")
                user.last_name = form.cleaned_data.get("last_name", "")
                email = form.cleaned_data.get("email")
                if email:
                    user.email = email
                user.save(update_fields=["first_name", "last_name", "email"])
                messages.success(request, "Profile updated.")
                return HttpResponseRedirect(reverse("newsfeed:user_settings"))
        elif request.POST.get("form") == "reader" and reader:
            rform = ReaderProfileForm(
                request.POST, request.FILES, instance=reader
            )
            if rform.is_valid():
                # If avatar crop data provided, crop to square
                processed = False
                uploaded = rform.cleaned_data.get("photo") or getattr(
                    reader, "photo", None
                )
                if uploaded and any(
                    rform.cleaned_data.get(k)
                    for k in ["avatar_crop_w", "avatar_crop_h"]
                ):
                    try:
                        x = float(rform.cleaned_data.get("avatar_crop_x") or 0)
                        y = float(rform.cleaned_data.get("avatar_crop_y") or 0)
                        w = float(rform.cleaned_data.get("avatar_crop_w") or 0)
                        h = float(rform.cleaned_data.get("avatar_crop_h") or 0)
                        img = Image.open(uploaded)
                        # Normalize color mode
                        img = (
                            img.convert("RGBA")
                            if img.mode in ("P", "LA")
                            else img.convert("RGB")
                        )
                        if w > 0 and h > 0:
                            iw, ih = img.size
                            left = max(0, min(iw, x))
                            top = max(0, min(ih, y))
                            right = max(left + 1, min(iw, left + w))
                            bottom = max(top + 1, min(ih, top + h))
                            img = img.crop(
                                (int(left), int(top), int(right), int(bottom))
                            )
                        # Ensure square by center-cropping smallest dimension
                        min_side = min(img.width, img.height)
                        left = (img.width - min_side) // 2
                        top = (img.height - min_side) // 2
                        img = img.crop(
                            (left, top, left + min_side, top + min_side)
                        )
                        # Resize to a reasonable avatar size
                        img = img.resize((512, 512), RESAMPLE_FILTER)
                        buf = BytesIO()
                        img.save(buf, format="JPEG", optimize=True, quality=88)
                        buf.seek(0)
                        filename = f"avatar_{request.user.pk or 'user'}.jpg"
                        reader.photo.save(
                            filename, ContentFile(buf.read()), save=False
                        )
                        processed = True
                    except Exception:
                        logger.exception(
                            "Avatar processing failed; saving original upload."
                        )
                        processed = False
                if processed:
                    reader.save(update_fields=["photo"])
                else:
                    rform.save()
                messages.success(request, "Reader profile updated.")
                return HttpResponseRedirect(reverse("newsfeed:user_settings"))
        elif request.POST.get("form") == "password":
            pw_form = FloatingPasswordChangeForm(user, request.POST)
            if pw_form.is_valid():
                user = pw_form.save()
                update_session_auth_hash(request, user)
                messages.success(request, "Password updated successfully.")
                return HttpResponseRedirect(reverse("newsfeed:user_settings"))
    form = None
    rform = None
    form = ProfileUpdateForm(
        initial={
            "first_name": user.first_name,
            "last_name": user.last_name,
            "email": user.email,
        }
    )
    if reader:
        rform = ReaderProfileForm(instance=reader)
    ctx = {
        "section": "profile",
        "section_title": "Profile",
        "form": form,
        "rform": rform,
        "pw_form": pw_form,
        "x_oauth_enabled": _x_oauth_enabled(),
        "x_connected": bool(getattr(user, "x_access_token", "")),
    }
    return render(request, "newsfeed/user/settings_profile.html", ctx)


@login_required
def x_connect_view(request: HttpRequest) -> HttpResponse:
    if not _x_oauth_enabled():
        messages.error(request, "X OAuth is not configured.")
        return HttpResponseRedirect(reverse("newsfeed:user_settings"))
    state = secrets.token_urlsafe(32)
    verifier = _pkce_verifier()
    challenge = _pkce_challenge(verifier)
    request.session["x_oauth_state"] = state
    request.session["x_oauth_verifier"] = verifier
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
def x_callback_view(request: HttpRequest) -> HttpResponse:
    if not _x_oauth_enabled():
        messages.error(request, "X OAuth is not configured.")
        return HttpResponseRedirect(reverse("newsfeed:user_settings"))
    code = request.GET.get("code")
    state = request.GET.get("state")
    expected_state = request.session.pop("x_oauth_state", None)
    verifier = request.session.pop("x_oauth_verifier", None)

    # Publisher OAuth path (single callback)
    pub_state_map = request.session.get("x_oauth_pub_state_map", {})
    pub_verifier_map = request.session.get("x_oauth_pub_verifier_map", {})
    publisher_id = pub_state_map.pop(state, None) if state else None
    pub_verifier = pub_verifier_map.pop(state, None) if state else None
    request.session["x_oauth_pub_state_map"] = pub_state_map
    request.session["x_oauth_pub_verifier_map"] = pub_verifier_map

    if publisher_id and pub_verifier and code:
        publisher = Publisher.objects.filter(pk=publisher_id).first()
        if not publisher:
            messages.error(request, "Publisher not found.")
            return HttpResponseRedirect(reverse("newsfeed:user_settings"))
        is_admin = bool(request.user.is_superuser)
        if not is_admin:
            is_admin = Editor.objects.filter(
                user=request.user,
                publisher=publisher,
                is_publisher_admin=True,
            ).exists()
        if not is_admin:
            return HttpResponseForbidden(
                "Only publisher admins can connect X."
            )
        try:
            import requests

            data = {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.X_REDIRECT_URI,
                "client_id": settings.X_CLIENT_ID,
                "code_verifier": pub_verifier,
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
                    from django.utils import timezone

                    publisher.x_token_expires_at = timezone.now() + timezone.timedelta(
                        seconds=int(expires_in)
                    )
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
                    logger.exception("X profile lookup failed")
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
            logger.exception("X OAuth exchange failed")
            messages.error(request, "X OAuth failed. Please try again.")
        return HttpResponseRedirect(
            reverse("newsfeed:publisher_dashboard", args=[publisher.slug])
        )

    if not code or not state or state != expected_state or not verifier:
        messages.error(request, "Invalid X OAuth response.")
        return HttpResponseRedirect(reverse("newsfeed:user_settings"))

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
            user = request.user
            user.x_access_token = access_token
            user.x_refresh_token = refresh_token or ""
            user.x_token_scopes = scope or ""
            if expires_in:
                from django.utils import timezone

                user.x_token_expires_at = timezone.now() + timezone.timedelta(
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
                    user.x_handle = username
            except Exception:
                logger.exception("X profile lookup failed")

            user.save(
                update_fields=[
                    "x_access_token",
                    "x_refresh_token",
                    "x_token_expires_at",
                    "x_token_scopes",
                    "x_handle",
                ]
            )
            messages.success(request, "X account connected.")
        else:
            messages.error(request, "X did not return an access token.")
    except Exception:
        logger.exception("X OAuth exchange failed")
        messages.error(request, "X OAuth failed. Please try again.")
    return HttpResponseRedirect(reverse("newsfeed:user_settings"))


@login_required
def x_disconnect_view(request: HttpRequest) -> HttpResponse:
    user = request.user
    user.x_access_token = ""
    user.x_refresh_token = ""
    user.x_token_scopes = ""
    user.x_token_expires_at = None
    user.x_handle = ""
    user.save(
        update_fields=[
            "x_access_token",
            "x_refresh_token",
            "x_token_scopes",
            "x_token_expires_at",
            "x_handle",
        ]
    )
    messages.info(request, "X account disconnected.")
    return HttpResponseRedirect(reverse("newsfeed:user_settings"))


@login_required
def user_settings_articles_view(request: HttpRequest) -> HttpResponse:
    """Show the current user's articles, grouped by publisher.

    :param request: HTTP request object.
    :type request: HttpRequest
    :return: Rendered articles settings page.
    :rtype: HttpResponse

    Independent posts are grouped under the "Independent" label and
    shown last.
    """
    user: Any = request.user
    grouped = {}
    ordered = []
    if hasattr(user, "journalist_profile"):
        jp = getattr(user, "journalist_profile", None)
        qs = (
            Article.objects.filter(author=jp)
            .select_related("publisher")
            .order_by("-updated_date")
        )
        for a in qs:
            if a.publisher:
                label = a.publisher.name
                slug = a.publisher.slug
            else:
                label = "Independent"
                slug = None
            bucket = grouped.setdefault(label, {"slug": slug, "articles": []})
            # Keep first computed slug for this label
            if "slug" not in bucket or bucket["slug"] is None:
                bucket["slug"] = slug
            bucket["articles"].append(a)
        labels = sorted(
            [label for label in grouped.keys() if label != "Independent"]
        )
        if "Independent" in grouped:
            labels.append("Independent")
        ordered = [
            (label, grouped[label]["articles"], grouped[label]["slug"])
            for label in labels
        ]
    ctx = {
        "section": "articles",
        "section_title": "Your Articles",
        "article_groups": ordered,
    }
    return render(request, "newsfeed/user/settings_articles.html", ctx)


@login_required
def user_settings_subscriptions_view(request: HttpRequest) -> HttpResponse:
    """List and manage the user's subscriptions to publishers and journalists.

    :param request: HTTP request object.
    :type request: HttpRequest
    :return: Rendered subscriptions settings page or redirect.
    :rtype: HttpResponse

    Supports bulk unsubscribe via a POST action.
    """
    user: Any = request.user
    reader = getattr(user, "reader_profile", None)
    if not reader:
        ctx = {"section": "subscriptions", "publishers": [], "journalists": []}
        return render(
            request, "newsfeed/user/settings_subscriptions.html", ctx
        )
    # Handle bulk cancel
    if (
        request.method == "POST"
        and request.POST.get("action") == "bulk_unsubscribe"
    ):
        pub_ids = [
            int(pid) for pid in request.POST.getlist("publishers") if pid
        ]
        jour_ids = [
            int(jid) for jid in request.POST.getlist("journalists") if jid
        ]
        if pub_ids:
            reader.subscriptions.remove(*pub_ids)
        if jour_ids:
            reader.writer_subscriptions.remove(*jour_ids)
        messages.info(request, "Selected subscriptions canceled.")
        return HttpResponseRedirect(
            reverse("newsfeed:user_settings_subscriptions")
        )
    publishers = list(reader.subscriptions.all())
    journalists = list(reader.writer_subscriptions.all())
    ctx = {
        "section": "subscriptions",
        "section_title": "Subscriptions",
        "publishers": publishers,
        "journalists": journalists,
    }
    return render(request, "newsfeed/user/settings_subscriptions.html", ctx)


@login_required
def user_settings_jobs_view(request: HttpRequest) -> HttpResponse:
    """Show per-publisher roles and outstanding items.

    :param request: HTTP request object.
    :type request: HttpRequest
    :return: Rendered jobs/settings page.
    :rtype: HttpResponse

    Editor roles are grouped by publisher. Journalist association is
    derived in this order: active memberships (authoritative), accepted
    invites, approved applications, and finally authored-article hints
    (non-relinquishable).

    POST actions:
    - ``accept_invite``: accept a pending invite (editor or journalist)
    - ``decline_invite``: decline a pending invite (editor or journalist)
    """
    user: Any = request.user

    # Handle POST actions for accepting/declining invites
    if request.method == "POST":
        action = request.POST.get("action")
        invite_id = request.POST.get("invite_id")
        if action in ("accept_invite", "decline_invite") and invite_id:
            invite = PublisherInvite.objects.filter(
                pk=invite_id,
                invited_user=user,
                status=PublisherInvite.Status.PENDING,
            ).select_related("publisher").first()
            if invite:
                if action == "accept_invite":
                    # Mark invite as accepted
                    invite.mark_status(PublisherInvite.Status.ACCEPTED)
                    if invite.role_type == PublisherInvite.RoleType.JOURNALIST:
                        # Create journalist profile if needed
                        jp = getattr(user, "journalist_profile", None)
                        if not jp:
                            jp = Journalist.objects.create(user=user, bio="")
                        # Create active membership for posting rights
                        mem, created = PublisherJournalistMembership.objects.get_or_create(
                            user=user,
                            publisher=invite.publisher,
                            defaults={
                                "is_active": True,
                                "source": PublisherJournalistMembership.Source.INVITE,
                            },
                        )
                        if not created and not mem.is_active:
                            mem.activate(source=PublisherJournalistMembership.Source.INVITE)
                    elif invite.role_type == PublisherInvite.RoleType.EDITOR:
                        # Create Editor role for this publisher
                        Editor.objects.get_or_create(
                            user=user,
                            publisher=invite.publisher,
                            defaults={"is_publisher_admin": False},
                        )
                    messages.success(
                        request,
                        f"You are now a {invite.get_role_type_display()} for {invite.publisher.name}.",
                    )
                else:  # decline_invite
                    invite.mark_status(PublisherInvite.Status.DECLINED)
                    messages.info(
                        request,
                        f"Invite from {invite.publisher.name} declined.",
                    )
            else:
                messages.error(request, "Invite not found or already processed.")
            return HttpResponseRedirect(reverse("newsfeed:user_settings_jobs"))

    is_journalist = hasattr(user, "journalist_profile")
    invites = PublisherInvite.objects.filter(
        invited_user=user,
        status=PublisherInvite.Status.PENDING,
    ).select_related("publisher")
    pending_articles = (
        Article.objects.filter(
            author__user=user, approved=False
        ).select_related("publisher")
        if is_journalist
        else Article.objects.none()
    )
    # Current roles grouped by publisher: editors + journalist
    editor_roles_qs = (
        Editor.objects.filter(user=user)
        .select_related("publisher")
        .order_by("publisher__name")
    )
    grouped = {}
    for role in editor_roles_qs:
        pub_id = role.publisher.pk
        if pub_id not in grouped:
            grouped[pub_id] = {
                "publisher": role.publisher,
                "roles": [],
            }
        grouped[pub_id]["roles"].append(role)

    # Active journalist memberships take precedence
    active_mems = PublisherJournalistMembership.objects.filter(
        user=user, is_active=True
    ).select_related("publisher")
    for mem in active_mems:
        pid = getattr(mem.publisher, "pk", None)
        if not pid:
            continue
        if pid not in grouped:
            grouped[pid] = {"publisher": mem.publisher, "roles": []}
        grouped[pid]["journalist"] = {
            "can_relinquish": True,
            "source": "membership",
        }

    # Accepted journalist invites: user can relinquish these.
    # Note: Memberships remain the authoritative source for posting
    # rights; we still surface accepted invites for visibility and
    # relinquish flows.
    accepted_invites = PublisherInvite.objects.filter(
        invited_user=user,
        role_type=PublisherInvite.RoleType.JOURNALIST,
        status=PublisherInvite.Status.ACCEPTED,
    ).select_related("publisher")
    accepted_map = {}
    for inv in accepted_invites:
        pid = getattr(inv.publisher, "pk", None)
        if pid:
            accepted_map[pid] = inv
    for pid, inv in accepted_map.items():
        pub = inv.publisher
        if pid not in grouped:
            grouped[pid] = {"publisher": pub, "roles": []}
        grouped[pid]["journalist"] = {
            "can_relinquish": True,
            "source": "invite",
        }

    # Approved applications also grant submit permission; allow relinquish
    jp = getattr(user, "journalist_profile", None)
    approved_apps = PublisherJournalistApplication.objects.none()
    if jp:
        approved_apps = PublisherJournalistApplication.objects.filter(
            journalist=jp,
            status=PublisherJournalistApplication.Status.APPROVED,
        ).select_related("publisher")
    for app in approved_apps:
        pub = app.publisher
        pid = getattr(pub, "pk", None)
        if not pid:
            continue
        if pid not in grouped:
            grouped[pid] = {"publisher": pub, "roles": []}
        # If already present via invite, keep can_relinquish True
        if "journalist" not in grouped[pid]:
            grouped[pid]["journalist"] = {
                "can_relinquish": True,
                "source": "application",
            }

    # Authored articles imply a journalist association; allow display,
    # but relinquish will only be actionable if invite/app present for
    # that publisher.
    if jp:
        pub_ids = (
            Article.objects.filter(author=jp, publisher__isnull=False)
            .values_list("publisher_id", flat=True)
            .distinct()
        )
        for pub in Publisher.objects.filter(pk__in=list(pub_ids)):
            pid = pub.pk
            if pid not in grouped:
                grouped[pid] = {"publisher": pub, "roles": []}
            # Only set inferred journalist if not already set by invite/app
            if "journalist" not in grouped[pid]:
                grouped[pid]["journalist"] = {
                    "can_relinquish": False,
                    "source": "authored",
                }

    roles_by_publisher = [
        grouped[k]
        for k in sorted(
            grouped.keys(),
            key=lambda pid: grouped[pid]["publisher"].name or "",
        )
    ]
    # Journalist roles: derive from active memberships, accepted invites
    # and authored articles with publisher
    journalist_publishers_map = {}
    for mem in active_mems:
        p = mem.publisher
        if p:
            journalist_publishers_map[p.slug or f"pub-{p.pk}"] = {
                "name": p.name,
                "slug": p.slug,
            }
    # Accepted journalist invites (reuse the queryset above to avoid
    # re-querying)
    for inv in accepted_invites:
        p = inv.publisher
        if p:
            journalist_publishers_map[p.slug or f"pub-{p.pk}"] = {
                "name": p.name,
                "slug": p.slug,
            }
    # Authored articles as signal of journalist association
    if jp:
        extra = (
            Article.objects.filter(author=jp, publisher__isnull=False)
            .select_related("publisher")
            .values_list("publisher__name", "publisher__slug")
            .distinct()
        )
        for name, slug in extra:
            journalist_publishers_map[slug or name] = {
                "name": name,
                "slug": slug,
            }
    journalist_publishers = list(journalist_publishers_map.values())
    journalist_publishers.sort(key=lambda d: (d["name"] or "").lower())
    ctx = {
        "section": "jobs",
        "section_title": "User Roles",
        "is_journalist": is_journalist,
        "pending_invites": invites,
        "pending_articles": pending_articles,
        "roles_by_publisher": roles_by_publisher,
        "journalist_publishers": journalist_publishers,
        "x_oauth_enabled": _x_oauth_enabled(),
        "x_connected": bool(getattr(user, "x_access_token", "")),
    }
    return render(request, "newsfeed/user/settings_jobs.html", ctx)


@login_required
def user_settings_photo_view(request: HttpRequest) -> HttpResponse:
    """Standalone page to upload and crop the user's avatar image.

    :param request: HTTP request object.
    :type request: HttpRequest
    :return: Rendered avatar page or redirect response.
    :rtype: HttpResponse
    """
    user = request.user
    reader = getattr(user, "reader_profile", None)
    if not reader:
        # Ensure minimal reader profile exists so we have a place to
        # store photo
        reader = _ensure_reader_profile(user)
    rform = ReaderProfileForm(instance=reader) if reader else None
    if request.method == "POST" and reader:
        post_form_id = request.POST.get("form")
        if post_form_id in (None, "", "reader"):
            rform = ReaderProfileForm(
                request.POST, request.FILES, instance=reader
            )
            if rform.is_valid():
                processed = False
                uploaded = rform.cleaned_data.get("photo") or getattr(
                    reader, "photo", None
                )
                if uploaded and any(
                    rform.cleaned_data.get(k)
                    for k in ["avatar_crop_w", "avatar_crop_h"]
                ):
                    try:
                        x = float(rform.cleaned_data.get("avatar_crop_x") or 0)
                        y = float(rform.cleaned_data.get("avatar_crop_y") or 0)
                        w = float(rform.cleaned_data.get("avatar_crop_w") or 0)
                        h = float(rform.cleaned_data.get("avatar_crop_h") or 0)
                        img = Image.open(uploaded)
                        img = (
                            img.convert("RGBA")
                            if img.mode in ("P", "LA")
                            else img.convert("RGB")
                        )
                        if w > 0 and h > 0:
                            iw, ih = img.size
                            left = max(0, min(iw, x))
                            top = max(0, min(ih, y))
                            right = max(left + 1, min(iw, left + w))
                            bottom = max(top + 1, min(ih, top + h))
                            img = img.crop(
                                (int(left), int(top), int(right), int(bottom))
                            )
                        min_side = min(img.width, img.height)
                        left = (img.width - min_side) // 2
                        top = (img.height - min_side) // 2
                        img = img.crop(
                            (left, top, left + min_side, top + min_side)
                        )
                        img = img.resize((512, 512), RESAMPLE_FILTER)
                        buf = BytesIO()
                        img.save(buf, format="JPEG", optimize=True, quality=88)
                        buf.seek(0)
                        filename = f"avatar_{user.pk or 'user'}.jpg"
                        reader.photo.save(
                            filename, ContentFile(buf.read()), save=False
                        )
                        processed = True
                    except Exception:
                        logger.exception(
                            "Avatar processing failed; saving original upload."
                        )
                        processed = False
                if processed:
                    reader.save(update_fields=["photo"])
                else:
                    rform.save()
                messages.success(request, "Display picture updated.")
                return HttpResponseRedirect(
                    reverse("newsfeed:user_settings_photo")
                )
    ctx = {
        "section": "photo",
        "section_title": "Display Picture",
        "rform": rform,
    }
    return render(request, "newsfeed/user/settings_photo.html", ctx)


def home_view(request: HttpRequest) -> HttpResponse:
    """Home page with latest approved articles and optional search query.

    :param request: HTTP request object.
    :type request: HttpRequest
    :return: Rendered articles list view.
    :rtype: HttpResponse
    """
    q = request.GET.get("q", "")
    articles = Article.objects.filter(approved=True)
    if q:
        articles = articles.filter(
            Q(title__icontains=q)
            | Q(summary__icontains=q)
            | Q(content__icontains=q)
            | Q(publisher__name__icontains=q)
            | Q(author__display_name__icontains=q)
            | Q(author__user__first_name__icontains=q)
            | Q(author__user__last_name__icontains=q)
            | Q(author__user__username__icontains=q)
            | Q(author__user__email__icontains=q)
        )
    articles = articles.select_related("publisher", "author").order_by(
        "-published_date"
    )
    ctx = {"articles": articles, "view": "home", "q": q}
    return render(request, "newsfeed/articles_list.html", ctx)


def search_view(request: HttpRequest) -> HttpResponse:
    """Search endpoint alias that reuses the home list view.

    :param request: HTTP request object.
    :type request: HttpRequest
    :return: Rendered articles list view.
    :rtype: HttpResponse
    """
    return home_view(request)


def article_detail_view(request: HttpRequest, pk: int) -> HttpResponse:
    """Show article detail with comments, votes, and thumbs state.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param pk: Article primary key.
    :type pk: int
    :return: Rendered article detail view or redirect.
    :rtype: HttpResponse

    Builds a flat comment list, derives a one-level child map, and
    annotates each comment with vote counts and UI flags. Also returns
    the user's current thumb vote state when available.
    """
    article = (
        Article.objects.select_related("publisher", "author")
        .filter(approved=True)
        .filter(pk=pk)
        .first()
    )
    if not article:
        messages.error(request, "Article not found.")
        return HttpResponseRedirect(reverse("newsfeed:home"))

    author_user_id = getattr(article.author, "user_id", None)
    # Flat list for now (nested rendering handled in a later task).
    # Order oldest -> newest.
    qs = (
        Comments.objects.filter(article=article, is_removed=False)
        .select_related("reader", "reader__user")
        .order_by("created_at")
    )
    # Build simple parent->children mapping (1 level for now)
    top_level = []
    children_map = {}
    # Preload comment votes in bulk
    comment_ids = [c.pk for c in qs]
    vote_counts = {}
    if comment_ids:
        agg = (
            CommentVote.objects.filter(comment_id__in=comment_ids)
            .values("comment_id")
            .annotate(
                up=Count("id", filter=Q(is_upvote=True)),
                down=Count("id", filter=Q(is_upvote=False)),
            )
        )
        vote_counts = {
            row["comment_id"]: (row["up"], row["down"]) for row in agg
        }
    user_votes = {}
    if request.user.is_authenticated and comment_ids:
        rp_votes = getattr(request.user, "reader_profile", None)
        if rp_votes is not None:
            rows = CommentVote.objects.filter(
                comment_id__in=comment_ids, reader=rp_votes
            ).values("comment_id", "is_upvote")
            user_votes = {
                r["comment_id"]: ("up" if r["is_upvote"] else "down")
                for r in rows
            }

    # Visual aid for heavily downvoted comments
    threshold = COMMENT_GREY_THRESHOLD
    for c in qs:
        pid = getattr(c, "parent_id", None)
        commenter_user_id = getattr(
            getattr(c.reader, "user", None), "id", None
        )
        setattr(
            c,
            "is_article_author",
            bool(
                author_user_id
                and commenter_user_id
                and commenter_user_id == author_user_id
            ),
        )
        up, down = vote_counts.get(c.pk, (0, 0))
        setattr(c, "votes_up", up)
        setattr(c, "votes_down", down)
        setattr(c, "user_vote", user_votes.get(c.pk))
        setattr(c, "is_greyed", down >= threshold and down > up)
        if pid:
            children_map.setdefault(pid, []).append(c)
        else:
            top_level.append(c)
    # Thumbs
    thumbs_agg = Thumbs.objects.filter(article=article).aggregate(
        up=Count("id", filter=Q(is_upvote=True)),
        down=Count("id", filter=Q(is_upvote=False)),
    )
    thumbs_up = thumbs_agg.get("up") or 0
    thumbs_down = thumbs_agg.get("down") or 0
    user_vote = None
    if request.user.is_authenticated:
        rp_thumb = getattr(request.user, "reader_profile", None)
        uv = (
            Thumbs.objects.filter(article=article, reader=rp_thumb).first()
            if rp_thumb is not None
            else None
        )
        if uv:
            user_vote = "up" if uv.is_upvote else "down"

    # Handle comment form (auto-create reader profile if user is
    # logged in)
    comment_form = None
    if request.user.is_authenticated:
        _ensure_reader_profile(request.user)
    if request.user.is_authenticated:
        rp_form = getattr(request.user, "reader_profile", None)
        if rp_form is not None:
            if request.method == "POST" and "comment_submit" in request.POST:
                comment_form = CommentForm(request.POST)
                if comment_form.is_valid():
                    parent_obj = None
                    parent_id = comment_form.cleaned_data.get("parent")
                    if parent_id:
                        parent_obj = Comments.objects.filter(
                            pk=parent_id, article=article
                        ).first()
                        if parent_obj is None:
                            messages.warning(
                                request,
                                "Original comment not found; posting as top-level.",
                            )
                    Comments.objects.create(
                        article=article,
                        reader=rp_form,
                        content=comment_form.cleaned_data["content"],
                        parent=parent_obj,
                    )
                    messages.success(
                        request,
                        "Comment added." if not parent_obj else "Reply added.",
                    )
                    # Add a query flag to trigger a transient toast on load and jump to form
                    return HttpResponseRedirect(
                        reverse("newsfeed:article_detail", args=[article.pk]) + "?posted=1#comment-form"
                    )
            else:
                # GET: show an empty comment form when the user has a reader profile
                comment_form = CommentForm()
        else:
            comment_form = CommentForm()

    ctx = {
        "article": article,
        "comments": top_level,
        "comment_children": children_map,
        "thumbs_up": thumbs_up,
        "thumbs_down": thumbs_down,
        "user_vote": user_vote,
        "comment_form": comment_form,
        "comment_grey_threshold": threshold,
        # Inline moderation affordances: editor within publisher scope, or superuser
        "can_moderate_comments": _can_moderate_comments(request.user, article),
    }
    return render(request, "newsfeed/article_detail.html", ctx)


@login_required
@require_POST
def toggle_thumb_view(
    request: HttpRequest, article_id: int, direction: str
) -> JsonResponse:
    """Toggle a thumbs up/down on an article for the current reader.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param article_id: Article primary key.
    :type article_id: int
    :param direction: Vote direction, ``up`` or ``down``.
    :type direction: str
    :return: JSON response with counts and state.
    :rtype: JsonResponse

    Returns JSON with counts, current state (up/down/None), and flags for
    whether the action changed or removed a previous vote.
    """
    _ensure_reader_profile(request.user)
    if not hasattr(request.user, "reader_profile"):
        return JsonResponse({"error": "reader_profile_required"}, status=403)
    article = get_object_or_404(Article, pk=article_id, approved=True)
    reader = getattr(request.user, "reader_profile", None)
    if reader is None:
        return JsonResponse({"error": "reader_profile_required"}, status=403)
    is_up = direction == "up"
    obj, created = Thumbs.objects.get_or_create(
        article=article, reader=reader, defaults={"is_upvote": is_up}
    )
    changed = False
    removed = False
    if not created:
        if obj.is_upvote == is_up:
            obj.delete()
            removed = True
        else:
            obj.is_upvote = is_up
            obj.save(update_fields=["is_upvote"])
            changed = True
    counts = Thumbs.objects.filter(article=article).aggregate(
        up=Count("id", filter=Q(is_upvote=True)),
        down=Count("id", filter=Q(is_upvote=False)),
    )
    up_count = counts.get("up") or 0
    down_count = counts.get("down") or 0
    return JsonResponse(
        {
            "up": up_count,
            "down": down_count,
            "state": None if removed else ("up" if is_up else "down"),
            "changed": changed,
            "removed": removed,
        }
    )


@login_required
@require_POST
def toggle_comment_vote_view(
    request: HttpRequest, comment_id: int, direction: str
) -> JsonResponse:
    """Toggle up/down vote for a comment and return counts/state as JSON.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param comment_id: Comment primary key.
    :type comment_id: int
    :param direction: Vote direction, ``up`` or ``down``.
    :type direction: str
    :return: JSON response with counts and state.
    :rtype: JsonResponse
    """
    _ensure_reader_profile(request.user)
    if not hasattr(request.user, "reader_profile"):
        return JsonResponse({"error": "reader_profile_required"}, status=403)
    comment = get_object_or_404(Comments, pk=comment_id, is_removed=False)
    reader = getattr(request.user, "reader_profile", None)
    if reader is None:
        return JsonResponse({"error": "reader_profile_required"}, status=403)
    is_up = direction == "up"
    obj, created = CommentVote.objects.get_or_create(
        comment=comment, reader=reader, defaults={"is_upvote": is_up}
    )
    removed = False
    changed = False
    if not created:
        if obj.is_upvote == is_up:
            obj.delete()
            removed = True
        else:
            obj.is_upvote = is_up
            obj.save(update_fields=["is_upvote"])
            changed = True
    up = CommentVote.objects.filter(comment=comment, is_upvote=True).count()
    down = CommentVote.objects.filter(comment=comment, is_upvote=False).count()
    return JsonResponse(
        {
            "up": up,
            "down": down,
            "state": None if removed else ("up" if is_up else "down"),
            "changed": changed,
            "removed": removed,
        }
    )


@login_required
@require_POST
def hide_comment_view(request: HttpRequest, comment_id: int) -> JsonResponse:
    """Mark a comment as removed (moderation hide).

    :param request: HTTP request object.
    :type request: HttpRequest
    :param comment_id: Comment primary key.
    :type comment_id: int
    :return: JSON response indicating moderation state.
    :rtype: JsonResponse

    Requires the user to be a superuser OR have the
    ``can_moderate_comment`` permission AND be an editor for the
    comment's article publisher.
    """
    comment = get_object_or_404(Comments.objects.select_related("article", "article__publisher"), pk=comment_id)
    pub = getattr(comment.article, "publisher", None)
    user = request.user
    allowed = False
    if getattr(user, "is_superuser", False):
        allowed = True
    elif pub is not None and user.has_perm("newsfeed.can_moderate_comment"):
        # Ensure the user is an editor within this publisher scope
        allowed = Editor.objects.filter(user=user, publisher=pub).exists()
    if not allowed:
        return JsonResponse({"error": "forbidden"}, status=403)
    if not comment.is_removed:
        # Try to record which editor removed it (if within a publisher scope)
        remover = None
        if pub is not None:
            remover = Editor.objects.filter(user=user, publisher=pub).first()
        comment.is_removed = True
        comment.removed_by = remover
        comment.save(update_fields=["is_removed", "removed_by", "updated_at"])
    return JsonResponse({"ok": True, "is_removed": True})


@login_required
@require_POST
def unhide_comment_view(request: HttpRequest, comment_id: int) -> JsonResponse:
    """Clear moderation hide flag on a comment.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param comment_id: Comment primary key.
    :type comment_id: int
    :return: JSON response indicating moderation state.
    :rtype: JsonResponse

    Same permission model as ``hide_comment_view``.
    """
    comment = get_object_or_404(Comments.objects.select_related("article", "article__publisher"), pk=comment_id)
    pub = getattr(comment.article, "publisher", None)
    user = request.user
    allowed = False
    if getattr(user, "is_superuser", False):
        allowed = True
    elif pub is not None and user.has_perm("newsfeed.can_moderate_comment"):
        allowed = Editor.objects.filter(user=user, publisher=pub).exists()
    if not allowed:
        return JsonResponse({"error": "forbidden"}, status=403)
    if comment.is_removed:
        comment.is_removed = False
        # Keep removed_by for audit trail; just unhide the comment
        comment.save(update_fields=["is_removed", "updated_at"])
    return JsonResponse({"ok": True, "is_removed": False})
