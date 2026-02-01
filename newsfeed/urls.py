"""URL configuration for the newsfeed app.

Defines all the routes for the application including authentication,
article views, user settings, publisher dashboards, and API endpoints.
Uses Django's path() function with named URLs for easy reverse lookups.
"""

from django.urls import path
from django.contrib.auth import views as auth_views
from .forms import FloatingPasswordResetForm, FloatingSetPasswordForm
from .views import (
    home_view,
    search_view,
    article_detail_view,
    user_settings_profile_view,
    user_settings_articles_view,
    user_settings_subscriptions_view,
    user_settings_jobs_view,
    user_settings_photo_view,
    login_view,
    reader_signup_view,
    toggle_thumb_view,
    toggle_comment_vote_view,
    hide_comment_view,
    unhide_comment_view,
    logout_view,
    x_connect_view,
    x_callback_view,
    x_disconnect_view,
)
from .editor_views import (
    approve_article_view,
    edit_article_as_editor_view,
    delete_article_as_editor_view,
    relinquish_editor_role_view,
)
from .journalist_views import (
    journalist_view,
    apply_to_publisher_view,
    subscribe_journalist_view,
    unsubscribe_journalist_view,
    relinquish_journalist_role_view,
    relinquish_journalist_permission_view,
    tinymce_image_upload_view,
    add_article_view,
    edit_article_view,
    delete_article_view,
)
from .publisher_views import (
    create_publisher_view,
    publisher_view,
    publisher_dashboard_overview_view,
    publisher_dashboard_editors_view,
    publisher_dashboard_journalists_view,
    publisher_dashboard_articles_view,
    publisher_dashboard_readers_view,
    subscribe_publisher_view,
    unsubscribe_publisher_view,
    publisher_x_connect_view,
    publisher_x_callback_view,
    publisher_x_disconnect_view,
)
from .api_views import api_articles_view

app_name = 'newsfeed'

urlpatterns = [
    path("api/articles/", api_articles_view, name="api_articles"),
    path("", home_view, name="home"),
    path("search/", search_view, name="search"),
    path("publisher/create/", create_publisher_view, name="create_publisher"),
    path("publisher/<slug:slug>/", publisher_view, name="publisher"),
    path("publisher/<slug:slug>/subscribe/", subscribe_publisher_view, name="subscribe_publisher"),
    path("publisher/<slug:slug>/unsubscribe/", unsubscribe_publisher_view, name="unsubscribe_publisher"),
    path("publisher/<slug:slug>/apply/", apply_to_publisher_view, name="apply_publisher"),
    path("publisher/<slug:slug>/dashboard/", publisher_dashboard_overview_view, name="publisher_dashboard"),
    path("publisher/<slug:slug>/x/connect/", publisher_x_connect_view, name="publisher_x_connect"),
    path("publisher/x/callback/", publisher_x_callback_view, name="publisher_x_callback"),
    path("publisher/<slug:slug>/x/disconnect/", publisher_x_disconnect_view, name="publisher_x_disconnect"),
    path(
        "publisher/<slug:slug>/dashboard/editors/",
        publisher_dashboard_editors_view,
        name="publisher_dashboard_editors",
    ),
    path(
        "publisher/<slug:slug>/dashboard/journalists/",
        publisher_dashboard_journalists_view,
        name="publisher_dashboard_journalists",
    ),
    path(
        "publisher/<slug:slug>/dashboard/articles/",
        publisher_dashboard_articles_view,
        name="publisher_dashboard_articles",
    ),
    path(
        "publisher/<slug:slug>/dashboard/readers/",
        publisher_dashboard_readers_view,
        name="publisher_dashboard_readers",
    ),
    path("journalist/<slug:slug>/", journalist_view, name="journalist"),
    path("journalist/<slug:slug>/subscribe/", subscribe_journalist_view, name="subscribe_journalist"),
    path("journalist/<slug:slug>/unsubscribe/", unsubscribe_journalist_view, name="unsubscribe_journalist"),
    path('articles/<int:article_id>/approve/', approve_article_view, name='approve_article'),
    path('articles/<slug:slug>/add/', add_article_view, name='add_article'),
    path('articles/<int:pk>/', article_detail_view, name='article_detail'),
    path('articles/<int:pk>/edit/', edit_article_view, name='edit_article'),
    path('articles/<int:pk>/editor-edit/', edit_article_as_editor_view, name='edit_article_as_editor'),
    path('articles/<int:pk>/editor-delete/', delete_article_as_editor_view, name='delete_article_as_editor'),
    path('articles/<int:pk>/delete/', delete_article_view, name='delete_article'),
    path('login/', login_view, name='login'),
    path('signup/', reader_signup_view, name='signup'),
    path('logout/', logout_view, name='logout'),
    path('x/connect/', x_connect_view, name='x_connect'),
    path('x/callback/', x_callback_view, name='x_callback'),
    path('x/disconnect/', x_disconnect_view, name='x_disconnect'),
    path('tinymce/upload/', tinymce_image_upload_view, name='tinymce_upload'),
    # New sectioned settings; keep name 'user_settings' pointing to profile for back-compat
    path('user/settings/', user_settings_profile_view, name='user_settings'),
    path('user/settings/photo/', user_settings_photo_view, name='user_settings_photo'),
    path('user/settings/articles/', user_settings_articles_view, name='user_settings_articles'),
    path('user/settings/subscriptions/', user_settings_subscriptions_view, name='user_settings_subscriptions'),
    path('user/settings/jobs/', user_settings_jobs_view, name='user_settings_jobs'),
    path(
        "user/settings/jobs/relinquish/<int:editor_id>/",
        relinquish_editor_role_view,
        name="relinquish_editor_role",
    ),
    path(
        "user/settings/jobs/relinquish-journalist/<int:invite_id>/",
        relinquish_journalist_role_view,
        name="relinquish_journalist_role",
    ),
    path(
        "user/settings/jobs/relinquish-journalist-permission/<int:publisher_id>/",
        relinquish_journalist_permission_view,
        name="relinquish_journalist_permission",
    ),
    path('articles/<int:article_id>/thumb/<str:direction>/', toggle_thumb_view, name='toggle_thumb'),
    path('comments/<int:comment_id>/vote/<str:direction>/', toggle_comment_vote_view, name='toggle_comment_vote'),
    path('comments/<int:comment_id>/hide/', hide_comment_view, name='hide_comment'),
    path('comments/<int:comment_id>/unhide/', unhide_comment_view, name='unhide_comment'),
    # Password reset flow (using built-in views with custom forms/templates)
    path(
        'password-reset/',
        auth_views.PasswordResetView.as_view(
            form_class=FloatingPasswordResetForm,
            template_name='newsfeed/auth/password_reset.html',
            email_template_name='newsfeed/auth/password_reset_email.txt',
            extra_context={'stage': 'request'},
            success_url='/password-reset/done/',
        ),
        name='password_reset',
    ),
    path(
        'password-reset/done/',
        auth_views.PasswordResetDoneView.as_view(
            template_name='newsfeed/auth/password_reset.html',
            extra_context={'stage': 'done'},
        ),
        name='password_reset_done',
    ),
    path(
        'reset/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(
            form_class=FloatingSetPasswordForm,
            template_name='newsfeed/auth/password_reset.html',
            extra_context={'stage': 'confirm'},
            success_url='/reset/complete/',
        ),
        name='password_reset_confirm',
    ),
    path(
        'reset/complete/',
        auth_views.PasswordResetCompleteView.as_view(
            template_name='newsfeed/auth/password_reset.html',
            extra_context={'stage': 'complete'},
        ),
        name='password_reset_complete',
    ),
]
