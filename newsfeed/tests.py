"""Test suite for the newsfeed application.

Covers admin actions, model behaviour, view permissions, and integration
scenarios like article approval workflows, commenting, and subscriptions.
Run with pytest: python -m pytest -q
"""

import tempfile
import json
from unittest.mock import patch

from django.test import TestCase, override_settings, RequestFactory
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.db import SessionStore
from django.urls import reverse

from .models import (
    Publisher,
    Editor,
    Journalist,
    Reader,
    Article,
    Newsletter,
    Comments,
)
from .admin import ArticleAdmin, NewsletterAdmin
from .roles import setup_roles_and_permissions


class TestAdminActionsApproval(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_roles_and_permissions()
        cls.factory = RequestFactory()

        cls.publisher = Publisher.objects.create(
            name="Test Pub",
            website="https://test.example.com",
            contact_email="test@example.com",
        )

        cls.user_editor = get_user_model().objects.create_user(
            username="test_editor",
            email="test_editor@example.com",
            password="x",
            is_staff=True,
        )
        cls.editor = Editor.objects.create(
            user=cls.user_editor,
            publisher=cls.publisher,
            is_publisher_admin=True,
        )
        editor_group = Group.objects.get(name="Editor")
        cls.user_editor.groups.add(editor_group)

        cls.user_journalist = get_user_model().objects.create_user(
            username="test_journo",
            email="test_journo@example.com",
            password="x",
            is_staff=True,
        )
        cls.journalist = Journalist.objects.create(
            user=cls.user_journalist, bio="bio"
        )

    def _admin_request(self, user):
        request = self.factory.post("/")
        request.user = user
        request.session = SessionStore()
        request._messages = FallbackStorage(request)
        return request

    def test_approve_article_sets_approved_flag(self):
        article = Article.objects.create(
            title="Test Article",
            content="content",
            summary="summary",
            tags="tags",
            author=self.journalist,
            publisher=self.publisher,
        )
        self.assertFalse(article.approved)

        model_admin = ArticleAdmin(Article, admin.site)
        request = self._admin_request(self.user_editor)
        model_admin.approve_selected_articles(
            request, Article.objects.filter(pk=article.pk)
        )

        article.refresh_from_db()
        self.assertTrue(article.approved)

    def test_approve_article_sets_approved_by_editor(self):
        article = Article.objects.create(
            title="Test Article 2",
            content="content",
            summary="summary",
            tags="tags",
            author=self.journalist,
            publisher=self.publisher,
        )

        model_admin = ArticleAdmin(Article, admin.site)
        request = self._admin_request(self.user_editor)
        model_admin.approve_selected_articles(
            request, Article.objects.filter(pk=article.pk)
        )

        article.refresh_from_db()
        self.assertEqual(article.approved_by, self.editor)

    def test_approve_without_editor_permission_fails(self):
        plain_user = get_user_model().objects.create_user(
            username="plain_user", password="x", is_staff=True
        )
        article = Article.objects.create(
            title="Unauthorized Article",
            content="content",
            summary="summary",
            tags="tags",
            author=self.journalist,
            publisher=self.publisher,
        )

        model_admin = ArticleAdmin(Article, admin.site)
        request = self._admin_request(plain_user)
        model_admin.approve_selected_articles(
            request, Article.objects.filter(pk=article.pk)
        )

        article.refresh_from_db()
        self.assertFalse(article.approved)


class TestAdminActionsNewsletter(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_roles_and_permissions()
        cls.factory = RequestFactory()

        cls.publisher = Publisher.objects.create(
            name="NL Pub",
            website="https://nl.example.com",
            contact_email="nl@example.com",
        )

        cls.user_journalist = get_user_model().objects.create_user(
            username="nl_journo",
            email="nl_journo@example.com",
            password="x",
            is_staff=True,
        )
        cls.journalist = Journalist.objects.create(
            user=cls.user_journalist, bio="bio"
        )
        journalist_group = Group.objects.get(name="Journalist")
        cls.user_journalist.groups.add(journalist_group)

        cls.reader_user = get_user_model().objects.create_user(
            username="nl_reader", email="nl_reader@example.com", password="x"
        )
        cls.reader = Reader.objects.create(user=cls.reader_user)

    def _admin_request(self, user):
        request = self.factory.post("/")
        request.user = user
        request.session = SessionStore()
        request._messages = FallbackStorage(request)
        return request

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"
    )
    def test_send_newsletter_sends_email(self):
        perm = Permission.objects.get(codename="can_send_newsletter")
        self.user_journalist.user_permissions.add(perm)
        self.user_journalist.refresh_from_db()

        newsletter = Newsletter.objects.create(
            title="Test Newsletter",
            content="Newsletter body",
            publisher=self.publisher,
            journalist=self.journalist,
        )
        newsletter.readers.add(self.reader)

        model_admin = NewsletterAdmin(Newsletter, admin.site)
        request = self._admin_request(self.user_journalist)

        self.assertEqual(len(mail.outbox), 0)
        sent = model_admin.send_selected_newsletters(
            request, Newsletter.objects.filter(pk=newsletter.pk)
        )

        self.assertEqual(sent, 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Test Newsletter", mail.outbox[0].subject)


class TestPublicViews(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_roles_and_permissions()
        cls.publisher = Publisher.objects.create(
            name="Public Pub",
            website="https://public.example.com",
            contact_email="public@example.com",
        )
        cls.user_journalist = get_user_model().objects.create_user(
            username="public_journo",
            email="public_journo@example.com",
            password="x",
        )
        cls.journalist = Journalist.objects.create(
            user=cls.user_journalist, bio="bio"
        )
        cls.approved_article = Article.objects.create(
            title="Approved Story",
            content="content",
            summary="summary",
            tags="news",
            author=cls.journalist,
            publisher=cls.publisher,
            approved=True,
            requires_review=False,
        )
        cls.unapproved_article = Article.objects.create(
            title="Draft Story",
            content="content",
            summary="summary",
            tags="draft",
            author=cls.journalist,
            publisher=cls.publisher,
            approved=False,
        )

    def test_home_shows_only_approved_articles(self):
        response = self.client.get(reverse("newsfeed:home"))
        self.assertEqual(response.status_code, 200)
        articles = list(response.context["articles"])
        self.assertIn(self.approved_article, articles)
        self.assertNotIn(self.unapproved_article, articles)

    def test_search_filters_results(self):
        response = self.client.get(
            reverse("newsfeed:search"), {"q": "Approved"}
        )
        self.assertEqual(response.status_code, 200)
        titles = [a.title for a in response.context["articles"]]
        self.assertIn("Approved Story", titles)
        self.assertNotIn("Draft Story", titles)


class TestArticleDetailInteractions(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_roles_and_permissions()
        cls.publisher = Publisher.objects.create(
            name="Detail Pub",
            website="https://detail.example.com",
            contact_email="detail@example.com",
        )
        cls.user_journalist = get_user_model().objects.create_user(
            username="detail_journo",
            email="detail_journo@example.com",
            password="x",
        )
        cls.journalist = Journalist.objects.create(
            user=cls.user_journalist, bio="bio"
        )
        cls.article = Article.objects.create(
            title="Detail Story",
            content="content",
            summary="summary",
            tags="tag",
            author=cls.journalist,
            publisher=cls.publisher,
            approved=True,
            requires_review=False,
        )
        cls.user_reader = get_user_model().objects.create_user(
            username="detail_reader",
            email="detail_reader@example.com",
            password="x",
        )
        cls.reader = Reader.objects.create(user=cls.user_reader)

    def test_add_comment_to_article(self):
        self.client.login(username="detail_reader", password="x")
        response = self.client.post(
            reverse("newsfeed:article_detail", args=[self.article.pk]),
            {"content": "Great read", "comment_submit": "1"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            Comments.objects.filter(
                article=self.article, reader=self.reader, content="Great read"
            ).exists()
        )

    def test_toggle_thumb_up_and_remove(self):
        self.client.login(username="detail_reader", password="x")
        url = reverse(
            "newsfeed:toggle_thumb", args=[self.article.pk, "up"]
        )
        response = self.client.post(url)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["up"], 1)
        self.assertEqual(payload["state"], "up")

        response = self.client.post(url)
        payload = response.json()
        self.assertEqual(payload["up"], 0)
        self.assertIsNone(payload["state"])

    def test_toggle_comment_vote(self):
        self.client.login(username="detail_reader", password="x")
        comment = Comments.objects.create(
            article=self.article, reader=self.reader, content="Comment"
        )
        url = reverse(
            "newsfeed:toggle_comment_vote", args=[comment.pk, "up"]
        )
        response = self.client.post(url)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["up"], 1)

        response = self.client.post(url)
        payload = response.json()
        self.assertEqual(payload["up"], 0)
        self.assertIsNone(payload["state"])

    def test_hide_unhide_comment_permissions(self):
        comment = Comments.objects.create(
            article=self.article, reader=self.reader, content="Hidden"
        )
        self.client.login(username="detail_reader", password="x")
        hide_url = reverse("newsfeed:hide_comment", args=[comment.pk])
        response = self.client.post(hide_url)
        self.assertEqual(response.status_code, 403)

        editor_user = get_user_model().objects.create_user(
            username="detail_editor",
            email="detail_editor@example.com",
            password="x",
            is_staff=True,
        )
        Editor.objects.create(
            user=editor_user, publisher=self.publisher, is_publisher_admin=False
        )
        perm = Permission.objects.get(codename="can_moderate_comment")
        editor_user.user_permissions.add(perm)
        self.client.login(username="detail_editor", password="x")

        response = self.client.post(hide_url)
        self.assertEqual(response.status_code, 200)
        comment.refresh_from_db()
        self.assertTrue(comment.is_removed)

        unhide_url = reverse(
            "newsfeed:unhide_comment", args=[comment.pk]
        )
        response = self.client.post(unhide_url)
        self.assertEqual(response.status_code, 200)
        comment.refresh_from_db()
        self.assertFalse(comment.is_removed)


class TestPublisherAndJournalistFlows(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_roles_and_permissions()
        cls.user = get_user_model().objects.create_user(
            username="publisher_user",
            email="publisher_user@example.com",
            password="x",
        )
        cls.publisher = Publisher.objects.create(
            name="Flow Pub",
            website="https://flow.example.com",
            contact_email="flow@example.com",
        )
        cls.journalist = Journalist.objects.create(
            user=cls.user, bio="bio"
        )
        cls.approved_article = Article.objects.create(
            title="Flow Story",
            content="content",
            summary="summary",
            tags="tag",
            author=cls.journalist,
            publisher=cls.publisher,
            approved=True,
            requires_review=False,
        )

    def test_create_publisher_grants_editor_role(self):
        self.client.login(username="publisher_user", password="x")
        response = self.client.post(
            reverse("newsfeed:create_publisher"),
            {
                "name": "Created Pub",
                "website": "https://created.example.com",
                "contact_email": "created@example.com",
                "requires_review_by_default": True,
            },
        )
        self.assertEqual(response.status_code, 302)
        created = Publisher.objects.get(name="Created Pub")
        self.assertTrue(
            Editor.objects.filter(
                user=self.user, publisher=created, is_publisher_admin=True
            ).exists()
        )

    def test_subscribe_unsubscribe_publisher_xhr(self):
        self.client.login(username="publisher_user", password="x")
        sub_url = reverse(
            "newsfeed:subscribe_publisher", args=[self.publisher.slug]
        )
        response = self.client.post(
            sub_url, HTTP_X_REQUESTED_WITH="XMLHttpRequest"
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["subscribed"])

        unsub_url = reverse(
            "newsfeed:unsubscribe_publisher", args=[self.publisher.slug]
        )
        response = self.client.post(
            unsub_url, HTTP_X_REQUESTED_WITH="XMLHttpRequest"
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["subscribed"])

    def test_journalist_page_lists_articles(self):
        response = self.client.get(
            reverse("newsfeed:journalist", args=[self.journalist.slug])
        )
        self.assertEqual(response.status_code, 200)
        titles = [a.title for a in response.context["articles"]]
        self.assertIn("Flow Story", titles)


class TestUserSettingsAndUploads(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_roles_and_permissions()
        cls.user = get_user_model().objects.create_user(
            username="settings_user",
            email="settings_user@example.com",
            password="x",
            first_name="Old",
        )
        cls.reader = Reader.objects.create(user=cls.user)

    def test_update_profile_updates_names(self):
        self.client.login(username="settings_user", password="x")
        response = self.client.post(
            reverse("newsfeed:user_settings"),
            {
                "form": "profile",
                "first_name": "New",
                "last_name": "Name",
                "email": "settings_user@example.com",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "New")

    def test_tinymce_upload_accepts_image(self):
        self.client.login(username="settings_user", password="x")
        upload = SimpleUploadedFile(
            "tiny.png",
            b"\x89PNG\r\n\x1a\n",
            content_type="image/png",
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(MEDIA_ROOT=tmpdir):
                response = self.client.post(
                    reverse("newsfeed:tinymce_upload"), {"file": upload}
                )
        self.assertEqual(response.status_code, 200)
        self.assertIn("location", response.json())


class TestXIntegration(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_roles_and_permissions()
        cls.publisher = Publisher.objects.create(
            name="X Pub",
            website="https://xpub.example.com",
            contact_email="xpub@example.com",
            x_handle="xpub",
        )
        cls.user_journalist = get_user_model().objects.create_user(
            username="x_journo",
            email="x_journo@example.com",
            password="x",
        )
        cls.user_journalist.x_handle = "xjourno"
        cls.user_journalist.save(update_fields=["x_handle"])
        cls.journalist = Journalist.objects.create(
            user=cls.user_journalist, bio="bio"
        )
        cls.reader_user = get_user_model().objects.create_user(
            username="x_reader",
            email="x_reader@example.com",
            password="x",
        )
        cls.reader = Reader.objects.create(user=cls.reader_user)

    @override_settings(
        X_POST_ON_APPROVAL=True,
        X_API_BEARER_TOKEN="token",
        X_API_BASE_URL="https://api.x.com/2",
        SITE_URL="https://news.example.com",
    )
    @patch("requests.post")
    def test_article_approval_posts_to_x(self, mock_post):
        mock_resp = mock_post.return_value
        mock_resp.raise_for_status.return_value = None
        article = Article.objects.create(
            title="X Story",
            content="content",
            summary="summary",
            tags="tag",
            author=self.journalist,
            publisher=self.publisher,
            approved=False,
            requires_review=False,
            post_to_author_x_on_approval=True,
        )
        self.reader.subscriptions.add(self.publisher)
        article.approved = True
        article.save(update_fields=["approved"])

        self.assertTrue(mock_post.called)
        args, kwargs = mock_post.call_args
        self.assertIn("https://api.x.com/2/tweets", args[0])


class TestApiArticles(TestCase):
    @classmethod
    def setUpTestData(cls):
        setup_roles_and_permissions()
        cls.pub_a = Publisher.objects.create(
            name="Pub A",
            website="https://a.example.com",
            contact_email="a@example.com",
        )
        cls.pub_b = Publisher.objects.create(
            name="Pub B",
            website="https://b.example.com",
            contact_email="b@example.com",
        )
        cls.user_journalist = get_user_model().objects.create_user(
            username="journo_api",
            email="journo_api@example.com",
            password="x",
        )
        cls.journalist = Journalist.objects.create(
            user=cls.user_journalist, bio="bio"
        )
        cls.article_a = Article.objects.create(
            title="A",
            content="c",
            summary="s",
            tags="t",
            author=cls.journalist,
            publisher=cls.pub_a,
            approved=True,
        )
        cls.article_b = Article.objects.create(
            title="B",
            content="c",
            summary="s",
            tags="t",
            author=cls.journalist,
            publisher=cls.pub_b,
            approved=True,
        )
        cls.article_unapproved = Article.objects.create(
            title="C",
            content="c",
            summary="s",
            tags="t",
            author=cls.journalist,
            publisher=cls.pub_a,
            approved=False,
        )
        cls.reader_user = get_user_model().objects.create_user(
            username="reader_api",
            email="reader_api@example.com",
            password="x",
        )
        cls.reader = Reader.objects.create(user=cls.reader_user)
        cls.reader.subscriptions.add(cls.pub_a)

    def _get_json(self, url, params=None):
        resp = self.client.get(url, params or {})
        self.assertEqual(resp.status_code, 200)
        return json.loads(resp.content.decode("utf-8"))

    def test_reader_subscription_filters_articles(self):
        url = reverse("newsfeed:api_articles")
        data = self._get_json(url, {"reader_id": self.reader.id})
        ids = {item["id"] for item in data["results"]}
        self.assertIn(self.article_a.id, ids)
        self.assertNotIn(self.article_b.id, ids)
        self.assertNotIn(self.article_unapproved.id, ids)

    def test_filter_by_publisher_slug(self):
        url = reverse("newsfeed:api_articles")
        data = self._get_json(url, {"publisher": self.pub_b.slug})
        ids = {item["id"] for item in data["results"]}
        self.assertIn(self.article_b.id, ids)
        self.assertNotIn(self.article_a.id, ids)

    def test_filter_by_journalist_slug(self):
        url = reverse("newsfeed:api_articles")
        data = self._get_json(url, {"journalist": self.journalist.slug})
        ids = {item["id"] for item in data["results"]}
        self.assertIn(self.article_a.id, ids)
        self.assertIn(self.article_b.id, ids)

    def test_xml_format(self):
        url = reverse("newsfeed:api_articles")
        resp = self.client.get(url, {"publisher": self.pub_a.slug, "format": "xml"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("application/xml", resp["Content-Type"])
        self.assertIn(b"<articles>", resp.content)
