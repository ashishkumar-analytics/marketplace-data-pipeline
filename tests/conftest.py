import sys
from datetime import date
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from generator.make_raw_files import make_files          # noqa: E402
from pipeline.run import run                             # noqa: E402

END = date(2026, 12, 29)


class Lab:
    """A small landing folder and database for one test."""

    def __init__(self, folder):
        self.landing, self.db, self.output = folder / "landing", folder / "w.duckdb", folder / "output"

    def files(self, days=4, end=END, **kw):
        return make_files(self.landing, end, days, **kw)

    def run(self, **kw):
        return run(self.landing, self.db, self.output, **kw)

    def ask(self, sql):
        con = duckdb.connect(str(self.db))
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()

    def one(self, sql):
        return self.ask(sql)[0][0]


@pytest.fixture
def lab(tmp_path):
    return Lab(tmp_path)


def problems(result, name):
    return next(p for n, _, p in result.checks if n == name)
