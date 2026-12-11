"""The data the resolver ships with (scripts/build_reference_data.py)."""

import csv

from routing.locations import PLACES_PATH, in_contiguous_us
from stations.cleaning import CONTIGUOUS_US_STATES
from stations.geocoding import Point


def read_places():
    with PLACES_PATH.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="|"))


def test_places_cover_every_contiguous_state_and_nothing_else():
    states = {place["USPS"] for place in read_places()}

    assert states == CONTIGUOUS_US_STATES


def test_every_place_lies_inside_the_outline():
    outside = [
        f"{p['NAME']}, {p['USPS']}"
        for p in read_places()
        if not in_contiguous_us(Point(float(p["INTPTLAT"]), float(p["INTPTLONG"])))
    ]

    assert outside == []
