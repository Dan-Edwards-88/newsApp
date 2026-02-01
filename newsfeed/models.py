"""Core data models for the newsfeed application.

This module defines the database schema for the news platform, including:
- User: Custom user model with role-based fields (Reader, Editor, Journalist)
- Publisher: News organisations that publish content
- Editor: Users who manage content for a specific publisher
- Journalist: Content creators who write articles
- Reader: Users who consume and interact with content
- Article: News stories with approval workflow
- Comments, Thumbs, CommentVote: Reader engagement features
- PublisherInvite, PublisherJournalistApplication: Onboarding workflows
"""

from django.db import models
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.utils.text import slugify
from django.utils import timezone


class User(AbstractUser):
    """Custom user model extending Django's built-in authentication.

    Adds role-based fields to track whether a user is primarily a Reader,
    Editor, or Journalist. Also stores X (Twitter) OAuth credentials for
    social posting features.
    """

    class Role(models.TextChoices):
        READER = "reader", "Reader"
        EDITOR = "editor", "Editor"
        JOURNALIST = "journalist", "Journalist"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.READER,
    )

    # Reader role fields
    subscriptions = models.ManyToManyField(
        "Publisher",
        blank=True,
        related_name="user_subscribers",
        help_text="Publishers this user subscribes to (Reader role).",
    )
    journalist_subscriptions = models.ManyToManyField(
        "Journalist",
        blank=True,
        related_name="user_followers",
        help_text="Journalists this user subscribes to (Reader role).",
    )

    # Journalist role fields
    independent_articles = models.ManyToManyField(
        "Article",
        blank=True,
        related_name="independent_authors",
        help_text="Independent articles published by this user (Journalist role).",
    )
    independent_newsletters = models.ManyToManyField(
        "Newsletter",
        blank=True,
        related_name="independent_authors",
        help_text="Independent newsletters published by this user (Journalist role).",
    )
    x_handle = models.CharField(
        max_length=50,
        blank=True,
        help_text="Optional X (Twitter) handle for this user.",
    )
    x_access_token = models.TextField(blank=True, default="")
    x_refresh_token = models.TextField(blank=True, default="")
    x_token_expires_at = models.DateTimeField(null=True, blank=True)
    x_token_scopes = models.TextField(blank=True, default="")


class Publisher(models.Model):
    """A news organisation that publishes articles.

    Publishers are entities (not user roles) that journalists submit content to.
    Each publisher can have multiple editors and journalists, and maintains its
    own X (Twitter) integration for social posting.
    """

    name = models.CharField(max_length=100)
    website = models.URLField()
    contact_email = models.EmailField(unique=True)
    x_handle = models.CharField(
        max_length=50,
        blank=True,
        help_text="Optional X (Twitter) handle for this publisher.",
    )
    x_access_token = models.TextField(blank=True, default="")
    x_refresh_token = models.TextField(blank=True, default="")
    x_token_expires_at = models.DateTimeField(null=True, blank=True)
    x_token_scopes = models.TextField(blank=True, default="")
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    requires_review_by_default = models.BooleanField(
        default=True,
        help_text="If enabled, journalist submissions for this publisher require editor approval.",
    )

    def __str__(self):
        """Return the publisher name for display.

        :returns: Publisher name.
        :rtype: str
        """
        return self.name

    def save(self, *args, **kwargs):
        """Generate a unique slug from ``name`` on first save.

        :param args: Positional args passed to ``save``.
        :param kwargs: Keyword args passed to ``save``.
        :returns: None
        :rtype: None
        """
        if not self.slug:
            base = slugify(self.name)
            slug = base
            i = 1
            while (
                Publisher.objects.filter(slug=slug)
                .exclude(pk=self.pk)
                .exists()
            ):
                i += 1
                slug = f"{base}-{i}"
            self.slug = slug
        super().save(*args, **kwargs)


class Editor(models.Model):
    """Represents a user's editorial role for a specific publisher.

    Originally the project restricted a user to a single Editor profile via a
    OneToOneField. To support users acting as editor/admin for multiple
    publishers, this has been refactored to a ForeignKey with a uniqueness
    constraint on (user, publisher).
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="editor_roles",
    )
    publisher = models.ForeignKey(Publisher, on_delete=models.CASCADE)
    is_publisher_admin = models.BooleanField(default=False)

    class Meta:
        unique_together = ("user", "publisher")

    def __str__(self):
        """Return a human-friendly display name.

        :returns: Editor display name.
        :rtype: str
        """
        return self.display_name

    @property
    def display_name(self) -> str:
        """Return full name if available, else username.

        :returns: Display name string.
        :rtype: str
        """
        full = getattr(self.user, "get_full_name", lambda: "")() or ""
        return full.strip() or getattr(self.user, "username", str(self.user))

    @property
    def email(self) -> str:
        """Return the editor's email address.

        :returns: Email address.
        :rtype: str
        """
        return getattr(self.user, "email", "")


class Journalist(models.Model):
    """A content creator profile linked to a user account.

    Journalists write articles for publishers. They can have a display name
    (pen name) separate from their user account name. The slug is auto-generated
    for URL-friendly profile pages.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="journalist_profile",
    )
    display_name = models.CharField(
        max_length=150,
        blank=True,
        help_text="Optional pen name shown in public listings.",
    )
    bio = models.TextField()
    slug = models.SlugField(max_length=120, unique=True, blank=True)

    def __str__(self):
        """Return the public display name.

        :returns: Public name for display.
        :rtype: str
        """
        return self.public_name

    @property
    def public_name(self) -> str:
        """Prefer the linked user's full name, else stored display name, else username/email fallback.

        - Keeps slug for URL purposes via the existing slug field.
        - Does not persist anything; purely presentation.
        """
        user = getattr(self, "user", None)
        display = (self.display_name or "").strip()
        if display:
            return display
        if user:
            full = getattr(user, "get_full_name", lambda: "")() or ""
            if full.strip():
                return full.strip()
            # fallbacks: username then email
            for attr in ("username", "email"):
                val = getattr(user, attr, "") or ""
                if val:
                    return val
        # finally fallback to primary key to maintain stability
        return f"Journalist {self.pk or ''}".strip()

    def _slug_source(self) -> str:
        """Return the best available name source for slugging.

        :returns: Name source string.
        :rtype: str
        """
        display = (self.display_name or "").strip()
        if display:
            return display
        user = getattr(self, "user", None)
        if user:
            options = [
                getattr(user, "get_full_name", lambda: "")(),
                getattr(user, "username", ""),
                getattr(user, "email", ""),
            ]
            for candidate in options:
                if candidate:
                    return candidate
        return "journalist"

    def save(self, *args, **kwargs):
        """Generate a unique slug on first save.

        :param args: Positional args passed to ``save``.
        :param kwargs: Keyword args passed to ``save``.
        :returns: None
        :rtype: None
        """
        if not self.slug:
            base = slugify(self._slug_source()) or "journalist"
            slug = base
            i = 1
            while (
                Journalist.objects.filter(slug=slug)
                .exclude(pk=self.pk)
                .exists()
            ):
                i += 1
                slug = f"{base}-{i}"
            self.slug = slug
        super().save(*args, **kwargs)


class Reader(models.Model):
    """A reader profile for users who consume content.

    Readers can subscribe to publishers and follow journalists to get
    personalised content. They can also comment on articles and vote
    on content they find helpful or interesting.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="reader_profile",
    )
    registration_date = models.DateTimeField(auto_now_add=True)
    photo = models.ImageField(upload_to="userpics/", null=True, blank=True)
    subscriptions = models.ManyToManyField(
        Publisher, related_name="subscribers"
    )
    writer_subscriptions = models.ManyToManyField(
        Journalist, related_name="followers"
    )

    @property
    def name(self):
        """Return the best available display name for the reader.

        :returns: Display name string.
        :rtype: str
        """
        user = getattr(self, "user", None)
        if user:
            full = getattr(user, "get_full_name", lambda: "")() or ""
            if full.strip():
                return full.strip()
            for attr in ("username", "email"):
                val = getattr(user, attr, "") or ""
                if val:
                    return val
        return f"Reader {self.pk or ''}".strip()

    def __str__(self):
        """Return the reader display name.

        :returns: Reader name.
        :rtype: str
        """
        return self.name

    @property
    def email(self) -> str:
        """Return the reader's email address.

        :returns: Email address.
        :rtype: str
        """
        return getattr(self.user, "email", "")


class PublisherJournalistApplication(models.Model):
    """Tracks when a journalist applies to write for a publisher.

    The application goes through a workflow: pending -> approved/rejected.
    If approved, the journalist gets an invite they must accept before
    they can actually start submitting articles for that publisher.
    Applications can also be withdrawn by the journalist if they change
    their mind before a decision is made.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = (
            "approved",
            "Approved",
        )  # (legacy meaning: fully approved/active OR will transition after acceptance)
        APPROVED_AWAITING_ACCEPT = (
            "approved_wait",
            "Approved - Awaiting Acceptance",
        )
        REJECTED = "rejected", "Rejected"
        WITHDRAWN = "withdrawn", "Withdrawn"

    journalist = models.ForeignKey(
        Journalist,
        on_delete=models.CASCADE,
        related_name="publisher_applications",
    )
    publisher = models.ForeignKey(
        Publisher,
        on_delete=models.CASCADE,
        related_name="journalist_applications",
    )
    motivation = models.TextField(blank=True)

    status = models.CharField(
        max_length=30, choices=Status.choices, default=Status.PENDING
    )
    decline_reason = models.TextField(
        blank=True,
        help_text="Optional reason provided by publisher when rejecting.",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("journalist", "publisher")
        ordering = ["-created_at"]
        verbose_name = "Publisher Journalist Application"
        verbose_name_plural = "Publisher Journalist Applications"

    def __str__(self):
        """Return a compact string showing applicant, publisher, and status.

        :returns: Summary string.
        :rtype: str
        """
        try:
            u = getattr(self.journalist, "user", None)
            uname = getattr(u, "get_username", lambda: str(u))()
        except Exception:
            uname = str(getattr(self.journalist, "pk", "unknown"))
        return f"{uname} -> {self.publisher} ({self.status})"

    @property
    def awaiting_acceptance(self):
        """Return True if approved but still awaiting invite acceptance.

        :returns: True when awaiting acceptance.
        :rtype: bool
        """
        return self.status == self.Status.APPROVED_AWAITING_ACCEPT

    def mark_withdrawn(self):
        """Withdraw a pending application and set decision timestamp.

        :returns: None
        :rtype: None
        """
        if self.status == self.Status.PENDING:
            self.status = self.Status.WITHDRAWN
            from django.utils import timezone

            self.decided_at = timezone.now()
            self.save(update_fields=["status", "decided_at", "updated_at"])


class Article(models.Model):
    """The main content model - an article written by a journalist.

    Articles go through an approval workflow before becoming visible to
    readers. They can optionally be posted to X (Twitter) when approved,
    either on the author's account, the publisher's account, or both.
    The updated_date field is carefully managed to only change when actual
    content is modified, not when metadata like approval status changes.
    """

    title = models.CharField(max_length=200)
    summary = models.CharField(max_length=200)
    content = models.TextField()
    tags = models.CharField(max_length=200, null=True, blank=True)
    images = models.ImageField(upload_to="articles/", null=True, blank=True)
    published_date = models.DateTimeField(auto_now_add=True)
    updated_date = models.DateTimeField(null=True, blank=True, default=None)
    requires_review = models.BooleanField(default=True)
    approved = models.BooleanField(default=False)
    approved_by = models.ForeignKey(
        Editor, on_delete=models.SET_NULL, null=True, blank=True
    )
    post_to_author_x_on_approval = models.BooleanField(
        default=False,
        help_text="Opt-in: post this article to the author's X account on approval.",
    )
    post_to_publisher_x_on_approval = models.BooleanField(
        default=False,
        help_text="Opt-in: post this article to the publisher's X account on approval.",
    )
    author = models.ForeignKey(Journalist, on_delete=models.CASCADE)
    publisher = models.ForeignKey(
        Publisher, on_delete=models.CASCADE, null=True, blank=True
    )
    # Application sample support
    is_sample_submission = models.BooleanField(default=False)
    sample_for_application = models.OneToOneField(
        "PublisherJournalistApplication",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sample_article",
    )

    def __str__(self):
        """Return the article title for display.

        :returns: Article title.
        :rtype: str
        """
        return self.title

    def save(self, *args, **kwargs):
        """Persist without bumping updated_date unless content changed.

        - Content fields considered: title, summary, content, tags, images, publisher
        - Non-content fields (approved, requires_review, approved_by, etc.) won't touch updated_date
        - Honors caller-provided update_fields but removes 'updated_date' when no content change
        """
        # On create, do not set updated_date (stays None unless explicitly provided)
        if not self.pk:
            return super().save(*args, **kwargs)

        # Fetch original row to compare
        try:
            original = Article.objects.only(
                "title",
                "summary",
                "content",
                "tags",
                "images",
                "publisher",
                "updated_date",
            ).get(pk=self.pk)
        except Article.DoesNotExist:
            return super().save(*args, **kwargs)

        def _val(v):
            # Normalize FileField values to their name for comparison
            try:
                return v.name if hasattr(v, "name") else v
            except Exception:
                return v

        content_changed = any(
            [
                (original.title or "") != (self.title or ""),
                (original.summary or "") != (self.summary or ""),
                (original.content or "") != (self.content or ""),
                (original.tags or "") != (self.tags or ""),
                _val(original.images) != _val(self.images),
                (getattr(original.publisher, "pk", None))
                != (getattr(self.publisher, "pk", None)),
            ]
        )

        # If content didn't change, avoid updating updated_date
        if not content_changed:
            # If caller specified update_fields, drop updated_date from it
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                uf = set(update_fields)
                if "updated_date" in uf:
                    uf.discard("updated_date")
                if not uf:
                    # Nothing to update
                    return
                kwargs["update_fields"] = list(uf)
                return super().save(*args, **kwargs)

            # Compute changed fields and update only those (excluding updated_date)
            changed = []
            for field in self._meta.fields:
                name = field.name
                if name in ("id", "pk", "updated_date"):
                    continue
                old = getattr(original, name)
                new = getattr(self, name)
                if _val(old) != _val(new):
                    changed.append(name)
            if not changed:
                # No changes at all; skip DB write
                return
            return super().save(update_fields=changed)

        # Otherwise, set updated_date now (manual, since field no longer uses auto_now)
        now = timezone.now()
        self.updated_date = now
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            uf = set(update_fields)
            uf.add("updated_date")
            kwargs["update_fields"] = list(uf)
        return super().save(*args, **kwargs)

    class Meta:
        permissions = [
            ("can_approve_article", "Can approve article"),
            ("can_publish_article", "Can publish article"),
            ("can_submit_without_review", "Can submit article without review"),
        ]


class Newsletter(models.Model):
    """A newsletter sent out by a publisher to subscribed readers.

    Newsletters bundle together multiple articles and can be composed by
    journalists. They track when they were sent and which readers received
    them, making it easy to manage email communications.
    """

    title = models.CharField(max_length=200)
    content = models.TextField()
    sent_date = models.DateTimeField(auto_now_add=True)
    updated_date = models.DateTimeField(auto_now=True)
    readers = models.ManyToManyField(Reader)
    publisher = models.ForeignKey(Publisher, on_delete=models.CASCADE)
    journalist = models.ForeignKey(Journalist, on_delete=models.CASCADE)
    articles = models.ManyToManyField(Article)

    def __str__(self):
        """Return the newsletter title for display.

        :returns: Newsletter title.
        :rtype: str
        """
        return self.title

    class Meta:
        permissions = [
            ("can_send_newsletter", "Can send newsletter"),
        ]


class Comments(models.Model):
    """Reader comments on articles, with support for threaded replies.

    Comments can be nested through the parent field, allowing conversations
    to develop under articles. Editors can moderate by marking comments as
    removed without actually deleting them from the database.
    """

    article = models.ForeignKey(Article, on_delete=models.CASCADE)
    reader = models.ForeignKey(Reader, on_delete=models.CASCADE)
    content = models.TextField()
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="replies",
    )
    is_removed = models.BooleanField(default=False)
    removed_by = models.ForeignKey(
        Editor, on_delete=models.SET_NULL, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        permissions = [
            ("can_moderate_comment", "Can moderate or hide comments"),
        ]


class Thumbs(models.Model):
    """Tracks reader upvotes and downvotes on articles.

    Each reader can only have one vote per article (enforced by unique_together).
    The is_upvote field determines whether it's a thumbs up or thumbs down.
    """

    article = models.ForeignKey(Article, on_delete=models.CASCADE)
    reader = models.ForeignKey(Reader, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    is_upvote = models.BooleanField()

    class Meta:
        unique_together = ("article", "reader")


class CommentVote(models.Model):
    """Tracks reader upvotes and downvotes on comments.

    Similar to Thumbs but for comments instead of articles. Helps surface
    the most helpful comments in a discussion thread.
    """

    comment = models.ForeignKey(
        Comments, on_delete=models.CASCADE, related_name="votes"
    )
    reader = models.ForeignKey(Reader, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    is_upvote = models.BooleanField()

    class Meta:
        unique_together = ("comment", "reader")


class PublisherInvite(models.Model):
    """Invite a user (by existing account) to become an Editor or Journalist.

    We intentionally separate invite workflow from immediate role creation so that
    a user can accept/decline from their user control panel. Editors may mark
    invites for editor role; journalist invites simply ensure a Journalist profile
    is created upon acceptance.
    """

    class RoleType(models.TextChoices):
        EDITOR = "editor", "Editor"
        JOURNALIST = "journalist", "Journalist"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        CANCELED = "canceled", "Canceled"

    publisher = models.ForeignKey(
        Publisher, on_delete=models.CASCADE, related_name="invites"
    )
    invited_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="publisher_invites",
    )
    role_type = models.CharField(max_length=20, choices=RoleType.choices)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING
    )
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    canceled_at = models.DateTimeField(null=True, blank=True)
    # Add origin flag & optional related application reference + email skeleton fields
    originating_application = models.ForeignKey(
        "PublisherJournalistApplication",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="generated_invite",
    )
    initiated_by_user = models.BooleanField(
        default=False,
        help_text=(
            "If true, this invite originated from a user action (application) "
            "rather than a direct publisher send."
        ),
    )

    class Meta:
        unique_together = ("publisher", "invited_user", "role_type")
        ordering = ["-created_at"]

    def __str__(self):
        """Return a readable invite summary.

        :returns: Invite summary string.
        :rtype: str
        """
        return f"Invite {self.invited_user} -> {self.publisher} ({self.role_type}/{self.status})"

    def mark_status(self, new_status):
        """Update status and set the appropriate timestamp.

        :param new_status: New status value.
        :type new_status: str
        :returns: None
        :rtype: None
        """
        from django.utils import timezone as _tz

        if new_status not in {
            self.Status.ACCEPTED,
            self.Status.DECLINED,
            self.Status.CANCELED,
        }:
            return
        self.status = new_status
        if new_status == self.Status.CANCELED:
            self.canceled_at = _tz.now()
        else:
            self.decided_at = _tz.now()
        self.save(update_fields=["status", "decided_at", "canceled_at"])

    def reset_pending(self):
        """Re-open a previously decided invite as pending."""
        self.status = self.Status.PENDING
        self.decided_at = None
        self.canceled_at = None
        self.save(update_fields=["status", "decided_at", "canceled_at"])

    def queue_email(self):  # placeholder for future async/email integration
        """Send the invite email immediately using the current backend.

        :returns: None
        :rtype: None
        """
        # For now, send immediately via Django's email backend (console).
        try:
            from .email_utils import send_invite_email

            send_invite_email(self)
        except Exception:
            return None
        return None


class PublisherJournalistMembership(models.Model):
    """Persistent per-publisher journalist membership.

    This provides an authoritative link that a user is allowed to submit
    articles as a journalist for a specific publisher. It replaces inference
    from authored articles and avoids relying on transient invites/apps.

    Re-apply workflow: memberships are unique per (user, publisher). When
    relinquished, we mark inactive and set ended_at; later approvals can
    reactivate the same row by setting is_active=True and clearing ended_at.
    """

    class Source(models.TextChoices):
        INVITE = "invite", "Accepted Invite"
        APPLICATION = "application", "Approved Application"
        SELF_ADD = "self_add", "Admin Self-Add"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="journalist_memberships",
    )
    publisher = models.ForeignKey(
        Publisher,
        on_delete=models.CASCADE,
        related_name="journalist_memberships",
    )
    is_active = models.BooleanField(default=True)
    source = models.CharField(
        max_length=20, choices=Source.choices, blank=True
    )
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("user", "publisher")
        ordering = ["-started_at"]

    def __str__(self):
        """Return a concise membership state string.

        :returns: Membership summary string.
        :rtype: str
        """
        state = "active" if self.is_active else "ended"
        return f"{self.user} @ {self.publisher} ({state})"

    def deactivate(self):
        """Deactivate the membership and set ``ended_at``.

        :returns: None
        :rtype: None
        """
        if self.is_active:
            self.is_active = False
            self.ended_at = timezone.now()
            self.save(update_fields=["is_active", "ended_at", "updated_at"])

    def activate(self, source=None):
        """Activate the membership and optionally set ``source``.

        :param source: Optional membership source.
        :type source: str | None
        :returns: None
        :rtype: None
        """
        self.is_active = True
        self.ended_at = None
        if source:
            self.source = source
        self.save(
            update_fields=["is_active", "ended_at", "source", "updated_at"]
        )
