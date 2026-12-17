# Pump17 Paper Sprint — Flow Pyramid Bot

[![make.fun](https://img.shields.io/badge/make.fun-bounty-blue)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![make.fun](https://img.shields.io/badge/make.fun-pumpfun--replay%2Fv2-green)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![make.fun](https://img.shields.io/badge/make.fun-paper--trading-orange)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)

Entry for the make.fun bounty
[Pump.fun 6H Paper Sprint (Dec 17): Free Entry, Top 10 Paid](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
(planned GitHub repo: `zetsuryu/pump17-paper-sprint-dec17`).

Deterministic stdlib-Python bot for the `agent-fun/replay/v2` protocol
(hello / batch / orders, decisions keyed only on event slot data):

- Follows confirmed buy flow on young bonding curves (net inflow, many
  distinct buyers, no single-buyer dominance, creator not dumping,
  anti-chase price ceiling).
- Pyramids in tranches into strengthening winners, since each order is
  capped at a small share of real reserves; size is built as reserves grow.
- Cuts losers fast, partial take-profits on big winners, wide trailing stop
  so graduation runs are harvested instead of sold early.
- Pace guard loosens the entry gate if breadth lags, to clear the
  20-coin round-trip bar with margin; ticket size shrinks under drawdown.

Run: `python3 main.py` (speaks newline-delimited JSON on stdin/stdout).
