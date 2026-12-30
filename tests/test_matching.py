"""The matcher is checked against the answer key: the generator knows the true SKU of every code."""
import pytest

from generator.make_raw_files import NOT_MATCHABLE, PORTALS, PRODUCTS, portal_code
from pipeline.match import Matcher
from pipeline.read import load_portals

matcher = Matcher(load_portals())


@pytest.mark.parametrize("portal", PORTALS)
def test_every_code_goes_to_its_true_sku(portal):
    for sku, _, _ in PRODUCTS:
        if (portal, sku) not in NOT_MATCHABLE:
            assert matcher.match(portal.title(), portal_code(portal, sku))[0] == sku


@pytest.mark.parametrize("portal, code, sku, method", [
    ("Amazon", "DW-TSH-BLK-S", "DW-TSH-BLK-S", "exact"),
    ("Amazon", "AZ_DW_TSH_BLK_S", "DW-TSH-BLK-S", "rule"),
    ("Amazon", "DWTSHBLKS-FBA", "DW-TSH-BLK-S", "rule"),
    ("Flipkart", '"""SKU:DW_TSH_WHITE_XL"""', "DW-TSH-WHT-XL", "rule"),
    ("Ajio", "dw-polo-nvy-m ", "DW-POLO-NVY-M", "rule"),
    ("Myntra", "FLCWINTER22MRNM", "DW-HOOD-MRN-M", "link"),
])
def test_how_a_code_is_matched(portal, code, sku, method):
    assert matcher.match(portal, code)[:2] == (sku, method)


def test_a_typo_is_suggested_but_never_linked():
    assert matcher.match("Flipkart", "SKU:DW_TRK_GYR_XL") == (None, "unmatched", "DW-TRK-GRY-XL")


def test_l_is_not_mixed_up_with_xl():
    assert matcher.match("Myntra", "DWTSHBLKL")[0] == "DW-TSH-BLK-L"
    assert matcher.match("Myntra", "DWTSHBLKXL")[0] == "DW-TSH-BLK-XL"


def test_a_code_without_a_size_stays_unmatched():
    assert matcher.match("Amazon", "DW-TSH-BLK")[0] is None


def test_no_two_master_skus_look_the_same_after_cleaning():
    assert all(len(skus) == 1 for skus in matcher.by_key.values())
