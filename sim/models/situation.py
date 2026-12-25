"""Game situations, worked out the same way when fitting and when simulating. NumPy arrays in, small integer codes out."""
import numpy as np

# Score classes from the offense's side: down 17+, 9 to 16, 4 to 8, 1 to 3, tied, up 1 to 8, 9 to 16, 17+.
CLASSES = 8
LATE = np.array([600, 420, 300, 200, 120, 75, 40])  # fourth-quarter seconds left where behavior changes
OPENING, SECOND_Q, THIRD_Q, TWO_MIN = range(4)  # TWO_MIN starts 15 codes: five time spans by three field zones
HALF_END = np.array([75, 55, 40, 20])  # seconds left in the first half where the hurry steps up
FIRST_LATE = TWO_MIN + 3 * (len(HALF_END) + 1)
N_CONTEXT = FIRST_LATE + CLASSES * (len(LATE) + 1)


def score_class(diff):
    return np.searchsorted([-16, -8, -3, 0, 1, 9, 17], diff, side="right")


def context(qtr, clock, diff, yl):
    """clock is seconds left in the half (or in the overtime period). Overtime is treated as a close fourth quarter. When it is
    tied with five minutes left, teams hurry as if a field goal behind, because time running out no longer means another period.

    At the end of the first half, field position decides whether a team is still trying to score, so it is part of the code.
    """
    drill = TWO_MIN + 3 * (HALF_END[None, :] >= np.asarray(clock)[:, None]).sum(1) + np.searchsorted([51, 71], yl, side="right")
    early = np.select([qtr == 1, (qtr == 2) & (clock > 120), qtr == 2], [OPENING, SECOND_Q, drill], THIRD_Q)
    diff = np.where((np.asarray(qtr) >= 5) & (np.asarray(clock) <= 300) & (np.asarray(diff) == 0), -1, diff)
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
    return 3 * np.where(ctx < TWO_MIN, ctx, np.where(ctx < FIRST_LATE, TWO_MIN + (ctx - TWO_MIN) // 3, TWO_MIN + len(HALF_END) + 1 + (ctx - FIRST_LATE) // CLASSES)) + group(ctx)


def nearby(ctx):
    """The last two time spans of the first half together, still split by field zone."""
    ctx = np.asarray(ctx)
    return np.where((ctx >= FIRST_LATE - 3) & (ctx < FIRST_LATE), ctx - 3, ctx)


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
    4 last seconds of the first half, 5 chasing with some time left, 6 behind by a field goal or less with time nearly gone,
    7 the last snap of the first half, 8 tied late.
    """
    late = (qtr >= 5) | ((qtr == 4) & (clock <= 300))
    now = (qtr >= 5) | ((qtr == 4) & (clock <= 120))
    behind = ((qtr >= 4) & (clock <= 120)) & (diff < 0)
    long_way = (qtr == 4) & (clock <= 600) & (diff <= -9)
    return np.select([now & (diff < -3) & (diff >= -8), (late & (diff < -3)) | long_way, behind, late & (diff == 0), late & (diff < 0), late, (qtr == 2) & (clock <= 8), (qtr == 2) & (clock <= 40)], [2, 5, 6, 8, 1, 3, 7, 4], 0)


N_MUST = 9
FOURTH_FIELD = np.array([3, 6, 11, 21, 31, 38, 43, 51, 61, 76])
FOURTH_TOGO = np.array([2, 3, 5, 8, 13])


def fourth(qtr, clock, diff, togo, yl):
    return must_score(qtr, clock, diff) * 66 + np.searchsorted(FOURTH_FIELD, yl, side="right") * 6 + np.searchsorted(FOURTH_TOGO, togo, side="right")


def quick_kick(qtr, clock, diff, yl):
    """Field goals before fourth down as time runs out. 0 means not a kicking spot."""
    last = np.searchsorted([4, 6, 10, 20, 40], clock)  # four seconds or less, six, ten, twenty, forty
    spot = np.searchsorted([21, 36, 46], yl, side="right")
    useful = np.select([qtr == 2, (qtr >= 4) & (diff <= 0) & (diff >= -3)], [0, 1], -1)
    return np.where((useful >= 0) & (last < 5) & (spot < 3), 1 + useful * 15 + last * 3 + spot, 0)


N_QUICK = 31


def sudden(qtr, diff, possessions, down, yl):
    """Overtime, tied, both teams have had the ball and it is in range, so a field goal wins. By down and distance to the end zone. 0 means no."""
    on = (qtr >= 5) & (diff == 0) & (possessions >= 1) & (yl <= 36) & (down >= 1) & (down < 4)
    return np.where(on, 1 + 2 * (np.asarray(down) - 1) + (yl > 20), 0)


N_SUDDEN = 7


def kneel(qtr, clock, diff, down, yl, to_def):
    """How close the offense is to running out the clock by kneeling. 0 means it would not kneel."""
    left = np.maximum(4 - down, 0)
    spare = left * 42 - 36 * np.minimum(to_def, left) - clock
    ahead = 1 + np.searchsorted([-60, -20, 0, 40], spare, side="right")
    end = 6 + 5 * np.searchsorted([9, 21, 41], clock) + np.searchsorted([51, 61, 71, 81], yl, side="right")
    return np.select([(qtr >= 4) & (diff > 0) & (clock <= 180), (clock <= 120) & ((qtr == 2) | ((qtr == 4) & (diff == 0)))], [ahead, end], 0)


N_KNEEL = 26


def last_kick(qtr, clock, diff, yl):
    """After a play that keeps the clock running: could the offense let it run down and use a timeout just before a final field goal?

    0 means no. Otherwise by time left, and by whether the ball is already in range.
    """
    now = np.searchsorted([10, 20, 30, 43], clock)
    useful = np.select([qtr == 2, (qtr >= 4) & (diff <= 0) & (diff >= -3)], [0, 1], -1)
    return np.where((useful >= 0) & (now < 4), 1 + useful * 8 + now * 2 + (yl <= 36), 0)


N_LAST_KICK = 17


def stuck(qtr, clock, diff, to_off):
    """Out of timeouts and still trying to score as a half ends. Only the sideline, a spike or an incomplete pass stops the clock."""
    return (to_off == 0) & (clock <= 40) & ((qtr == 2) | ((qtr >= 4) & (diff <= 0)))


def last_shots(qtr, clock, diff):
    """Trying to score with under 40 seconds left in a half, when throws go deeper."""
    return (clock <= 40) & ((qtr == 2) | ((qtr >= 4) & (diff <= 0) & (diff >= -8)))


def dying(qtr, clock):
    """Inside the last two minutes of a half, when penalties take little time off the clock."""
    return ((qtr == 2) | (qtr >= 4)) & (clock <= 120)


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
