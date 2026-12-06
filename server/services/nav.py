"""Project GPS fixes onto a walking route and format the next TMAP instruction."""

import math
from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise
from typing import Literal, TypedDict

from pydantic import PrivateAttr

from server.config import settings
from server.core.models import Facility, GpsFix, NavUpdate
from server.services.facilities import EARTH_RADIUS_M, haversine_m
from server.services.tmap import Coordinate, Route, RouteStep

ARRIVAL_M = 20.0
OFF_ROUTE_M = 40.0
HARD_ACCURACY_LIMIT_M = 150.0
STEP_PASS_MARGIN_M = 3.0
ADVANCE_NOTICE_M = 30.0
HUD_TURN_LIMIT_M = 60.0
DEPARTURE_MOVEMENT_M = 15.0
REVERSE_ANGLE_DEG = 120.0
WRONG_WAY_KO = "반대 방향이에요. 뒤로 돌아서 가세요."
CORRECTED_KO = "맞아요, 이쪽이에요."

TurnDirection = Literal["left", "right", "straight", "uturn", "slight_left", "slight_right", "crosswalk", "arrive"]
TURN_DIRECTIONS: dict[int, TurnDirection] = {
    11: "straight", 12: "left", 13: "right", 14: "uturn",
    16: "left", 17: "slight_left", 18: "slight_right", 19: "right",
    211: "crosswalk", 212: "crosswalk", 213: "crosswalk", 214: "crosswalk",
    215: "crosswalk", 216: "crosswalk", 217: "crosswalk", 201: "arrive",
}


class TurnCue(TypedDict):
    dir: TurnDirection
    dist_m: int


class _RouteUpdate(NavUpdate):
    # Two successive guide points can have the same description. Keep their
    # identity for speech deduplication without adding fields to the payload.
    _guide_point: tuple[Coordinate, int] | None = PrivateAttr(default=None)
    _guide_turn_type: int | None = PrivateAttr(default=None)
    _hud_turn: TurnCue | None = PrivateAttr(default=None)


def usable_fix(fix: GpsFix) -> bool:
    accuracy = fix.accuracy_m
    return (-90 <= fix.lat <= 90 and -180 <= fix.lng <= 180
            and (accuracy is None or 0 <= accuracy <= HARD_ACCURACY_LIMIT_M))


def degraded_accuracy(fix: GpsFix) -> bool:
    accuracy = fix.accuracy_m
    return accuracy is not None and settings.NAV_MAX_ACCURACY_M < accuracy <= HARD_ACCURACY_LIMIT_M


def _distance(start: Coordinate, end: Coordinate) -> float:
    return haversine_m(start[1], start[0], end[1], end[0])


def _bearing(start: Coordinate, end: Coordinate) -> float:
    delta_lng = math.radians(end[0] - start[0])
    lat1, lat2 = math.radians(start[1]), math.radians(end[1])
    east = math.sin(delta_lng) * math.cos(lat2)
    north = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(delta_lng)
    return math.degrees(math.atan2(east, north))


def _bearing_gap(first: float, second: float) -> float:
    return abs((first - second + 180) % 360 - 180)


@dataclass(slots=True)
class DirectionCheck:
    departure: Coordinate
    route_bearing: float | None
    warned: bool = False
    wrong_way: bool = False
    departure_checked: bool = False
    previous_remaining_m: float | None = None
    initial_remaining_m: float | None = None
    increasing_fixes: int = 0
    wrong_anchor: Coordinate | None = None
    worst_remaining_m: float = 0.0

    @classmethod
    def start(cls, route: Route, fix: GpsFix, *, warned: bool = False) -> "DirectionCheck":
        segment = next(((a, b) for a, b in pairwise(route.points) if a != b), None)
        return cls((fix.lng, fix.lat), _bearing(*segment) if segment else None, warned=warned)

    def pause(self) -> None:
        self.previous_remaining_m = None
        self.increasing_fixes = 0

    def update(self, fix: GpsFix, remaining_m: float | None) -> Literal["wrong", "corrected"] | None:
        position = (fix.lng, fix.lat)

        if self.wrong_way:
            if remaining_m is not None:
                self.worst_remaining_m = max(self.worst_remaining_m, remaining_m)
            turned = False
            if self.wrong_anchor is not None and self.route_bearing is not None and position != self.wrong_anchor:
                gap = _bearing_gap(_bearing(self.wrong_anchor, position), self.route_bearing)
                turned = gap <= 60 and _distance(self.wrong_anchor, position) >= DEPARTURE_MOVEMENT_M
                if gap >= REVERSE_ANGLE_DEG:
                    self.wrong_anchor = position
            if turned or (remaining_m is not None and self.worst_remaining_m - remaining_m >= 5):
                self.wrong_way = False
                return "corrected"
            return None
        if self.warned:
            return None

        if self.initial_remaining_m is None:
            self.initial_remaining_m = remaining_m
        if (self.previous_remaining_m is not None and remaining_m is not None
                and remaining_m > self.previous_remaining_m + 1e-3):
            self.increasing_fixes += 1
        else:
            self.increasing_fixes = 0
        self.previous_remaining_m = remaining_m

        reverse_departure = False
        if not self.departure_checked and _distance(self.departure, position) >= DEPARTURE_MOVEMENT_M:
            self.departure_checked = True
            advanced = (self.initial_remaining_m is not None and remaining_m is not None
                        and self.initial_remaining_m - remaining_m >= DEPARTURE_MOVEMENT_M)
            if self.route_bearing is not None and not advanced:
                reverse_departure = _bearing_gap(_bearing(self.departure, position), self.route_bearing) >= REVERSE_ANGLE_DEG
        if reverse_departure or self.increasing_fixes >= 3:
            self.warned = self.wrong_way = True
            self.wrong_anchor = position if reverse_departure else None
            self.worst_remaining_m = remaining_m or 0.0
            return "wrong"
        return None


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
    if not usable_fix(fix):
        return NavUpdate(facility=target, remaining_m=route.total_distance_m, paused_reason="low_accuracy")

    degraded = degraded_accuracy(fix)
    if not degraded and haversine_m(fix.lat, fix.lng, target.lat, target.lng) <= ARRIVAL_M:
        update = _RouteUpdate(facility=target, remaining_m=0.0, arrived=True)
        if any(step.turn_type == 201 for step in route.steps):
            update._hud_turn = {"dir": "arrive", "dist_m": 0}
        return update

    cumulative, step_distances = _measure(route.points, route.steps)
    along_m, lateral_m = _project(route.points, cumulative, (fix.lng, fix.lat))
    remaining_m = max(0.0, cumulative[-1] - along_m)
    if lateral_m > max(OFF_ROUTE_M, fix.accuracy_m or 0):
        return NavUpdate(facility=target, remaining_m=remaining_m, off_route=True)

    update = _RouteUpdate(facility=target, remaining_m=remaining_m)
    guides = [(step, distance) for step, distance in zip(route.steps, step_distances)
              if step.point_type != "EP" and step.description]
    if guides:
        index = min(bisect_left(guides, along_m - STEP_PASS_MARGIN_M, key=lambda guide: guide[1]), len(guides) - 1)
        step, guide_m = guides[index]
        update.next_instruction = step.description
        update.distance_to_next_m = max(0.0, guide_m - along_m)
        update._guide_point = (step.point, index)
        update._guide_turn_type = step.turn_type
    if not degraded:
        for step, step_m in zip(route.steps, step_distances):
            ahead_m = step_m - along_m
            if ahead_m > HUD_TURN_LIMIT_M:
                break
            direction = TURN_DIRECTIONS.get(step.turn_type)
            if direction and ahead_m >= -STEP_PASS_MARGIN_M:
                update._hud_turn = {"dir": direction, "dist_m": max(0, round(ahead_m))}
                break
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


def hud_turn(update: NavUpdate) -> TurnCue | None:
    return getattr(update, "_hud_turn", None)


_VOICE_KO = {
    "straight": "직진이에요", "left": "왼쪽이에요", "right": "오른쪽이에요", "uturn": "돌아서 가요",
    "slight_left": "살짝 왼쪽이에요", "slight_right": "살짝 오른쪽이에요", "crosswalk": "횡단보도를 건너요",
}
_VOICE_EN = {
    "straight": "continue straight", "left": "turn left", "right": "turn right", "uturn": "turn around",
    "slight_left": "bear left", "slight_right": "bear right", "crosswalk": "cross at the crosswalk",
}


def guide_voice_line(
    update: NavUpdate, spoken: set[tuple[int, str]], lang: str, *, announce_new: bool = True,
) -> str | None:
    """Issue each step and approach cue once per route, including during GPS jitter."""
    point = getattr(update, "_guide_point", None)
    description = update.next_instruction
    if point is None or not description or update.off_route or update.paused_reason or update.arrived:
        return None

    _, index = point
    new_cue = (index, "step")
    approach_cue = (index, "approach")
    new_step = new_cue not in spoken
    spoken.add(new_cue)
    if new_step and not announce_new:
        return None

    direction = TURN_DIRECTIONS.get(getattr(update, "_guide_turn_type", None))
    en = lang == "en"
    instruction = (_VOICE_EN if en else _VOICE_KO).get(direction)
    if not instruction:
        return f"{_short_instruction(description, 30).rstrip('.')}." if new_step else None

    distance = update.distance_to_next_m
    if distance is not None and 0 < distance <= ADVANCE_NOTICE_M and approach_cue not in spoken:
        spoken.add(approach_cue)
        meters = max(1, round(distance))
        return f"In {meters} meters, {instruction}." if en else f"{meters}미터 앞에서 {instruction}."
    if new_step:
        return f"Next, {instruction}." if en else f"다음은 {instruction}."
    return None
