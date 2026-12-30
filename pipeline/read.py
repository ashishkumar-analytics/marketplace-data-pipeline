"""Step 1: read raw portal files into one shape, using config/portals.yml.

Nothing is cleaned away here. Every row of every file is kept in raw.order_lines
with the file it came from, so any number can be traced back to its source row.
"""
import csv
import hashlib
import json
import re
from datetime import date, datetime, timedelta
from fnmatch import fnmatch
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
MAX_BAD_DATE_SHARE = 0.05          # above this the whole file is rejected
FILE_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def load_portals(path=ROOT / "config" / "portals.yml"):
    return yaml.safe_load(Path(path).read_text())


def load_plan_settings(path=ROOT / "config" / "production.yml"):
    return yaml.safe_load(Path(path).read_text())


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def portal_of(name, portals):
    for key, cfg in portals.items():
        if fnmatch(name, cfg["files"]):
            return key
    return None


def file_date(name):
    m = FILE_DATE.search(name)
    return date.fromisoformat(m.group(1)) if m else None


def _rows(path, cfg):
    """Rows of a file as flat dicts, whatever the format."""
    if cfg["reader"] == "json":
        for order in json.loads(Path(path).read_text())[cfg["records"]]:
            head = _flatten({k: v for k, v in order.items() if k != cfg["items"]})
            for item in order[cfg["items"]]:
                yield head | {f"{cfg['items']}.{k}": v for k, v in item.items()}
    else:
        delimiter = "\t" if cfg["reader"] == "tsv" else ","
        with open(path, newline="", encoding="utf-8-sig") as f:
            yield from csv.DictReader(f, delimiter=delimiter)


def _flatten(d, prefix=""):
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out |= _flatten(v, f"{prefix}{k}.")
        else:
            out[prefix + k] = v
    return out


def _number(text):
    try:
        return float(str(text).replace(",", "")) if str(text).strip() else 0.0
    except ValueError:
        return None


def _when(text, cfg):
    try:
        return datetime.strptime(str(text).strip(), cfg["date_format"]) + timedelta(minutes=cfg["clock"])
    except ValueError:
        return None


class BadFile(Exception):
    """The file can't be used at all. The message says why, in plain words."""


def read_file(path, cfg):
    """Return the rows of one raw file as tuples ready for raw.order_lines."""
    col = cfg["columns"]
    out = []
    for n, r in enumerate(_rows(path, cfg), start=1):
        if n == 1:
            missing = [c for c in col.values() if c not in r]
            if missing:
                raise BadFile(f"columns missing: {', '.join(missing)}")
        when = _when(r[col["order_ts"]], cfg)
        code = str(r[col["code"]])
        qty = 1.0 if cfg.get("one_row_per_piece") else _number(r[col["qty"]])
        amount = _number(r[col["amount"]])
        if cfg["amount_is"] == "unit" and None not in (qty, amount):
            amount *= qty
        discount = abs(_number(r[col["discount"]]) or 0) if "discount" in col else 0.0
        if cfg["grain"] == "day":
            order_id, line_id = None, f"{when:%Y-%m-%d}|{code.strip()}" if when else None
        else:
            order_id, line_id = str(r[col["order_id"]]).strip("' "), str(r[col["line_id"]]).strip("' ")
        out.append((n, order_id, line_id, str(r[col["order_ts"]]), when, code, qty, amount, discount,
                    str(r[col["status"]]).strip() if "status" in col else "",
                    str(r.get(col.get("state"), "") or "").strip().title() or None))
    if not out:
        raise BadFile("the file has no rows")
    bad = sum(1 for r in out if r[4] is None)
    if bad / len(out) > MAX_BAD_DATE_SHARE:
        sample = next(r[3] for r in out if r[4] is None)
        raise BadFile(f"{bad} of {len(out)} dates can't be read (example: \"{sample}\"). "
                      "Download it again and don't open it in Excel first")
    return out


def read_plain_file(path, cfg):
    """Read a stock or production file: just the columns in the config, numbers checked."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise BadFile("the file has no rows")
    missing = [c for c in cfg["columns"].values() if c not in rows[0]]
    if missing:
        raise BadFile(f"columns missing: {', '.join(missing)}")
    out = []
    for n, r in enumerate(rows, start=1):
        line = []
        for column in cfg["columns"].values():
            value = str(r[column]).strip()
            if column.endswith("_qty"):
                value = _number(value) if value else None
                if value is None:
                    raise BadFile(f"row {n}: {column} is \"{r[column]}\", not a number")
            line.append(value)
        out.append((n, *line))
    return out
