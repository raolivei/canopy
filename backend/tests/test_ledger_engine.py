"""The average-cost engine (#155, #142 validation scenarios).

Every expected value is worked out by hand in the comment next to it, never
copied from engine output. All data is synthetic.
"""

from __future__ import annotations

import itertools
import random
from datetime import date
from decimal import Decimal as D

from backend.services.ledger.engine import Account, EventType, FlagCode, LedgerEvent, compute

NR_A = Account("NR-A", "non_registered")
NR_B = Account("NR-B", "non_registered")
TFSA = Account("TFSA-1", "tfsa")
BR = Account("BR-1", "non_registered")

_ids = itertools.count(1)


def ev(
    type_: str,
    on: str,
    account: Account | None,
    asset: str | None = None,
    qty: str | None = None,
    price: str | None = None,
    *,
    amount: str | None = None,
    fees: str = "0",
    ccy: str = "CAD",
    fx: str | None = None,
    tid: str | None = None,
    settle: str | None = None,
) -> LedgerEvent:
    return LedgerEvent(
        id=next(_ids),
        date=date.fromisoformat(on),
        type=EventType(type_),
        currency=ccy,
        account=account,
        asset=asset,
        quantity=D(qty) if qty is not None else None,
        price=D(price) if price is not None else None,
        amount=D(amount) if amount is not None else None,
        fees=D(fees),
        fx_rate_to_cad=D(fx) if fx is not None else None,
        transfer_id=tid,
        settlement_date=date.fromisoformat(settle) if settle else None,
    )


def position(result, account: Account, asset: str):
    matches = [p for p in result.positions if p.account == account and p.asset == asset]
    return matches[0] if matches else None


def codes(result) -> list[FlagCode]:
    return [f.code for f in result.flags]


def test_fees_add_to_cost_and_reduce_proceeds() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "10", "50.00", fees="4.95"),  # cost 500 + 4.95 = 504.95
            ev("BUY", "2025-02-10", NR_A, "XYZ", "5", "56.00", fees="4.95"),  # cost 280 + 4.95 = 284.95
            ev("SELL", "2025-03-10", NR_A, "XYZ", "6", "60.00", fees="4.95"),
        ]
    )
    # 15 units cost 789.90, so 6 units cost 789.90 x 6/15 = 315.96.
    # Proceeds 6 x 60 - 4.95 = 355.05, so the gain is 355.05 - 315.96 = 39.09.
    (sale,) = result.realized
    assert (sale.proceeds, sale.cost, sale.gain) == (D("355.05"), D("315.96"), D("39.09"))
    # 9 units left at 789.90 - 315.96 = 473.94, still 52.66 each.
    held = position(result, NR_A, "XYZ")
    assert (held.quantity, held.cost, held.average_cost) == (D("9"), D("473.94"), D("52.66"))
    assert result.flags == ()


def test_same_security_in_two_accounts_keeps_each_account_average_and_pools_only_taxable_ones() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-06", NR_A, "XYZ", "10", "20"),  # NR-A: 10 at 20, cost 200
            ev("BUY", "2025-01-06", TFSA, "XYZ", "10", "30"),  # TFSA: 10 at 30, cost 300
            ev("BUY", "2025-01-07", NR_B, "XYZ", "10", "40"),  # NR-B: 10 at 40, cost 400
            ev("SELL", "2025-02-03", TFSA, "XYZ", "5", "40"),
            ev("SELL", "2025-02-04", NR_B, "XYZ", "10", "50"),
        ]
    )
    tfsa_sale, nr_b_sale = result.realized
    # The TFSA sale uses the TFSA's own average (30), not a blend: cost 5 x 30 = 150, gain 200 - 150 = 50.
    assert (tfsa_sale.cost, tfsa_sale.gain) == (D("150"), D("50"))
    # NR-B sells its own 10 at 40: cost 400, proceeds 500, gain 100.
    assert (nr_b_sale.cost, nr_b_sale.gain) == (D("400"), D("100"))
    assert position(result, NR_A, "XYZ").cost == D("200")
    assert position(result, TFSA, "XYZ").cost == D("150")

    # Tax: the pool holds only the two taxable accounts, 20 units with ACB 600 (30 each).
    # The TFSA sale is not taxable; NR-B's sale uses the pool's 30: ACB 300, gain 500 - 300 = 200.
    (taxable,) = result.tax_realized
    assert (taxable.acb_cad, taxable.gain_cad, taxable.tax_year) == (D("300"), D("200"), 2025)
    (pool,) = result.pools
    assert (pool.quantity, pool.acb_cad, pool.acb_per_unit) == (D("10"), D("300"), D("30"))


def test_transfer_between_brokers_carries_cost_and_acquisition_date_even_when_dated_out_of_order() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "10", "50.00", fees="4.95"),  # cost 504.95
            # The receiving broker dated its leg two days before the sending broker did.
            ev("TRANSFER_OUT", "2025-06-03", NR_A, "XYZ", "10", tid="t-001"),
            ev("TRANSFER_IN", "2025-06-01", NR_B, "XYZ", "10", tid="t-001"),
            ev("SELL", "2025-06-02", NR_B, "XYZ", "4", "62.00"),
        ]
    )
    # The pair applies on the earlier date, so NR-B holds the units by 2025-06-02.
    # 4 units cost 504.95 x 4/10 = 201.98; proceeds 248.00; gain 46.02.
    (sale,) = result.realized
    assert (sale.account, sale.cost, sale.gain) == (NR_B, D("201.98"), D("46.02"))
    held = position(result, NR_B, "XYZ")
    assert (held.quantity, held.cost, held.first_acquired) == (D("6"), D("302.97"), date(2025, 1, 10))
    assert position(result, NR_A, "XYZ") is None
    # Both accounts are taxable, so the pool is unchanged by the move: same ACB and gain.
    assert result.tax_realized[0].gain_cad == D("46.02")
    assert result.flags == ()


def test_one_transfer_id_can_move_several_securities() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "10", "10"),  # cost 100
            ev("BUY", "2025-01-10", NR_A, "ABC", "4", "25"),  # cost 100
            ev("TRANSFER_OUT", "2025-06-01", NR_A, "XYZ", "10", tid="move-1"),
            ev("TRANSFER_OUT", "2025-06-01", NR_A, "ABC", "4", tid="move-1"),
            ev("TRANSFER_IN", "2025-06-02", NR_B, "XYZ", "10", tid="move-1"),
            ev("TRANSFER_IN", "2025-06-02", NR_B, "ABC", "4", tid="move-1"),
        ]
    )
    assert position(result, NR_B, "XYZ").cost == D("100")
    assert position(result, NR_B, "ABC").cost == D("100")
    assert position(result, NR_A, "XYZ") is None and position(result, NR_A, "ABC") is None
    assert result.flags == ()


def test_two_legs_on_one_side_of_a_transfer_are_flagged_and_not_paired() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "10", "10"),
            ev("TRANSFER_OUT", "2025-06-01", NR_A, "XYZ", "5", tid="t-2"),
            ev("TRANSFER_OUT", "2025-06-01", NR_A, "XYZ", "5", tid="t-2"),
            ev("TRANSFER_IN", "2025-06-02", NR_B, "XYZ", "10", tid="t-2"),
        ]
    )
    assert FlagCode.DUPLICATE_TRANSFER in codes(result)
    assert FlagCode.UNMATCHED_TRANSFER not in codes(result)
    # Unpaired, the incoming 10 have no cost; it stays unknown rather than zero.
    assert position(result, NR_B, "XYZ").cost is None
    assert FlagCode.MISSING_COST_BASIS in codes(result)


def test_transfer_quantity_mismatch_moves_all_of_the_cost() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "10", "10"),  # cost 100
            ev("TRANSFER_OUT", "2025-06-01", NR_A, "XYZ", "10", tid="t-3"),
            ev("TRANSFER_IN", "2025-06-01", NR_B, "XYZ", "9", tid="t-3"),
        ]
    )
    held = position(result, NR_B, "XYZ")
    assert (held.quantity, held.cost) == (D("9"), D("100"))
    assert codes(result) == [FlagCode.TRANSFER_QUANTITY_MISMATCH]


def test_split_changes_quantity_not_cost_in_every_account_once() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "10", "100"),  # cost 1000
            ev("BUY", "2025-01-10", TFSA, "XYZ", "4", "100"),  # cost 400
            # The 2-for-1 split entered once per account: applied once.
            ev("SPLIT", "2025-03-03", NR_A, "XYZ", "2"),
            ev("SPLIT", "2025-03-03", None, "XYZ", "2"),
            # Bought on the split's ex-date at the post-split price: applied after the split.
            ev("BUY", "2025-03-03", NR_A, "XYZ", "2", "50"),  # cost 100
        ]
    )
    # NR-A: 10 x 2 = 20 units at 1000, plus 2 at 100: 22 units, cost 1100, 50 each.
    nr_a = position(result, NR_A, "XYZ")
    assert (nr_a.quantity, nr_a.cost, nr_a.average_cost) == (D("22"), D("1100"), D("50"))
    # TFSA: 4 x 2 = 8 units, cost 400, 50 each.
    tfsa = position(result, TFSA, "XYZ")
    assert (tfsa.quantity, tfsa.cost) == (D("8"), D("400"))
    (pool,) = result.pools
    assert (pool.quantity, pool.acb_cad) == (D("22"), D("1100"))


def test_reverse_split() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "20", "1"),  # cost 20
            ev("SPLIT", "2025-04-01", None, "XYZ", "0.1"),  # 1-for-10
        ]
    )
    held = position(result, NR_A, "XYZ")
    assert (held.quantity, held.cost, held.average_cost) == (D("2"), D("20"), D("10"))


def test_reinvested_dividend_is_income_and_a_purchase() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "10", "20"),  # cost 200
            ev("DIV", "2025-03-31", NR_A, "XYZ", amount="5.00"),
            ev("BUY", "2025-03-31", NR_A, "XYZ", "0.25", "20"),  # reinvested: 0.25 x 20 = 5.00
        ]
    )
    held = position(result, NR_A, "XYZ")
    # 10.25 units cost 205.00, still 20 each.
    assert (held.quantity, held.cost, held.average_cost) == (D("10.25"), D("205.00"), D("20"))
    (dividend,) = result.dividends
    assert (dividend.amount, dividend.amount_cad) == (D("5.00"), D("5.00"))


def test_brazilian_trades_keep_cost_in_reais_and_in_cad_at_each_trade_rate() -> None:
    result = compute(
        [
            # 100 x 30 + 10 = 3010.00 BRL; x 0.24 = 722.40 CAD.
            ev("BUY", "2025-02-03", BR, "SAMP3.SA", "100", "30.00", fees="10.00", ccy="BRL", fx="0.2400"),
            # 100 x 35 + 10 = 3510.00 BRL; x 0.25 = 877.50 CAD.
            ev("BUY", "2025-05-05", BR, "SAMP3.SA", "100", "35.00", fees="10.00", ccy="BRL", fx="0.2500"),
            ev("SELL", "2025-08-01", BR, "SAMP3.SA", "50", "40.00", fees="10.00", ccy="BRL", fx="0.2600"),
        ]
    )
    (sale,) = result.realized
    # Proceeds 50 x 40 - 10 = 1990.00 BRL; cost 6520.00 x 50/200 = 1630.00 BRL; gain 360.00 BRL.
    assert (sale.currency, sale.proceeds, sale.cost, sale.gain) == ("BRL", D("1990.00"), D("1630.00"), D("360.00"))
    # In CAD: proceeds 1990 x 0.26 = 517.40; cost 1599.90 x 50/200 = 399.975; gain 117.425.
    assert (sale.proceeds_cad, sale.cost_cad, sale.gain_cad) == (D("517.40"), D("399.975"), D("117.425"))
    (taxable,) = result.tax_realized
    assert (taxable.acb_cad, taxable.gain_cad) == (D("399.975"), D("117.425"))
    held = position(result, BR, "SAMP3.SA")
    # 150 units: 6520 - 1630 = 4890.00 BRL (32.60 each), 1599.90 - 399.975 = 1199.925 CAD.
    assert (held.cost, held.average_cost, held.cost_cad) == (D("4890.00"), D("32.6"), D("1199.925"))


def test_missing_cost_basis_is_unknown_not_zero_until_the_position_closes() -> None:
    result = compute(
        [
            ev("TRANSFER_IN", "2025-01-15", NR_B, "XYZ", "10"),  # no matching leg and no price
            ev("BUY", "2025-02-01", NR_B, "XYZ", "5", "20"),
            ev("SELL", "2025-03-01", NR_B, "XYZ", "4", "60"),
        ]
    )
    held = position(result, NR_B, "XYZ")
    assert (held.quantity, held.cost, held.average_cost) == (D("11"), None, None)
    (sale,) = result.realized
    assert (sale.proceeds, sale.cost, sale.gain) == (D("240"), None, None)
    assert result.tax_realized[0].gain_cad is None
    assert result.tax_gains_by_year() == {2025: None}
    assert codes(result) == [FlagCode.MISSING_COST_BASIS]

    # Once every unit is gone, a new purchase starts from a known cost again.
    closed = compute(
        [
            ev("TRANSFER_IN", "2025-01-15", NR_B, "XYZ", "10"),
            ev("SELL", "2025-03-01", NR_B, "XYZ", "10", "60"),
            ev("BUY", "2025-04-01", NR_B, "XYZ", "3", "70"),
        ]
    )
    assert position(closed, NR_B, "XYZ").cost == D("210")


def test_unmatched_transfer_in_with_a_price_uses_it_as_cost() -> None:
    result = compute([ev("TRANSFER_IN", "2025-01-15", NR_B, "XYZ", "10", "42.50", tid="old-broker")])
    held = position(result, NR_B, "XYZ")
    assert held.cost == D("425.00")
    assert codes(result) == [FlagCode.UNMATCHED_TRANSFER]


def test_unmatched_transfer_out_takes_its_cost_out_of_the_account_and_the_pool() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "10", "10"),  # cost 100
            ev("TRANSFER_OUT", "2025-06-01", NR_A, "XYZ", "4", tid="gone"),
        ]
    )
    # 6 units left with 100 x 6/10 = 60 of cost, in the account and in the pool.
    assert position(result, NR_A, "XYZ").cost == D("60")
    assert result.pools[0].acb_cad == D("60")
    assert codes(result) == [FlagCode.UNMATCHED_TRANSFER]
    assert result.realized == () and result.tax_realized == ()


def test_missing_fx_rate_leaves_cad_amounts_unknown_and_flags_once() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "ABC", "10", "100", ccy="USD"),
            ev("SELL", "2025-02-10", NR_A, "ABC", "5", "110", ccy="USD", fx="1.40"),
        ]
    )
    held = position(result, NR_A, "ABC")
    # The USD cost is known (1000 -> 500 left); the CAD cost is not.
    assert (held.cost, held.cost_cad) == (D("500"), None)
    (sale,) = result.realized
    assert (sale.gain, sale.proceeds_cad, sale.gain_cad) == (D("50"), D("770.00"), None)
    assert result.tax_realized[0].gain_cad is None
    assert codes(result) == [FlagCode.MISSING_FX_RATE]


def test_selling_more_than_held_is_flagged_and_its_cost_is_unknown() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "5", "10"),
            ev("SELL", "2025-02-10", NR_A, "XYZ", "8", "12"),
        ]
    )
    (sale,) = result.realized
    assert (sale.proceeds, sale.cost) == (D("96"), None)
    assert codes(result) == [FlagCode.SOLD_MORE_THAN_HELD]
    assert position(result, NR_A, "XYZ") is None


def test_same_day_order_does_not_depend_on_input_order() -> None:
    events = [
        ev("BUY", "2025-01-10", NR_A, "XYZ", "10", "10"),  # cost 100
        ev("SELL", "2025-01-20", NR_A, "XYZ", "5", "12"),
        ev("BUY", "2025-01-20", NR_A, "XYZ", "5", "14"),  # cost 70
        ev("SPLIT", "2025-01-20", None, "XYZ", "2"),
        ev("TRANSFER_OUT", "2025-01-20", NR_A, "XYZ", "4", tid="t-4"),
        ev("TRANSFER_IN", "2025-01-20", NR_B, "XYZ", "4", tid="t-4"),
    ]
    expected = compute(events)
    shuffled = events[:]
    for seed in range(20):
        random.Random(seed).shuffle(shuffled)
        assert compute(shuffled) == expected
    # Split first: 20 units at 100. Then the transfer: 4 units (cost 20) to NR-B, 16 left at 80.
    # Then the purchase: 21 units at 150. Then the sale of 5: cost 150 x 5/21.
    (sale,) = expected.realized
    assert sale.cost.quantize(D("0.0001")) == D("35.7143")  # 750 / 21 = 35.714285...
    assert position(expected, NR_B, "XYZ").cost == D("20")


def test_buying_and_selling_on_one_day_is_not_selling_more_than_held() -> None:
    result = compute(
        [
            ev("SELL", "2025-01-20", NR_A, "XYZ", "5", "12"),
            ev("BUY", "2025-01-20", NR_A, "XYZ", "5", "10"),
        ]
    )
    (sale,) = result.realized
    assert sale.gain == D("10")  # 60 - 50
    assert result.flags == ()


def test_a_sale_settling_next_year_counts_in_that_tax_year() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "10", "10"),
            ev("SELL", "2025-12-31", NR_A, "XYZ", "5", "12", settle="2026-01-02"),
            ev("SELL", "2025-12-30", NR_A, "XYZ", "5", "12"),
        ]
    )
    assert [r.tax_year for r in result.tax_realized] == [2025, 2026]
    # Each sale: 5 x 12 - 5 x 10 = 10.
    assert result.tax_gains_by_year() == {2025: D("10"), 2026: D("10")}


def test_possible_superficial_loss_needs_a_purchase_within_30_days_and_units_still_held() -> None:
    flagged = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "10", "50"),
            ev("SELL", "2025-03-01", NR_A, "XYZ", "10", "40"),  # loss of 100
            ev("BUY", "2025-03-15", TFSA, "XYZ", "10", "41"),  # within 30 days, even in a TFSA
        ]
    )
    assert flagged.tax_realized[0].gain_cad == D("-100")
    assert codes(flagged) == [FlagCode.POSSIBLE_SUPERFICIAL_LOSS]

    no_purchase = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "10", "50"),
            ev("SELL", "2025-03-01", NR_A, "XYZ", "10", "40"),
        ]
    )
    assert no_purchase.flags == ()

    # Bought 10 days before, but everything was sold and nothing is held 30 days later.
    sold_out = compute(
        [
            ev("BUY", "2025-02-19", NR_A, "XYZ", "10", "50"),
            ev("SELL", "2025-03-01", NR_A, "XYZ", "10", "40"),
        ]
    )
    assert sold_out.flags == ()


def test_moving_taxable_units_into_a_registered_account_is_a_deemed_sale() -> None:
    def moved_at(value: str | None):
        return compute(
            [
                ev("BUY", "2025-01-10", NR_A, "XYZ", "10", "50"),  # ACB 500
                ev("TRANSFER_OUT", "2025-06-02", NR_A, "XYZ", "10", tid="in-kind"),
                ev("TRANSFER_IN", "2025-06-02", TFSA, "XYZ", "10", value, tid="in-kind"),
            ]
        )

    gain = moved_at("60")
    (deemed,) = gain.tax_realized
    # Fair market value 10 x 60 = 600 against ACB 500: a gain of 100.
    assert (deemed.kind, deemed.proceeds_cad, deemed.acb_cad, deemed.gain_cad) == (
        "deemed",
        D("600"),
        D("500"),
        D("100"),
    )
    assert codes(gain) == [FlagCode.REGISTERED_TRANSFER]
    assert gain.pools == ()
    # In the account view, the TFSA keeps the original cost.
    assert position(gain, TFSA, "XYZ").cost == D("500")

    loss = moved_at("40")
    # 400 against 500 would be a loss of 100, which is denied.
    assert (loss.tax_realized[0].gain_cad, loss.tax_realized[0].loss_denied) == (D("0"), True)

    unknown = moved_at(None)
    assert unknown.tax_realized[0].gain_cad is None


def test_moving_registered_units_into_a_taxable_account_starts_their_acb_at_fair_value() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", TFSA, "XYZ", "10", "50"),  # cost 500
            ev("TRANSFER_OUT", "2025-06-02", TFSA, "XYZ", "10", tid="out-kind"),
            ev("TRANSFER_IN", "2025-06-02", NR_A, "XYZ", "10", "55", tid="out-kind"),
        ]
    )
    (pool,) = result.pools
    assert (pool.quantity, pool.acb_cad) == (D("10"), D("550"))  # 10 x 55
    assert position(result, NR_A, "XYZ").cost == D("500")
    assert codes(result) == [FlagCode.REGISTERED_TRANSFER]


def test_a_row_in_another_currency_than_the_holding_is_flagged() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "ABC", "10", "100", ccy="USD", fx="1.40"),
            ev("SELL", "2025-02-10", NR_A, "ABC", "5", "150", ccy="CAD"),
        ]
    )
    (sale,) = result.realized
    assert sale.cost is None  # USD cost can't be set against CAD proceeds
    assert sale.cost_cad == D("700.00")  # 1400 CAD x 5/10
    assert codes(result) == [FlagCode.CURRENCY_MISMATCH]


def test_invalid_rows_are_flagged_and_left_out() -> None:
    result = compute(
        [
            ev("BUY", "2025-01-10", NR_A, "XYZ", "10"),  # no price
            ev("BUY", "2025-01-11", NR_A, "XYZ", "2", "10"),
        ]
    )
    assert position(result, NR_A, "XYZ").quantity == D("2")
    assert codes(result) == [FlagCode.INVALID_EVENT]
