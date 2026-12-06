"""TMAP 도보 경로의 가상 GPS를 안경 제어 WebSocket으로 전송한다."""

import argparse
import asyncio
import json
import math
import sys
from collections.abc import Iterator
from itertools import count, pairwise
from pathlib import Path

import websockets
from websockets.exceptions import WebSocketException

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.fake_glasses import HEADERS, LOCAL_SERVER, monitored, ws_address
from server.config import settings
from server.core.models import GpsFix
from server.core.state import now_ms
from server.services import tmap
from server.services.facilities import EARTH_RADIUS_M, haversine_m, load_facilities
from server.services.tmap import Coordinate


def _offset_to_side(point: Coordinate, start: Coordinate, end: Coordinate, offset_m: float) -> Coordinate:
    lng, lat = map(math.radians, point)
    east = math.radians(end[0] - start[0]) * math.cos(lat)
    north = math.radians(end[1] - start[1])
    bearing = math.atan2(east, north) + math.pi / 2
    angular = offset_m / EARTH_RADIUS_M
    sin_latitude = math.sin(lat) * math.cos(angular) + math.cos(lat) * math.sin(angular) * math.cos(bearing)
    latitude = math.asin(max(-1.0, min(1.0, sin_latitude)))
    longitude = lng + math.atan2(math.sin(bearing) * math.sin(angular) * math.cos(lat),
                                 math.cos(angular) - math.sin(lat) * math.sin(latitude))
    return (math.degrees(longitude) + 180) % 360 - 180, math.degrees(latitude)


def timed_points(points: tuple[Coordinate, ...], speed: float, jitter: float = 0) -> Iterator[tuple[float, Coordinate]]:
    """Interpolate once per second along the path, then emit the exact endpoint."""
    if not math.isfinite(speed) or speed <= 0:
        raise ValueError("--speed는 0보다 큰 유한한 수여야 합니다.")
    segments = []
    distance = 0.0
    for start, end in pairwise(points):
        length = haversine_m(start[1], start[0], end[1], end[0])
        if length:
            segments.append((distance, distance + length, start, end))
            distance += length
    if not segments:
        raise ValueError("재생할 경로 선분이 없습니다.")

    yield 0.0, points[0]
    path = iter(segments)
    start_m, end_m, start, end = next(path)
    for tick in count(1):
        walked = speed * tick
        if walked >= distance:
            yield distance / speed, points[-1]
            return
        while walked > end_m:
            start_m, end_m, start, end = next(path)
        fraction = (walked - start_m) / (end_m - start_m)
        point = (start[0] + (end[0] - start[0]) * fraction, start[1] + (end[1] - start[1]) * fraction)
        if jitter:
            # Hold each side for three fixes so a reroute can be reproduced.
            offset = jitter if ((tick - 1) // 3) % 2 == 0 else -jitter
            point = _offset_to_side(point, start, end, offset)
        yield float(tick), point


async def load_points(from_id: str | None, to_id: str | None, save: Path | None) -> tuple[Coordinate, ...]:
    if save is not None and save.exists():
        return tmap.parse_route_points(json.loads(save.read_text(encoding="utf-8")))

    if not from_id or not to_id:
        raise ValueError("저장된 JSON이 없으면 --from과 --to에 시설 ID를 지정하세요.")
    facilities = {facility.id: facility for facility in load_facilities()}
    origin, target = facilities.get(from_id), facilities.get(to_id)
    if origin is None or target is None:
        raise ValueError("시설 ID를 data/facilities.json에서 확인하세요.")
    fix = GpsFix(lat=origin.lat, lng=origin.lng, ts=now_ms(), source="simulated_gps")
    payload = await tmap._fetch_route_json(fix, target)
    points = tmap.parse_route_points(payload)
    if save is not None:
        save.parent.mkdir(parents=True, exist_ok=True)
        with save.open("x", encoding="utf-8") as output:
            json.dump(payload, output, ensure_ascii=False, indent=2)
            output.write("\n")
    return points


async def replay(server: str, points: tuple[Coordinate, ...], speed: float, accuracy: float, jitter: float) -> int:
    async with websockets.connect(
        ws_address(server, settings.GLASSES_TOKEN), additional_headers=HEADERS, open_timeout=5, close_timeout=2,
    ) as ws:
        hello_ack = asyncio.Event()

        async def receive() -> None:
            async for frame in ws:
                if isinstance(frame, str) and json.loads(frame).get("type") == "hello_ack":
                    hello_ack.set()
            raise ConnectionError("안경 WebSocket 연결이 종료됐습니다.")

        async def send() -> int:
            await ws.send(json.dumps({"type": "hello", "device": "gps_replay", "app_version": "0.1.0"}))
            await asyncio.wait_for(hello_ack.wait(), 5)
            clock = asyncio.get_running_loop().time
            started = clock()
            started_ms = now_ms()
            frames = 0
            for elapsed, (lng, lat) in timed_points(points, speed, jitter):
                delay = started + elapsed - clock()
                if delay > 0:
                    await asyncio.sleep(delay)
                await ws.send(json.dumps({
                    "type": "gps", "lat": lat, "lng": lng, "accuracy_m": accuracy,
                    "ts": started_ms + round(elapsed * 1000),
                }))
                frames += 1
            return frames

        receiver = asyncio.create_task(receive())
        try:
            return await monitored(send(), (receiver,))
        finally:
            receiver.cancel()
            await asyncio.gather(receiver, return_exceptions=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", default=LOCAL_SERVER, help="FastAPI 서버 HTTP(S) 주소")
    parser.add_argument("--from", dest="from_id", metavar="ID", help="출발 시설 ID")
    parser.add_argument("--to", dest="to_id", metavar="ID", help="도착 시설 ID")
    parser.add_argument("--save", type=Path, metavar="JSON", help="기존 TMAP JSON 읽기 또는 새로 받은 응답 저장")
    parser.add_argument("--speed", type=float, default=1.4, metavar="M/S", help="보행 속도, 기본 1.4m/s")
    parser.add_argument("--accuracy", type=float, default=10, metavar="M", help="GPS 정확도, 기본 10m")
    parser.add_argument("--jitter", type=float, default=0, metavar="M", help="가상 좌우 오차 크기, 기본 0m")
    args = parser.parse_args()
    if not math.isfinite(args.speed) or args.speed <= 0:
        parser.error("--speed는 0보다 큰 유한한 수여야 합니다.")
    if not all(math.isfinite(m) and m >= 0 for m in (args.accuracy, args.jitter)):
        parser.error("--accuracy와 --jitter는 0 이상의 유한한 수여야 합니다.")

    async def run() -> int:
        points = await load_points(args.from_id, args.to_id, args.save)
        print(f"모의 GPS 재생 · {args.speed:g}m/s · 정확도 {args.accuracy:g}m · 좌우 오차 {args.jitter:g}m", flush=True)
        return await replay(args.server, points, args.speed, args.accuracy, args.jitter)

    try:
        frames = asyncio.run(run())
    except (tmap.RouteUnavailable, ValueError) as error:
        parser.exit(1, f"GPS 재생 실패 · {error}\n")
    except (OSError, WebSocketException) as error:
        parser.exit(1, f"GPS 재생 실패 · {type(error).__name__}\n")
    except KeyboardInterrupt:
        parser.exit(130, "GPS 재생 중지\n")
    print(f"GPS 재생 완료 · {frames}개 프레임")


if __name__ == "__main__":
    main()
