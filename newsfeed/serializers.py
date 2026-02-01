"""Serialization helpers for converting models to dictionaries.

Used primarily by the API views to format article data for JSON and XML
responses. Keeps the serialization logic separate from the view code.
"""

from __future__ import annotations

from typing import Dict, Any
from django.conf import settings
from .models import Article


def serialize_article(article: Article) -> Dict[str, Any]:
    publisher = article.publisher
    author = article.author
    site_url = getattr(settings, "SITE_URL", "").rstrip("/")
    link = f"{site_url}/articles/{article.pk}/" if site_url else ""
    image_url = ""
    try:
        if getattr(article, "images", None) and getattr(article.images, "name", ""):
            image_url = article.images.url
    except Exception:
        image_url = ""

    return {
        "id": article.pk,
        "title": article.title,
        "summary": article.summary,
        "content": article.content,
        "tags": article.tags,
        "image": image_url,
        "published_date": article.published_date.isoformat() if article.published_date else None,
        "updated_date": article.updated_date.isoformat() if article.updated_date else None,
        "publisher": {
            "id": publisher.pk,
            "name": publisher.name,
            "slug": publisher.slug,
        } if publisher else None,
        "author": {
            "id": author.pk,
            "name": author.public_name,
            "slug": author.slug,
        } if author else None,
        "link": link,
    }
