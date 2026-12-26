"""The chance of a double-double: ten or more in two of points, rebounds, assists, steals and blocks."""
import json
from pathlib import Path

import numpy as np

from .engine import B, expit, logit

PATH = Path(__file__).resolve().parent / "params" / "double.json"
COUNTED = [B[x] for x in ("PTS", "REB", "AST", "STL", "BLK")]


def params():
    return json.loads(PATH.read_text())


def own(box, p):
    """The simulator's chance over the games he plays (box: one row per simulated game), with its small past error taken out."""
    hit = ((box[:, COUNTED] >= 10).sum(1) >= 2).sum()
    return float(expit(p["own"][0] + p["own"][1] * logit((hit + .25) / (len(box) + .5))))


def book(price, p):
    """The chance in DraftKings' price with its cut removed. Only "yes" has a price, so the cut comes from how often past prices came in."""
    said = -price / (100 - price) if price < 0 else 100 / (100 + price)
    return float(expit(p["book"][0] + p["book"][1] * logit(np.clip(said, .001, .995))))


def shown(mine, price, p):
    """What the page uses: mostly the book's chance where there is a price, because the book has been a little better."""
    return mine if price is None else float(expit(p["trust"] * logit(mine) + (1 - p["trust"]) * logit(book(price, p))))
