#!/usr/bin/env python3
"""Pump.fun 6H paper sprint bot (agent-fun/replay/v2).

Protocol: read hello, then batch messages (each with a slot, events, marks,
fills and the account), answer every batch with one reply line holding up to
caps.max_orders_per_batch orders, stop on done. Deterministic: decisions use
only event slot/timestamp data, never the clock, randomness or the network.

Strategy: scalp confirmed momentum bursts. Enter only when buy flow over a
300-slot window strongly dominates sell flow with many distinct buyers, the
price sits near its peak and is rising over the last 40 slots without going
vertical, and the curve already holds meaningful real reserves. Take profit
at +35%, stop at -10%, and drop flat positions quickly so the five position
slots keep cycling into fresh bursts. Pyramiding and wide trailing were
tested and rejected: adds filled near local tops and gave the gains back.
A pace guard loosens every entry gate over time so the 20-coin round-trip
bar is cleared with margin even in a quiet final window.
"""

import json
import sys
from collections import deque

SOL = 1_000_000_000

# --- tunables -------------------------------------------------------------
WINDOW_SLOTS = 300          # flow window (~6 min of slots)
MIN_REAL = 8 * SOL        # curve must already hold some real SOL
MAX_REAL_ENTRY = 72 * SOL   # past this the remaining upside is thin
MAX_AGE_SLOTS = 999999       # no age ceiling: sustained curves qualify
MIN_BUY_FLOW = 2.2 * SOL    # buy SOL inside the window
MIN_FLOW_RATIO = 2.2        # buy_sol / sell_sol inside the window
MIN_BUYERS = 8              # distinct buyers inside the window
MAX_PRICE_MULT = 99.0        # no first-price ceiling; peak proximity gates
FIRST_TICKET = 0.25 * SOL   # entry ticket ceiling (cap may bind lower)
ADD_TICKET = 0.60 * SOL     # pyramid tranche ceiling (disabled below)
MAX_COIN_COST = 6.0 * SOL   # total cost ceiling per coin
ADD_GAP_SLOTS = 40         # minimum slots between tranches on one coin
ADD_MIN_RATIO = 99.0        # pyramiding disabled: adds filled at local tops
STOP_RATIO = 0.90           # hard stop vs cost
TRAIL_ARM = 99.0            # trailing disabled: fixed TP tested better
TRAIL_KEEP = 0.74           # exit when value falls to this share of peak
TP1_RATIO, TP1_FRAC = 1.35, 1.0
TP2_RATIO, TP2_FRAC = 99.0, 0.35
STALE_SLOTS = 400          # give up on a flat position after this long
TARGET_COINS = 34           # breadth target for the pace guard
SLIPPAGE_BPS = 2500


def as_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class Coin:
    __slots__ = ("mint", "created_slot", "first_price", "price", "real",
                 "complete", "creator", "creator_sold", "flow", "last_slot",
                 "peak_price", "trades", "price_hist")

    def __init__(self, mint, slot):
        self.mint = mint
        self.created_slot = slot
        self.first_price = 0.0
        self.price = 0.0
        self.real = 0
        self.complete = False
        self.creator = None
        self.creator_sold = False
        self.flow = deque()      # (slot, signed_sol, user, is_buy)
        self.last_slot = slot
        self.peak_price = 0.0
        self.trades = 0
        self.price_hist = deque()  # (slot, price) on trades, for trend checks

    def set_reserves(self, vsol, vtok, real):
        if vsol > 0 and vtok > 0:
            self.price = vsol / vtok
            if self.first_price <= 0:
                self.first_price = self.price
            if self.price > self.peak_price:
                self.peak_price = self.price
        if real >= 0:
            self.real = real

    def flow_stats(self, slot):
        buy = sell = 0
        buyers = set()
        biggest = 0
        per_user = {}
        while self.flow and self.flow[0][0] < slot - WINDOW_SLOTS:
            self.flow.popleft()
        for _, amount, user, is_buy in self.flow:
            if is_buy:
                buy += amount
                buyers.add(user)
                per_user[user] = per_user.get(user, 0) + amount
                if per_user[user] > biggest:
                    biggest = per_user[user]
            else:
                sell += amount
        return buy, sell, len(buyers), (biggest / buy if buy else 1.0)


class Position:
    __slots__ = ("entry_slot", "peak_ratio", "tranches", "last_buy_slot",
                 "tp1_done", "tp2_done", "spent")

    def __init__(self, slot):
        self.entry_slot = slot
        self.peak_ratio = 1.0
        self.tranches = 0
        self.last_buy_slot = -10 ** 9
        self.tp1_done = False
        self.tp2_done = False
        self.spent = 0


class Bot:
    def __init__(self, hello):
        caps = hello.get("caps") or {}
        self.max_open = as_int(caps.get("max_open_positions"), 5) or 5
        self.max_orders = as_int(caps.get("max_orders_per_batch"), 16) or 16
        self.cap_bps = as_int(caps.get("max_order_bps_of_real_reserve"), 100)
        fees = hello.get("fees") or {}
        self.tx_fee = as_int(fees.get("base_fee_lamports"), 5000) + \
            as_int(fees.get("priority_fee_lamports"), 100000)
        self.cash = as_int((hello.get("capital") or {}).get("lamports"), 10 * SOL)
        self.coins = {}
        self.holdings = {}       # mint -> (tokens, cost_lamports)
        self.positions = {}      # mint -> Position (our bookkeeping)
        self.pending = {}        # client_id -> (side, mint, amount)
        self.bought = set()      # distinct mints ever bought (breadth)
        self.last_sell_try = {}  # mint -> slot, throttles rejected-exit retries
        self.exited = {}         # mint -> slot of last full exit
        self.first_slot = None
        self.seq_orders = 0
        self.peak_equity = float(self.cash)

    # -- state updates ------------------------------------------------------
    def coin(self, mint, slot):
        c = self.coins.get(mint)
        if c is None:
            c = Coin(mint, slot)
            self.coins[mint] = c
        return c

    def apply_batch(self, batch):
        slot = as_int(batch.get("slot"))
        if self.first_slot is None:
            self.first_slot = slot
        for fill in batch.get("fills") or []:
            if isinstance(fill, dict):
                self.pending.pop(fill.get("client_id"), None)
        account = batch.get("account") or {}
        if "cash_lamports" in account:
            self.cash = as_int(account.get("cash_lamports"), self.cash)
        self.holdings = {}
        for p in account.get("positions") or []:
            if not isinstance(p, dict):
                continue
            tokens = as_int(p.get("token_amount"))
            if tokens > 0 and isinstance(p.get("mint"), str):
                self.holdings[p["mint"]] = (tokens, as_int(p.get("cost_lamports")))
        for mint in list(self.positions):
            if mint not in self.holdings and not self._pending_buy(mint):
                del self.positions[mint]
                self.exited[mint] = slot
        for mark in batch.get("marks") or []:
            if not isinstance(mark, dict) or not isinstance(mark.get("mint"), str):
                continue
            c = self.coin(mark["mint"], slot)
            c.set_reserves(as_int(mark.get("virtual_sol_reserves") or
                                  mark.get("virtual_quote_reserves")),
                           as_int(mark.get("virtual_token_reserves")),
                           as_int(mark.get("real_sol_reserves") or
                                  mark.get("real_quote_reserves"), -1))
        touched = []
        for e in batch.get("events") or []:
            if not isinstance(e, dict) or not isinstance(e.get("mint"), str):
                continue
            kind = e.get("event")
            eslot = as_int(e.get("slot"), slot)
            c = self.coin(e["mint"], eslot)
            c.last_slot = eslot
            if kind == "CreateEvent":
                c.created_slot = eslot
                c.creator = e.get("creator") or e.get("user")
                c.set_reserves(as_int(e.get("virtual_sol_reserves") or
                                      e.get("virtual_quote_reserves")),
                               as_int(e.get("virtual_token_reserves")), 0)
            elif kind == "TradeEvent":
                c.trades += 1
                if c.creator is None:
                    c.creator = e.get("creator")
                c.set_reserves(as_int(e.get("virtual_sol_reserves") or
                                      e.get("virtual_quote_reserves")),
                               as_int(e.get("virtual_token_reserves")),
                               as_int(e.get("real_sol_reserves") or
                                      e.get("real_quote_reserves"), -1))
                if c.price > 0:
                    c.price_hist.append((eslot, c.price))
                    while c.price_hist and c.price_hist[0][0] < eslot - 1200:
                        c.price_hist.popleft()
                amount = as_int(e.get("sol_amount"))
                is_buy = bool(e.get("is_buy"))
                user = e.get("user") or ""
                c.flow.append((eslot, amount, user, is_buy))
                if not is_buy and c.creator and user == c.creator:
                    c.creator_sold = True
                touched.append(c)
            elif kind == "CompleteEvent":
                c.complete = True
        return slot, touched

    def _pending_buy(self, mint):
        return any(side == "buy" and m == mint
                   for side, m, _ in self.pending.values())

    def _pending_sell(self, mint):
        return any(side == "sell" and m == mint
                   for side, m, _ in self.pending.values())

    def free_cash(self):
        free = self.cash
        for side, _, amount in self.pending.values():
            free -= self.tx_fee
            if side == "buy":
                free -= amount
        return free

    def order_cap(self, coin):
        if coin.complete or coin.real <= 0:
            return 0
        return coin.real * self.cap_bps // 10000

    def equity(self):
        total = float(self.cash)
        for mint, (tokens, _cost) in self.holdings.items():
            c = self.coins.get(mint)
            if c is not None and c.price > 0:
                total += tokens * c.price
        return total

    # -- decisions ------------------------------------------------------------
    def decide(self, batch):
        slot, touched = self.apply_batch(batch)
        orders = []
        equity = self.equity()
        if equity > self.peak_equity:
            self.peak_equity = equity
        drawdown = 1.0 - equity / self.peak_equity if self.peak_equity else 0.0
        size_scale = 0.55 if drawdown > 0.18 else (0.8 if drawdown > 0.10 else 1.0)

        # Exits and partial take-profits first: they free position slots.
        for mint in sorted(self.holdings):
            if len(orders) >= self.max_orders:
                break
            if self._pending_sell(mint):
                continue
            if slot - self.last_sell_try.get(mint, -10 ** 9) < 45:
                continue
            tokens, cost = self.holdings[mint]
            c = self.coins.get(mint)
            pos = self.positions.get(mint)
            if c is None or c.price <= 0 or cost <= 0 or pos is None:
                continue
            ratio = tokens * c.price / cost
            if ratio > pos.peak_ratio:
                pos.peak_ratio = ratio
            buy, sell, _buyers, _conc = c.flow_stats(slot)
            sell_frac = 0.0
            if c.complete:
                continue  # harness closes completed curves itself
            if ratio <= STOP_RATIO:
                sell_frac = 1.0
            elif pos.peak_ratio >= TRAIL_ARM and ratio <= pos.peak_ratio * TRAIL_KEEP:
                sell_frac = 1.0
            elif sell > buy * 99 and ratio < 1.35:
                sell_frac = 1.0
            elif slot - pos.entry_slot > STALE_SLOTS and ratio < 1.03:
                sell_frac = 1.0
            elif ratio >= TP2_RATIO and not pos.tp2_done:
                sell_frac, pos.tp2_done = TP2_FRAC, True
            elif ratio >= TP1_RATIO and not pos.tp1_done:
                sell_frac, pos.tp1_done = TP1_FRAC, True
            if sell_frac > 0:
                amount = tokens if sell_frac >= 1.0 else int(tokens * sell_frac)
                # Chunk big exits: dumping a large share of the curve at once
                # breaches the slippage guard and the order is rejected, so
                # cap one sell near 3% of real reserves and retry next gap.
                chunk_value = max(0.18 * SOL, 0.03 * c.real)
                if amount * c.price > chunk_value:
                    amount = int(chunk_value / c.price)
                if amount > 0:
                    orders.append(self._order("sell", mint, amount))
                    self.last_sell_try[mint] = slot

        # Pyramiding into strengthening winners.
        for mint in sorted(self.holdings):
            if len(orders) >= self.max_orders:
                break
            if self._pending_buy(mint) or self._pending_sell(mint):
                continue
            tokens, cost = self.holdings[mint]
            c = self.coins.get(mint)
            pos = self.positions.get(mint)
            if c is None or c.price <= 0 or cost <= 0 or pos is None or c.complete:
                continue
            ratio = tokens * c.price / cost
            if ratio < ADD_MIN_RATIO or slot - pos.last_buy_slot < ADD_GAP_SLOTS:
                continue
            if pos.spent >= MAX_COIN_COST:
                continue
            buy, sell, buyers, _conc = c.flow_stats(slot)
            if buy < 0.5 * SOL or buy < sell * 1.15:
                continue
            amount = int(min(self.order_cap(c) * 0.97, ADD_TICKET * size_scale,
                             MAX_COIN_COST - pos.spent,
                             self.free_cash() - self.tx_fee))
            if amount >= 0.02 * SOL:
                orders.append(self._order("buy", mint, amount))
                pos.last_buy_slot = slot
                pos.spent += amount
                pos.tranches += 1

        # Fresh entries, best flow first.
        open_count = len(set(self.holdings) |
                         {m for s, m, _ in self.pending.values() if s == "buy"})
        elapsed = slot - (self.first_slot or slot)
        pace = self._pace(elapsed)
        if open_count < self.max_open and len(orders) < self.max_orders:
            candidates = []
            seen = set()
            for c in touched:
                if c.mint in seen or c.mint in self.holdings:
                    continue
                seen.add(c.mint)
                score = self._entry_score(c, slot, pace)
                if score is not None:
                    candidates.append((score, c))
            candidates.sort(key=lambda item: (-item[0], item[1].mint))
            for _score, c in candidates:
                if open_count >= self.max_open or len(orders) >= self.max_orders:
                    break
                amount = int(min(self.order_cap(c) * 0.97,
                                 FIRST_TICKET * size_scale,
                                 self.free_cash() - self.tx_fee))
                if amount < 0.02 * SOL:
                    continue
                orders.append(self._order("buy", c.mint, amount))
                pos = self.positions.get(c.mint) or Position(slot)
                pos.entry_slot = slot
                pos.last_buy_slot = slot
                pos.spent += amount
                pos.tranches += 1
                pos.peak_ratio = max(pos.peak_ratio, 1.0)
                self.positions[c.mint] = pos
                self.bought.add(c.mint)
                open_count += 1
        return orders[:self.max_orders]

    def _pace(self, elapsed_slots):
        """0 = strict gate, larger = looser, driven by breadth vs elapsed."""
        if len(self.bought) >= TARGET_COINS:
            return 0.0
        expected = TARGET_COINS * min(1.0, elapsed_slots / 54000.0)
        behind = expected - len(self.bought)
        if behind <= 2:
            return 0.0
        return min(1.0, behind / 14.0)

    def _entry_score(self, c, slot, pace):
        if c.complete or c.creator_sold or c.price <= 0:
            return None
        if c.real < MIN_REAL * (1.0 - 0.45 * pace):
            return None
        if c.real > MAX_REAL_ENTRY:
            return None
        if slot - c.created_slot > MAX_AGE_SLOTS:
            return None
        if c.trades < 30:
            return None  # core entries need sustained activity, not a bundle
        if c.first_price > 0 and c.price / c.first_price > \
                MAX_PRICE_MULT * (1.0 + 0.8 * pace):
            return None
        if c.peak_price > 0 and c.price < (0.92 - 0.10 * pace) * c.peak_price:
            return None  # already rolling over from its high
        if slot - self.exited.get(c.mint, -10 ** 9) < 999999:
            return None
        # Trend confirmation: price must be rising over the last ~100 slots
        # but not vertical (a vertical print is usually the local top).
        past = None
        for hslot, hprice in c.price_hist:
            if hslot <= slot - 40:
                past = hprice
            else:
                break
        if past is None or past <= 0:
            return None
        trend = c.price / past
        if trend < 1.08 - 0.06 * pace or trend > 1.70:
            return None
        buy, sell, buyers, concentration = c.flow_stats(slot)
        if buy < MIN_BUY_FLOW * (1.0 - 0.5 * pace):
            return None
        if buy < sell * MIN_FLOW_RATIO * (1.0 - 0.35 * pace):
            return None
        if buyers < max(3, int(MIN_BUYERS * (1.0 - 0.4 * pace))):
            return None
        if concentration > 0.50:
            return None
        if self.order_cap(c) < 0.02 * SOL:
            return None
        # Prefer strong net inflow, many buyers, earlier curves.
        net = (buy - sell) / SOL
        score = net + 0.35 * buyers - 0.04 * (c.real / SOL)
        return score if score >= 6 - 4 * pace else None

    def _order(self, side, mint, amount):
        self.seq_orders += 1
        client_id = "o%d" % self.seq_orders
        self.pending[client_id] = (side, mint, int(amount))
        key = "quote_lamports" if side == "buy" else "token_amount"
        return {"side": side, "client_id": client_id, "mint": mint,
                key: str(int(amount)), "max_slippage_bps": SLIPPAGE_BPS}


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            if bot is None:
                bot = Bot({})
            try:
                orders = bot.decide(msg)
            except Exception:
                orders = []
            reply = {"type": "reply", "seq": as_int(msg.get("seq")),
                      "orders": orders}
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
