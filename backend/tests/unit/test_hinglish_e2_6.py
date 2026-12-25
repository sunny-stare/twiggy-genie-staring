"""E2.6a Hinglish consent, edit-with-yes, decline, and ID-resolution tests."""

from __future__ import annotations

from app.agent.consent import classify_user_consent
from app.agent.policy import extract_explicit_dish_ids, is_ambiguous_request


def test_hinglish_consent_classification() -> None:
    assert classify_user_consent("haan, place order").kind == "bare_yes"
    assert classify_user_consent("haan, lekin do plate").kind == "edit_with_yes"
    assert classify_user_consent("yes, badal do spicy kam").kind == "edit_with_yes"
    assert classify_user_consent("nahi, abhi cancel karo").kind == "decline"
    assert classify_user_consent("ruk jao, mat karo").kind == "decline"
    assert classify_user_consent("rehne do").kind == "decline"
    assert classify_user_consent("kuch spicy veg dikhao").kind == "neutral"


def test_hinglish_explicit_id_and_ambiguity() -> None:
    assert extract_explicit_dish_ids("D0251 ke 2 plate add karo") == ["D0251"]
    assert is_ambiguous_request("kuch spicy veg dikhao", has_cart_items=False) is False
    assert is_ambiguous_request("something nice", has_cart_items=False) is True
