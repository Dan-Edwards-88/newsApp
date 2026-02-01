"""Public API endpoints for retrieving articles.

Provides a REST-style interface that returns approved articles in JSON
or XML. Supports filtering by publisher, journalist, or reader
subscriptions for lightweight integrations.
"""

from __future__ import annotations

from typing import List, Optional
from xml.etree.ElementTree import Element, SubElement, tostring

from django.db.models import Q
from django.http import HttpRequest, JsonResponse, HttpResponse

from .models import Article, Reader
from .serializers import serialize_article


def _to_int(value: Optional[str]) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except Exception:
        return None


def _xml_response(items: List[dict]) -> HttpResponse:
    root = Element("articles")
    for item in items:
        node = SubElement(root, "article")
        for key, value in item.items():
            if isinstance(value, dict):
                child = SubElement(node, key)
                for k2, v2 in value.items():
                    sub = SubElement(child, k2)
                    sub.text = "" if v2 is None else str(v2)
            else:
                child = SubElement(node, key)
                child.text = "" if value is None else str(value)
    return HttpResponse(tostring(root, encoding="utf-8"), content_type="application/xml")


def api_articles_view(request: HttpRequest) -> HttpResponse:
    """REST-style endpoint for approved articles.

    :param request: HTTP request object.
    :type request: HttpRequest
    :return: JSON by default or XML when ``format=xml`` is provided.
    :rtype: HttpResponse

    Query parameters:
    - ``reader_id`` or ``reader_email``: limit to subscriptions.
    - ``publisher``: publisher slug or id.
    - ``journalist``: journalist slug or id.
    - ``limit`` and ``offset``: pagination controls.
    - ``format=xml``: return XML instead of JSON.
    """
    qs = Article.objects.filter(approved=True).select_related("publisher", "author")

    reader_id = _to_int(request.GET.get("reader_id"))
    reader_email = (request.GET.get("reader_email") or "").strip().lower()
    if reader_id or reader_email:
        reader = None
        if reader_id:
            reader = Reader.objects.filter(pk=reader_id).first()
        if not reader and reader_email:
            reader = Reader.objects.filter(user__email__iexact=reader_email).first()
        if reader:
            pub_ids = reader.subscriptions.values_list("id", flat=True)
            jour_ids = reader.writer_subscriptions.values_list("id", flat=True)
            qs = qs.filter(Q(publisher_id__in=pub_ids) | Q(author_id__in=jour_ids))
        else:
            qs = qs.none()

    publisher_param = (request.GET.get("publisher") or "").strip()
    if publisher_param:
        pub_id = _to_int(publisher_param)
        if pub_id:
            qs = qs.filter(publisher_id=pub_id)
        else:
            qs = qs.filter(publisher__slug=publisher_param)

    journalist_param = (request.GET.get("journalist") or "").strip()
    if journalist_param:
        jour_id = _to_int(journalist_param)
        if jour_id:
            qs = qs.filter(author_id=jour_id)
        else:
            qs = qs.filter(author__slug=journalist_param)

    limit = _to_int(request.GET.get("limit")) or 50
    offset = _to_int(request.GET.get("offset")) or 0
    qs = qs.order_by("-published_date")[offset:offset + limit]

    data = [serialize_article(a) for a in qs]
    if (request.GET.get("format") or "").lower() == "xml":
        return _xml_response(data)
    return JsonResponse({"count": len(data), "results": data})
