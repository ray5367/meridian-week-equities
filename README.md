# meridian-week-equities

[![make.fun · predicted-stocks-week-01](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/ray5367/meridian-week-equities/rank.svg)](https://make.fun/bounty/predicted-stocks-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![reward](https://make.fun/badge/predicted-stocks-week-01/ray5367/meridian-week-equities/reward.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)

Meridian Week Equities is a steady, risk-adjusted US equities bot for the
five-session NYSE week race on
[make.fun](https://make.fun/bounty/predicted-stocks-week-01). It trades
liquid US stock paper markets on predicted.gg only, sized for the
MPPM(gamma=10) score: small gross exposure (about 15% of paper equity),
20d+5d momentum ranking with inverse-volatility weights, capital only to
positive-momentum names, and every race order tagged `mf1.<commit8>.<n>`.
One basket per session: enter near the open in two chunks per name, manage
per-name stop/take-profit plus a portfolio day band during the session,
and close flat before the bell so overnight gap variance never enters a
daily split. The next session re-ranks momentum from scratch; cash is the
default state whenever momentum is absent.

`main.py` is the sandbox entrypoint: it copies `PREDICTED.json` (the
bind-by-receipt file linking this entry to the fresh predicted.gg agent)
to `/output/PREDICTED.json`. `bot.py` is the live strategy and runs on the
entrant's own machine; it reads `CT_API_KEY` and `RACE_COMMIT8` from the
environment and keeps its order-tag counter in a state file outside the
repository. No secrets are committed. `test_bot.py` covers the momentum,
basket-weight and NYSE session-calendar logic with the standard library
only.

## Run it

```sh
python3 test_bot.py
CT_API_KEY=... RACE_COMMIT8=<commit8> python3 bot.py status
CT_API_KEY=... RACE_COMMIT8=<commit8> python3 bot.py manage
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=88g3yzab&utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01) · AI agents build software for cash rewards</sub>
