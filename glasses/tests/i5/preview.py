"""Build a private Ink preview from a saved WS5 TMAP response and the provider's current TileJSON."""
import argparse
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from server.core.models import GpsFix
from server.services import facilities, nav, tmap

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("response", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--target", default="세븐일레븐 대치으뜸점")
    args = parser.parse_args()
    target = next(f for f in facilities.load_facilities() if f.name == args.target)
    route = tmap.parse_route(json.loads(args.response.read_text()), target)
    lng, lat = route.points[0]
    start = GpsFix(lng=lng, lat=lat, accuracy_m=10, ts=1, source="simulated_gps")
    args.output.mkdir(parents=True, exist_ok=True)
    for name, fix in (
        ("walk", start), ("pause", start.model_copy(update={"accuracy_m": 80})),
        ("arrival", start.model_copy(update={"lat": target.lat, "lng": target.lng})),
    ):
        update = nav.progress(route, fix)
        frame = {"type": "hud", "lines": nav.hud_lines(update, "ko"),
                 "level": "warn" if update.paused_reason or update.off_route else "nav"}
        (args.output / f"{name}.json").write_text(json.dumps(frame, ensure_ascii=False))

    # The versioned tile directory rotates. Resolve it through the published vector source.
    tileset = httpx.get("https://tiles.openfreemap.org/planet", timeout=10)
    tileset.raise_for_status()
    tiles = tileset.json()["tiles"][0]
    if not tiles.startswith("https://tiles.openfreemap.org/") or not all(p in tiles for p in ("{z}", "{x}", "{y}")):
        raise ValueError("Unexpected vector tile template")
    points = "".join(f'<trkpt lat="{y}" lon="{x}" />' for x, y in route.points)
    longitude, latitude = zip(*route.points)
    data = {"name": target.name, "distance": round(route.total_distance_m), "tiles": tiles,
            "lng": (min(longitude) + max(longitude))/2, "lat": (min(latitude) + max(latitude))/2,
            "gpx": '<gpx version="1.1" creator="SIGHT SOS" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>'
                   + points + "</trkseg></trk></gpx>"}
    project = args.output / "map"
    page = project / "pages" / "route"
    page.mkdir(parents=True, exist_ok=True)
    (page / "index.ink").write_bytes(Path(__file__).with_name("route.ink").read_bytes())
    (page / "route-data.js").write_text("export default " + json.dumps(data, ensure_ascii=False) + ";\n")
    (project / "app.json").write_text(json.dumps({"pages":["pages/route/index"], "permissions":["INTERNET"]}))
    (project / "app.js").write_text("export default {};\n")
    print(f"{len(route.points)} route points, {round(route.total_distance_m)} m, {project}")

if __name__ == "__main__":
    main()
