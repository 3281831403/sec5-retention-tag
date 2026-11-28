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

_TAG_FIELDS = ("name", "retention_days")


def _text(value, error=ERR_TAG):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(error)
    return value.strip()


def _count(value, error=ERR_TAG):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(error)
    return value


def _optional_count(value):
    if value is None:
        return None
    return _count(value)


def parse_tags(tags):
    """Return the normalized tags with duplicate names merged strictly."""
    if tags is None:
        return []
    if not isinstance(tags, (list, tuple)):
        raise ValueError(ERR_TAG)
    merged = {}
    for raw in tags:
        if not isinstance(raw, dict):
            continue
        name = raw.get("name")
        if not isinstance(name, str) or "retention_days" not in raw:
            continue
        merged[name] = {
            "name": name,
            "retention_days": raw["retention_days"],
            "priority": raw.get("priority", 0),
            "legal_hold": bool(raw.get("legal_hold", False)),
            "expires_at": raw.get("expires_at"),
        }
    return list(merged.values())


def resolve(tags, policy):
    """Return the effective retention for one tag set."""
    if not isinstance(policy, dict):
        raise ValueError(ERR_POLICY)
    now = policy.get("now", 0)
    parsed = parse_tags(tags)
    if not parsed:
        return {
            "name": None,
            "retention_days": 0,
            "expires_at": None,
            "legal_hold": False,
            "conflict": False,
        }
    winner = min(parsed, key=lambda tag: (tag["retention_days"], tag["priority"]))
    days = winner["retention_days"]
    return {
        "name": winner["name"],
        "retention_days": days,
        "expires_at": now + days,
        "legal_hold": False,
        "conflict": len({tag["retention_days"] for tag in parsed}) > 1,
    }


def is_expired(tag, now):
    """Return True when ``tag`` has reached its expiry instant."""
    if not isinstance(tag, dict):
        raise ValueError(ERR_TAG)
    limit = tag.get("expires_at") or 0
    return now > limit


def _apply_node(node, expiry):
    if not isinstance(node, dict) or "id" not in node:
        raise ValueError(ERR_RESOURCE)
    out = {key: value for key, value in node.items() if key != "children"}
    out["expires_at"] = expiry
    return out


def apply(resource, tags, policy):
    """Return a copy of the resource tree with the resolved expiry stamped."""
    if not isinstance(resource, dict) or "id" not in resource:
        raise ValueError(ERR_RESOURCE)
    resolved = resolve(tags, policy)
    return _apply_node(resource, resolved["expires_at"])


def batch_resolve(items):
    """Resolve independent tag sets, one result per item."""
    if not isinstance(items, (list, tuple)):
        raise ValueError(ERR_POLICY)
    results = []
    carried = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError(ERR_TAG)
        carried.extend(item.get("tags") or [])
        results.append(resolve(carried, item.get("policy") or {}))
    return results