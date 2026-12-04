# Undervisited Radar

A forecaster that reads a snapshot of Roblox game records and ranks the small games most likely to pass 100,000 visits within 30 days. Built for a make.fun bounty.

[Bounty page](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

[![Bounty](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![Rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/dankurniaone/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![Reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/dankurniaone/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

## How it works

Each game needs about 75,000 to 99,000 more visits in 30 days to break out, so the program projects each game's next month from its own history and ranks by projected gain against the gain it still needs.

- **Growth rate:** a log-linear slope over the 14 daily counts, with days above 2.5x the median dropped first so one spike cannot fake a trend. The first week's slope is mixed in, since steady growth from the start outlasts a late surge.
- **Current level:** the median of the last 7 days, moved to today by the slope. Medians ignore spikes.
- **Staying power:** favorites share and session length stretch the growth duration. A game players favorite and sit in keeps growing longer.
- **New launches** (4 or fewer days of history) get a flat prior growth rate and are judged on quality instead of a slope they do not have yet.
- **Old games** (over 40 days since release) lose duration: a long run behind them means less runway ahead.
- **The week itself:** when the median growth slope across the snapshot sits below -0.010, the week is one where nothing breaks out, and the program answers with an empty list, the only answer that scores there. Otherwise it guesses how many breakouts the week holds from that same median and lists about that many of its best projections.

The method was tuned on the kit's 12 public practice snapshots and held up when each snapshot was left out in turn: 9 of 12 pass the 0.4 bar, all three quiet weeks with nothing breaking out score a full 1.0, and the viral weeks land between 0.52 and 0.74.

## Run it

```sh
python3 main.py <snapshot.in> <answer.out>
```

Standard library only, deterministic, no network. On the grading sandbox it reads `/input/<id>.in` and writes `/output/<id>.out` with no arguments.
