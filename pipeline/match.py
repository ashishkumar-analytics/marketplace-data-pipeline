"""Step 2: find the master SKU behind every portal code.

A wrong match is worse than no match, because it moves stock and sales to the
wrong product without anyone noticing. So there is no fuzzy matching. A code is
linked only when one of these gives exactly one answer:

    link    a person approved it in reference/listing_links.csv
    exact   the portal uses the master SKU as it is
    rule    the same SKU once prefixes, separators, letter case and long colour
            names are removed

Anything else stays unmatched and is reported with the closest SKU as a
suggestion. The suggestion is never applied by itself.
"""
import csv
import re
from difflib import get_close_matches
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _table(name, folder):
    with open(Path(folder) / name, newline="") as f:
        return list(csv.DictReader(f))


class Matcher:
    def __init__(self, portals, folder=ROOT / "reference"):
        self.portals = portals
        self.words = {r["written_as"]: r["means"] for r in _table("code_words.csv", folder)}
        singles = {r["sku"] for r in _table("sku_master.csv", folder)}
        combos = {r["combo_sku"] for r in _table("combo_map.csv", folder)}
        self.known = singles | combos
        self.links = {(r["portal"], self.tidy(r["portal"], r["portal_code"])): r["master_sku"]
                      for r in _table("listing_links.csv", folder)}
        self.by_key = {}
        for sku in self.known:
            self.by_key.setdefault(self.key(sku), []).append(sku)

    def tidy(self, portal, code):
        """Remove quotes, spaces and the extra letters a portal adds."""
        cfg = self.portals[portal]
        code = code.strip().strip("\"'").strip().upper()
        for p in cfg.get("strip_prefixes", []):
            if code.startswith(p):
                code = code[len(p):]
                break
        for s in cfg.get("strip_suffixes", []):
            code = code.removesuffix(s)
        return code

    def key(self, code):
        """DW_TSH_BLACK_M, DWTSHBLKM and dw-tsh-blk-m all give DWTSHBLKM."""
        key = re.sub(r"[^A-Z0-9]", "", code.upper())
        for long, short in self.words.items():
            key = key.replace(long, short)
        return key

    def match(self, portal, code):
        """Return (master_sku or None, method, suggestion or None)."""
        tidy = self.tidy(portal, code)
        if (portal, tidy) in self.links:
            return self.links[(portal, tidy)], "link", None
        if code.strip() in self.known:
            return code.strip(), "exact", None
        found = self.by_key.get(self.key(tidy), [])
        if len(found) == 1:
            return found[0], "rule", None
        close = get_close_matches(self.key(tidy), self.by_key, n=1, cutoff=0.85)
        return None, "unmatched", self.by_key[close[0]][0] if close else None
