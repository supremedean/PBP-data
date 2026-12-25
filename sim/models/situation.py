"""Game situations, worked out the same way when fitting and when simulating. NumPy arrays in, small integer codes out."""
import numpy as np

# Score classes from the offense's side: down 17+, 9 to 16, 4 to 8, 1 to 3, tied, up 1 to 8, 9 to 16, 17+.
CLASSES = 8
LATE = np.array([600, 420, 300, 200, 120, 75, 40])  # fourth-quarter seconds left where behavior changes
OPENING, SECOND_Q, THIRD_Q, TWO_MIN = range(4)  # TWO_MIN starts nine codes: three time spans by three field zones
FIRST_LATE = TWO_MIN + 9
N_CONTEXT = FIRST_LATE + CLASSES * (len(LATE) + 1)


def score_class(diff):
    return np.searchsorted([-16, -8, -3, 0, 1, 9, 17], diff, side="right")


def context(qtr, clock, diff, yl):
    """clock is seconds left in the half (or in the overtime period). Overtime is treated as a close fourth quarter.

    At the end of the first half, field position decides whether a team is still trying to score, so it is part of the code.
    """
    drill = TWO_MIN + 3 * ((np.asarray(clock) <= 75) * 1 + (np.asarray(clock) <= 40)) + np.searchsorted([51, 71], yl, side="right")
    early = np.select([qtr == 1, (qtr == 2) & (clock > 120), qtr == 2], [OPENING, SECOND_Q, drill], THIRD_Q)
    late = FIRST_LATE + CLASSES * (LATE[None, :] >= np.asarray(clock)[:, None]).sum(1) + score_class(diff)
    return np.where(qtr >= 4, late, early)


def parent(ctx):
    """The broader situation a thin one borrows from."""
    ctx = np.asarray(ctx)
    late = ctx - FIRST_LATE
    return np.where(late < 0, ctx, FIRST_LATE + 5 * (late // CLASSES) + np.array([0, 1, 1, 1, 2, 3, 4, 4])[late % CLASSES])


def span(ctx):
    """Just the stretch of the game and whether the offense is hurrying."""
    ctx = np.asarray(ctx)
    return 3 * np.where(ctx < TWO_MIN, ctx, np.where(ctx < FIRST_LATE, TWO_MIN + (ctx - TWO_MIN) // 3, TWO_MIN + 3 + (ctx - FIRST_LATE) // CLASSES)) + group(ctx)


def down_distance(down, togo):
    """First down by distance, then second, third and fourth by short to very long."""
    first = np.searchsorted([5, 10, 11], togo, side="right")
    later = 4 + 6 * (np.asarray(down) - 2) + np.searchsorted([2, 3, 5, 8, 12], togo, side="right")
    return np.where(np.asarray(down) == 1, first, later)


N_DOWN_DISTANCE = 4 + 6 * 3
FIELD = np.array([3, 6, 11, 21, 36, 51, 91])  # yards to the end zone


def field(yl):
    return np.searchsorted(FIELD, yl, side="right")


N_FIELD = len(FIELD) + 1


def must_score(qtr, clock, diff):
    """What a fourth-down choice has to achieve.

    0 nothing special, 1 a field goal helps late, 2 only a touchdown will do and time is nearly gone, 3 protecting a late lead,
    4 last seconds of the first half, 5 chasing with some time left, 6 behind by a field goal or less with time nearly gone.
    """
    late = (qtr >= 5) | ((qtr == 4) & (clock <= 300))
    now = (qtr >= 5) | ((qtr == 4) & (clock <= 120))
    long_way = (qtr == 4) & (clock <= 600) & (diff <= -9)
    return np.select([now & (diff < -3) & (diff >= -8), (late & (diff < -3)) | long_way, now & (diff < 0), late & (diff <= 0), late, (qtr == 2) & (clock <= 40)], [2, 5, 6, 1, 3, 4], 0)


N_MUST = 7
FOURTH_FIELD = np.array([3, 6, 11, 21, 31, 38, 43, 51, 61, 76])
FOURTH_TOGO = np.array([2, 3, 5, 8, 13])


def fourth(qtr, clock, diff, togo, yl):
    return must_score(qtr, clock, diff) * 66 + np.searchsorted(FOURTH_FIELD, yl, side="right") * 6 + np.searchsorted(FOURTH_TOGO, togo, side="right")


def quick_kick(qtr, clock, diff, yl):
    """Field goals before fourth down as time runs out. 0 means not a kicking spot."""
    last = np.searchsorted([6, 11, 21, 41], clock)  # five seconds or less, ten, twenty, forty
    spot = np.searchsorted([21, 36, 46], yl, side="right")
    useful = np.select([qtr == 2, (qtr >= 4) & (diff <= 0) & (diff >= -3)], [0, 1], -1)
    return np.where((useful >= 0) & (last < 4) & (spot < 3), 1 + useful * 12 + last * 3 + spot, 0)


N_QUICK = 25


def kneel(qtr, clock, diff, down, yl, to_def):
    """How close the offense is to running out the clock by kneeling. 0 means it would not kneel."""
    left = np.maximum(4 - down, 0)
    spare = left * 42 - 36 * np.minimum(to_def, left) - clock
    ahead = 1 + np.searchsorted([-60, -20, 0, 40], spare, side="right")
    end = 6 + 4 * np.searchsorted([9, 21, 41], clock) + np.searchsorted([40, 60, 80], yl, side="right")
    return np.select([(qtr >= 4) & (diff > 0) & (clock <= 180), (clock <= 120) & ((qtr == 2) | ((qtr == 4) & (diff == 0)))], [ahead, end], 0)


N_KNEEL = 22


def group(ctx):
    """0 ordinary, 1 hurrying (end of the first half, or behind late), 2 protecting a lead late."""
    late, cls = ctx >= FIRST_LATE + CLASSES, (np.asarray(ctx) - FIRST_LATE) % CLASSES  # late: inside the last ten minutes
    return np.select([(ctx >= TWO_MIN) & (ctx < FIRST_LATE) | (late & (cls <= 3)), late & (cls >= 5)], [1, 2], 0)


def onside(qtr, clock, diff):
    """diff is from the kicking team's side. 0 means an onside kick is not on the table."""
    behind = np.searchsorted([-16, -8], diff, side="right")
    return np.where((qtr == 4) & (diff < 0) & (clock <= 600), 1 + 3 * np.searchsorted([121, 181, 301], clock) + behind, 0)


N_ONSIDE = 13


def two_point(qtr, diff):
    """diff is the scoring team's lead after the touchdown, before the try."""
    return 41 * (np.asarray(qtr) >= 4) + np.clip(diff, -20, 20) + 20
