"""강남구청 공식 안심지킴이집 목록(116곳) → TMAP 주소 좌표 → data/raw/safety_houses_gangnam.csv

전국안심지킴이집표준데이터(data.go.kr/15034535)를 못 받을 때의 대체·보강 데이터.
열 이름을 표준데이터와 맞춰서 ws5 `scripts/build_facilities.py`가 같은 코드로 읽을 수 있다.

  uv run python prep/build_safehouse_seed.py
"""
import asyncio
import csv
import html
import re
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server.config import ROOT, settings  # noqa: E402

SRC = "https://www.gangnam.go.kr/contents/womansafe/2/view.do?mid=ID06_04162204"
OUT = ROOT / "data" / "raw" / "safety_houses_gangnam.csv"
COLS = ["점포명", "시도명", "시군구명", "소재지도로명주소", "위도", "경도", "여성안심지킴이집전화번호", "관할경찰서명", "운영여부",
        "브랜드", "행정동", "좌표종류", "좌표매칭", "출처"]


def parse(page: str) -> list[list[str]]:
    table = next(t for t in re.findall(r"<table.*?</table>", page, re.S) if "대치메트로칸점" in t)
    body = re.search(r"<tbody.*?</tbody>", table, re.S).group(0)
    rows = []
    for tr in re.findall(r"<tr.*?</tr>", body, re.S):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", td)).strip() for td in re.findall(r"<td.*?</td>", tr, re.S)]
        if len(cells) >= 4:
            rows.append(cells[-4:])  # 브랜드, 점포명, 행정동, 주소 (앞에 번호 열이 있으면 버림)
    return rows


async def geocode(c: httpx.AsyncClient, sem: asyncio.Semaphore, addr: str) -> tuple[str, str, str, str]:
    base = addr.split(",")[0].strip()  # 상세(층·호·건물명) 앞까지
    if "강남구" not in base:  # 원문에 구가 빠진 행 보정 ("서울특별시 남부순환로…")
        base = base.replace("서울특별시 ", "서울특별시 강남구 ", 1)
    async with sem:  # TMAP 무료는 초당 요청 수 제한(429) → 하나씩, 429면 물러났다가 재시도
        for wait in (0, 1, 2, 4, 8):
            await asyncio.sleep(wait + 0.35)
            r = await c.get("https://apis.openapi.sk.com/tmap/geo/fullAddrGeo",
                            params={"version": 1, "coordType": "WGS84GEO", "fullAddr": base})
            if r.status_code != 429:
                break
    if r.status_code != 200:
        return "", "", "", f"HTTP{r.status_code}"
    coords = (r.json().get("coordinateInfo") or {}).get("coordinate") or []
    if not coords:
        return "", "", "", "none"
    k = coords[0]
    if k.get("newLatEntr") and k.get("newLonEntr"):
        return k["newLatEntr"], k["newLonEntr"], "입구", k.get("newMatchFlag", "")
    if k.get("newLat"):
        return k["newLat"], k["newLon"], "건물", k.get("newMatchFlag", "")
    return k.get("lat", ""), k.get("lon", ""), "지번", k.get("matchFlag", "")


async def main() -> None:
    async with httpx.AsyncClient(timeout=15, headers={"appKey": settings.TMAP_APP_KEY}) as c:
        page = (await c.get(SRC, headers={"User-Agent": "Mozilla/5.0"})).text
        rows = parse(page)
        print("목록 행:", len(rows))
        sem = asyncio.Semaphore(1)
        done = {}
        if OUT.exists():  # 이미 받은 좌표는 다시 요청하지 않는다 (일일 한도 절약)
            for d in csv.DictReader(OUT.open(encoding="utf-8-sig")):
                if d["위도"]:
                    done[d["소재지도로명주소"]] = (d["위도"], d["경도"], d["좌표종류"], d["좌표매칭"])
        async def get(addr: str):
            return done.get(addr) or await geocode(c, sem, addr)
        geos = await asyncio.gather(*(get(r[3]) for r in rows))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    miss = 0
    with OUT.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        for (brand, name, dong, addr), (lat, lng, kind, flag) in zip(rows, geos):
            miss += not lat
            w.writerow([f"{brand} {name}", "서울특별시", "강남구", addr, lat, lng, "", "", "", brand, dong, kind, flag,
                        "강남구청 여성안전 안심지킴이집 목록 (gangnam.go.kr)"])
    print(f"저장: {OUT.relative_to(ROOT)} — {len(rows)}곳, 좌표 없음 {miss}곳")
    for r, g in zip(rows, geos):
        if "메트로칸" in r[1] or not g[0]:
            print(" ", r[0], r[1], r[3], "→", g)


if __name__ == "__main__":
    asyncio.run(main())
