"""Project GPS fixes onto a walking route and format the next TMAP instruction."""

import math
from bisect import bisect_left
from functools import lru_cache
from itertools import pairwise

from pydantic import PrivateAttr

from server.core.models import Facility, GpsFix, NavUpdate
from server.services.facilities import EARTH_RADIUS_M, haversine_m
from server.services.tmap import Coordinate, Route, RouteStep

ARRIVAL_M = 20.0
OFF_ROUTE_M = 40.0
MAX_ACCURACY_M = 50.0
STEP_PASS_MARGIN_M = 3.0


class _RouteUpdate(NavUpdate):
    # Two successive guide points can have the same description. Keep their
    # identity for speech deduplication without adding fields to the payload.
    _guide_point: tuple[Coordinate, int] | None = PrivateAttr(default=None)


def _project(
    points: tuple[Coordinate, ...],
    cumulative_m: tuple[float, ...],
    position: Coordinate,
    after_m: float = 0.0,
) -> tuple[float, float]:
    """Return meters down the path and lateral distance to the closest segment."""
    lng, lat = position
    lat_scale = math.radians(1) * EARTH_RADIUS_M
    lng_scale = lat_scale * math.cos(math.radians(lat))
    offsets = [((x - lng) * lng_scale, (y - lat) * lat_scale) for x, y in points]

    nearest_m = math.inf
    along_m = 0.0
    for index, ((ax, ay), (bx, by)) in enumerate(pairwise(offsets)):
        end_m = cumulative_m[index + 1]
        if end_m < after_m:
            continue
        start_m = cumulative_m[index]
        segment_m = end_m - start_m
        dx, dy = bx - ax, by - ay
        length_squared = dx * dx + dy * dy
        if not length_squared or not segment_m:
            continue
        min_fraction = max(0.0, (after_m - start_m) / segment_m)
        fraction = min(1.0, max(min_fraction, -(ax * dx + ay * dy) / length_squared))
        lateral_m = math.hypot(ax + fraction * dx, ay + fraction * dy)
        if lateral_m < nearest_m:
            nearest_m = lateral_m
            along_m = start_m + segment_m * fraction
    return along_m, nearest_m


@lru_cache(maxsize=16)
def _measure(
    points: tuple[Coordinate, ...], guides: tuple[RouteStep, ...],
) -> tuple[tuple[float, ...], tuple[float, ...]]:
    cumulative = [0.0]
    for (lng1, lat1), (lng2, lat2) in pairwise(points):
        cumulative.append(cumulative[-1] + haversine_m(lat1, lng1, lat2, lng2))
    cumulative_m = tuple(cumulative)

    guide_distances = []
    after_m = 0.0
    for guide in guides:
        after_m, _ = _project(points, cumulative_m, guide.point, after_m=after_m)
        guide_distances.append(after_m)
    return cumulative_m, tuple(guide_distances)


def progress(route: Route, fix: GpsFix) -> NavUpdate:
    target = route.facility
    if not (-90 <= fix.lat <= 90 and -180 <= fix.lng <= 180):
        return NavUpdate(facility=target, remaining_m=route.total_distance_m, paused_reason="low_accuracy")

    accuracy = fix.accuracy_m
    if accuracy is not None and (not math.isfinite(accuracy) or not 0 <= accuracy <= MAX_ACCURACY_M):
        return NavUpdate(facility=target, remaining_m=route.total_distance_m, paused_reason="low_accuracy")

    if haversine_m(fix.lat, fix.lng, target.lat, target.lng) <= ARRIVAL_M:
        return NavUpdate(facility=target, remaining_m=0.0, arrived=True)

    guides = tuple(step for step in route.steps if step.point_type != "EP" and step.description)
    cumulative, guide_distances = _measure(route.points, guides)
    along_m, lateral_m = _project(route.points, cumulative, (fix.lng, fix.lat))
    remaining_m = max(0.0, cumulative[-1] - along_m)
    if lateral_m >= OFF_ROUTE_M:
        return NavUpdate(facility=target, remaining_m=remaining_m, off_route=True)

    update = _RouteUpdate(facility=target, remaining_m=remaining_m)
    if guides:
        index = min(bisect_left(guide_distances, along_m - STEP_PASS_MARGIN_M), len(guides) - 1)
        update.next_instruction = guides[index].description
        update.distance_to_next_m = max(0.0, guide_distances[index] - along_m)
        update._guide_point = (guides[index].point, index)
    return update


def static_update(fix: GpsFix, target: Facility) -> NavUpdate:
    if not (-90 <= fix.lat <= 90 and -180 <= fix.lng <= 180):
        return NavUpdate(facility=target, remaining_m=0.0, paused_reason="low_accuracy")
    distance = haversine_m(fix.lat, fix.lng, target.lat, target.lng)
    return NavUpdate(facility=target, remaining_m=distance, paused_reason="static_mode")


def _short_instruction(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    maneuver = text.split(" 후 ", 1)[0].rsplit("에서 ", 1)[-1]
    return maneuver.replace("를 따라 ", " ").replace("을 따라 ", " ")


def hud_lines(update: NavUpdate, lang: str) -> list[str]:
    en = lang == "en"
    name = update.facility.name
    distance = round(update.remaining_m)
    if update.paused_reason == "static_mode":
        lines = [name, "Distance only" if en else "방향 안내 없음", f"Direct {distance}m" if en else f"직선 {distance}m"]
    elif update.paused_reason == "low_accuracy":
        lines = [name, "GPS accuracy low" if en else "위치 정확도 낮음", "Guidance paused" if en else "안내를 잠시 멈출게요"]
    elif update.paused_reason == "route_unavailable":
        lines = [name, "No walking route" if en else "도보 경로 없음", "Guidance paused" if en else "안내를 잠시 멈출게요"]
    elif update.off_route:
        lines = [name, "Off route" if en else "경로에서 벗어났어요", "Guidance paused" if en else "안내를 잠시 멈출게요"]
    elif update.arrived:
        lines = [name, "Did you arrive?" if en else "도착했나요?", "Did you get help?" if en else "도움을 받았나요?"]
    else:
        instruction = update.next_instruction or ""
        next_distance = round(update.distance_to_next_m or 0)
        prefix = ""
        if instruction and next_distance > 5:
            prefix = f"{next_distance}m " if en else f"{next_distance}m 앞 "
        instruction = prefix + _short_instruction(instruction, 16 - len(prefix))
        lines = [f"→ {name}", instruction, f"{distance}m left" if en else f"남은 {distance}m"]
    return [line if len(line) <= 16 else line[:15].rstrip() + "…" for line in lines]


def speak_line(prev: NavUpdate | None, cur: NavUpdate, lang: str) -> str | None:
    en = lang == "en"
    if cur.paused_reason or cur.off_route:
        return None
    same_target = prev is not None and prev.facility.id == cur.facility.id
    if cur.arrived:
        if same_target and prev.arrived:
            return None
        if en:
            return "Did you arrive? Please tell me if you got help."
        return "도착했나요? 도움을 받았는지 알려 주세요."
    if not cur.next_instruction:
        return None

    if same_target and prev.next_instruction == cur.next_instruction:
        prev_point = getattr(prev, "_guide_point", None)
        cur_point = getattr(cur, "_guide_point", None)
        if prev_point is None or cur_point is None or prev_point == cur_point:
            return None

    next_distance = round(cur.distance_to_next_m or 0)
    if next_distance > 5:
        prefix = f"In {next_distance} meters. " if en else f"약 {next_distance}미터 앞이에요. "
        return prefix + cur.next_instruction
    return cur.next_instruction
