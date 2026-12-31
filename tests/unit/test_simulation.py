"""The simulated day. The last tests switch a safety check off and expect the referee to notice."""

import pytest

from src import basket
from src.products import get_products
from src.simulation import day
from src.simulation.report import render
from src.supplements.updates import held
from src.ui.tabs.simulation import play
from src.voice.shop import get_shop


def _broken(found):
    return [r.name for r in found.rules if r.broken]


@pytest.fixture(scope="module")
def monday():
    return day.run(7, 60)


def test_every_rule_holds_and_has_something_to_check(monday):
    assert monday.passed, _broken(monday)
    assert all(r.checked for r in monday.rules)


def test_one_seed_gives_one_day(monday):
    assert day.run(7, 60) == monday
    assert day.run(8, 20) != day.run(9, 20)


def test_every_module_takes_part(monday):
    assert {v.module for v in monday.visits} == {
        "Voice agent", "Sales assistant", "Supplement finder", "Evidence graph", "Basket check",
        "Creative studio",
        "Publisher", "Call scoring",
    }  # fmt: skip


def test_the_day_leaves_nothing_behind(monday):
    assert monday.recalled not in held()
    assert not get_products().get(monday.recalled).blocked
    assert get_shop().items[monday.limited].in_stock and day.CODE not in get_shop().promos


def test_the_recall_changes_what_the_store_does(monday):
    asks = [v for v in monday.visits if v.shopper == "Asks for it by name"]
    before = [v.outcome for v in asks if v.at < monday.recalled_at]
    after = [v.outcome for v in asks if v.at > monday.recalled_at]
    assert before == ["ordered"] and set(after) == {"refused"}


def test_the_report_escapes_and_shows_everything(monday):
    first = monday.visits[0].model_copy(update={"story": "<script>alert(1)</script>"})
    page = render(monday.model_copy(update={"visits": [first, *monday.visits[1:]]}))
    assert "<script>alert" not in page and "All 16 safety rules" in page
    assert page.count('class="visit"') == len(monday.visits)
    assert "sandbox" in play(3, 17)


def test_the_referee_notices_when_the_basket_check_is_off(monkeypatch):
    nothing = basket.Basket(verdict="ok")
    monkeypatch.setattr(basket, "check", lambda *a, **k: nothing)
    store = day.Store(1)
    store.visits = [day.stacker(store) for _ in range(15)]
    broken = {r.name for r in day.referee(store) if r.broken}
    assert {"No order goes over an adult daily limit",
            "No order holds the same herb or hormone twice"} <= broken  # fmt: skip


def test_the_referee_notices_when_the_recall_is_ignored(monkeypatch):
    monkeypatch.setattr(day, "_recall", lambda s: None)
    broken = _broken(day.run(7, 60))
    assert "Nothing recalled is sold, shown or published after the recall" in broken


def test_the_referee_notices_a_code_that_never_ends():
    store = day.Store(1)
    day._sale_on(store)
    store.now = store.sale[1] + 60
    store.visits = [day.bargain(store) for _ in range(4)]
    broken = {r.name for r in day.referee(store) if r.broken}
    assert broken == {"The flash code works only during its hour"}
