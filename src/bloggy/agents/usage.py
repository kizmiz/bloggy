"""Turn provider usage objects into JSON-safe dictionaries."""

from __future__ import annotations

import threading
from typing import Any

from bloggy.core.jsonutil import jsonable

# Serializes read-modify-write updates of a run's usage JSON across worker threads.
USAGE_LOCK = threading.RLock()


def usage_to_dict(usage: Any) -> dict[str, Any]:
    return jsonable(
        {
            "input_tokens": getattr(usage, "input_tokens", None),
            "output_tokens": getattr(usage, "output_tokens", None),
            "total_tokens": getattr(usage, "total_tokens", None),
            "requests": getattr(usage, "requests", None),
            "cache_read_tokens": getattr(usage, "cache_read_tokens", None),
            "cache_write_tokens": getattr(usage, "cache_write_tokens", None),
            "cost_usd": getattr(usage, "cost", None),
        }
    )


def merge_usage(*parts: dict[str, Any] | None) -> dict[str, Any]:
    total: dict[str, Any] = {}
    for part in parts:
        if not part:
            continue
        for key, value in part.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                total[key] = round(float(total.get(key, 0)) + float(value), 6)
            else:
                total.setdefault(key, value)
    return total
