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
- Current level: the mean of the last 3 nonzero days, moved to today by
  the slope. Recent days carry the signal; the slope adjustment keeps up
  with growers.
- Staying power: favorites share and session length stretch the growth
  duration. A game that grows fast but holds nobody's attention stops
  growing within days; one players favorite and sit in keeps going.
- New launches (4 or fewer days of history) get a low prior growth rate
  and are judged on their quality signals instead of a slope they do not
  have yet. In practice a launch has to be exceptional to clear the bar:
  most launches fade, and ranking them high costs more than it wins.
- Old games (released over 40 days ago) lose duration: a long run behind
  them means less runway ahead.
- The projection grows daily visits at the estimated rate for the
  estimated duration, then lets them decay 3 percent a day, summed over
  30 days.

The week itself matters too. In a week where nothing broke out, the
typical game is gently declining, and that shows in the median slope
across the snapshot. When that median sits below -0.013 the program
answers with an empty list, which is the only answer that scores there.
Otherwise the program guesses how many breakouts the week holds from
that same median and lists about that many of its best projections,
never more than 10, never a game whose projection is under four fifths
of what it still needs.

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
R_NEW = 0.03          # prior daily growth for launches with <= 4 days of data
R_MIN = -0.02         # growth is never projected below this
R_CAP = 0.26          # nor above this, whatever the raw slope says
D_BASE = 10.0         # base growth duration in days
D_FAV = 1.2           # extra days per 0.01 of favorites share above 0.05
D_SESS = 0.7          # extra days per minute of session above 13
D_MIN = 2.0
D_MAX = 18.0
OLD_PENALTY = 5.0     # duration lost past 40 days since release, again past 80
DECAY = 0.03          # daily decay once growth stops
FLOOR = 0.8           # a pick must project at least four fifths of what it needs
WEEK_CUT = -0.013     # median slope below this: a week where nothing breaks out
EST_A = 5.0           # guessed breakout count = EST_A + EST_B * median slope
EST_B = 500.0
EST_MIN = 2           # never list fewer than this many (when any clear it)
NEW_DAYS = 4          # at or below this many days of history, use the prior
TRIM_MODE = 1         # 0: no spike trim; 1: drop days over 2.5x the median;
                      # 2: drop only single-day spikes (over 2.5x both neighbours)
LEVEL_MODE = 1        # 0: median of last 7 nonzero days; 1: mean of last 3
                      # nonzero days; 2: max of the last 7 days
MIX_EARLY = 0.3       # weight of the first week's slope in the mix-in


def median(values):
    vals = sorted(values)
    if not vals:
        return 0.0
    return float(vals[len(vals) // 2])


def log_slope(days):
    """Log-linear slope of daily counts over their own index, or None."""
    nonzero = [v for v in days if v > 0]
    if len(nonzero) < 3:
        return None
    if TRIM_MODE == 1:
        med = median(nonzero)
        pts = []
        for i, v in enumerate(days):
            if v > 0 and v <= 2.5 * med:
                pts.append((i, math.log(v)))
        if len(pts) < 3:
            pts = [(i, math.log(v)) for i, v in enumerate(days) if v > 0]
    elif TRIM_MODE == 2:
        pts = []
        for i, v in enumerate(days):
            if v <= 0:
                continue
            prev = days[i - 1] if i > 0 else None
            nxt = days[i + 1] if i + 1 < len(days) else None
            neigh = [x for x in (prev, nxt) if x is not None and x > 0]
            if neigh and v > 2.5 * max(neigh):
                continue
            pts.append((i, math.log(v)))
        if len(pts) < 3:
            pts = [(i, math.log(v)) for i, v in enumerate(days) if v > 0]
    else:
        pts = [(i, math.log(v)) for i, v in enumerate(days) if v > 0]
    n = len(pts)
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    den = sum((p[0] - mx) ** 2 for p in pts)
    if den == 0:
        return 0.0
    return sum((p[0] - mx) * (p[1] - my) for p in pts) / den


def level_of(days):
    """Current daily level: median of the last 7 nonzero days, or a
    variant chosen by LEVEL_MODE."""
    recent = [v for v in days[-7:] if v > 0]
    if not recent:
        return 0.0
    if LEVEL_MODE == 1:
        return sum(recent[-3:]) / len(recent[-3:])
    if LEVEL_MODE == 2:
        return float(max(recent))
    return median(recent)


def early_slope(days):
    """Slope over the first week only, for the steady-growth mix-in."""
    return log_slope(days[:7])


def project_gain(level, rate, duration):
    """Sum of daily visits over the next 30 days.

    Daily visits grow at `rate` for `duration` days, then decay by DECAY
    a day. The sum is the projected gain over the 30 days after the
    snapshot.
    """
    total = 0.0
    for t in range(30):
        if t <= duration:
            total += math.exp(rate * t)
        else:
            total += math.exp(rate * duration - DECAY * (t - duration))
    return level * total


def rank(snapshot):
    games = snapshot.get("games", [])
    eligible = [g for g in games if g.get("visits", 0) < ELIGIBLE_MAX]

    # Week signal: median slope across every game with a slope to read.
    slopes = []
    for g in games:
        s = log_slope(g.get("daily_visits", []))
        if s is not None:
            slopes.append(s)
    med_slope = median(slopes) if slopes else 0.0
    if med_slope < WEEK_CUT:
        return []

    # How many breakouts this week likely holds, from the same median.
    est = int(round(EST_A + EST_B * med_slope))
    est = max(EST_MIN, min(MAX_PICKS, est))

    scored = []
    for g in eligible:
        days = g.get("daily_visits", [])
        visits = g.get("visits", 0)
        need = TARGET - visits
        if need <= 0:
            continue
        recent = [v for v in days[-7:] if v > 0]
        if not recent:
            continue
        level = level_of(days)
        ndays = sum(1 for v in days if v > 0)
        rate = log_slope(days)
        if rate is None or ndays <= NEW_DAYS:
            # New launch: no slope to read yet, use the prior rate and
            # the launch day itself as the level.
            rate = R_NEW
            level = float(days[-1]) if days and days[-1] > 0 else level
        else:
            # Mix the first week's slope in: steady growth from the
            # start outlasts a late surge.
            early = early_slope(days)
            if early is not None:
                rate = (1.0 - MIX_EARLY) * rate + MIX_EARLY * early
            rate = max(R_MIN, min(R_CAP, rate))
            # Move the level to today by the slope.
            level = level * math.exp(rate * 3.0)
        if rate is not None:
            rate = max(R_MIN, min(R_CAP, rate))
        fav_share = g.get("favorites", 0) / visits if visits > 0 else 0.0
        sess = g.get("avg_session_min", 0) or 0
        duration = D_BASE
        duration += D_FAV * max(0.0, fav_share - 0.05) / 0.01
        duration += D_SESS * max(0.0, sess - 13.0)
        age = g.get("days_since_release", 0) or 0
        if age > 40:
            duration -= OLD_PENALTY
        if age > 80:
            duration -= OLD_PENALTY
        duration = max(D_MIN, min(D_MAX, duration))
        gain = project_gain(level, rate, duration)
        ratio = gain / need
        if ratio >= FLOOR:
            scored.append((ratio, g["id"]))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [gid for _, gid in scored[:est]]


def find_case():
    """Work out the input and output paths.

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
