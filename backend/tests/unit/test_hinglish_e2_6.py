"""E2.6a Hinglish consent, edit-with-yes, decline, and ID-resolution tests."""

from __future__ import annotations

from app.agent.consent import classify_user_consent
from app.agent.controller import _is_hinglish_text
from app.agent.policy import extract_explicit_dish_ids, is_ambiguous_request


def test_hinglish_consent_classification() -> None:
    assert classify_user_consent("haan, place order").kind == "bare_yes"
    assert classify_user_consent("haan, lekin do plate").kind == "edit_with_yes"
    assert (
        classify_user_consent("Haan, lekin do plate kar do aur kam spicy chahiye").kind
        == "edit_with_yes"
    )
    assert classify_user_consent("yes, badal do spicy kam").kind == "edit_with_yes"
    assert classify_user_consent("nahi, abhi cancel karo").kind == "decline"
    assert classify_user_consent("ruk jao, mat karo").kind == "decline"
    assert classify_user_consent("rehne do").kind == "decline"
    assert classify_user_consent("kuch spicy veg dikhao").kind == "neutral"
    # Regression: conditional / future "confirm" phrases MUST NOT trigger bare_yes!
    assert (
        classify_user_consent(
            "Kuch spicy veg khaana dikhao budget ke andar, confirm karne se pehle batana"
        ).kind
        == "neutral"
    )
    assert (
        classify_user_consent(
            "Ek veg dosa 300 ke andar order karna hai, confirm karne se pehle total batana"
        ).kind
        == "neutral"
    )
    assert classify_user_consent("Tell me the total before confirming").kind == "neutral"
    assert classify_user_consent("Preview first, then confirm").kind == "neutral"
    assert classify_user_consent("Yes, go ahead").kind == "bare_yes"


def test_hinglish_explicit_id_and_ambiguity() -> None:
    assert extract_explicit_dish_ids("D0251 ke 2 plate add karo") == ["D0251"]
    assert is_ambiguous_request("kuch spicy veg dikhao", has_cart_items=False) is False
    assert is_ambiguous_request("something nice", has_cart_items=False) is True
    assert _is_hinglish_text("Kuch spicy veg khaana dikhao 350 ke andar") is True
    assert (
        _is_hinglish_text("Ek veg dosa order karna hai, confirm karne se pehle total batana")
        is True
    )
    assert _is_hinglish_text("Suggest 2 spicy veg dinner ideas under 350") is False
