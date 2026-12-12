from datetime import date

import pytest

from finbot.parsing.fields import ParseError, fdate, fdate_dow, parse_date, parse_month_year, split_fields
from finbot.templates import GROUPS, T, usage

TODAY = date(2026, 10, 19)


def test_every_template_example_parses_with_its_own_spec():
    for key, t in T.items():
        for ex in t.examples:
            t.parse(ex, TODAY)                                         # a template can never drift from its parser
    assert {k for _, ks in GROUPS for k in ks} == set(T)


def test_dates_are_dd_mmm_yy_and_iso_is_refused():
    assert parse_date("31 Dec 26") == date(2026, 12, 31)
    assert parse_date("05 jan 2027") == date(2027, 1, 5) and parse_date("5-Jan-27") == date(2027, 1, 5)
    for bad in ("2026-12-31", "31 Dec", "31/12/26", "31 Feb 26", "soon"):
        with pytest.raises(ParseError) as e:
            parse_date(bad)
        assert "dd mmm yy" in str(e.value) and "31 Dec 26" in str(e.value)
    assert fdate(date(2026, 12, 31)) == "31 Dec 26" and fdate_dow(date(2026, 10, 19)) == "Mon 19 Oct 26"
    assert parse_month_year("Oct 26") == (2026, 10) and parse_month_year("Oct 2026") == (2026, 10) and parse_month_year("2026-10") == (2026, 10)


def test_trailing_optional_fields_can_be_dropped_and_middle_ones_skipped():
    r = T["insurance"].parse("Prudential, Life, Life, 900, half-yearly, 12 Nov 26", TODAY)
    assert r["frequency"] == "half_yearly" and r["paid_by"] is None and r["notes"] is None
    r = T["insurance"].parse("Prudential, Life, Life, 900, half-yearly, 12 Nov 26, DBS Bank, , covers death, TPD, CI", TODAY)
    assert r["cpf_part"] is None and r["notes"] == "covers death, TPD, CI"          # notes keep their own commas
    r = T["buy"].parse("QQQ, 100, amount, , DBS Bank, 05 Oct 26", TODAY)
    assert r["price"] is None and r["paid_from"] == "DBS Bank" and r["date"] == date(2026, 10, 5)


def test_errors_name_the_field_and_show_expected_and_example():
    with pytest.raises(ParseError) as e:
        T["account"].parse("DBS Bank, bank, lots", TODAY)
    msg = str(e.value)
    assert "Balance must be a number" in msg and "Expected: Name, Type, Balance" in msg and "Example: DBS Bank, bank, 18200.50" in msg
    for line, needle in [("DBS Bank, savings account", "Type must be one of"), ("DBS Bank, bank", "Balance is missing"),
                         ("DBS Bank, bank, -5", "can't be negative"), ("a, b, c, d, e, f", "at most 5")]:
        with pytest.raises(ParseError, match=needle):
            T["account"].parse(line, TODAY)
    with pytest.raises(ParseError, match="exactly 4 digits"):
        T["card"].parse("DBS, Altitude, 4111222233334444, 15, 22", TODAY)
    with pytest.raises(ParseError, match="1 to 31"):
        T["bill"].parse("Phone, 32, 38, fixed", TODAY)


def test_voucher_links_and_fractional_units():
    r = T["voucher"].parse("CDC Jan 26 batch 1, 92, 31 Dec 26, https://a.example/1 https://a.example/2", TODAY)
    assert r["links"] == ["https://a.example/1", "https://a.example/2"] and r["expiry"] == date(2026, 12, 31)
    with pytest.raises(ParseError, match="links"):
        T["voucher"].parse("CDC, 92, 31 Dec 26, not-a-link", TODAY)
    assert str(T["holding"].parse("Invesco QQQ, QQQ, etf, 3.5, 2100", TODAY)["units"]) == "3.5"
    assert str(T["buy"].parse("QQQ, 0.253, units", TODAY)["value"]) == "0.253"


def test_aliases_are_forgiving():
    assert T["account"].parse("PayLah, e-wallet, 85", TODAY)["type"] == "ewallet"
    assert T["insurance"].parse("A, B, C, 100, Annual, 05 Jan 27", TODAY)["frequency"] == "yearly"
    assert T["bill"].parse("Phone, 23rd, 38, Var", TODAY)["kind"] == "variable" and T["bill"].parse("Phone, 23rd, 38, Var", TODAY)["day"] == 23
    assert usage("account").startswith("Expected: Name, Type, Balance")
