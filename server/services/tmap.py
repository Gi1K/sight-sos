"""TMAP pedestrian routes and reverse geocoding using WGS84 coordinates."""

import asyncio
import math
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from server.config import settings
from server.core.models import Facility, GpsFix

PEDESTRIAN_URL = "https://apis.openapi.sk.com/tmap/routes/pedestrian"
REVERSE_GEOCODING_URL = "https://apis.openapi.sk.com/tmap/geo/reversegeocoding"
TIMEOUT_S = 5.0
REVERSE_TIMEOUT_S = 1.5

Coordinate = tuple[float, float]


class RouteUnavailable(Exception):
    """No usable pedestrian route was returned."""


@dataclass(frozen=True, slots=True)
class RouteStep:
    point: Coordinate
    description: str
    turn_type: int | None
    point_type: str | None


@dataclass(frozen=True, slots=True)
class Route:
    facility: Facility
    points: tuple[Coordinate, ...]
    steps: tuple[RouteStep, ...]
    total_distance_m: float
    total_time_s: float


def _coordinate(value: list[float]) -> Coordinate:
    lng, lat = float(value[0]), float(value[1])
    if not (-180 <= lng <= 180 and -90 <= lat <= 90):
        raise ValueError("좌표 범위를 벗어났습니다")
    return lng, lat


def parse_route_points(payload: dict) -> tuple[Coordinate, ...]:
    """Read continuous path vertices from a TMAP pedestrian response."""
    try:
        if payload["type"] != "FeatureCollection":
            raise ValueError("FeatureCollection이 아닙니다")
        points = []
        for feature in payload["features"]:
            geometry = feature["geometry"]
            if geometry["type"] != "LineString":
                continue
            line = [_coordinate(value) for value in geometry["coordinates"]]
            if len(line) < 2 or (points and points[-1] != line[0]):
                raise ValueError("도보 경로 선분이 이어지지 않습니다")
            for coordinate in line:
                if not points or coordinate != points[-1]:
                    points.append(coordinate)
        if len(points) < 2:
            raise ValueError("도보 경로 선분이 없습니다")
    except (IndexError, KeyError, OverflowError, TypeError, ValueError):
        raise RouteUnavailable("TMAP 도보 경로 응답을 읽을 수 없어요.") from None
    return tuple(points)


def parse_route(payload: dict, target: Facility) -> Route:
    """Read the ordered Point/LineString features in a TMAP FeatureCollection."""
    points = parse_route_points(payload)
    try:
        features = payload["features"]
        start = features[0]["properties"]
        distance = float(start["totalDistance"])
        duration = float(start["totalTime"])
        if not all(math.isfinite(value) and value >= 0 for value in (distance, duration)):
            raise ValueError("거리 또는 시간이 잘못되었습니다")

        steps = []
        for feature in features:
            geometry = feature["geometry"]
            if geometry["type"] == "Point":
                props = feature["properties"]
                steps.append(RouteStep(
                    point=_coordinate(geometry["coordinates"]),
                    description=" ".join((props.get("description") or "").split()),
                    turn_type=props.get("turnType"),
                    point_type=props.get("pointType"),
                ))
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError):
        raise RouteUnavailable("TMAP 도보 경로 응답을 읽을 수 없어요.") from None

    return Route(target, points, tuple(steps), distance, duration)


async def _fetch_route_json(fix: GpsFix, target: Facility) -> dict:
    if not settings.TMAP_APP_KEY:
        raise RouteUnavailable("TMAP 앱키가 설정되지 않았어요.")
    body = {
        "startX": fix.lng,
        "startY": fix.lat,
        "endX": target.lng,
        "endY": target.lat,
        "startName": quote("현재 위치", safe=""),
        "endName": quote(target.name, safe=""),
        "reqCoordType": "WGS84GEO",
        "resCoordType": "WGS84GEO",
        "searchOption": settings.TMAP_SEARCH_OPTION,
    }
    try:
        async with asyncio.timeout(TIMEOUT_S), httpx.AsyncClient(timeout=TIMEOUT_S) as client:
            response = await client.post(
                PEDESTRIAN_URL,
                params={"version": "1"},
                headers={"appKey": settings.TMAP_APP_KEY},
                json=body,
            )
            response.raise_for_status()
            return response.json()
    except httpx.HTTPStatusError as error:
        raise RouteUnavailable(f"TMAP 도보 경로 요청 실패 (HTTP {error.response.status_code}).") from None
    except (TimeoutError, httpx.TimeoutException):
        raise RouteUnavailable("TMAP 도보 경로 요청 시간이 초과됐어요.") from None
    except (httpx.HTTPError, ValueError):
        raise RouteUnavailable("TMAP 도보 경로를 받을 수 없어요.") from None


async def route(fix: GpsFix, target: Facility) -> Route:
    return parse_route(await _fetch_route_json(fix, target), target)


async def reverse_geocode(fix: GpsFix) -> str | None:
    """Look up a nearby road address as optional context for the situation card."""
    if not settings.TMAP_APP_KEY or not (-90 <= fix.lat <= 90 and -180 <= fix.lng <= 180):
        return None

    try:
        async with asyncio.timeout(REVERSE_TIMEOUT_S), httpx.AsyncClient(timeout=REVERSE_TIMEOUT_S) as client:
            response = await client.get(
                REVERSE_GEOCODING_URL,
                params={"version": "1", "lat": fix.lat, "lon": fix.lng, "coordType": "WGS84GEO",
                        "addressType": "A04", "newAddressExtend": "N"},
                headers={"appKey": settings.TMAP_APP_KEY},
            )
            response.raise_for_status()
            info = response.json().get("addressInfo")
            if not isinstance(info, dict) or not isinstance(info.get("fullAddress"), str):
                return None

            address = " ".join(info["fullAddress"].split())
            if not address:
                return None
            building = info.get("buildingName")
            if isinstance(building, str):
                building = " ".join(building.split())
                if building and building not in address:
                    address = f"{address} {building}"
            return address
    except Exception:
        # Address lookup is optional. Caller cancellation still propagates.
        return None
