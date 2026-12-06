"""Smoke-test the walking route from the configured mock location."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.config import ROOT, settings
from server.core.models import GpsFix
from server.core.state import now_ms
from server.services.facilities import nearest
from server.services.nav import hud_lines, progress
from server.services.tmap import RouteUnavailable, _fetch_route_json, parse_route, route


async def smoke(args: argparse.Namespace) -> None:
    if settings.MOCK_LAT is None or settings.MOCK_LNG is None:
        raise SystemExit("MOCK_LAT, MOCK_LNG 설정이 필요합니다.")
    fix = GpsFix(
        lat=settings.MOCK_LAT, lng=settings.MOCK_LNG, accuracy_m=settings.MOCK_ACCURACY_M,
        ts=now_ms(), source="simulated_gps",
    )
    places = nearest(fix.lat, fix.lng, k=6 if args.other_building else 1)
    if places and args.other_building:
        current_building = places[0][0].road_address.split(",", 1)[0].strip()
        places = [item for item in places if item[0].road_address.split(",", 1)[0].strip() != current_building]
    if not places:
        raise SystemExit("모의 위치 주변에 조건에 맞는 등록 시설이 없습니다.")
    target, distance = places[0]
    print(f"모의 GPS → {target.name} · 직선 {distance:.0f}m · searchOption={settings.TMAP_SEARCH_OPTION}")

    try:
        if args.save is None:
            result = await route(fix, target)
        else:
            payload = await _fetch_route_json(fix, target)
            result = parse_route(payload, target)
            args.save.parent.mkdir(parents=True, exist_ok=True)
            args.save.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"응답 저장 · {args.save}")
    except RouteUnavailable as error:
        raise SystemExit(str(error)) from None

    print(f"도보 {result.total_distance_m:g}m · {result.total_time_s:g}초 · 경로점 {len(result.points)}개 · 안내점 {len(result.steps)}개")
    print("HUD · " + " / ".join(hud_lines(progress(result, fix), settings.DEMO_LANG)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", nargs="?", type=Path, const=ROOT / "runtime" / "tmap_smoke.json")
    parser.add_argument("--other-building", action="store_true", help="가장 가까운 시설과 건물이 다른 후보를 조회합니다.")
    asyncio.run(smoke(parser.parse_args()))
