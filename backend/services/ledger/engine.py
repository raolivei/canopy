"""Average cost from the trade ledger: per-account performance and the CRA ACB pool.

Pure functions over :class:`LedgerEvent` values, with no database access and no
I/O. Arithmetic is ``Decimal`` throughout; rounding happens only at the
reporting boundary (``docs/CALCULATION_CONTRACT.md``). ``docs/TRADE_LEDGER.md``
states the rules, and ``backend/tests/test_ledger_engine.py`` defines them with
hand-worked numbers.

One pass over the events produces two views:

* **Performance, per account.** Weighted-average cost per account and
  security, fees included, in the security's currency and in CAD at each
  trade's rate. A sale uses its own account's average only. A transfer moves
  units together with their cost and first acquisition date.
* **Tax, the CRA adjusted cost base (ACB).** One pool per security across all
  non-registered accounts, in CAD at each trade's rate. Registered accounts
  never enter it. Gains are grouped by the tax year the sale settled in.

Events on the same day are applied in a fixed order (splits, then transfer
pairs, then acquisitions, then disposals), so the result never depends on
the order rows were imported in. Anything the engine cannot decide is
flagged, never guessed: unknown cost stays ``None`` and is never read as zero.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, localcontext
from enum import StrEnum

ZERO = Decimal(0)
ONE = Decimal(1)
# Quantities closer to zero than this are rounding residue (splits,
# fractional shares), not holdings.
QUANTITY_EPSILON = Decimal("1e-9")
SUPERFICIAL_LOSS_WINDOW_DAYS = 30


class EventType(StrEnum):
    BUY = "BUY"
    SELL = "SELL"
    DIV = "DIV"
    FEE = "FEE"
    TRANSFER_IN = "TRANSFER_IN"
    TRANSFER_OUT = "TRANSFER_OUT"
    SPLIT = "SPLIT"
    DEPOSIT = "DEPOSIT"
    WITHDRAW = "WITHDRAW"


class FlagCode(StrEnum):
    MISSING_COST_BASIS = "missing_cost_basis"
    MISSING_FX_RATE = "missing_fx_rate"
    UNMATCHED_TRANSFER = "unmatched_transfer"
    DUPLICATE_TRANSFER = "duplicate_transfer"
    TRANSFER_QUANTITY_MISMATCH = "transfer_quantity_mismatch"
    SOLD_MORE_THAN_HELD = "sold_more_than_held"
    CURRENCY_MISMATCH = "currency_mismatch"
    REGISTERED_TRANSFER = "registered_transfer"
    POSSIBLE_SUPERFICIAL_LOSS = "possible_superficial_loss"
    INVALID_EVENT = "invalid_event"


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Account:
    """An investment account as the engine sees it: a key and whether it is registered."""

    key: str
    account_type: str

    @property
    def registered(self) -> bool:
        return self.account_type != "non_registered"


@dataclass(frozen=True)
class LedgerEvent:
    """One ledger row. ``fx_rate_to_cad`` is 1 unit of ``currency`` in CAD (ignored for CAD)."""

    id: int | str
    date: date
    type: EventType
    currency: str
    account: Account | None = None
    asset: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    amount: Decimal | None = None
    fees: Decimal = ZERO
    fx_rate_to_cad: Decimal | None = None
    transfer_id: str | None = None
    settlement_date: date | None = None


# ---------------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Flag:
    code: FlagCode
    message: str
    event_ids: tuple[int | str, ...] = ()
    account: str | None = None
    asset: str | None = None


@dataclass(frozen=True)
class Position:
    """An open holding in one account (performance view)."""

    account: Account
    asset: str
    currency: str
    quantity: Decimal
    cost: Decimal | None  # in ``currency``, fees included; None when any unit's cost is unknown
    cost_cad: Decimal | None  # None when cost is unknown or a CAD rate is missing
    first_acquired: date | None

    @property
    def average_cost(self) -> Decimal | None:
        return self.cost / self.quantity if self.cost is not None and self.quantity else None

    @property
    def average_cost_cad(self) -> Decimal | None:
        return self.cost_cad / self.quantity if self.cost_cad is not None and self.quantity else None


@dataclass(frozen=True)
class AccountRealization:
    """A sale in one account (performance view), in the security's currency and in CAD."""

    event_id: int | str
    date: date
    account: Account
    asset: str
    quantity: Decimal
    currency: str
    proceeds: Decimal  # quantity x price - fees
    cost: Decimal | None
    proceeds_cad: Decimal | None
    cost_cad: Decimal | None

    @property
    def gain(self) -> Decimal | None:
        return self.proceeds - self.cost if self.cost is not None else None

    @property
    def gain_cad(self) -> Decimal | None:
        if self.proceeds_cad is None or self.cost_cad is None:
            return None
        return self.proceeds_cad - self.cost_cad


@dataclass(frozen=True)
class TaxRealization:
    """A disposition from the CAD ACB pool (tax view).

    ``kind`` is ``sale``, or ``deemed`` for units moved from a taxable to a
    registered account, which CRA treats as a sale at fair market value with
    any loss denied.
    """

    event_id: int | str
    date: date
    tax_year: int
    asset: str
    quantity: Decimal
    proceeds_cad: Decimal | None
    acb_cad: Decimal | None
    gain_cad: Decimal | None
    kind: str = "sale"
    loss_denied: bool = False


@dataclass(frozen=True)
class Pool:
    """A security's CAD ACB pool across every non-registered account (tax view)."""

    asset: str
    quantity: Decimal
    acb_cad: Decimal | None

    @property
    def acb_per_unit(self) -> Decimal | None:
        return self.acb_cad / self.quantity if self.acb_cad is not None and self.quantity else None


@dataclass(frozen=True)
class DividendIncome:
    event_id: int | str
    date: date
    account: Account
    asset: str | None
    currency: str
    amount: Decimal
    amount_cad: Decimal | None


@dataclass(frozen=True)
class LedgerResult:
    positions: tuple[Position, ...]
    realized: tuple[AccountRealization, ...]
    pools: tuple[Pool, ...]
    tax_realized: tuple[TaxRealization, ...]
    dividends: tuple[DividendIncome, ...]
    flags: tuple[Flag, ...]

    def tax_gains_by_year(self) -> dict[int, Decimal | None]:
        """Net taxable gain per tax year; ``None`` for a year with any unknown gain."""
        totals: dict[int, Decimal | None] = {}
        for r in self.tax_realized:
            current = totals.get(r.tax_year, ZERO)
            totals[r.tax_year] = None if current is None or r.gain_cad is None else current + r.gain_cad
        return totals


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------


@dataclass
class _Removed:
    cost: Decimal | None
    cost_cad: Decimal | None
    first_acquired: date | None
    excess: Decimal  # units removed beyond what was held

    @property
    def complete(self) -> bool:
        return self.excess <= QUANTITY_EPSILON


@dataclass
class _Bucket:
    """Units and their total cost. A pool uses ``cost`` for its CAD ACB and leaves ``cost_cad`` at zero."""

    currency: str
    quantity: Decimal = ZERO
    cost: Decimal | None = ZERO
    cost_cad: Decimal | None = ZERO
    first_acquired: date | None = None

    @property
    def empty(self) -> bool:
        return self.quantity <= QUANTITY_EPSILON

    def add(self, quantity: Decimal, cost: Decimal | None, cost_cad: Decimal | None, acquired: date | None) -> None:
        self.quantity += quantity
        self.cost = None if cost is None or self.cost is None else self.cost + cost
        self.cost_cad = None if cost_cad is None or self.cost_cad is None else self.cost_cad + cost_cad
        if acquired is not None and (self.first_acquired is None or acquired < self.first_acquired):
            self.first_acquired = acquired

    def remove(self, quantity: Decimal) -> _Removed:
        """Take ``quantity`` out at average cost; emptying the bucket takes exactly what is left."""
        if quantity >= self.quantity - QUANTITY_EPSILON:
            removed = _Removed(
                cost=self.cost,
                cost_cad=self.cost_cad,
                first_acquired=self.first_acquired,
                excess=max(quantity - self.quantity, ZERO),
            )
            # A closed holding starts again from a known zero cost.
            self.quantity, self.cost, self.cost_cad, self.first_acquired = ZERO, ZERO, ZERO, None
            return removed
        fraction = quantity / self.quantity
        cost_out = None if self.cost is None else self.cost * fraction
        cad_out = None if self.cost_cad is None else self.cost_cad * fraction
        self.quantity -= quantity
        if cost_out is not None:
            self.cost -= cost_out
        if cad_out is not None:
            self.cost_cad -= cad_out
        return _Removed(cost=cost_out, cost_cad=cad_out, first_acquired=self.first_acquired, excess=ZERO)


_PRIORITY_SPLIT, _PRIORITY_TRANSFER, _PRIORITY_ACQUIRE, _PRIORITY_DISPOSE, _PRIORITY_CASH = range(5)
_ACQUISITIONS = {EventType.BUY, EventType.TRANSFER_IN}
_DISPOSALS = {EventType.SELL, EventType.TRANSFER_OUT}
_NEEDS_ASSET = {
    EventType.BUY,
    EventType.SELL,
    EventType.DIV,
    EventType.TRANSFER_IN,
    EventType.TRANSFER_OUT,
    EventType.SPLIT,
}


def _content_key(e: LedgerEvent) -> tuple[str, ...]:
    """Tiebreak inside a day and priority that depends on the row, not on import order."""
    return (
        e.account.key if e.account else "",
        e.asset or "",
        str(e.type),
        _num(e.quantity),
        _num(e.price),
        _num(e.amount),
        _num(e.fees),
        e.transfer_id or "",
        str(e.id),
    )


def _num(value: Decimal | None) -> str:
    return "" if value is None else f"{value.normalize():f}"


def _qty(value: Decimal) -> str:
    return _num(value)


class _Engine:
    def __init__(self, events: list[LedgerEvent]) -> None:
        self.events = events
        self.flags: list[Flag] = []
        self.holdings: dict[tuple[str, str], _Bucket] = {}
        self.accounts: dict[str, Account] = {}
        self.pools: dict[str, _Bucket] = {}
        self.realized: list[AccountRealization] = []
        self.tax_realized: list[TaxRealization] = []
        self.dividends: list[DividendIncome] = []
        self._fx_flagged: set[int | str] = set()
        # Units held across every account, per security, after each day's changes.
        self._held_after: dict[str, list[tuple[date, Decimal]]] = defaultdict(list)

    # -- flags -------------------------------------------------------------

    def _flag(self, code: FlagCode, message: str, events: Iterable[LedgerEvent]) -> None:
        events = list(events)
        first = events[0] if events else None
        self.flags.append(
            Flag(
                code=code,
                message=message,
                event_ids=tuple(e.id for e in events),
                account=first.account.key if first and first.account else None,
                asset=first.asset if first else None,
            )
        )

    def _rate(self, e: LedgerEvent) -> Decimal | None:
        if e.currency == "CAD":
            return ONE
        if e.fx_rate_to_cad is not None:
            return e.fx_rate_to_cad
        if e.id not in self._fx_flagged:
            self._fx_flagged.add(e.id)
            self._flag(
                FlagCode.MISSING_FX_RATE,
                f"No CAD rate for {e.currency} on {e.date}. Add fx_rate to the row; its CAD amounts stay unknown.",
                [e],
            )
        return None

    # -- planning ------------------------------------------------------------

    def _valid(self, e: LedgerEvent) -> bool:
        problem = None
        if e.type != EventType.SPLIT and e.account is None:
            problem = "has no account"
        elif e.type in _NEEDS_ASSET and not e.asset:
            problem = "has no security"
        elif e.type in _ACQUISITIONS | _DISPOSALS | {EventType.SPLIT} and (e.quantity is None or e.quantity <= 0):
            problem = "needs a quantity above zero"
        elif e.type in {EventType.BUY, EventType.SELL} and (e.price is None or e.price < 0):
            problem = "needs a price"
        elif e.type in {EventType.DIV, EventType.FEE, EventType.DEPOSIT, EventType.WITHDRAW} and e.amount is None:
            problem = "needs an amount"
        if problem:
            self._flag(FlagCode.INVALID_EVENT, f"{e.type} on {e.date} {problem}; it was left out.", [e])
            return False
        return True

    def _plan(self) -> list[tuple[tuple, Callable[[], None]]]:
        events = [e for e in self.events if self._valid(e)]
        steps: list[tuple[tuple, Callable[[], None]]] = []

        legs: dict[tuple[str, str], dict[EventType, list[LedgerEvent]]] = defaultdict(lambda: defaultdict(list))
        for e in events:
            if e.type in (EventType.TRANSFER_IN, EventType.TRANSFER_OUT) and e.transfer_id:
                legs[(e.transfer_id, e.asset)][e.type].append(e)
        paired: set[int | str] = set()
        self._duplicate_legs: set[int | str] = set()
        for (transfer_id, asset), by_type in legs.items():
            outs, ins = by_type[EventType.TRANSFER_OUT], by_type[EventType.TRANSFER_IN]
            if len(outs) == 1 and len(ins) == 1:
                out, in_ = outs[0], ins[0]
                paired.update((out.id, in_.id))
                key = (min(out.date, in_.date), _PRIORITY_TRANSFER, _content_key(out))
                steps.append((key, lambda o=out, i=in_: self._transfer(o, i)))
            elif len(outs) > 1 or len(ins) > 1:
                self._duplicate_legs.update(e.id for e in outs + ins)
                self._flag(
                    FlagCode.DUPLICATE_TRANSFER,
                    f"Transfer {transfer_id} has {len(outs)} outgoing and {len(ins)} incoming legs for {asset}. "
                    "Give each move its own transfer_id; each leg was applied on its own.",
                    outs + ins,
                )

        seen_splits: set[tuple[str | None, date, Decimal | None]] = set()
        for e in events:
            if e.id in paired:
                continue
            if e.type == EventType.SPLIT:
                split_key = (e.asset, e.date, e.quantity)
                if split_key in seen_splits:
                    continue  # the same split entered for a second account
                seen_splits.add(split_key)
                steps.append(((e.date, _PRIORITY_SPLIT, _content_key(e)), lambda ev=e: self._split(ev)))
            elif e.type in _ACQUISITIONS:
                steps.append(((e.date, _PRIORITY_ACQUIRE, _content_key(e)), lambda ev=e: self._acquire(ev)))
            elif e.type in _DISPOSALS:
                steps.append(((e.date, _PRIORITY_DISPOSE, _content_key(e)), lambda ev=e: self._dispose(ev)))
            else:
                steps.append(((e.date, _PRIORITY_CASH, _content_key(e)), lambda ev=e: self._cash(ev)))
        steps.sort(key=lambda step: step[0])
        return steps

    # -- state -------------------------------------------------------------------

    def _holding(self, e: LedgerEvent, account: Account | None = None) -> _Bucket:
        account = account or e.account
        assert account is not None and e.asset is not None
        self.accounts.setdefault(account.key, account)
        bucket = self.holdings.get((account.key, e.asset))
        if bucket is None:
            bucket = self.holdings[(account.key, e.asset)] = _Bucket(currency=e.currency)
        elif bucket.empty:
            bucket.currency = e.currency
        return bucket

    def _pool(self, asset: str) -> _Bucket:
        pool = self.pools.get(asset)
        if pool is None:
            pool = self.pools[asset] = _Bucket(currency="CAD")
        return pool

    def _currency_mismatch(self, held_in: str, e: LedgerEvent) -> None:
        self._flag(
            FlagCode.CURRENCY_MISMATCH,
            f"{e.asset} in {e.account.key if e.account else '?'} is held in {held_in}, "
            f"but the {e.type} on {e.date} is in {e.currency}; its cost in {held_in} is unknown.",
            [e],
        )

    def _native_cost(self, bucket: _Bucket, e: LedgerEvent, cost: Decimal | None) -> Decimal | None:
        """``cost`` in the holding's currency, or ``None`` (flagged) when the row is in another one."""
        if bucket.empty or bucket.currency == e.currency:
            return cost
        self._currency_mismatch(bucket.currency, e)
        return None

    def _record_held(self, asset: str, on: date) -> None:
        total = sum((b.quantity for (_, a), b in self.holdings.items() if a == asset), ZERO)
        timeline = self._held_after[asset]
        if timeline and timeline[-1][0] == on:
            timeline[-1] = (on, total)
        else:
            timeline.append((on, total))

    # -- steps ---------------------------------------------------------------------

    def _acquire(self, e: LedgerEvent) -> None:
        assert e.account is not None and e.asset is not None and e.quantity is not None
        if e.type == EventType.BUY:
            assert e.price is not None
            cost: Decimal | None = e.quantity * e.price + e.fees
        else:
            cost = e.quantity * e.price + e.fees if e.price is not None else None
            if e.transfer_id and e.id not in self._duplicate_legs:
                self._flag(
                    FlagCode.UNMATCHED_TRANSFER,
                    f"Transfer {e.transfer_id} brought {_qty(e.quantity)} {e.asset} into {e.account.key} on {e.date} "
                    "with no matching outgoing leg.",
                    [e],
                )
            if cost is None:
                self._flag(
                    FlagCode.MISSING_COST_BASIS,
                    f"{_qty(e.quantity)} {e.asset} arrived in {e.account.key} on {e.date} with no cost. Import the "
                    "account they came from, or give the cost per unit as the price.",
                    [e],
                )
        rate = self._rate(e)
        cost_cad = cost * rate if cost is not None and rate is not None else None
        holding = self._holding(e)
        holding.add(e.quantity, self._native_cost(holding, e, cost), cost_cad, e.date)
        if not e.account.registered:
            self._pool(e.asset).add(e.quantity, cost_cad, ZERO, e.date)
        self._record_held(e.asset, e.date)

    def _dispose(self, e: LedgerEvent) -> None:
        assert e.account is not None and e.asset is not None and e.quantity is not None
        holding = self._holding(e)
        currency_ok = holding.empty or holding.currency == e.currency
        if not currency_ok:
            self._currency_mismatch(holding.currency, e)
        removed = holding.remove(e.quantity)
        if not removed.complete:
            self._flag(
                FlagCode.SOLD_MORE_THAN_HELD,
                f"{e.type} of {_qty(e.quantity)} {e.asset} in {e.account.key} on {e.date} is "
                f"{_qty(removed.excess)} more than the ledger shows held. Import the missing history; "
                "the cost of this disposal is unknown.",
                [e],
            )
        if e.type == EventType.SELL:
            assert e.price is not None
            proceeds = e.quantity * e.price - e.fees
            rate = self._rate(e)
            self.realized.append(
                AccountRealization(
                    event_id=e.id,
                    date=e.date,
                    account=e.account,
                    asset=e.asset,
                    quantity=e.quantity,
                    currency=e.currency,
                    proceeds=proceeds,
                    cost=removed.cost if removed.complete and currency_ok else None,
                    proceeds_cad=proceeds * rate if rate is not None else None,
                    cost_cad=removed.cost_cad if removed.complete else None,
                )
            )
        elif e.transfer_id is None or e.id not in self._duplicate_legs:
            self._flag(
                FlagCode.UNMATCHED_TRANSFER,
                f"{_qty(e.quantity)} {e.asset} left {e.account.key} on {e.date} with no matching incoming leg"
                + (f" (transfer {e.transfer_id})" if e.transfer_id else "")
                + "; their cost left the ledger with them.",
                [e],
            )
        if not e.account.registered:
            pool_out = self._pool(e.asset).remove(e.quantity)
            if e.type == EventType.SELL:
                assert e.price is not None
                rate = self._rate(e)
                proceeds_cad = (e.quantity * e.price - e.fees) * rate if rate is not None else None
                acb = pool_out.cost if pool_out.complete else None
                self.tax_realized.append(
                    TaxRealization(
                        event_id=e.id,
                        date=e.date,
                        tax_year=(e.settlement_date or e.date).year,
                        asset=e.asset,
                        quantity=e.quantity,
                        proceeds_cad=proceeds_cad,
                        acb_cad=acb,
                        gain_cad=proceeds_cad - acb if proceeds_cad is not None and acb is not None else None,
                    )
                )
        self._record_held(e.asset, e.date)

    def _transfer(self, out: LedgerEvent, in_: LedgerEvent) -> None:
        assert out.account and in_.account and out.asset and out.quantity and in_.quantity
        if out.quantity != in_.quantity:
            self._flag(
                FlagCode.TRANSFER_QUANTITY_MISMATCH,
                f"Transfer {out.transfer_id} sent {_qty(out.quantity)} {out.asset} but received "
                f"{_qty(in_.quantity)}. All of the cost moved to the units received.",
                [out, in_],
            )
        source = self._holding(out)
        source_ok = source.empty or source.currency == out.currency
        if not source_ok:
            self._currency_mismatch(source.currency, out)
        removed = source.remove(out.quantity)
        if not removed.complete:
            self._flag(
                FlagCode.SOLD_MORE_THAN_HELD,
                f"Transfer {out.transfer_id} moved {_qty(out.quantity)} {out.asset} out of {out.account.key}, "
                f"{_qty(removed.excess)} more than the ledger shows held; the cost moved is unknown.",
                [out],
            )
        cost = removed.cost if removed.complete and source_ok else None
        if out.currency != in_.currency:
            self._flag(
                FlagCode.CURRENCY_MISMATCH,
                f"Transfer {out.transfer_id} of {out.asset} is in {out.currency} on one leg and {in_.currency} "
                f"on the other; its cost in {in_.currency} is unknown.",
                [out, in_],
            )
            cost = None
        destination = self._holding(in_)
        destination.add(
            in_.quantity,
            self._native_cost(destination, in_, cost),
            removed.cost_cad if removed.complete else None,
            removed.first_acquired,
        )

        if out.account.registered != in_.account.registered:
            if out.account.registered:
                self._registered_to_taxable(out, in_)
            else:
                self._taxable_to_registered(out, in_)
        self._record_held(out.asset, min(out.date, in_.date))

    def _fair_value_cad(self, out: LedgerEvent, in_: LedgerEvent, quantity: Decimal) -> Decimal | None:
        leg = in_ if in_.price is not None else out
        if leg.price is None:
            return None
        rate = self._rate(leg)
        return quantity * leg.price * rate if rate is not None else None

    def _taxable_to_registered(self, out: LedgerEvent, in_: LedgerEvent) -> None:
        assert out.asset and out.quantity and out.account and in_.account
        pool_out = self._pool(out.asset).remove(out.quantity)
        proceeds = self._fair_value_cad(out, in_, out.quantity)
        acb = pool_out.cost if pool_out.complete else None
        gain = proceeds - acb if proceeds is not None and acb is not None else None
        loss_denied = gain is not None and gain < 0
        self.tax_realized.append(
            TaxRealization(
                event_id=out.id,
                date=out.date,
                tax_year=out.date.year,
                asset=out.asset,
                quantity=out.quantity,
                proceeds_cad=proceeds,
                acb_cad=acb,
                gain_cad=ZERO if loss_denied else gain,
                kind="deemed",
                loss_denied=loss_denied,
            )
        )
        self._flag(
            FlagCode.REGISTERED_TRANSFER,
            f"{_qty(out.quantity)} {out.asset} moved from taxable {out.account.key} to registered "
            f"{in_.account.key} on {out.date}. CRA treats this as a sale at fair market value, and a loss "
            "is denied. "
            + ("Check the value used." if proceeds is not None else "Give the value per unit as the price."),
            [out, in_],
        )

    def _registered_to_taxable(self, out: LedgerEvent, in_: LedgerEvent) -> None:
        assert in_.asset and in_.quantity and out.account and in_.account
        acb = self._fair_value_cad(out, in_, in_.quantity)
        self._pool(in_.asset).add(in_.quantity, acb, ZERO, in_.date)
        self._flag(
            FlagCode.REGISTERED_TRANSFER,
            f"{_qty(in_.quantity)} {in_.asset} moved from registered {out.account.key} to taxable "
            f"{in_.account.key} on {in_.date}. Their ACB is the fair market value on that day. "
            + ("Check the value used." if acb is not None else "Give the value per unit as the price."),
            [out, in_],
        )

    def _split(self, e: LedgerEvent) -> None:
        assert e.asset is not None and e.quantity is not None
        for (_, asset), bucket in self.holdings.items():
            if asset == e.asset and not bucket.empty:
                bucket.quantity *= e.quantity
        pool = self.pools.get(e.asset)
        if pool is not None and not pool.empty:
            pool.quantity *= e.quantity
        self._record_held(e.asset, e.date)

    def _cash(self, e: LedgerEvent) -> None:
        if e.type == EventType.DIV:
            assert e.account is not None and e.amount is not None
            rate = self._rate(e)
            self.dividends.append(
                DividendIncome(
                    event_id=e.id,
                    date=e.date,
                    account=e.account,
                    asset=e.asset,
                    currency=e.currency,
                    amount=e.amount,
                    amount_cad=e.amount * rate if rate is not None else None,
                )
            )
        # FEE, DEPOSIT and WITHDRAW move cash, not units or cost.

    # -- checks after the pass ---------------------------------------------------

    def _held_on(self, asset: str, on: date) -> Decimal:
        held = ZERO
        for day, total in self._held_after.get(asset, []):
            if day > on:
                break
            held = total
        return held

    def _check_superficial_losses(self) -> None:
        buys: dict[str, list[LedgerEvent]] = defaultdict(list)
        for e in self.events:
            if e.type == EventType.BUY and e.asset:
                buys[e.asset].append(e)
        window = timedelta(days=SUPERFICIAL_LOSS_WINDOW_DAYS)
        for r in self.tax_realized:
            if r.kind != "sale" or r.gain_cad is None or r.gain_cad >= 0:
                continue
            nearby = [b for b in buys[r.asset] if r.date - window <= b.date <= r.date + window]
            if nearby and self._held_on(r.asset, r.date + window) > QUANTITY_EPSILON:
                sale = next(e for e in self.events if e.id == r.event_id)
                self._flag(
                    FlagCode.POSSIBLE_SUPERFICIAL_LOSS,
                    f"The loss on {_qty(r.quantity)} {r.asset} sold on {r.date} may be superficial: it was also "
                    f"bought within {SUPERFICIAL_LOSS_WINDOW_DAYS} days and was still held "
                    f"{SUPERFICIAL_LOSS_WINDOW_DAYS} days after the sale. If so, CRA denies the loss and adds it "
                    "to the cost of the units bought.",
                    [sale, *nearby],
                )

    # -- run -------------------------------------------------------------------------

    def replay(self) -> dict[str, list[tuple[date, Decimal]]]:
        for _, apply in self._plan():
            apply()
        return dict(self._held_after)

    def run(self) -> LedgerResult:
        self.replay()
        self._check_superficial_losses()
        positions = tuple(
            Position(
                account=self.accounts[account_key],
                asset=asset,
                currency=bucket.currency,
                quantity=bucket.quantity,
                cost=bucket.cost,
                cost_cad=bucket.cost_cad,
                first_acquired=bucket.first_acquired,
            )
            for (account_key, asset), bucket in sorted(self.holdings.items())
            if not bucket.empty
        )
        pools = tuple(
            Pool(asset=asset, quantity=pool.quantity, acb_cad=pool.cost)
            for asset, pool in sorted(self.pools.items())
            if not pool.empty
        )
        return LedgerResult(
            positions=positions,
            realized=tuple(self.realized),
            pools=pools,
            tax_realized=tuple(self.tax_realized),
            dividends=tuple(self.dividends),
            flags=tuple(self.flags),
        )


def quantity_history(events: Iterable[LedgerEvent]) -> dict[str, list[tuple[date, Decimal]]]:
    """End-of-day quantities from the same replay as positions, without running tax checks."""
    with localcontext() as ctx:
        ctx.prec = 34
        return _Engine(list(events)).replay()


def compute(events: Iterable[LedgerEvent]) -> LedgerResult:
    """Derive positions, average cost, the CAD ACB pools, realized gains and flags from ledger events."""
    with localcontext() as ctx:
        ctx.prec = 34
        return _Engine(list(events)).run()


__all__ = [
    "Account",
    "AccountRealization",
    "DividendIncome",
    "EventType",
    "Flag",
    "FlagCode",
    "LedgerEvent",
    "LedgerResult",
    "Pool",
    "Position",
    "TaxRealization",
    "compute",
    "quantity_history",
]
