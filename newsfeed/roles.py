"""Role and permission setup for the newsfeed app.

Defines the three main user groups (Reader, Journalist, Editor) and their
associated permissions. The setup function is idempotent and safe to run
multiple times - it gets called automatically after migrations.
"""

from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType

from .models import Article, Comments, Newsletter


ROLE_EDITOR = "Editor"
ROLE_JOURNALIST = "Journalist"
ROLE_READER = "Reader"


def setup_roles_and_permissions():
    """
    Idempotently create Groups and assign both built-in and custom permissions.
    Safe to run multiple times; uses get_or_create and set operations.
    """
    # Content types
    article_ct = ContentType.objects.get_for_model(Article)
    newsletter_ct = ContentType.objects.get_for_model(Newsletter)
    comment_ct = ContentType.objects.get_for_model(Comments)

    # Ensure custom permissions exist (mirrors Meta.permissions)
    can_approve_article, _ = Permission.objects.get_or_create(
        codename="can_approve_article",
        name="Can approve article",
        content_type=article_ct,
    )
    can_publish_article, _ = Permission.objects.get_or_create(
        codename="can_publish_article",
        name="Can publish article",
        content_type=article_ct,
    )
    can_submit_without_review, _ = Permission.objects.get_or_create(
        codename="can_submit_without_review",
        name="Can submit article without review",
        content_type=article_ct,
    )
    can_send_newsletter, _ = Permission.objects.get_or_create(
        codename="can_send_newsletter",
        name="Can send newsletter",
        content_type=newsletter_ct,
    )
    can_moderate_comment, _ = Permission.objects.get_or_create(
        codename="can_moderate_comment",
        name="Can moderate or hide comments",
        content_type=comment_ct,
    )

    # Default model permissions
    add_article = Permission.objects.get(codename="add_article", content_type=article_ct)
    change_article = Permission.objects.get(codename="change_article", content_type=article_ct)
    # delete_article intentionally not assigned broadly; omit retrieval to avoid unused var
    view_article = Permission.objects.get(codename="view_article", content_type=article_ct)

    add_newsletter = Permission.objects.get(codename="add_newsletter", content_type=newsletter_ct)
    change_newsletter = Permission.objects.get(codename="change_newsletter", content_type=newsletter_ct)
    # delete_newsletter intentionally not assigned broadly; omit retrieval to avoid unused var
    view_newsletter = Permission.objects.get(codename="view_newsletter", content_type=newsletter_ct)

    add_comment = Permission.objects.get(codename="add_comments", content_type=comment_ct)
    change_comment = Permission.objects.get(codename="change_comments", content_type=comment_ct)
    delete_comment = Permission.objects.get(codename="delete_comments", content_type=comment_ct)
    view_comment = Permission.objects.get(codename="view_comments", content_type=comment_ct)

    # Groups
    editor_group, _ = Group.objects.get_or_create(name=ROLE_EDITOR)
    journalist_group, _ = Group.objects.get_or_create(name=ROLE_JOURNALIST)
    reader_group, _ = Group.objects.get_or_create(name=ROLE_READER)

    # Assign permissions to groups (idempotent add)
    editor_group.permissions.add(
        view_article, change_article, can_approve_article,
        view_newsletter, change_newsletter,
        view_comment, change_comment, delete_comment, can_moderate_comment,
    )

    journalist_group.permissions.add(
        view_article, add_article, change_article,
        can_submit_without_review, can_send_newsletter,
        view_newsletter, add_newsletter,
        view_comment, add_comment,
    )

    reader_group.permissions.add(
        view_article, view_newsletter, view_comment, add_comment,
    )

    return {
        "created_or_updated_groups": [
            ROLE_EDITOR,
            ROLE_JOURNALIST,
            ROLE_READER,
        ]
    }
