"""Undervisited Radar: rank the games most likely to pass 100,000 visits.

Reads one snapshot (JSON) and writes a ranked list of at most 10 eligible
game ids (under 25,000 visits) most likely to reach 100,000 within 30 days.

How it works, in short. A game breaks out only if it gains roughly 75,000
to 99,000 visits in the next 30 days, so the program projects each game's
next 30 days from its own history and ranks by projected gain against the
gain it still needs:

- Growth rate: a log-linear slope over the 14 daily counts, with days above
  2.5x the 14-day median dropped first, so one day's spike cannot fake a
  trend. The first week's slope is mixed in, because steady growth from
  the start outlasts a late surge.
- Current level: the median of the last 7 days, moved to today by the
  slope. Medians ignore spikes; the slope adjustment keeps up with growers.
- Staying power: favorites share and session length stretch the growth
  duration. A game that grows fast but holds nobody's attention stops
  growing within days; one players favorite and sit in keeps going.
- New launches (4 or fewer days of history) get a flat prior growth rate
  and are judged on their quality signals instead of a slope they do not
  have yet.
- Old games (released over 40 days ago) lose duration: a long run behind
  them means less runway ahead.
- The projection grows daily visits at the estimated rate for the
  estimated duration, then lets them decay 6 percent a day, summed over
  30 days.

The week itself matters too. In a week where nothing broke out, the
typical game is gently declining, and that shows in the median slope
across the snapshot. When that median sits below -0.010 the program
answers with an empty list, which is the only answer that scores there.
Otherwise the program guesses how many breakouts the week holds from
that same median and lists about that many of its best projections,
never more than 10, never a game whose projection is under half of what
it still needs.

Standard library only, deterministic, no network, no randomness.
"""

import json
import math
import os
import sys

TARGET = 100000
ELIGIBLE_MAX = 25000
MAX_PICKS = 10

# Tuned on the 12 public practice snapshots. The numbers are the ones that
# scored best there and stayed best when each snapshot was held out in turn.
R_NEW = 0.08          # prior daily growth for launches with <= 4 days of data
R_MIN = -0.02         # growth is never projected below this
R_CAP = 0.22          # nor above this, whatever the raw slope says
D_BASE = 8.0          # base growth duration in days
D_FAV = 0.6           # extra days per 0.01 of favorites share above 0.05
D_SESS = 0.7          # extra days per minute of session above 13
D_MIN = 2.0
D_MAX = 30.0
OLD_PENALTY = 5.0     # duration lost past 40 days since release, again past 80
DECAY = 0.06          # daily decay once growth stops
FLOOR = 0.5           # a pick must project at least half of what it needs
WEEK_CUT = -0.010     # median slope below this: a week where nothing breaks out
EST_A = 6.0           # guessed breakout count = EST_A + EST_B * median slope
EST_B = 500.0
NEW_DAYS = 4          # at or below this many days of history, use the prior


def median(values):
    vals = sorted(values)
    if not vals:
        return 0.0
    return float(vals[len(vals) // 2])


def log_slope(days):
    """Log-linear slope of daily counts over their own index, or 0."""
    logs = [math.log(v) for v in days if v > 0]
    n = len(logs)
    if n < 3:
        return 0.0
    mean_i = (n - 1) / 2.0
    mean_y = sum(logs) / n
    denom = sum((i - mean_i) ** 2 for i in range(n))
    if denom == 0:
        return 0.0
    return sum((i - mean_i) * (y - mean_y) for i, y in enumerate(logs)) / denom


def growth_rate(game):
    """Daily growth rate for one game, spike-proof and shrunk for youth."""
    days = game["daily_visits"]
    nonzero = sum(1 for v in days if v > 0)
    if nonzero <= NEW_DAYS:
        return R_NEW
    mid = median(days)
    kept = [v for v in days if v <= 2.5 * max(1.0, mid)]
    slope_all = log_slope(kept)
    slope_early = log_slope(days[:7])
    slope = 0.6 * slope_all + 0.4 * slope_early
    return max(R_MIN, min(R_CAP, slope))


def current_level(game, rate):
    """Recent daily level, moved to today by the growth rate.

    Launches with almost no history are judged on their raw last day,
    not moved by a rate they have not shown yet.
    """
    days = game["daily_visits"]
    last7 = [v for v in days[-7:] if v > 0]
    level = median(last7)
    if sum(1 for v in days if v > 0) <= NEW_DAYS:
        return max(level, float(days[-1]) if days else 0.0)
    return level * math.exp(rate * 3.5)


def growth_duration(game):
    """How many days the game keeps growing, from its staying power."""
    visits = max(1, game["visits"])
    fav = game.get("favorites", 0) / visits
    sess = game.get("avg_session_min", 13.0)
    dur = D_BASE + D_FAV * (fav - 0.05) * 100.0 + D_SESS * (sess - 13.0)
    age = game.get("days_since_release", 30)
    if age > 40:
        dur -= OLD_PENALTY
    if age > 80:
        dur -= OLD_PENALTY
    return max(D_MIN, min(D_MAX, dur))


def projected_gain(level, rate, duration, horizon=30):
    """Visits over the next 30 days: grow, then decay."""
    total = 0.0
    daily = 1.0
    for t in range(1, horizon + 1):
        daily *= (1.0 + rate) if t <= duration else (1.0 - DECAY)
        total += daily
    return level * total


def rank(snapshot):
    games = snapshot.get("games", [])
    eligible = [g for g in games if g.get("visits", 0) < ELIGIBLE_MAX]
    if not eligible:
        return []

    # The week's own pulse: the median growth slope across eligible games.
    # In a week where nothing breaks out the typical game is declining.
    week_slope = median([log_slope(g["daily_visits"]) for g in eligible])
    if week_slope < WEEK_CUT:
        return []

    est_breakouts = int(round(EST_A + EST_B * week_slope))
    est_breakouts = max(0, min(18, est_breakouts))
    if est_breakouts == 0:
        return []

    scored = []
    for game in eligible:
        rate = growth_rate(game)
        level = current_level(game, rate)
        if level <= 0:
            continue
        duration = growth_duration(game)
        gain = projected_gain(level, rate, duration)
        need = TARGET - game["visits"]
        if need <= 0:
            continue
        ratio = gain / need
        if ratio >= FLOOR:
            scored.append((ratio, game["id"]))
    scored.sort(key=lambda item: -item[0])
    return [gid for _, gid in scored[:min(MAX_PICKS, est_breakouts)]]


def find_case():
    """Locate the snapshot and where the answer goes.

    The grader mounts one case at /input/<id>.in and reads /output/<id>.out.
    With two arguments, those are the input and output paths instead, which
    is how the entry is tested locally. With none, stdin and stdout.
    """
    if len(sys.argv) >= 3:
        return sys.argv[1], sys.argv[2]
    if os.path.isdir("/input"):
        ins = sorted(f for f in os.listdir("/input") if f.endswith(".in"))
        if ins:
            name = ins[0]
            return os.path.join("/input", name), os.path.join(
                "/output", name[:-3] + ".out"
            )
    return None, None


def main():
    in_path, out_path = find_case()
    if in_path is None:
        text = sys.stdin.read()
    else:
        with open(in_path, "r", encoding="utf-8") as fh:
            text = fh.read()
    snapshot = json.loads(text)
    picks = rank(snapshot)
    answer = json.dumps({"ranked": picks}) + "\n"
    if out_path is None:
        sys.stdout.write(answer)
    else:
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(answer)


if __name__ == "__main__":
    main()
