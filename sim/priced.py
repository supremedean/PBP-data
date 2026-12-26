"""Props where the book usually moves the price instead of the line. Standard library only.

A line of 2.5 catches can cost -160 on one side, so being far from even there is no edge until the price is known. These props stay off the
lists of biggest edges while they have no price, and they get their own correction (sim/calibrate/trust.py).
"""
PRICED = ("REC", "PASSTD", "INT")


def numbers(settings, stat):
    """The correction's (lift, trust) for one stat. Files from before the split hold one pair for every stat."""
    s = settings.get("priced") or settings if stat in PRICED else settings
    return s.get("lift") or 0, s.get("trust")
