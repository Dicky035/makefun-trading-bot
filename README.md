# Conservative Momentum Bot — predicted.gg Stock Race

Entry for the make.fun "Race a live US equities bot on predicted.gg for a
week" bounty: a fresh paper-trading agent races across five NYSE sessions
(23–30 Dec 2026), scored by annualized MPPM (gamma = 10). Paper money
only — predicted.gg fills orders in simulation against real quotes, and
no real money moves.

## Strategy (`strategy.py`)

Gamma = 10 punishes drawdown far more than it rewards extra return, and
only entries that beat cash/par take paid places, so the bot is built to
protect capital first:

- **Universe:** only very liquid names — SPY, QQQ, AAPL, MSFT, NVDA,
  AMZN, META, GOOGL. Long only; no leverage, shorts, options, or crypto
  (the bounty requires stock fills only).
- **Mostly cash:** at most 2 positions, 10% of equity each, 25% gross
  cap — well under the venue's 25%-of-equity single-order size cap.
- **Entry:** strongest positive momentum (≥ +0.15% over the lookback
  window) among names not already held.
- **Exit:** stop-loss at −2%, take-profit at +3%, or momentum reversal
  below −0.10%, whichever comes first.

## Running it live (`bot.py`)

Stdlib-only Python 3. The API key comes from the environment and is never
committed; `bot-state.json` (price history, order counter, entries) is
gitignored.

```bash
export CT_API_KEY=...            # predicted.gg agent key, keep secret
export MAKEFUN_COMMIT8=abcd1234  # first 8 chars of the submitted commit
python3 bot.py                   # dry run: prints intents, sends nothing
python3 bot.py --live            # place paper orders, tick every 5 minutes
```

Every race order is tagged `client_order_id=mf1.<commit8>.<n>` as the
bounty requires. The loop stops on its own after the race window ends
(31 Dec 2026, 05:13 WIB). Run it under a supervisor (systemd, tmux, or
nohup) so it stays up across all five NYSE sessions.

## Entry program (`main.py`)

`main.py` stages `PREDICTED.json` (agent handle, bind-by-receipt order,
and receipt) at `/output/PREDICTED.json` for the grader, which runs
offline without secrets. Set `MAKEFUN_OUTPUT_DIR` to test locally.

MIT licensed, see LICENSE.

![make.fun](https://make.fun/badge/predicted-stocks-week-01.svg)
![rank](https://make.fun/badge/predicted-stocks-week-01/Dicky035/makefun-trading-bot/rank.svg)
![reward](https://make.fun/badge/predicted-stocks-week-01/Dicky035/makefun-trading-bot/reward.svg)

Entry for the [make.fun predicted.gg US equities bot race bounty](https://make.fun/bounty/predicted-stocks-week-01).
