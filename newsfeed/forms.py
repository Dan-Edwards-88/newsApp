"""Django forms for the newsfeed application.

This module contains all the form classes used throughout the app, including
forms for articles, comments, user registration, authentication, and various
admin/editor operations. Most forms are styled with Bootstrap classes and
support floating labels where appropriate.
"""

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordChangeForm, PasswordResetForm, SetPasswordForm
from typing import cast
from .models import (
    Article,
    PublisherJournalistApplication,
    Publisher,
    Comments,
    Editor,
    Reader,
)
from tinymce.widgets import TinyMCE


class CommentForm(forms.ModelForm):
    """Form for posting comments on articles.

    Supports threaded replies through a hidden parent field. The textarea
    is styled to look minimal initially and expands as the user types.
    """

    parent = forms.IntegerField(required=False, widget=forms.HiddenInput())

    class Meta:
        model = Comments
        fields = ["content"]
        widgets = {
            "content": forms.Textarea(
                attrs={
                    "class": "form-control comment-composer-textarea",
                    "rows": 1,
                    "placeholder": "Add a comment...",
                    "data-single-line": "true",
                    "data-maxlength": "1000",
                    "maxlength": "1000",
                    "aria-label": "Comment content",
                    "enterkeyhint": "send",
                }
            ),
        }


class ArticleForm(forms.ModelForm):
    """Main form for creating and editing articles.

    Includes hidden fields for image cropping coordinates (used with Cropper.js
    on the frontend). The TinyMCE widget provides rich text editing for the
    main content. The form can optionally hide certain fields based on context.
    """

    # Client-provided crop box (from Cropper.js); optional and not persisted on model
    main_image_crop_x = forms.FloatField(required=False, widget=forms.HiddenInput())
    main_image_crop_y = forms.FloatField(required=False, widget=forms.HiddenInput())
    main_image_crop_w = forms.FloatField(required=False, widget=forms.HiddenInput())
    main_image_crop_h = forms.FloatField(required=False, widget=forms.HiddenInput())

    class Meta:
        model = Article
        # Author removed: it's determined from request.user's journalist profile.
        fields = [
            "title",
            "summary",
            "content",
            "tags",
            "images",
            "publisher",
            "post_to_author_x_on_approval",
            "post_to_publisher_x_on_approval",
        ]
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "class": "form-control",
                    # Single space placeholder required for Bootstrap floating labels
                    "placeholder": " ",
                }
            ),
            "summary": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "placeholder": " ",
                    "style": "height: 120px",
                }
            ),
            "content": TinyMCE(
                attrs={
                    "cols": 80,
                    "rows": 30,
                    # Add a class so we can style invalid state consistently
                    "class": "form-control",
                },
            ),
            "tags": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": " ",
                }
            ),
            "publisher": forms.Select(attrs={"class": "form-select"}),
            "images": forms.ClearableFileInput(
                attrs={"class": "form-control"}
            ),
            "post_to_author_x_on_approval": forms.CheckboxInput(
                attrs={"class": "form-check-input", "type": "checkbox"}
            ),
            "post_to_publisher_x_on_approval": forms.CheckboxInput(
                attrs={"class": "form-check-input", "type": "checkbox"}
            ),
        }

    def __init__(self, *args, **kwargs):
        hide_publisher = kwargs.pop("hide_publisher", False)
        show_author_x_opt_in = kwargs.pop("show_author_x_opt_in", True)
        show_publisher_x_opt_in = kwargs.pop("show_publisher_x_opt_in", True)
        super().__init__(*args, **kwargs)
        if hide_publisher and "publisher" in self.fields:
            # Remove publisher field entirely for independent submission UX.
            self.fields.pop("publisher")
        if not show_author_x_opt_in:
            self.fields.pop("post_to_author_x_on_approval", None)
        if not show_publisher_x_opt_in:
            self.fields.pop("post_to_publisher_x_on_approval", None)
        # Ensure each widget has a base class applied (already done in Meta for most)
        for name, field in self.fields.items():
            css = field.widget.attrs.get("class", "")
            field.widget.attrs["class"] = css.strip()

        # After binding, append is-invalid class to any field with errors so template can stay simple
        if self.is_bound:
            for name in self.errors:
                if name in self.fields:
                    css = self.fields[name].widget.attrs.get("class", "")
                    if "is-invalid" not in css.split():
                        self.fields[name].widget.attrs["class"] = (
                            css + " is-invalid"
                        ).strip()


class PublisherJournalistApplicationForm(forms.ModelForm):
    """Form for journalists to apply to write for a publisher.

    Filters out publishers the user has already applied to, preventing
    duplicate applications. The motivation field lets applicants explain
    why they want to contribute.
    """

    class Meta:
        model = PublisherJournalistApplication
        fields = ["publisher", "motivation"]
        widgets = {
            "motivation": forms.Textarea(
                attrs={
                    "rows": 4,
                    "class": "form-control",
                    "placeholder": "Why do you want to contribute?",
                }
            ),
            "publisher": forms.Select(attrs={"class": "form-select"}),
        }

    def __init__(self, *args, **kwargs):
        user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        if user is not None and "publisher" in self.fields:
            # Resolve journalist profile if exists to filter existing applications
            jp = getattr(user, 'journalist_profile', None)
            qs = PublisherJournalistApplication.objects.all()
            if jp:
                qs = qs.filter(journalist=jp)
            else:
                qs = qs.none()
            applied_ids = qs.values_list("publisher_id", flat=True)
            publisher_field = cast(
                forms.ModelChoiceField, self.fields["publisher"]
            )  # type: ignore[assignment]
            publisher_field.queryset = Publisher.objects.exclude(
                id__in=applied_ids
            )


class PublisherJournalistApplicationForPublisherForm(forms.ModelForm):
    first_name = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "First name"}),
    )
    last_name = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Last name"}),
    )

    class Meta:
        model = PublisherJournalistApplication
        fields = ["motivation"]
        widgets = {
            "motivation": forms.Textarea(
                attrs={
                    "rows": 4,
                    "class": "form-control",
                    "placeholder": "Why do you want to contribute?",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        if user is not None:
            # Pre-fill from user profile
            self.fields["first_name"].initial = getattr(user, "first_name", "")
            self.fields["last_name"].initial = getattr(user, "last_name", "")
            # display_name is no longer captured at application time; use user names only.


class PublisherCreateForm(forms.ModelForm):
    """Form for creating a new publisher organisation.

    All fields use Bootstrap floating label styling to match the rest of
    the site's forms.
    """

    class Meta:
        model = Publisher
        fields = [
            "name",
            "website",
            "contact_email",
            "requires_review_by_default",
        ]
        widgets = {
            "name": forms.TextInput(
                attrs={"class": "form-control", "placeholder": " "}
            ),
            "website": forms.URLInput(
                attrs={"class": "form-control", "placeholder": " "}
            ),
            "contact_email": forms.EmailInput(
                attrs={"class": "form-control", "placeholder": " "}
            ),
            "requires_review_by_default": forms.CheckboxInput(
                attrs={"class": "form-check-input"}
            ),
        }
        labels = {
            "name": "Publisher Name",
            "website": "Website URL",
            "contact_email": "Contact Email",
            "requires_review_by_default": "Require article review before publishing",
        }
        help_texts = {
            "requires_review_by_default": (
                "When enabled, articles submitted by journalists will need "
                "editor approval before they go live."
            ),
        }


class AuthenticationForm(forms.Form):
    email = forms.EmailField(
        widget=forms.EmailInput(
            attrs={
                "class": "form-control",
                "placeholder": "Email",
                "autofocus": True,
            }
        )
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "placeholder": "Password"}
        ),
    )


class EditorInviteForm(forms.Form):
    identifier = forms.CharField(
        label="Username or Email",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "username or email"}),
    )

    def already_editor(self, publisher: Publisher) -> bool:
        val = self.cleaned_data.get("identifier", "").strip()
        User = get_user_model()
        user = User.objects.filter(username__iexact=val).first()
        if not user:
            user = User.objects.filter(email__iexact=val).first()
        if not user:
            return False
        return Editor.objects.filter(user=user, publisher=publisher).exists()

    def find_user(self):
        val = self.cleaned_data.get("identifier", "").strip()
        User = get_user_model()
        user = User.objects.filter(username__iexact=val).first()
        if not user:
            user = User.objects.filter(email__iexact=val).first()
        return user


class JournalistInviteForm(forms.Form):
    identifier = forms.CharField(
        label="Username or Email",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": " "}),
    )

    def find_user(self):
        val = self.cleaned_data.get("identifier", "").strip()
        User = get_user_model()
        user = User.objects.filter(username__iexact=val).first()
        if not user:
            user = User.objects.filter(email__iexact=val).first()
        return user


class TransferAdminForm(forms.Form):
    new_admin = forms.ChoiceField(label="Transfer to", choices=(), widget=forms.Select(attrs={"class": "form-select"}))

    def __init__(self, *args, **kwargs):
        publisher = kwargs.pop("publisher", None)
        super().__init__(*args, **kwargs)
        if publisher is not None:
            from .models import Editor
            editors = Editor.objects.filter(publisher=publisher)
            self.fields["new_admin"].choices = [
                (
                    e.user.pk,
                    f"{e.display_name} ({getattr(e.user, 'email', e.user.pk)})",
                )
                for e in editors
            ]


class PublisherSettingsForm(forms.ModelForm):
    class Meta:
        model = Publisher
        fields = [
            "name",
            "website",
            "contact_email",
            "requires_review_by_default",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "website": forms.URLInput(attrs={"class": "form-control"}),
            "contact_email": forms.EmailInput(attrs={"class": "form-control"}),
            "requires_review_by_default": forms.CheckboxInput(
                attrs={"class": "form-check-input", "type": "checkbox", "role": "switch"}
            ),
        }


class EditorArticleForm(ArticleForm):
    approve_now = forms.BooleanField(label="Approve now", required=False, initial=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Editors shouldn't opt-in on behalf of authors; hide the field.
        self.fields.pop("post_to_author_x_on_approval", None)
        self.fields.pop("post_to_publisher_x_on_approval", None)


class ReaderSignupForm(forms.Form):
    """Registration form for new readers.

    Collects name, email, and password with confirmation. Validates that
    the email isn't already in use and that both password fields match.
    """

    name = forms.CharField(
        label="Full name",
        max_length=120,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": " ", "autofocus": True}),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"class": "form-control", "placeholder": " "}),
    )
    password1 = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": " ", "id": "id_password1"}),
    )
    password2 = forms.CharField(
        label="Confirm password",
        strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": " ", "id": "id_password2"}),
    )

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip().lower()
        User = get_user_model()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("password1")
        p2 = cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "Passwords do not match.")
        return cleaned


# User settings: profile update
class ProfileUpdateForm(forms.Form):
    first_name = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "First name"}),
    )
    last_name = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Last name"}),
    )
    email = forms.EmailField(
        required=False,
        widget=forms.EmailInput(attrs={"class": "form-control", "placeholder": "Email"}),
    )


class ReaderProfileForm(forms.ModelForm):
    # Optional client-provided crop box for avatar (from Cropper.js)
    avatar_crop_x = forms.FloatField(required=False, widget=forms.HiddenInput())
    avatar_crop_y = forms.FloatField(required=False, widget=forms.HiddenInput())
    avatar_crop_w = forms.FloatField(required=False, widget=forms.HiddenInput())
    avatar_crop_h = forms.FloatField(required=False, widget=forms.HiddenInput())

    class Meta:
        model = Reader
        # Only expose photo in UI; interests removed from UI
        fields = ["photo"]
        widgets = {
            "photo": forms.ClearableFileInput(attrs={"class": "form-control", "accept": "image/*"}),
        }
        labels = {
            "photo": "Display Picture",
        }


# Local password change form with Bootstrap form-floating friendly widgets
class FloatingPasswordChangeForm(PasswordChangeForm):
    """Password change form styled for Bootstrap floating labels.

    Extends Django's built-in PasswordChangeForm with Bootstrap classes
    and proper placeholder attributes for the floating label effect.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Configure widgets for form-floating: placeholder must be a single space
        config = {
            "old_password": {
                "placeholder": " ",
                "autocomplete": "current-password",
                "autofocus": True,
            },
            "new_password1": {
                "placeholder": " ",
                "autocomplete": "new-password",
            },
            "new_password2": {
                "placeholder": " ",
                "autocomplete": "new-password",
            },
        }
        # Set human-friendly labels
        self.fields["old_password"].label = "Current password"
        self.fields["new_password1"].label = "New password"
        self.fields["new_password2"].label = "Confirm new password"

        for name, field in self.fields.items():
            w = field.widget
            existing = (w.attrs.get("class", "")).strip()
            classes = set(existing.split()) if existing else set()
            classes.add("form-control")
            w.attrs["class"] = " ".join(sorted(classes))
            # Apply field-specific config
            cfg = config.get(name, {})
            for k, v in cfg.items():
                w.attrs.setdefault(k, v)
            # Floating labels require a placeholder (single space)
            w.attrs.setdefault("placeholder", " ")

        # When bound, add is-invalid to fields with errors for Bootstrap styling
        if self.is_bound:
            for fname in self.errors:
                if fname in self.fields:
                    w = self.fields[fname].widget
                    existing = (w.attrs.get("class", "")).strip()
                    if "is-invalid" not in existing.split():
                        w.attrs["class"] = (existing + " is-invalid").strip()


class FloatingPasswordResetForm(PasswordResetForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        f = self.fields.get("email")
        if f:
            w = f.widget
            existing = (w.attrs.get("class", "")).strip()
            classes = set(existing.split()) if existing else set()
            classes.add("form-control")
            w.attrs["class"] = " ".join(sorted(classes))
            w.attrs.setdefault("placeholder", " ")
            w.attrs.setdefault("autofocus", True)
        if self.is_bound:
            if self.errors.get("email"):
                w = f.widget  # type: ignore[union-attr]
                existing = (w.attrs.get("class", "")).strip()
                if "is-invalid" not in existing.split():
                    w.attrs["class"] = (existing + " is-invalid").strip()


class FloatingSetPasswordForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        config = {
            "new_password1": {
                "placeholder": " ",
                "autocomplete": "new-password",
                "autofocus": True,
            },
            "new_password2": {
                "placeholder": " ",
                "autocomplete": "new-password",
            },
        }
        for name, field in self.fields.items():
            w = field.widget
            existing = (w.attrs.get("class", "")).strip()
            classes = set(existing.split()) if existing else set()
            classes.add("form-control")
            w.attrs["class"] = " ".join(sorted(classes))
            cfg = config.get(name, {})
            for k, v in cfg.items():
                w.attrs.setdefault(k, v)
            w.attrs.setdefault("placeholder", " ")
        if self.is_bound:
            for fname in self.errors:
                if fname in self.fields:
                    w = self.fields[fname].widget
                    existing = (w.attrs.get("class", "")).strip()
                    if "is-invalid" not in existing.split():
                        w.attrs["class"] = (existing + " is-invalid").strip()
