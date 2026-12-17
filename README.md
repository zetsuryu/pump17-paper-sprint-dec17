# Pump17 Paper Sprint — Flow Pyramid Bot

[![make.fun](https://img.shields.io/badge/make.fun-bounty-blue)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![make.fun](https://img.shields.io/badge/make.fun-pumpfun--replay%2Fv2-green)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![make.fun](https://img.shields.io/badge/make.fun-paper--trading-orange)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)

Entry for the make.fun bounty
[Pump.fun 6H Paper Sprint (Dec 17): Free Entry, Top 10 Paid](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
(planned GitHub repo: `zetsuryu/pump17-paper-sprint-dec17`).

Deterministic stdlib-Python bot for the `agent-fun/replay/v2` protocol
(hello / batch / orders, decisions keyed only on event slot data):

- Scalps confirmed momentum bursts: buy flow dominating sell flow over a
  300-slot window, many distinct buyers, no single-buyer dominance, creator
  not dumping, price near its peak and rising over the last 40 slots
  without going vertical, on curves already holding real reserves.
- Fixed exits: take profit at +35%, stop at -10%, flat positions dropped
  quickly so the five position slots keep cycling. Chunked exits with a
  retry cooldown avoid slippage rejections on large sells.
- Pace guard loosens every entry gate if breadth lags, to clear the
  20-coin round-trip bar with margin; ticket size shrinks under drawdown.

Run: `python3 main.py` (speaks newline-delimited JSON on stdin/stdout).

[![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/zetsuryu/pump17-paper-sprint-dec17/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/zetsuryu/pump17-paper-sprint-dec17/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
