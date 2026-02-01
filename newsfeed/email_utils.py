"""Email utility functions for the newsfeed app.

Provides helpers for rendering email content from templates. Currently
used for invite emails, but can be extended for other notification types.
"""

from django.template.loader import render_to_string
from django.conf import settings
from django.utils.html import strip_tags
from django.core.mail import send_mail


def render_invite_email(invite):
    """Return (subject, body) for a PublisherInvite using a single template.

    Currently does not send email; caller may later plug into an email backend.
    The template uses the same file with a subject_only flag to avoid duplication.
    """
    ctx = {
        'invite': invite,
        'site_base_url': getattr(settings, 'SITE_BASE_URL', 'http://localhost:8000'),
    }
    # Render subject
    subject = render_to_string('newsfeed/emails/invite_email.txt', {**ctx, 'subject_only': True}).strip()
    # Render full body
    body = render_to_string('newsfeed/emails/invite_email.txt', {**ctx, 'subject_only': False})
    body = strip_tags(body)  # Defensive if template later becomes HTML
    return subject, body


def send_invite_email(invite) -> None:
    """Send the invite email via Django's email backend."""
    subject, body = render_invite_email(invite)
    recipient = getattr(invite.invited_user, "email", "") or ""
    if not recipient:
        return
    send_mail(
        subject=subject,
        message=body,
        from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
        recipient_list=[recipient],
        fail_silently=True,
    )
