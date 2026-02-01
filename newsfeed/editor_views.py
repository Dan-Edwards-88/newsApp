"""Editor-facing views: approve, edit-as-editor, and relinquish role.

These views are scoped to the editor's publishers and follow common
patterns in this project:
- Keep logic per-publisher and validate the current editor role.
- Return to named routes using reverse(); add user messages.
- Avoid unnecessary updates to Article.updated_date (the model takes
    care of this via its custom save() implementation).
"""

from typing import Any, List

from django.contrib.auth.decorators import login_required, permission_required
from django.shortcuts import get_object_or_404, render
from django.http import (
        HttpRequest,
        HttpResponse,
        HttpResponseForbidden,
        HttpResponseRedirect,
)
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.contrib import messages

from .models import Article, Editor
from .forms import EditorArticleForm


def _user_editor_publishers(user: Any) -> List[int]:
    """Return a list of publisher IDs the user is an editor for.

    Uses the related name `editor_roles` on the User model to gather
    publisher associations. Returns an empty list for non-editors.
    """
    roles = getattr(user, "editor_roles", None)
    if roles is None:
        return []
    return list(roles.values_list("publisher_id", flat=True))


@login_required
@permission_required("newsfeed.can_approve_article", raise_exception=True)
def approve_article_view(request: HttpRequest, article_id: int) -> HttpResponse:
    """Approve a pending article within the editor's publisher scope.

    Authorization rules:
    - Superusers can approve any article.
    - Editors may only approve articles that belong to their publisher.

    On success, sets approved=True and records approved_by when a
    matching editor role exists for the current user.
    """
    article = get_object_or_404(
        Article.objects.select_related("publisher"), pk=article_id
    )
    # Scope: editor can only approve within their publisher
    if not request.user.is_superuser and article.publisher is not None:
        editor_pubs = _user_editor_publishers(request.user)
        pub_id = getattr(article.publisher, "id", None)
        if pub_id not in editor_pubs:
            return HttpResponseForbidden(
                "You cannot approve articles outside your publisher."
            )

    if not article.approved:
        # Find a matching editor role for this article's publisher
        roles = getattr(request.user, "editor_roles", None)
        article.approved = True
        if roles and article.publisher is not None:
            role = roles.filter(publisher=article.publisher).first()
            if role:
                article.approved_by = role
        article.save(update_fields=["approved", "approved_by", "updated_date"])
    if article.publisher is not None:
        return HttpResponseRedirect(
            reverse(
                "newsfeed:publisher_dashboard_articles",
                args=[article.publisher.slug],
            )
        )
    return HttpResponseRedirect(
        reverse("newsfeed:article_detail", args=[article.pk])
    )


@login_required
def relinquish_editor_role_view(
    request: HttpRequest, editor_id: int
) -> HttpResponse:
    """Relinquish an editor role unless it is the master admin role.

    Editors with `is_publisher_admin=True` cannot relinquish directly;
    they must transfer admin first.
    """
    role = get_object_or_404(Editor, pk=editor_id, user=request.user)
    if role.is_publisher_admin:
        messages.error(
            request,
            (
                "You are the master admin for this publisher and "
                "cannot relinquish that role."
            ),
        )
        return HttpResponseRedirect(reverse("newsfeed:user_settings_jobs"))
    pub_name = role.publisher.name
    role.delete()
    messages.info(
        request, f"You have relinquished your editor role at {pub_name}."
    )
    return HttpResponseRedirect(reverse("newsfeed:user_settings_jobs"))


@login_required
def edit_article_as_editor_view(request: HttpRequest, pk: int) -> HttpResponse:
    """Edit an article as an editor within their publisher scope.

    - Requires editor role for the article's publisher (or superuser).
    - Keeps the article's publisher fixed; cannot be changed here.
    - Supports an optional "approve now" toggle in the form.
    """
    article = get_object_or_404(
        Article.objects.select_related("publisher"), pk=pk
    )
    publisher = article.publisher
    if publisher:
        # Authorization: must be an editor for this publisher or superuser
        roles = getattr(request.user, "editor_roles", None)
        is_allowed = bool(request.user.is_superuser)
        role_for_pub = None
        if roles:
            role_for_pub = roles.filter(publisher=publisher).first()
            if role_for_pub:
                is_allowed = True
        if not is_allowed:
            return HttpResponseForbidden(
                "You are not allowed to edit this article."
            )

        if request.method == "POST":
            form = EditorArticleForm(
                request.POST,
                request.FILES,
                instance=article,
                hide_publisher=True,
            )
            if form.is_valid():
                obj = form.save(commit=False)
                # Keep publisher fixed
                obj.publisher = publisher
                if form.cleaned_data.get("approve_now"):
                    obj.approved = True
                    obj.requires_review = False
                    if role_for_pub:
                        obj.approved_by = role_for_pub
                obj.save()
                messages.success(
                    request,
                    "Article updated."
                    if not form.cleaned_data.get("approve_now")
                    else "Article updated and approved.",
                )
                return HttpResponseRedirect(
                    reverse(
                        "newsfeed:publisher_dashboard", args=[publisher.slug]
                    )
                )
    else:
        form = EditorArticleForm(instance=article, hide_publisher=True)

    return render(
        request,
        "newsfeed/article_form.html",
        {
            "form": form,
            "is_edit": True,
            "article": article,
            "publisher": publisher,
            "slug": publisher.name if publisher else "Independent",
            "is_independent": False,
        },
    )


@login_required
@require_POST
def delete_article_as_editor_view(request: HttpRequest, pk: int) -> HttpResponse:
    """Delete an article within the editor's publisher scope.

    Rules:
    - Superusers may delete any article.
    - Editors may delete only articles belonging to their publisher.
    - Redirect back to the publisher's Articles dashboard with a message.
    """
    article = get_object_or_404(
        Article.objects.select_related("publisher"), pk=pk
    )
    publisher = article.publisher
    if not publisher:
        return HttpResponseForbidden(
            "Only publisher-owned articles can be deleted here."
        )
    # Authorization: must be superuser or an editor for this publisher
    is_allowed = bool(request.user.is_superuser)
    if not is_allowed:
        editor_pubs = _user_editor_publishers(request.user)
        pub_id = getattr(publisher, "id", None)
        is_allowed = pub_id in editor_pubs
    if not is_allowed:
        return HttpResponseForbidden(
            "You are not allowed to delete this article."
        )
    title = article.title
    article.delete()
    messages.success(request, f"Deleted: {title}")
    return HttpResponseRedirect(
        reverse("newsfeed:publisher_dashboard_articles", args=[publisher.slug])
    )
