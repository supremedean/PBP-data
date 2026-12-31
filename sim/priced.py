"""Props where the book usually moves the price instead of the line. Standard library only.

A line of 2.5 catches can cost -160 on one side, so being far from even there is no edge until the price is known. These props stay off the
lists of biggest edges, and they get their own correction (sim/calibrate/trust.py).
"""
PRICED = ("REC", "PASSTD", "INT")
# False keeps the NFL lists as they were before we had prices: every line counts as even and the props above get no place. With True a price
# sets the book's chance, and a priced prop can make a list. Dean decides. RANK_WITH_PRICES in sim-page.js must say the same.
RANK_WITH_PRICES = False


def numbers(settings, stat):
    """The correction's (lift, trust) for one stat. Files from before the split hold one pair for every stat."""
    s = settings.get("priced") or settings if stat in PRICED else settings
    return s.get("lift") or 0, s.get("trust")


def chance(settings, stat, price):
    """The fair chance of the over in a prop's two American prices, or None when the prop is pulled toward even as before."""
    if stat not in PRICED or not settings.get("price") or not price or not all(isinstance(v, (int, float)) and abs(v) >= 100 for v in price) or len(price) != 2:
        return None
    over, under = (100 / (v + 100) if v > 0 else -v / (100 - v) for v in price)
    return over / (over + under)
