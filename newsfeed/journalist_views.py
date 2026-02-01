"""Journalist views: profiles, applications, posting, and uploads.

Public journalist page, apply/relinquish flows, TinyMCE image upload,
and add/edit/delete article actions. Wrapped to ~73 columns.
"""

from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404, render
from django.http import (
    HttpResponseRedirect,
    JsonResponse,
    HttpResponseForbidden,
)
from django.views.decorators.http import require_POST
from django.urls import reverse
from django.contrib import messages
from django.db.models import Q
from django.utils import timezone
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.views.decorators.csrf import csrf_exempt

from .models import (
    Article,
    Publisher,
    Journalist,
    PublisherJournalistApplication,
    PublisherInvite,
    Reader,
    PublisherJournalistMembership,
)
from .forms import PublisherJournalistApplicationForPublisherForm, ArticleForm

from PIL import Image
from io import BytesIO
import os
import uuid


def _resample_filter() -> int:
    """Choose a Pillow resampling filter that works across versions.

    :return: Resampling constant compatible with the installed Pillow.
    :rtype: int

    Prefer LANCZOS, then ANTIALIAS, then others; last resort is ``1``
    (NEAREST).
    """
    try:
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
    return 1


# Cache once per process
RESAMPLE_FILTER: int = _resample_filter()


def journalist_view(request, slug):
    """Public page for a journalist with optional search query.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Journalist slug.
    :type slug: str
    :return: Rendered articles list view.
    :rtype: HttpResponse

    Lists approved articles by this journalist and shows follow state
    and follower count for the current user.
    """
    journalist = Journalist.objects.filter(slug=slug).first()
    if not journalist:
        messages.error(request, f"Journalist '{slug}' not found.")
        return HttpResponseRedirect(reverse("newsfeed:home"))
    q = request.GET.get("q", "")
    articles = Article.objects.filter(approved=True, author=journalist)
    if q:
        articles = articles.filter(
            Q(title__icontains=q)
            | Q(summary__icontains=q)
            | Q(content__icontains=q)
        )
    articles = articles.select_related("publisher", "author").order_by(
        "-published_date"
    )
    is_following = False
    follower_count = 0
    if request.user.is_authenticated and hasattr(
        request.user, "reader_profile"
    ):
        is_following = request.user.reader_profile.writer_subscriptions.filter(
            pk=journalist.pk
        ).exists()
    follower_count = Reader.objects.filter(
        writer_subscriptions=journalist
    ).count()

    ctx = {
        "articles": articles,
        "view": "journalist",
        "journalist": journalist,
        "q": q,
        "is_following": is_following,
        "follower_count": follower_count,
    }
    return render(request, "newsfeed/articles_list.html", ctx)


def _relinquish_journalist_for_publisher(user, publisher_id: int) -> str:
    """Relinquish posting rights for a specific publisher.

    :param user: User instance to update.
    :type user: Any
    :param publisher_id: Publisher primary key.
    :type publisher_id: int
    :return: Publisher display name for messaging.
    :rtype: str

    Cancels accepted invites, withdraws approved/awaiting applications,
    and deactivates active memberships for this user/publisher.
    """
    pub_name = None
    # Cancel accepted invite (if any)
    inv = PublisherInvite.objects.filter(
        invited_user=user,
        role_type=PublisherInvite.RoleType.JOURNALIST,
        status=PublisherInvite.Status.ACCEPTED,
        publisher_id=publisher_id,
    ).first()
    if inv:
        if inv.publisher and not pub_name:
            pub_name = inv.publisher.name
        inv.mark_status(PublisherInvite.Status.CANCELED)
    # Withdraw approved/awaiting application (if any)
    jp = getattr(user, "journalist_profile", None)
    if jp:
        app = PublisherJournalistApplication.objects.filter(
            journalist=jp,
            publisher_id=publisher_id,
            status__in=[
                PublisherJournalistApplication.Status.APPROVED,
                PublisherJournalistApplication.Status.APPROVED_AWAITING_ACCEPT,
            ],
        ).first()
        if app:
            app.status = PublisherJournalistApplication.Status.WITHDRAWN
            app.decided_at = timezone.now()
            app.save(update_fields=["status", "decided_at", "updated_at"])
            if not pub_name and app.publisher:
                pub_name = app.publisher.name
    # Deactivate membership (if any)
    try:
        pub = Publisher.objects.filter(pk=publisher_id).first()
        if pub:
            mem = PublisherJournalistMembership.objects.filter(
                user=user, publisher=pub, is_active=True
            ).first()
            if mem:
                mem.deactivate()
            if not pub_name and pub:
                pub_name = pub.name
    except Exception:
        pass
    if not pub_name:
        try:
            pub = Publisher.objects.get(pk=publisher_id)
            pub_name = pub.name
        except Publisher.DoesNotExist:
            pub_name = "publisher"
    return pub_name


@login_required
def apply_to_publisher_view(request, slug: str):
    """Apply to a publisher's journalist program.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Publisher slug.
    :type slug: str
    :return: Rendered application form or redirect response.
    :rtype: HttpResponse

    Blocks if the user already has rights via membership or has an
    application that is pending/approved. On POST, creates the
    application and updates the user's name fields if provided.
    """
    publisher = get_object_or_404(Publisher, slug=slug)
    # Determine block conditions: existing application in
    # flight/approved, or user already able to submit here.
    jp = getattr(request.user, "journalist_profile", None)
    existing = None
    if jp:
        existing = PublisherJournalistApplication.objects.filter(
            journalist=jp, publisher=publisher
        ).first()
    existing_status = getattr(existing, "status", None)
    has_active_membership = PublisherJournalistMembership.objects.filter(
        user=request.user, publisher=publisher, is_active=True
    ).exists()

    blocked_reason = None
    suggest_post_link = False
    suggest_settings_link = False
    if has_active_membership:
        blocked_reason = f"You're already able to submit articles to {publisher.name}. There's no need to apply."
        suggest_post_link = True
    elif existing and existing_status in (
        PublisherJournalistApplication.Status.PENDING,
        PublisherJournalistApplication.Status.APPROVED,
        PublisherJournalistApplication.Status.APPROVED_AWAITING_ACCEPT,
    ):
        if existing_status == PublisherJournalistApplication.Status.PENDING:
            blocked_reason = (
                "You already have an application in progress for this publisher."
            )
        elif (
            existing_status
            == PublisherJournalistApplication.Status.APPROVED_AWAITING_ACCEPT
        ):
            blocked_reason = (
                "Your application has been approved. Please accept the invite "
                "from your settings to start posting."
            )
            suggest_settings_link = True
        else:  # APPROVED
            blocked_reason = (
                "Your application for this publisher has already been approved. "
                "You can start posting."
            )
            suggest_post_link = True

    if request.method == "POST":
        if blocked_reason:
            messages.error(request, blocked_reason)
            ctx = {
                "form": None,
                "publisher": publisher,
                "blocked_reason": blocked_reason,
                "suggest_post_link": suggest_post_link,
                "suggest_settings_link": suggest_settings_link,
            }
            return render(request, "newsfeed/apply_to_publisher.html", ctx)
        form = PublisherJournalistApplicationForPublisherForm(
            request.POST, user=request.user
        )
        if form.is_valid():
            app_obj = form.save(commit=False)
            jp = getattr(request.user, "journalist_profile", None)
            if not jp:
                jp = Journalist.objects.create(user=request.user, bio="")
            app_obj.journalist = jp
            app_obj.publisher = publisher
            app_obj.save()
            fn = form.cleaned_data.get("first_name") or ""
            ln = form.cleaned_data.get("last_name") or ""
            user_changed = False
            if fn and fn != getattr(request.user, "first_name", ""):
                request.user.first_name = fn
                user_changed = True
            if ln and ln != getattr(request.user, "last_name", ""):
                request.user.last_name = ln
                user_changed = True
            if user_changed:
                request.user.save(
                    update_fields=[
                        f
                        for f in ["first_name", "last_name"]
                        if getattr(request.user, f)
                    ]
                )
            messages.success(request, "Application submitted.")
            return HttpResponseRedirect(
                reverse("newsfeed:publisher", args=[publisher.slug])
            )
    else:
        if blocked_reason:
            ctx = {
                "form": None,
                "publisher": publisher,
                "blocked_reason": blocked_reason,
                "suggest_post_link": suggest_post_link,
                "suggest_settings_link": suggest_settings_link,
            }
            return render(request, "newsfeed/apply_to_publisher.html", ctx)
        form = PublisherJournalistApplicationForPublisherForm(
            user=request.user
        )
    return render(
        request,
        "newsfeed/apply_to_publisher.html",
        {
            "form": form,
            "publisher": publisher,
            "blocked_reason": blocked_reason,
            "suggest_post_link": suggest_post_link,
            "suggest_settings_link": suggest_settings_link,
        },
    )


@login_required
def relinquish_journalist_role_view(request, invite_id: int):
    """Relinquish a journalist role granted by an accepted invite.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param invite_id: Invite primary key.
    :type invite_id: int
    :return: Redirect response to user settings.
    :rtype: HttpResponse

    Finds the accepted invite for this user, determines the publisher,
    then runs the common relinquish workflow.
    """
    inv = get_object_or_404(
        PublisherInvite,
        pk=invite_id,
        invited_user=request.user,
        role_type=PublisherInvite.RoleType.JOURNALIST,
        status=PublisherInvite.Status.ACCEPTED,
    )
    # Derive publisher id robustly (avoid static analyzer complaints
    # on implicit _id attr)
    pid = getattr(inv, "publisher_id", None)
    if pid is None:
        pid = getattr(getattr(inv, "publisher", None), "id", None)
    if pid is None:
        messages.error(
            request, "Could not determine publisher for this invite."
        )
        return HttpResponseRedirect(reverse("newsfeed:user_settings_jobs"))
    pub_name = _relinquish_journalist_for_publisher(request.user, pid)
    messages.info(
        request, f"You have relinquished your journalist role at {pub_name}."
    )
    return HttpResponseRedirect(reverse("newsfeed:user_settings_jobs"))


@login_required
def relinquish_journalist_permission_view(request, publisher_id: int):
    """Relinquish posting permission for a publisher.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param publisher_id: Publisher primary key.
    :type publisher_id: int
    :return: Redirect response to user settings.
    :rtype: HttpResponse

    Uses the common relinquish workflow and redirects with a message.
    """
    pub_name = _relinquish_journalist_for_publisher(request.user, publisher_id)
    messages.info(
        request,
        f"You have relinquished your journalist posting permission at {pub_name}.",
    )
    return HttpResponseRedirect(reverse("newsfeed:user_settings_jobs"))


@csrf_exempt
def tinymce_image_upload_view(request):
    """TinyMCE image upload endpoint.

    :param request: HTTP request object.
    :type request: HttpRequest
    :return: JSON response with upload location or error.
    :rtype: JsonResponse

    Accepts POST with a file under ``file``. Requires auth. Stores the
    file and returns ``{ location: url }``.
    """
    if request.method != "POST":
        return JsonResponse({"error": "Only POST is allowed."}, status=405)
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Authentication required."}, status=403)
    upload = request.FILES.get("file")
    if not upload:
        return JsonResponse({"error": "No file uploaded."}, status=400)
    ctype = getattr(upload, "content_type", "") or ""
    if not ctype.startswith("image/"):
        return JsonResponse(
            {"error": "Only image uploads are supported."}, status=400
        )
    # Optional: basic size guard (e.g., 10MB)
    if upload.size and upload.size > 10 * 1024 * 1024:
        return JsonResponse({"error": "File too large."}, status=400)

    ext = os.path.splitext(upload.name)[1].lower() or ".jpg"
    today = timezone.now()
    rel_dir = f"images/{today:%Y/%m}"
    filename = f"{uuid.uuid4().hex}{ext}"
    rel_path = f"{rel_dir}/{filename}"
    # Ensure directory exists if storage requires it; default_storage.save creates as needed
    saved_path = default_storage.save(rel_path, upload)
    url = default_storage.url(saved_path)
    return JsonResponse({"location": url})


@login_required
def add_article_view(request, slug: str):
    """Create a new article for a publisher or independently.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Publisher slug or ``independent``.
    :type slug: str
    :return: Rendered article form or redirect response.
    :rtype: HttpResponse

    Posting rights come only from active memberships. Editors do not
    imply posting rights. Handles optional main image crop/resize.
    """
    publisher = None
    is_independent = slug == "independent"
    if not is_independent:
        publisher = Publisher.objects.filter(slug=slug).first()
        if not publisher:
            messages.error(request, f"Publisher '{slug}' not found.")
            return HttpResponseRedirect(reverse("newsfeed:home"))

    # Determine permissions/affiliations (editor role excluded from
    # submit rights). Membership is the sole source of truth for
    # posting rights.
    has_active_membership_any = PublisherJournalistMembership.objects.filter(
        user=request.user, is_active=True
    ).exists()
    has_affiliation = bool(has_active_membership_any)

    can_submit_to_publisher = False
    if not is_independent and publisher is not None:
        has_active_mem_for_pub = PublisherJournalistMembership.objects.filter(
            user=request.user, publisher=publisher, is_active=True
        ).exists()
        can_submit_to_publisher = bool(has_active_mem_for_pub)

    journalist_profile = getattr(request.user, "journalist_profile", None)

    if not can_submit_to_publisher and not (is_independent or has_affiliation):
        messages.error(
            request, "You do not have permission to submit articles here."
        )
        return HttpResponseRedirect(reverse("newsfeed:home"))

    author_x_connected = bool(getattr(request.user, "x_access_token", ""))
    publisher_x_connected = bool(
        publisher and getattr(publisher, "x_access_token", "")
    )
    if request.method == "POST":
        form = ArticleForm(
            request.POST,
            request.FILES,
            hide_publisher=not has_affiliation,
            show_author_x_opt_in=author_x_connected,
            show_publisher_x_opt_in=publisher_x_connected,
        )
        if form.is_valid():
            article = form.save(commit=False)
            if not journalist_profile:
                journalist_profile = Journalist.objects.create(
                    user=request.user,
                    bio="",
                )
                User = get_user_model()
                if (
                    hasattr(User, "Role")
                    and getattr(request.user, "role", None)
                    != User.Role.JOURNALIST
                ):
                    request.user.role = User.Role.JOURNALIST
                    request.user.save(update_fields=["role"])
            article.author = journalist_profile
            # If targeting a publisher via URL, force it and validate
            # permissions
            if not is_independent and publisher is not None:
                if not can_submit_to_publisher:
                    messages.error(
                        request,
                        "You are not allowed to submit to this publisher.",
                    )
                    return HttpResponseRedirect(reverse("newsfeed:home"))
                article.publisher = publisher
            # If independent route and a publisher was selected in the
            # form, validate per-publisher rights
            elif is_independent:
                desired_pub = form.cleaned_data.get("publisher")
                if desired_pub is not None:
                    has_active_mem_for_pub = (
                        PublisherJournalistMembership.objects.filter(
                            user=request.user,
                            publisher=desired_pub,
                            is_active=True,
                        ).exists()
                    )
                    if not has_active_mem_for_pub:
                        messages.error(
                            request,
                            "You are not allowed to submit to this publisher.",
                        )
                        return HttpResponseRedirect(reverse("newsfeed:home"))
                    article.publisher = desired_pub
            # Process main image crop/resize if provided
            uploaded = form.cleaned_data.get("images")
            if uploaded and Image is not None:
                try:
                    x = float(form.cleaned_data.get("main_image_crop_x") or 0)
                    y = float(form.cleaned_data.get("main_image_crop_y") or 0)
                    w = float(form.cleaned_data.get("main_image_crop_w") or 0)
                    h = float(form.cleaned_data.get("main_image_crop_h") or 0)
                except Exception:
                    x = y = w = h = 0
                try:
                    img = Image.open(uploaded)
                    img = img.convert("RGB")
                    iw, ih = img.size
                    if w > 0 and h > 0:
                        left = max(0, min(iw, x))
                        top = max(0, min(ih, y))
                        right = max(left + 1, min(iw, left + w))
                        bottom = max(top + 1, min(ih, top + h))
                        img = img.crop((left, top, right, bottom))
                    target = (800, 600)
                    img = img.resize(target, RESAMPLE_FILTER)
                    buf = BytesIO()
                    img.save(buf, format="JPEG", quality=85)
                    buf.seek(0)
                    article.images.save(
                        "article_main.jpg", ContentFile(buf.read()), save=False
                    )
                except Exception:
                    pass
            # Determine review/approval status
            if article.publisher is None:
                article.requires_review = False
                article.approved = True
            else:
                requires = bool(
                    getattr(
                        article.publisher, "requires_review_by_default", True
                    )
                )
                article.requires_review = requires
                if not requires:
                    article.approved = True
            article.save()
            messages.success(
                request,
                "Article submitted."
                if article.publisher
                else "Independent article published immediately.",
            )
            return HttpResponseRedirect(reverse("newsfeed:home"))
    else:
        form = ArticleForm(
            hide_publisher=not has_affiliation,
            show_author_x_opt_in=author_x_connected,
            show_publisher_x_opt_in=publisher_x_connected,
        )

    ctx = {
        "form": form,
        "show_apply_link": bool(is_independent and not has_affiliation),
        "slug": publisher.name if publisher else "Independent",
        "publisher": publisher,
        "is_independent": is_independent,
        "can_submit_to_publisher": can_submit_to_publisher,
        "author_x_connected": author_x_connected,
        "author_x_handle": getattr(request.user, "x_handle", ""),
        "publisher_x_connected": publisher_x_connected,
        "publisher_x_handle": getattr(publisher, "x_handle", "")
        if publisher
        else "",
    }
    return render(request, "newsfeed/article_form.html", ctx)


@login_required
def edit_article_view(request, pk: int):
    """Allow a journalist to edit their own article.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param pk: Article primary key.
    :type pk: int
    :return: Rendered edit form or redirect response.
    :rtype: HttpResponse

    Only the author may edit. The publisher cannot be changed via this
    form. For publisher-owned articles that require review by default,
    edits reset approval (``approved=False`` and ``requires_review=True``)
    and clear ``approved_by`` for re-approval. Independent articles
    remain approved immediately.
    """
    article = get_object_or_404(
        Article.objects.select_related("author", "author__user", "publisher"),
        pk=pk,
    )
    # AuthZ: must be the author
    if (
        not request.user.is_authenticated
        or getattr(article.author, "user_id", None) != request.user.id
    ):
        return HttpResponseForbidden("You can only edit your own articles.")

    publisher = article.publisher
    if request.method == "POST":
        form = ArticleForm(
            request.POST, request.FILES, instance=article, hide_publisher=True
        )
        if form.is_valid():
            updated = form.save(commit=False)
            # Keep publisher as-is (not editable here)
            updated.publisher = publisher
            # Process main image only if a NEW file was uploaded (avoid
            # re-saving unchanged images)
            new_upload = request.FILES.get("images")
            if new_upload is not None and Image is not None:
                try:
                    x = float(form.cleaned_data.get("main_image_crop_x") or 0)
                    y = float(form.cleaned_data.get("main_image_crop_y") or 0)
                    w = float(form.cleaned_data.get("main_image_crop_w") or 0)
                    h = float(form.cleaned_data.get("main_image_crop_h") or 0)
                except Exception:
                    x = y = w = h = 0
                try:
                    img = Image.open(new_upload)
                    img = img.convert("RGB")
                    iw, ih = img.size
                    if w > 0 and h > 0:
                        left = max(0, min(iw, x))
                        top = max(0, min(ih, y))
                        right = max(left + 1, min(iw, left + w))
                        bottom = max(top + 1, min(ih, top + h))
                        img = img.crop((left, top, right, bottom))
                    target = (800, 600)
                    img = img.resize(target, RESAMPLE_FILTER)
                    buf = BytesIO()
                    img.save(buf, format="JPEG", quality=85)
                    buf.seek(0)
                    updated.images.save(
                        "article_main.jpg", ContentFile(buf.read()), save=False
                    )
                except Exception:
                    pass
            # Re-approval logic
            if updated.publisher is None:
                updated.requires_review = False
                updated.approved = True
            else:
                requires = bool(
                    getattr(
                        updated.publisher, "requires_review_by_default", True
                    )
                )
                updated.requires_review = requires
                if requires:
                    updated.approved = False
                    updated.approved_by = None
                else:
                    updated.approved = True
            updated.save()
            needs_review = bool(
                updated.publisher
                and updated.requires_review
                and not updated.approved
            )
            messages.success(
                request,
                "Changes saved and sent for re-approval."
                if needs_review
                else "Changes published.",
            )
            # If now unapproved, the detail page won't be visible;
            # redirect to home instead.
            if needs_review:
                return HttpResponseRedirect(reverse("newsfeed:home"))
            return HttpResponseRedirect(
                reverse("newsfeed:article_detail", args=[updated.pk])
            )
    else:
        form = ArticleForm(instance=article, hide_publisher=True)

    ctx = {
        "form": form,
        "is_edit": True,
        "article": article,
        "slug": (publisher.name if publisher else "Independent"),
        "publisher": publisher,
        "is_independent": publisher is None,
    }
    return render(request, "newsfeed/article_form.html", ctx)


@login_required
@require_POST
def delete_article_view(request, pk: int):
    """Delete an article the current user owns.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param pk: Article primary key.
    :type pk: int
    :return: Redirect response to user articles.
    :rtype: HttpResponse

    Editors should use the editor route separately. Only the
    article's author (``journalist_profile.user``) can delete here.
    """
    article = get_object_or_404(Article, pk=pk)
    jp = getattr(request.user, "journalist_profile", None)
    if not jp or article.author != jp:
        return HttpResponseForbidden("You cannot delete this article.")
    title = article.title
    article.delete()
    messages.success(request, f"Deleted: {title}")
    return HttpResponseRedirect(reverse("newsfeed:user_settings_articles"))


@login_required
def subscribe_journalist_view(request, slug):
    """Follow a journalist with the current user's Reader profile.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Journalist slug.
    :type slug: str
    :return: JSON for XHR or redirect response.
    :rtype: HttpResponse

    Creates a minimal Reader profile first if the user doesn't have one
    yet.
    """
    journalist = get_object_or_404(Journalist, slug=slug)
    reader = getattr(request.user, "reader_profile", None)
    if not reader:
        reader, _ = Reader.objects.get_or_create(user=request.user)
    reader.writer_subscriptions.add(journalist)
    count = Reader.objects.filter(writer_subscriptions=journalist).count()
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": True, "following": True, "count": count})
    messages.success(request, f"Subscribed to {journalist.public_name}.")
    return HttpResponseRedirect(
        reverse("newsfeed:journalist", args=[journalist.slug])
    )


@login_required
def unsubscribe_journalist_view(request, slug):
    """Unfollow a journalist for the current user's Reader profile.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param slug: Journalist slug.
    :type slug: str
    :return: JSON for XHR or redirect response.
    :rtype: HttpResponse
    """
    journalist = get_object_or_404(Journalist, slug=slug)
    reader = getattr(request.user, "reader_profile", None)
    if reader:
        reader.writer_subscriptions.remove(journalist)
    count = Reader.objects.filter(writer_subscriptions=journalist).count()
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": True, "following": False, "count": count})
    messages.info(request, f"Unsubscribed from {journalist.public_name}.")
    return HttpResponseRedirect(
        reverse("newsfeed:journalist", args=[journalist.slug])
    )
