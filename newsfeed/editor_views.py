"""Editor-facing views: approve, edit-as-editor, and relinquish role.

These views are scoped to the editor's publishers and follow common
project conventions: keep logic per-publisher, validate editor role, use
``reverse()`` with messages, and avoid unnecessary updates to
``Article.updated_date`` (handled by the model's ``save()``).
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
    """Return publisher IDs where the user is an editor.

    :param user: User instance to inspect.
    :type user: Any
    :return: List of publisher IDs. Empty when the user has no editor roles.
    :rtype: list[int]
    """
    roles = getattr(user, "editor_roles", None)
    if roles is None:
        return []
    return list(roles.values_list("publisher_id", flat=True))


@login_required
@permission_required("newsfeed.can_approve_article", raise_exception=True)
def approve_article_view(request: HttpRequest, article_id: int) -> HttpResponse:
    """Approve a pending article within the editor's publisher scope.

    :param request: HTTP request object.
    :type request: HttpRequest
    :param article_id: Article primary key.
    :type article_id: int
    :return: Redirect response to the publisher dashboard or article detail.
    :rtype: HttpResponse

    Superusers can approve any article. Editors can approve only
    articles within their publisher. On success, sets ``approved=True``
    and records ``approved_by`` when a matching editor role exists for
    the current user.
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

    :param request: HTTP request object.
    :type request: HttpRequest
    :param editor_id: Editor role primary key.
    :type editor_id: int
    :return: Redirect response to the jobs/settings page.
    :rtype: HttpResponse

    Editors with ``is_publisher_admin=True`` cannot relinquish directly;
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

    :param request: HTTP request object.
    :type request: HttpRequest
    :param pk: Article primary key.
    :type pk: int
    :return: Rendered edit form or redirect response after save.
    :rtype: HttpResponse

    Requires an editor role for the article's publisher (or superuser).
    Keeps the article's publisher fixed and supports an optional
    "approve now" toggle in the form.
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

    :param request: HTTP request object.
    :type request: HttpRequest
    :param pk: Article primary key.
    :type pk: int
    :return: Redirect response to the publisher's Articles dashboard.
    :rtype: HttpResponse

    Superusers may delete any article. Editors may delete only articles
    belonging to their publisher.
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
