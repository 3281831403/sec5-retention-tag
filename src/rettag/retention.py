"""Retention tag parsing and resolution.

Several retention tags can be attached to one resource.  Resolution picks the
strictest applicable tag, legal hold always dominates ordinary retention, and
the resolved expiry is stamped onto every node of the resource tree.  No wall
clock is read: the caller supplies the current instant in the policy.
"""

from __future__ import annotations

ERR_TAG = "invalid-tag"
ERR_POLICY = "invalid-policy"
ERR_RESOURCE = "invalid-resource"


def _is_int(value) -> bool:
    # ``bool`` is a subclass of ``int``; an explicit flag is not a count.
    return isinstance(value, int) and not isinstance(value, bool)


def _count(value, error: str) -> int:
    if not _is_int(value) or value < 0:
        raise ValueError(error)
    return value


def _optional_count(value, error: str):
    if value is None:
        return None
    return _count(value, error)


def _strictness(tag: dict):
    """Ordering key for merging same-name tags: bigger means stricter.

    Legal hold first, then longer retention, then higher priority, then the
    later own expiry.  An empty own expiry means "never expires" and therefore
    sorts after every concrete instant.
    """
    own_expiry = tag["expires_at"]
    return (
        tag["legal_hold"],
        tag["retention_days"],
        tag["priority"],
        float("inf") if own_expiry is None else own_expiry,
    )


def _normalize_tag(raw) -> dict:
    if not isinstance(raw, dict):
        raise ValueError(ERR_TAG)
    if "retention_days" not in raw:
        raise ValueError(ERR_TAG)
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(ERR_TAG)
    days = _count(raw.get("retention_days"), ERR_TAG)
    priority = _count(raw.get("priority", 0), ERR_TAG)
    legal_hold = raw.get("legal_hold", False)
    if not isinstance(legal_hold, bool):
        raise ValueError(ERR_TAG)
    expires_at = _optional_count(raw.get("expires_at"), ERR_TAG)
    return {
        "name": name.strip().lower(),
        "retention_days": days,
        "priority": priority,
        "legal_hold": legal_hold,
        "expires_at": expires_at,
    }


def parse_tags(tags):
    """Return the normalized tags with duplicate names merged strictly.

    Names are stripped and lower-cased before comparison.  Tags sharing a
    normalized name collapse to one entry holding the strictest variant; a
    later entry can never replace an equally strict earlier one.
    """
    if tags is None:
        return []
    if not isinstance(tags, (list, tuple)):
        raise ValueError(ERR_TAG)
    merged = {}
    for raw in tags:
        tag = _normalize_tag(raw)
        current = merged.get(tag["name"])
        if current is None or _strictness(tag) > _strictness(current):
            merged[tag["name"]] = tag
    return list(merged.values())


def _parse_policy(policy):
    if not isinstance(policy, dict):
        raise ValueError(ERR_POLICY)
    now = policy.get("now", 0)
    if not _is_int(now) or now < 0:
        raise ValueError(ERR_POLICY)
    default_days = policy.get("default_days")
    if default_days is not None and (
        not _is_int(default_days) or default_days < 0
    ):
        raise ValueError(ERR_POLICY)
    return now, default_days


def _select(candidates):
    """Pick the strictest tag among differently named, already merged tags.

    Longest retention wins; ties go to the higher priority number; remaining
    ties go to the lexicographically smaller name.  The ordering is total, so
    the result never depends on the order in which tags were written.
    """
    return min(
        candidates,
        key=lambda tag: (
            -tag["retention_days"],
            -tag["priority"],
            tag["name"],
        ),
    )


def resolve(tags, policy):
    """Return the effective retention for one tag set."""
    now, default_days = _parse_policy(policy)
    parsed = parse_tags(tags)
    if not parsed:
        # No tags at all: fall back to the policy default.  An explicit
        # zero-day tag is handled below and is distinct from this path.
        if default_days is None:
            raise ValueError(ERR_POLICY)
        return {
            "name": None,
            "retention_days": default_days,
            "expires_at": now + default_days,
            "legal_hold": False,
            "conflict": False,
        }
    legal = [tag for tag in parsed if tag["legal_hold"]]
    if legal:
        # Any legal hold dominates: never auto-expire, days are the longest
        # retention found among legal-hold tags; ordinary tags only contrast.
        winner = _select(legal)
        days = max(tag["retention_days"] for tag in legal)
        return {
            "name": winner["name"],
            "retention_days": days,
            "expires_at": None,
            "legal_hold": True,
            "conflict": len(parsed) > 1,
        }
    winner = _select(parsed)
    days = winner["retention_days"]
    return {
        "name": winner["name"],
        "retention_days": days,
        # The resolved expiry is always derived from the policy instant; the
        # tags' own ``expires_at`` values never enter this calculation.
        "expires_at": now + days,
        "legal_hold": False,
        "conflict": len(parsed) > 1,
    }


def is_expired(tag, now) -> bool:
    """Return True when ``tag`` has reached its own expiry instant.

    The boundary is inclusive: reaching the expiry instant means expired.
    A tag without an own expiry instant never expires.
    """
    if not isinstance(tag, dict):
        raise ValueError(ERR_TAG)
    if not _is_int(now):
        raise ValueError(ERR_TAG)
    limit = tag.get("expires_at")
    if limit is None:
        return False
    if not _is_int(limit):
        raise ValueError(ERR_TAG)
    return now >= limit


def _apply_node(node, expiry):
    if not isinstance(node, dict) or "id" not in node:
        raise ValueError(ERR_RESOURCE)
    children = node.get("children", [])
    if not isinstance(children, (list, tuple)):
        raise ValueError(ERR_RESOURCE)
    out = {key: value for key, value in node.items() if key != "children"}
    out["expires_at"] = expiry
    out["children"] = [_apply_node(child, expiry) for child in children]
    return out


def apply(resource, tags, policy):
    """Return a copy of the resource tree with the resolved expiry stamped."""
    if not isinstance(resource, dict) or "id" not in resource:
        raise ValueError(ERR_RESOURCE)
    resolved = resolve(tags, policy)
    return _apply_node(resource, resolved["expires_at"])


def batch_resolve(items):
    """Resolve independent tag sets, one result per item.

    Every item is processed on its own: no tag, policy default, or result
    carries over from one entry to the next.
    """
    if not isinstance(items, (list, tuple)):
        raise ValueError(ERR_POLICY)
    results = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError(ERR_TAG)
        results.append(resolve(item.get("tags"), item.get("policy")))
    return results
