"""URL configuration for newsApp project.

The ``urlpatterns`` list routes URLs to views. For more information, see
https://docs.djangoproject.com/en/5.2/topics/http/urls/.
"""
from django.contrib import admin
from django.urls import path
from django.urls import include
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('newsfeed.urls')),
    # Auth routes (login, logout, password reset, etc.)
    path('accounts/', include('django.contrib.auth.urls')),
    # TinyMCE rich text editor
    path('tinymce/', include('tinymce.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
