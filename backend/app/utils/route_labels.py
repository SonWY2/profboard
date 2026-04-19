from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit


def normalize_route_label(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None

    parsed = urlsplit(text)
    route = (parsed.path or text).strip()
    if not route:
        return None
    return route if route.startswith("/") else f"/{route}"


def route_label_from_path(path: str) -> str:
    return normalize_route_label(path) or "/"


def route_label_from_headers(headers: Mapping[str, Any] | None) -> str | None:
    if not headers:
        return None
    for key, value in headers.items():
        if str(key).lower() == "x-profboard-route":
            return normalize_route_label(value)
    return None
