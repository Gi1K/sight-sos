"""Build the Seoul facility registry from the official CSV available locally."""

import csv
import hashlib
import io
import json
import math
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
OUTPUT = ROOT / "data" / "facilities.json"
NATIONAL_CSV = RAW_DIR / "safety_houses.csv"
GANGNAM_CSV = RAW_DIR / "safety_houses_gangnam.csv"
NATIONAL_SOURCE = "data.go.kr/15034535"
GANGNAM_SOURCE = "gangnam.go.kr/contents/womansafe/2/view.do?mid=ID06_04162204"
DEMO_STORES = ("CU 대치메트로칸점", "세븐일레븐 메트로칸점")


def read_rows(path: Path) -> list[dict[str, str]]:
    try:
        content = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        content = path.read_text(encoding="cp949")
    return list(csv.DictReader(io.StringIO(content)))


def operating_value(value: str) -> bool | None:
    value = "".join(value.casefold().split())
    if value in {"y", "true", "1", "예", "운영", "운영중", "영업중"}:
        return True
    if value in {"n", "false", "0", "아니오", "미운영", "운영종료", "폐업"}:
        return False
    return None


def build_registry(rows: list[dict[str, str]], source: str) -> list[dict]:
    facilities = {}
    for row in rows:
        if row["시도명"].strip() != "서울특별시":
            continue
        try:
            lat, lng = float(row["위도"]), float(row["경도"])
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(lat) and math.isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180):
            continue

        name = row["점포명"].strip()
        address = row["소재지도로명주소"].strip()
        if not name or not address:
            continue
        facility_id = "f_" + hashlib.sha1((name + address).encode("utf-8")).hexdigest()[:8]
        facilities.setdefault(facility_id, {
            "id": facility_id,
            "name": name,
            "road_address": address,
            "lat": lat,
            "lng": lng,
            "phone": (row.get("여성안심지킴이집전화번호") or "").strip() or None,
            "police": (row.get("관할경찰서명") or "").strip() or None,
            "operating": operating_value(row.get("운영여부") or ""),
            "source": source,
        })
    return list(facilities.values())


def main() -> None:
    path, source = (NATIONAL_CSV, NATIONAL_SOURCE) if NATIONAL_CSV.exists() else (GANGNAM_CSV, GANGNAM_SOURCE)
    rows = read_rows(path)
    statuses = Counter(row.get("운영여부") or "" for row in rows)
    print(f"입력 {path.name} · 운영여부 원본 {dict(statuses)}")
    facilities = build_registry(rows, source)
    OUTPUT.write_text(json.dumps(facilities, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(facilities)}곳 저장 · {OUTPUT.relative_to(ROOT)}")

    for name in DEMO_STORES:
        addresses = [f["road_address"] for f in facilities if f["name"] == name]
        print(f"{name} · {', '.join(addresses) if addresses else '목록에 없음'}")


if __name__ == "__main__":
    main()
