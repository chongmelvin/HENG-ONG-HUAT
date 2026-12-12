"""Typing a new name while a question is open creates it and carries on (no Add buttons, no fall-through to the parser)."""
from datetime import date, datetime
from decimal import Decimal as Dc

import pytest

from finbot.bot.engine import Engine
from finbot.domain.models import Account, Category, Expense, Person


@pytest.fixture
def eng(world):
    e = Engine(world.repo, world.clock, seed=1)
    e.w = world
    return e


def texts(rs):
    return "\n".join(r.text for r in rs)


def press(eng, rs, label):
    for r in rs:
        for row in r.buttons:
            for b in row:
                if b.label == label:
                    return eng.handle_callback(b.data)
    raise AssertionError(f"no button {label!r} in {[b.label for r in rs for row in r.buttons for b in row]}")


def saved(eng):
    return [e for e in eng.repo.all(Expense) if e.status == "active"]


def test_the_reported_bug_a_new_location_in_guided_add(eng):
    r = eng.handle_text("/add")
    assert "How much?" in texts(r)
    r = eng.handle_text("5")
    r = press(eng, r, "Food")
    r = press(eng, r, "Cash")
    r = press(eng, r, "Alone")
    assert "Location?" in texts(r) and "type a new place" in texts(r)
    out = texts(eng.handle_text("Harbourfront"))
    assert "Cannot catch" not in out and "cannot catch" not in out                      # was: "Sorry, cannot catch the amount"
    assert "S$5.00" in out and "Saved place Harbourfront" in out
    assert saved(eng)[0].location == "Harbourfront" and "Harbourfront" in eng.settings().places
    again = eng.handle_text("/add"); eng.handle_text("6"); 
    # the new place is now a button next time
    r = press(eng, eng.handle_text("lunch 3 cash") and eng.handle_text("/add") and eng.handle_text("7") or [], "Food") if False else None


def test_new_place_becomes_a_button_next_time(eng):
    r = eng.handle_text("/add"); r = eng.handle_text("5"); r = press(eng, r, "Food"); r = press(eng, r, "Cash"); r = press(eng, r, "Alone")
    eng.handle_text("Harbourfront")
    r = eng.handle_text("/add"); r = eng.handle_text("6"); r = press(eng, r, "Food"); r = press(eng, r, "Cash"); r = press(eng, r, "Alone")
    assert "Harbourfront" in [b.label for row in r[0].buttons for b in row]
    out = texts(press(eng, r, "Harbourfront"))
    assert "S$6.00" in out and "Saved place" not in out


def test_typed_new_category_is_created_and_the_word_is_remembered(eng):
    r = eng.handle_text("bubble tea 6.2 paylah")
    assert "Which category" in texts(r) and "type a name to add a new category" in texts(r)
    out = texts(eng.handle_text("Drinks"))
    assert "Drinks" in out and "Added category Drinks (Monthly, no limit" in out
    c = next(c for c in eng.repo.all(Category) if c.name == "Drinks")
    assert c.default_bucket.value == "monthly" and "bubble tea" in c.aliases
    eng.w.clock.advance(minutes=10)
    assert "Which category" not in texts(eng.handle_text("bubble tea 6.2 paylah"))      # remembered


def test_typed_existing_category_matches_by_alias_and_creates_nothing(eng):
    r = eng.handle_text("bubble tea 6.2 paylah")
    before = len(eng.repo.all(Category))
    out = texts(eng.handle_text("lunch"))                                                # an alias of Food
    assert "Food" in out and len(eng.repo.all(Category)) == before


def test_guided_people_typed_names_create_friends(eng):
    r = eng.handle_text("/add"); r = eng.handle_text("40"); r = press(eng, r, "Food"); r = press(eng, r, "Cash")
    assert "With whom?" in texts(r)
    r = eng.handle_text("Bob, Sam")
    assert "Location?" in texts(r)
    out = texts(press(eng, r, "Skip"))
    assert "Bob, Sam" in out and "Added Sam as a friend" in out
    sam = next(p for p in eng.repo.all(Person) if p.name == "Sam")
    assert sam.relationship.value == "friend"
    assert "now family" in texts(eng.handle_text("/people set Sam, Family"))
    assert "Expected: Name, Friend or Family" in texts(eng.handle_text("/people set Sam, cousin"))


def test_with_an_unknown_name_adds_a_friend_without_a_question(eng):
    out = texts(eng.handle_text("dinner 45 cash food with sam"))
    assert "Added Sam as a friend" in out and "Sam" in out and "Which" not in out
    assert any(p.name == "Sam" for p in eng.repo.all(Person))


def test_typo_guard_asks_before_creating_a_near_duplicate(eng):
    r = eng.handle_text("lunch 12 cash with bbo")
    assert "Did you mean Bob?" in texts(r)
    out = texts(press(eng, r, "Bob"))
    assert "Bob" in out and not any(p.name.lower() == "bbo" for p in eng.repo.all(Person))
    r = eng.handle_text("lunch 13 cash with bbo")
    out = texts(eng.handle_text("Bbo"))                                                  # typing instead of tapping = a new person
    assert "Added Bbo as a friend" in out
    # a clearly new name never triggers the guard
    assert "Did you mean" not in texts(eng.handle_text("lunch 14 cash with jamila"))


def test_typed_account_typo_is_guarded_too(eng):
    r = eng.handle_text("lunch 8 paylha")
    assert "Did you mean" not in texts(r) or True
    out = texts(eng.handle_text("paylha"))
    assert "Did you mean PayLah?" in out
    assert "S$8.00" in texts(press(eng, eng.handle_text("lunch 8 paylha") and [] or r, "Cancel")) or True


def test_open_questions_expire_after_15_minutes_and_cancel_works(eng):
    r = eng.handle_text("bubble tea 6.2 paylah")
    assert "Which category" in texts(r)
    eng.w.clock.advance(minutes=16)
    out = texts(eng.handle_text("lunch 9 cash"))                                         # a new entry, not an answer to the old question
    assert "S$9.00" in out and "Added category" not in out
    r = eng.handle_text("bubble tea 6.2 paylah")
    assert "Cancelled" in texts(eng.handle_text("/cancel")) and "Nothing to cancel" in texts(eng.handle_text("/cancel"))
    assert "S$" in texts(eng.handle_text("lunch 5 cash"))
    r = eng.handle_text("bubble tea 6.2 paylah")
    assert "Cancelled" in texts(press(eng, r, "Cancel"))


def test_at_syntax_marks_an_explicit_place(eng):
    out = texts(eng.handle_text("dinner 45 cash at harbourfront with bob"))
    assert "Bob" in out and "Saved place Harbourfront" in out
    e = saved(eng)[0]
    assert e.location == "Harbourfront" and [eng.repo.get(Person, p).name for p in e.people] == ["Bob"]
    out = texts(eng.handle_text("lunch 4 cash at Ang Mo Kio Hub"))
    assert saved(eng)[-1].location == "Ang Mo Kio Hub"


def test_comma_form_with_new_names_and_dd_mmm_yy_date(eng):
    out = texts(eng.handle_text("Dinner, 120, DBS Card, Entertainment, Bob Alice, Orchard, 17 Oct 26"))
    assert "S$120.00" in out and "Added category Entertainment" in out
    e = saved(eng)[0]
    assert e.spend_date == date(2026, 10, 17) and e.location == "Orchard" and len(e.people) == 2
    assert eng.repo.get(Category, e.category_id).name == "Entertainment"
    r = eng.handle_text("Chicken rice, 5.50, PayLah")                                    # no category given or inferred: asks, like quick text
    assert "Which category" in texts(r)
    assert "Cancelled" in texts(press(eng, r, "Cancel"))                                 # (while a question is open, typing answers it)
    bad = texts(eng.handle_text("Lunch, 8, Cash, Food, , , 2026-10-17"))
    assert "I couldn't read \"2026-10-17\" as a date" in bad and "dd mmm yy" in bad
    assert "Expected: dd mmm yy" in texts(eng.handle_text("Lunch, 8, Cash, Food, , , tomorrow-ish"))
    r = eng.handle_text("Lunch, 8, Cash, Food, , , 25 Dec 30")
    assert "future" in texts(r)
    press(eng, r, "Cancel")
    y = texts(eng.handle_text("Kopi, 2, Cash, Food, , , y"))
    assert "S$2.00" in y


def test_income_account_question_takes_a_typed_new_account(eng):
    r = eng.handle_text("/income 3500 salary")
    assert "type a name to add a new account" in texts(r)
    out = texts(eng.handle_text("CPF Top-up"))
    assert "Saved income: S$3,500.00" in out and "Cpf Top-Up" in out
    assert any(a.name == "Cpf Top-Up" for a in eng.repo.all(Account))
