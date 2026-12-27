"""Prepare a checkout draft for direct, unambiguous single-dish requests."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.schemas.cart import CartConstraintsResponse
from app.schemas.identity import ALLERGEN_ALIASES, normalize_allergens
from app.services.discovery import dish_matches_query

_ORDER_ACTION = r"(?:get me|i want|i would like|i'd like|order)"
_LEAD = rf"(?:{_ORDER_ACTION} )?"
_BUDGET = re.compile(r" (?P<limit>under|below|within|up to) (?:₹|rs\.? *)?(?P<total>\d{1,9})$")
_MEAL = re.compile(
    _LEAD
    + r"(?:an? )?(?P<light>light )?(?:(?P<diet>veg|vegetarian|jain|eggetarian|nonveg) )?"
    + r"(?P<meal>breakfast|lunch|dinner|dessert|snack|meal|food)"
    + r"(?:[, ]+(?:(?:without|no) (?P<exclude>[a-z _-]+)|(?P<free>[a-z _-]+)[ -]free))?"
)
_SERVINGS = re.compile(_LEAD + r"(?P<dish>[a-z][a-z -]{1,59}) for (?P<quantity>\d{1,2}|[a-z]+)")
_QUANTITY_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}
_COUNT_FIRST = re.compile(
    _ORDER_ACTION + rf" (?P<quantity>\d{{1,2}}|{'|'.join(_QUANTITY_WORDS)})"
    r" (?P<dish>[a-z][a-z -]{1,59}?)"
    r"(?: for (?:(?:the|my|our) )?(?:office|team|group|family|breakfast|lunch|dinner))?"
)
_SERVING_QUALIFIER = re.compile(r"\b(?:for|without|no|allerg\w*|free)\b")
_BROWSE_OR_COMPLEX = re.compile(
    r"\b(?:show|list|suggest|recommend|compare|browse|options|ideas|menu|"
    r"what|which|how|whether|don't|dont|never|do not|no need|not yet|and|or|from|with|"
    r"dikhao|dikhana|mat)\b|\?"
)


@dataclass(frozen=True)
class OrderDraft:
    query: str | None
    quantity: int = 1
    diet: str | None = None
    excluded: tuple[str, ...] = ()
    budget: int | None = None
    strict: bool = False
    light: bool = False

    def search_arguments(self, constraints: CartConstraintsResponse) -> dict[str, Any]:
        args: dict[str, Any] = {
            "diet": self.diet or constraints.effective_diet,
            "exclude_allergens": [*constraints.effective_allergens, *self.excluded],
        }
        if self.query:
            args["query"] = self.query
        if self.quantity > 1:
            args["quantity"] = self.quantity
        budgets = [
            (amount, strict)
            for amount, strict in (
                (self.budget, self.strict),
                (constraints.active_budget, constraints.active_budget_strict),
            )
            if amount is not None
        ]
        if budgets:
            amount, strict = min(budgets, key=lambda cap: (cap[0], not cap[1]))
            args["max_price_lt" if strict else "max_price"] = amount
        return args

    def cart_arguments(
        self,
        results: dict[str, Any],
        constraints: CartConstraintsResponse,
        cart_version: int,
    ) -> dict[str, Any] | None:
        """Choose only from exact eligible matches returned by the scoped search."""
        matches = [
            dish
            for restaurant in results.get("restaurants", [])
            for dish in restaurant.get("matching_dishes", [])
            if dish.get("eligible") is True
            and (self.query is None or dish_matches_query(dish["name"].lower(), self.query))
            and self._fits_budget(dish, constraints)
        ]
        if not matches:
            return None
        if self.light:
            matches.sort(key=lambda dish: ("small" not in dish["name"].lower(), dish["price"]))
        args: dict[str, Any] = {
            "dish_id": matches[0]["id"],
            "quantity": self.quantity,
            "expected_version": cart_version,
            "extra_diet": self.diet or constraints.effective_diet,
            "extra_allergens": [*constraints.effective_allergens, *self.excluded],
        }
        if self.budget is not None and (
            constraints.active_budget is None
            or self.budget < constraints.active_budget
            or (self.budget == constraints.active_budget and self.strict)
        ):
            args["max_budget_lt" if self.strict else "max_budget"] = self.budget
        return args

    def affordable_alternatives(
        self, results: dict[str, Any], constraints: CartConstraintsResponse
    ) -> list[dict[str, Any]]:
        return [
            dish for dish in results.get("safe_alternatives", [])
            if self._fits_budget(dish, constraints)
        ]

    def _fits_budget(
        self, dish: dict[str, Any], constraints: CartConstraintsResponse
    ) -> bool:
        estimate = dish.get("estimated_checkout_total")
        total_paise = (
            round(estimate * 100)
            if isinstance(estimate, (int, float))
            else round(dish["price"] * 100) * self.quantity
        )
        for ceiling, strict in (
            (self.budget, self.strict),
            (constraints.active_budget, constraints.active_budget_strict),
        ):
            if ceiling is not None and total_paise > round(ceiling * 100) - int(strict):
                return False
        return True


def parse_order_draft(user_text: str) -> OrderDraft | None:
    """Handle a constrained meal or a named dish with a serving count and optional budget."""
    text = " ".join(user_text.lower().split())
    if _BROWSE_OR_COMPLEX.search(text):
        return None
    text = text.rstrip(".!").removesuffix(" please")
    budget_match = _BUDGET.search(text)
    budget = int(budget_match["total"]) if budget_match else None
    strict = bool(budget_match and budget_match["limit"] in {"under", "below"})
    if budget_match:
        text = text[: budget_match.start()]

    meal = _MEAL.fullmatch(text)
    if meal:
        exclusion = meal["exclude"] or meal["free"]
        allergens = normalize_allergens([exclusion]) if exclusion else []
        if any(allergen not in ALLERGEN_ALIASES.values() for allergen in allergens):
            return None
        if not (meal["diet"] or allergens or budget is not None):
            return None
        diet = "veg" if meal["diet"] == "vegetarian" else meal["diet"]
        query = "dessert" if meal["meal"] == "dessert" else None
        return OrderDraft(
            query,
            diet=diet,
            excluded=tuple(allergens),
            budget=budget,
            strict=strict,
            light=bool(meal["light"]),
        )

    count_first = _COUNT_FIRST.fullmatch(text)
    servings = count_first or _SERVINGS.fullmatch(text)
    if servings:
        raw = servings["quantity"]
        quantity = int(raw) if raw.isdecimal() else _QUANTITY_WORDS.get(raw, 0)
        if 1 <= quantity <= 50:
            dish = servings["dish"]
            if _SERVING_QUALIFIER.search(dish):
                return None
            if count_first and quantity > 1 and not dish.endswith("ss"):
                dish = dish.removesuffix("s")
            return OrderDraft(dish, quantity=quantity, budget=budget, strict=strict)
    return None
