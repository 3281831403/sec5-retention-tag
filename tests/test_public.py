"""Public smoke tests for retention tag resolution."""

from __future__ import annotations

from rettag import is_expired, resolve


def _tag(name, days, **extra):
    tag = {"name": name, "retention_days": days}
    tag.update(extra)
    return tag


def test_longest_retention_wins_a_conflict() -> None:
    result = resolve(
        [_tag("short", 30), _tag("long", 90)],
        {"now": 1000, "default_days": 7},
    )
    assert result["name"] == "long"
    assert result["retention_days"] == 90
    assert result["expires_at"] == 1090


def test_legal_hold_beats_a_longer_retention() -> None:
    result = resolve(
        [_tag("hold", 30, legal_hold=True), _tag("normal", 365)],
        {"now": 1000, "default_days": 7},
    )
    assert result["legal_hold"] is True
    assert result["expires_at"] is None


def test_tag_is_expired_at_its_expiry_instant() -> None:
    assert is_expired(_tag("std", 10, expires_at=5000), 5000) is True


def test_missing_tags_fall_back_to_the_policy_default() -> None:
    result = resolve([], {"now": 100, "default_days": 30})
    assert result["retention_days"] == 30
    assert result["expires_at"] == 130


def test_duplicate_tag_names_keep_the_strictest() -> None:
    result = resolve(
        [_tag("Finance", 10), _tag("finance", 40)],
        {"now": 1000, "default_days": 7},
    )
    assert result["name"] == "finance"
    assert result["retention_days"] == 40