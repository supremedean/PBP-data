"""Point-in-time store: Parquet tables where every row carries the UTC time it became public.

Feature code never sees a table directly. It gets a View fixed at one moment, and a View
only returns rows with as_of at or before that moment.
"""
from datetime import datetime
from pathlib import Path

import polars as pl

from ..timeutil import utc

ROOT = Path(__file__).resolve().parents[1] / "cache" / "store"
AS_OF = pl.Datetime("us", "UTC")


class LeakError(ValueError):
    pass


def check(name, df):
    if "as_of" not in df.columns:
        raise LeakError(f"{name}: no as_of column")
    if df.schema["as_of"] != AS_OF:
        raise LeakError(f"{name}: as_of must be a UTC time, got {df.schema['as_of']}")
    if df["as_of"].null_count():
        raise LeakError(f"{name}: {df['as_of'].null_count()} rows have no as_of")
    return df


class Store:
    def __init__(self, tables=None, root=ROOT):
        self.root, self.tables = Path(root), {}
        for name, df in (tables or {}).items():
            self.put(name, df)

    def put(self, name, df):
        self.tables[name] = check(name, df)

    def save(self):
        self.root.mkdir(parents=True, exist_ok=True)
        for name, df in self.tables.items():
            tmp = self.root / f"{name}.tmp"
            df.write_parquet(tmp)
            tmp.replace(self.root / f"{name}.parquet")

    def table(self, name):
        if name not in self.tables:
            self.put(name, pl.read_parquet(self.root / f"{name}.parquet"))
        return self.tables[name]

    def view(self, at):
        return View(self, utc(at))


class View:
    def __init__(self, store, at: datetime):
        self._store, self.at, self._seen = store, at, {}

    def read(self, name):
        if name not in self._seen:
            self._seen[name] = self._store.table(name).filter(pl.col("as_of") <= self.at)
        return self._seen[name]

    def latest(self, name, keys):
        """The newest public version of each record."""
        return self.read(name).sort("as_of", maintain_order=True).unique(subset=keys, keep="last", maintain_order=True)
