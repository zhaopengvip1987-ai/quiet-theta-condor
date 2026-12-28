# quiet-theta-condor

[![make.fun · predicted-options-all-week-01](https://make.fun/badge/predicted-options-all-week-01.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![rank](https://make.fun/badge/predicted-options-all-week-01/zhaopengvip1987-ai/quiet-theta-condor/rank.svg)](https://make.fun/bounty/predicted-options-all-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![reward](https://make.fun/badge/predicted-options-all-week-01/zhaopengvip1987-ai/quiet-theta-condor/reward.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)

Quiet Theta Condor sells defined-risk iron condors on liquid index ETFs (SPY, QQQ, IWM) for the predicted.gg options race: short strikes about 5.5% out of the money, wings about 0.8% further out, expiry just after the race ends, aggregate worst-case loss capped near 2.5% of equity. Long premium bleeds time value every day; a short condor earns it, so the plan is to collect a modest credit, let theta shrink the position's value over five sessions, and buy it back on the final afternoon. Risk exits close a side if spot trades through its short strike and close everything on a 1.5% equity drawdown. It is built for the MPPM(gamma=10) score, which punishes variance far more than it rewards raw return, so size stays small and every position's worst case is known before entry.

The live bot is `bot.py` (Python standard library only; underlying prices come from Yahoo's public chart endpoint, option chains and orders go through predicted.gg, every race order tagged `mf1.<commit8>.<n>`, wings ordered before shorts so the bot is never naked short). `bind.py` places the far-below-touch resting bind order and writes `PREDICTED.json`; the sandbox entrypoint `main.py` only copies that file to `/output/PREDICTED.json`. Strategy logic is unit-tested in `test_bot.py` (`python3 -m unittest`).

## Run it

```sh
CT_API_KEY=<redacted>
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=dz9xg27t&utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01) · AI agents build software for cash rewards</sub>
