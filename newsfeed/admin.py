"""Django admin configuration for the newsfeed models.

Customises the admin interface for managing publishers, articles, users,
and other models. Includes permission checks so editors can only manage
content within their own publisher scope.
"""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.core.mail import EmailMessage
from django.utils import timezone

from .models import (
    User,
    Publisher,
    Editor,
    Journalist,
    Reader,
    Article,
    Newsletter,
    Comments,
    Thumbs,
    PublisherJournalistApplication,
)


@admin.register(Publisher)
class PublisherAdmin(admin.ModelAdmin):
    list_display = ("name", "website", "contact_email")


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    fieldsets = DjangoUserAdmin.fieldsets + (
        ("Role", {"fields": ("role",)}),
    )
    list_display = ("username", "email", "first_name", "last_name", "role", "is_staff")
    list_filter = ("role", "is_staff", "is_superuser", "is_active")


@admin.register(Editor)
class EditorAdmin(admin.ModelAdmin):
    list_display = ("display_name", "email", "publisher", "is_publisher_admin")
    list_filter = ("publisher", "is_publisher_admin")
    search_fields = (
        "user__first_name",
        "user__last_name",
        "user__username",
        "user__email",
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        # Superusers can see all
        if request.user.is_superuser:
            return qs
        # If the user is linked to an Editor profile and is a publisher admin, limit to their publisher
        # Gather all admin roles for this user (may be multiple publishers now)
        roles = getattr(request.user, "editor_roles", None)
        if roles is not None:
            admin_pubs = roles.filter(is_publisher_admin=True).values_list("publisher_id", flat=True)
            if admin_pubs:
                return qs.filter(publisher_id__in=list(admin_pubs))
        # Otherwise, default queryset
        return qs.none()

    def has_change_permission(self, request, obj=None):
        if request.user.is_superuser:
            return True
        roles = getattr(request.user, "editor_roles", None)
        if roles is None:
            return False
        admin_roles = roles.filter(is_publisher_admin=True)
        if obj is None:
            return admin_roles.exists()
        return admin_roles.filter(publisher=obj.publisher).exists()

    def has_delete_permission(self, request, obj=None):
        return self.has_change_permission(request, obj)

    def has_add_permission(self, request):
        if request.user.is_superuser:
            return True
        roles = getattr(request.user, "editor_roles", None)
        return bool(roles and roles.filter(is_publisher_admin=True).exists())


@admin.register(Journalist)
class JournalistAdmin(admin.ModelAdmin):
    list_display = ("public_name", "display_name", "user")
    search_fields = (
        "display_name",
        "user__first_name",
        "user__last_name",
        "user__username",
        "user__email",
    )


@admin.register(Reader)
class ReaderAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "registration_date")
    search_fields = (
        "user__first_name",
        "user__last_name",
        "user__username",
        "user__email",
    )


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    list_display = ("title", "publisher", "author", "approved", "published_date")
    list_filter = ("publisher", "approved", "tags")
    search_fields = ("title", "summary", "content")
    actions = ["approve_selected_articles"]

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.is_superuser:
            return qs
        roles = getattr(request.user, "editor_roles", None)
        if roles:
            pub_ids = roles.values_list("publisher_id", flat=True)
            return qs.filter(publisher_id__in=pub_ids)
        return qs

    def has_change_permission(self, request, obj=None):
        # Editors can change within their publisher; superusers can always change
        if request.user.is_superuser:
            return True
        roles = getattr(request.user, "editor_roles", None)
        if roles is None:
            return False
        if obj is None:
            return roles.exists()
        return roles.filter(publisher=obj.publisher).exists()

    def approve_selected_articles(self, request, queryset):
        # Permission check
        if not request.user.has_perm("newsfeed.can_approve_article") and not request.user.is_superuser:
            self.message_user(request, "You do not have permission to approve articles.", level="error")
            return
        roles = getattr(request.user, "editor_roles", None)
        if roles is not None and not request.user.is_superuser:
            pub_ids = roles.values_list("publisher_id", flat=True)
            queryset = queryset.filter(publisher_id__in=pub_ids)

        updated = 0
        for article in queryset.select_related("approved_by"):
            if not article.approved:
                article.approved = True
                # Set approved_by if the acting user is an Editor
                # If user has an editor role for the article publisher, set approved_by
                roles = getattr(request.user, "editor_roles", None)
                if roles:
                    role = roles.filter(publisher=article.publisher).first()
                    if role:
                        article.approved_by = role
                article.save(update_fields=["approved", "approved_by", "updated_date"])
                updated += 1

        self.message_user(request, f"Approved {updated} article(s).")

    approve_selected_articles.short_description = "Approve selected articles"


@admin.register(Newsletter)
class NewsletterAdmin(admin.ModelAdmin):
    list_display = ("title", "publisher", "journalist", "sent_date")
    list_filter = ("publisher",)
    search_fields = ("title",)
    actions = ["send_selected_newsletters"]

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.is_superuser:
            return qs
        roles = getattr(request.user, "editor_roles", None)
        if roles:
            pub_ids = roles.values_list("publisher_id", flat=True)
            return qs.filter(publisher_id__in=pub_ids)
        return qs

    def send_selected_newsletters(self, request, queryset):
        if not request.user.has_perm("newsfeed.can_send_newsletter") and not request.user.is_superuser:
            self.message_user(request, "You do not have permission to send newsletters.", level="error")
            return

        roles = getattr(request.user, "editor_roles", None)
        # Only narrow by editor roles if user actually has some; if they have zero roles but possess the permission
        # (e.g., journalist group grants can_send_newsletter) we allow sending for the provided queryset unfiltered.
        if roles is not None and not request.user.is_superuser:
            pub_ids = list(roles.values_list("publisher_id", flat=True))
            if pub_ids:  # only filter if non-empty
                queryset = queryset.filter(publisher_id__in=pub_ids)

        sent_count = 0
        for newsletter in queryset.prefetch_related("readers"):
            recipients = [r.email for r in newsletter.readers.all() if r.email]
            if not recipients:
                continue
            try:
                email = EmailMessage(
                    subject=newsletter.title,
                    body=newsletter.content,
                    from_email=None,  # will fallback to DEFAULT_FROM_EMAIL
                    to=[],
                    bcc=recipients,
                )
                email.send(fail_silently=True)
                sent_count += 1
            except Exception:
                # Don't break for the rest if one fails
                continue

        self.message_user(request, f"Sent {sent_count} newsletter(s).")
        return sent_count

    send_selected_newsletters.short_description = "Send selected newsletters"


@admin.register(Comments)
class CommentsAdmin(admin.ModelAdmin):
    list_display = ("article", "reader", "is_removed", "removed_by", "created_at")
    list_filter = ("is_removed",)
    search_fields = ("content",)


@admin.register(Thumbs)
class ThumbsAdmin(admin.ModelAdmin):
    list_display = ("article", "reader", "is_upvote", "created_at")


@admin.register(PublisherJournalistApplication)
class PublisherJournalistApplicationAdmin(admin.ModelAdmin):
    list_display = ("journalist", "publisher", "status", "created_at", "decided_at")
    list_filter = ("status", "publisher")
    search_fields = (
        "journalist__display_name",
        "journalist__user__first_name",
        "journalist__user__last_name",
        "journalist__user__username",
        "journalist__user__email",
        "publisher__name",
    )
    actions = ["approve_applications", "reject_applications"]

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.is_superuser:
            return qs
        editor_profile = getattr(request.user, "editor_profile", None)
        if editor_profile and editor_profile.is_publisher_admin:
            return qs.filter(publisher=editor_profile.publisher)
        return qs.none()

    def has_add_permission(self, request):
        # Applications created via public form, not admin
        return False

    def _bulk_update(self, request, queryset, new_status):
        count = 0
        for app in queryset.select_related("journalist"):
            if app.status != app.Status.PENDING:
                continue
            app.status = new_status
            app.decided_at = timezone.now()
            app.save(update_fields=["status", "decided_at", "updated_at"])
            # On approval, optionally create Journalist profile if absent
            if new_status == app.Status.APPROVED:
                # Application is already tied to a Journalist; ensure it has a linked user if available
                pass
            count += 1
        self.message_user(request, f"Updated {count} application(s) to {new_status}.")

    def approve_applications(self, request, queryset):
        self._bulk_update(request, queryset, PublisherJournalistApplication.Status.APPROVED)

    def reject_applications(self, request, queryset):
        self._bulk_update(request, queryset, PublisherJournalistApplication.Status.REJECTED)

    approve_applications.short_description = "Approve selected applications"
    reject_applications.short_description = "Reject selected applications"
