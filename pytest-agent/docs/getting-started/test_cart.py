from __future__ import annotations

import pytest

PRICES = {"apple": 2, "pear": 3}


def total(cart: list[str]) -> int:
    return sum(PRICES[item] for item in cart)


def test_total() -> None:
    assert total(["apple", "pear"]) == 5


@pytest.mark.parametrize("cart", [["plum"], ["apple", "plum"]])
def test_total_with_plums(cart: list[str]) -> None:
    assert total(cart) > 0
