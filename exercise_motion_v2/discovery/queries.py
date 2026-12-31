"""Search-query generation: pure string work. Aliases come from the exercise name and its contract only."""
from __future__ import annotations

import re

from exercise_motion_v2.discovery import policy


def clean_query(query: str) -> str:
    """Drop negative terms and URLs, collapse spaces, cut at the last whole word under the length limit."""
    q = re.sub(r'(?:(?<=\s)|^)-(?:"[^"]+"|\S+)', " ", query)
    q = " ".join(q.split())
    if q.startswith(("http://", "https://")):
        return ""
    return q if len(q) <= policy.QUERY_MAX_CHARS else q[:policy.QUERY_MAX_CHARS].rsplit(" ", 1)[0]


_FALLBACK_MODIFIERS = (
    "weighted vest", "half-kneeling", "half kneeling", "right-arm", "left-arm",
    "right arm", "left arm", "single-arm", "single arm", "one-arm", "one arm",
    "two-handed", "two handed",
)


def stripped_aliases(name: str) -> list[str]:
    """The exercise name without leading equipment/load/side qualifiers for broader fallback search."""
    low = " ".join(name.lower().split())
    out: list[str] = []
    # Strip multi-word/side modifiers first (e.g. 'Weighted Vest Hook-Lying Chin-Up' -> 'Hook-Lying Chin-Up').
    reduced = low
    for mod in _FALLBACK_MODIFIERS:
        reduced = re.sub(rf"\b{re.escape(mod)}\b", " ", reduced)
    reduced = " ".join(reduced.split())
    if reduced and reduced != low:
        out.append(reduced.title())
    for q in policy.QUALIFIERS:
        if low.startswith(q + " ") and low[len(q) + 1:]:
            alias = low[len(q) + 1:].title()
            if alias not in out:
                out.append(alias)
        if reduced.startswith(q + " ") and reduced[len(q) + 1:]:
            alias = reduced[len(q) + 1:].title()
            if alias not in out:
                out.append(alias)
    return out


def build_queries(name: str, aliases: tuple[str, ...] = (), completion_mode: str | None = None,
                  motion_view: str | None = None) -> list[str]:
    """Ordered, deduplicated queries: name templates, stripped aliases, contract aliases, mode suffixes."""
    quote = lambda t: " ".join(t.replace(chr(34), "").split())  # noqa: E731  natural unquoted YouTube search
    raw = [t.format(quote(name)) for t in policy.QUERY_TEMPLATES]
    for alias in (*stripped_aliases(name), *aliases):
        raw += [t.format(quote(alias)) for t in policy.ALIAS_TEMPLATES]
    raw += [f"{quote(name)} {s}" for s in policy.MODE_SUFFIXES.get(completion_mode or "", policy.DEFAULT_SUFFIXES)]
    if motion_view == "front":  # the templates ask for a side view, which cannot show sideways movement
        raw = [q.replace("side view", "front view") for q in raw]
    unique = dict.fromkeys(q for q in map(clean_query, raw) if q)
    return list(unique)[:policy.MAX_QUERIES]
