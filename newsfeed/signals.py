"""Signal handlers for automatic side effects in the newsfeed app.

This module contains Django signal receivers that handle things like:
- Auto-creating Reader profiles when new users register
- Adding users to appropriate permission groups when profiles are created
- Sending email notifications for article submissions and approvals
- Posting approved articles to X (Twitter) when opted in
"""

import logging

from django.conf import settings
from django.utils import timezone
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.contrib.auth.models import Group
from django.core.mail import send_mail
from django.contrib.auth import get_user_model

from .models import Article, Editor, Journalist, Reader


READER = "Reader"
JOURNALIST = "Journalist"
EDITOR = "Editor"

logger = logging.getLogger(__name__)


def _refresh_x_token(entity) -> str:
    if not getattr(settings, "X_CLIENT_ID", ""):
        return ""
    refresh_token = getattr(entity, "x_refresh_token", "") or ""
    if not refresh_token:
        return ""
    try:
        import requests

        data = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": settings.X_CLIENT_ID,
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
        entity.x_access_token = payload.get("access_token", "") or ""
        entity.x_refresh_token = payload.get("refresh_token", refresh_token) or ""
        entity.x_token_scopes = payload.get("scope", "") or ""
        expires_in = payload.get("expires_in")
        if expires_in:
            entity.x_token_expires_at = timezone.now() + timezone.timedelta(
                seconds=int(expires_in)
            )
        entity.save(
            update_fields=[
                "x_access_token",
                "x_refresh_token",
                "x_token_scopes",
                "x_token_expires_at",
            ]
        )
        return entity.x_access_token
    except Exception:
        logger.exception("X token refresh failed for entity %s", getattr(entity, "pk", None))
        return ""


def _post_article_to_x(article: Article, token_owner=None) -> None:
    """Post a short update to X (formerly Twitter) for an approved article.

    Uses bearer token auth if configured. Silently no-ops if not configured.
    """
    if not getattr(settings, "X_POST_ON_APPROVAL", True):
        return
    author_user = getattr(getattr(article, "author", None), "user", None)
    publisher = getattr(article, "publisher", None)

    token = None
    if token_owner is not None:
        token = getattr(token_owner, "x_access_token", None)
    if not token:
        token = getattr(settings, "X_API_BEARER_TOKEN", None)

    if not token:
        return
    if token_owner and getattr(token_owner, "x_token_expires_at", None):
        if token_owner.x_token_expires_at <= timezone.now():
            token = _refresh_x_token(token_owner) or token
    base_url = getattr(settings, "X_API_BASE_URL", "https://api.x.com/2")
    site_url = getattr(settings, "SITE_URL", "").rstrip("/")
    link = ""
    if site_url:
        link = f" {site_url}/articles/{article.pk}/"
    publisher = getattr(article.publisher, "name", "Independent")
    pub_handle = getattr(article.publisher, "x_handle", "") if article.publisher else ""
    author_user = getattr(getattr(article, "author", None), "user", None)
    author_handle = getattr(author_user, "x_handle", "") if author_user else ""

    def _fmt(handle: str) -> str:
        h = (handle or "").strip()
        if not h:
            return ""
        return h if h.startswith("@") else f"@{h}"

    handle_bits = " ".join([h for h in [_fmt(pub_handle), _fmt(author_handle)] if h])
    text = f"{article.title} — {publisher}. {handle_bits}{link}".strip()

    try:
        import requests

        resp = requests.post(
            f"{base_url}/tweets",
            json={"text": text[:280]},
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
        resp.raise_for_status()
    except Exception:
        # Do not break the app if X API fails
        logger.exception("X post failed for article %s", getattr(article, "pk", None))


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def add_reader_group_on_user_create(sender, instance, created, **kwargs):
    # Assign role-based group on create or update
    User = get_user_model()
    role = getattr(instance, "role", None)
    role_cls = getattr(User, "Role", None)
    role_map = {}
    if role_cls is not None:
        role_map = {
            role_cls.READER: READER,
            role_cls.EDITOR: EDITOR,
            role_cls.JOURNALIST: JOURNALIST,
        }
    group_name = role_map.get(role)
    if group_name:
        group, _ = Group.objects.get_or_create(name=group_name)
        instance.groups.add(group)
    elif created:
        # Default to Reader for legacy users without role
        reader_group, _ = Group.objects.get_or_create(name=READER)
        instance.groups.add(reader_group)


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def enforce_role_fields(sender, instance, **kwargs):
    """Ensure role-specific fields are cleared when role is mutually exclusive.

    - Journalist: clear reader subscriptions
    - Reader: clear independent journalist fields
    """
    User = get_user_model()
    role = getattr(instance, "role", None)
    if not role or not hasattr(User, "Role"):
        return

    if role == User.Role.JOURNALIST:
        if hasattr(instance, "subscriptions"):
            instance.subscriptions.clear()
        if hasattr(instance, "journalist_subscriptions"):
            instance.journalist_subscriptions.clear()
    elif role == User.Role.READER:
        if hasattr(instance, "independent_articles"):
            instance.independent_articles.clear()
        if hasattr(instance, "independent_newsletters"):
            instance.independent_newsletters.clear()


@receiver(post_save, sender=Editor)
def add_editor_group_on_editor_create(sender, instance, created, **kwargs):
    # Ensure linked user (if present) is in Editor group and also Reader
    user = instance.user
    if not user:
        return
    editor_group, _ = Group.objects.get_or_create(name=EDITOR)
    reader_group, _ = Group.objects.get_or_create(name=READER)
    user.groups.add(editor_group, reader_group)
    # Align role if custom user is enabled
    User = get_user_model()
    if hasattr(User, "Role"):
        if getattr(user, "role", None) != User.Role.EDITOR:
            user.role = User.Role.EDITOR
            user.save(update_fields=["role"])


@receiver(post_save, sender=Journalist)
def add_journalist_group_on_journalist_create(sender, instance, created, **kwargs):
    user = instance.user
    if not user:
        return
    journalist_group, _ = Group.objects.get_or_create(name=JOURNALIST)
    reader_group, _ = Group.objects.get_or_create(name=READER)
    user.groups.add(journalist_group, reader_group)
    # Align role if custom user is enabled
    User = get_user_model()
    if hasattr(User, "Role"):
        if getattr(user, "role", None) != User.Role.JOURNALIST:
            user.role = User.Role.JOURNALIST
            user.save(update_fields=["role"])


@receiver(post_save, sender=Reader)
def add_reader_group_on_reader_profile(sender, instance, created, **kwargs):
    user = instance.user
    if not user:
        return
    reader_group, _ = Group.objects.get_or_create(name=READER)
    user.groups.add(reader_group)


@receiver(post_save, sender=Article)
def notify_editors_on_article_submission(sender, instance, created, **kwargs):
    # Notify editors of the publisher when a new article requires review
    if not created:
        return
    if not instance.requires_review or instance.approved:
        return
    editors = Editor.objects.filter(publisher=instance.publisher)
    to_emails = [e.email for e in editors if e.email]
    if to_emails:
        try:
            author_name = getattr(
                instance.author, 'public_name',
                getattr(instance.author, 'name', 'Unknown')
            )
            send_mail(
                subject=f"Article submitted for review: {instance.title}",
                message=(
                    f"An article has been submitted for review.\n\n"
                    f"Title: {instance.title}\n"
                    f"Author: {author_name}"
                ),
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
                recipient_list=to_emails,
                fail_silently=True,
            )
        except Exception:
            # Don't break app if email isn't configured
            pass


@receiver(pre_save, sender=Article)
def track_article_approval_state(sender, instance, **kwargs):
    """Track previous approval state for transition detection."""
    if not instance.pk:
        instance._was_approved = False
        return
    prev = (
        Article.objects.filter(pk=instance.pk)
        .values_list("approved", flat=True)
        .first()
    )
    instance._was_approved = bool(prev)


# Notify readers on approval of article (and post to X)
@receiver(post_save, sender=Article)
def notify_readers_on_article_approval(sender, instance, created, **kwargs):
    # Only on transition to approved
    if not instance.approved or getattr(instance, "_was_approved", False):
        return
    try:
        to_emails = []
        # Publisher subscribers
        if instance.publisher:
            pub_subs = Reader.objects.filter(subscriptions=instance.publisher)
            to_emails.extend([r.email for r in pub_subs if r.email])
        # Author followers
        if instance.author:
            author_followers = Reader.objects.filter(writer_subscriptions=instance.author)
            to_emails.extend([r.email for r in author_followers if r.email])
        # De-duplicate
        to_emails = list(dict.fromkeys(to_emails))
        if to_emails:
            author_name = getattr(
                instance.author, 'public_name',
                getattr(instance.author, 'name', 'Unknown')
            )
            pub_name = getattr(instance.publisher, 'name', 'Independent')
            send_mail(
                subject=f"New article: {instance.title}",
                message=(
                    f"A new article has been published.\n\n"
                    f"Title: {instance.title}\n"
                    f"Publisher: {pub_name}\n"
                    f"Author: {author_name}\n"
                    f"Summary: {instance.summary}"
                ),
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
                recipient_list=to_emails,
                fail_silently=True,
            )
        if getattr(instance, "post_to_author_x_on_approval", False):
            author_user = getattr(getattr(instance, "author", None), "user", None)
            _post_article_to_x(instance, token_owner=author_user)
        if getattr(instance, "post_to_publisher_x_on_approval", False):
            publisher = getattr(instance, "publisher", None)
            _post_article_to_x(instance, token_owner=publisher)
    except Exception:
        pass
