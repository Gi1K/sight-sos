"""Cached registry and straight-line distance queries."""

import math
from functools import lru_cache

from pydantic import TypeAdapter

from server.config import ROOT
from server.core.models import Facility

EARTH_RADIUS_M = 6_371_008.8
REGISTRY_PATH = ROOT / "data" / "facilities.json"


@lru_cache(maxsize=1)
def load_facilities() -> list[Facility]:
    return TypeAdapter(list[Facility]).validate_json(REGISTRY_PATH.read_bytes())


def haversine_m(lat: float, lng: float, other_lat: float, other_lng: float) -> float:
    lat1, lat2 = math.radians(lat), math.radians(other_lat)
    d_lat = lat2 - lat1
    d_lng = math.radians(other_lng - lng)
    a = math.sin(d_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(d_lng / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(max(0.0, min(1.0, a))))


def nearest(lat: float, lng: float, k: int = 3, max_m: float = 1500) -> list[tuple[Facility, float]]:
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or k <= 0:
        return []

    nearby = []
    for facility in load_facilities():
        if facility.operating is False:
            continue
        distance = haversine_m(lat, lng, facility.lat, facility.lng)
        if distance <= max_m:
            nearby.append((facility, distance))
    return sorted(nearby, key=lambda item: item[1])[:k]
