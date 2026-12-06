"""가짜 안경으로 SOS → 역질의 → 목적지 변경 → 착용자 도착 확인을 검증한다."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import sys
import time
from pathlib import Path

import httpx

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.fake_glasses import HEADERS, LOCAL_SERVER, connected, monitored
from server.config import settings


class CheckFailed(Exception):
    """토큰과 응답 본문을 출력하지 않는 검증 오류."""


def require(condition, message):
    if not condition:
        raise CheckFailed(message)


@asynccontextmanager
async def step(name, limit=10):
    start = time.monotonic()
    try:
        async with asyncio.timeout(limit):
            yield
    except Exception as exc:
        reason = str(exc) if isinstance(exc, CheckFailed) else type(exc).__name__
        print(f"FAIL  {time.monotonic() - start:5.2f}s  {name} · {reason}", flush=True)
        raise
    else:
        print(f"PASS  {time.monotonic() - start:5.2f}s  {name}", flush=True)


class Scenario:
    def __init__(self, http):
        self.http = http
        self.incident_id = None

    async def state(self):
        response = await self.http.get("/api/state")
        require(response.status_code == 200, f"/api/state HTTP {response.status_code}")
        return response.json()

    async def incident(self):
        inc = (await self.state()).get("incident") or {}
        if self.incident_id:
            require(inc.get("incident_id") == self.incident_id, "시험 도중 인시던트가 바뀌었습니다.")
        return inc

    async def until(self, predicate):
        while True:
            inc = await self.incident()
            if predicate(inc):
                return inc
            await asyncio.sleep(.1)

    async def tool(self, role, name, **args):
        params = {"incident": self.incident_id} if role == "b" else None
        response = await self.http.post(f"/tools/{role}/{name}", params=params, json=args)
        require(response.status_code == 200, f"{name} HTTP {response.status_code}")
        result = response.json()
        require(result.get("ok") is True, f"{name}가 ok=true를 반환하지 않았습니다.")
        return result["data"]

    async def check_card(self, visual_id):
        card = (await self.incident())["card"]
        visual = card.get("visual") or {}
        require(card["incident_id"] == self.incident_id and visual.get("request_id") == visual_id,
                "서버 카드가 이번 인시던트의 업로드와 다릅니다.")
        data = await self.tool("b", "getSituation")
        # B 도구는 §8에 따라 관측값만 구획 안에 노출한다. 요청 ID와 버전은 /api/state에 있다.
        photo = (data.get("observed") or {}).get("photo")
        require(isinstance(photo, dict), "B 도구 응답에 사진 관측이 없습니다.")
        require(all(photo.get(key) == visual.get(key) for key in ("texts", "purpose", "source", "readable")),
                "B가 받은 OCR·촬영 목적·출처·판독 여부가 현재 카드와 다릅니다.")
        return card

    async def exercise(self, glasses, call):
        async with step("안경 hello_ack 및 모의 GPS"):
            await glasses.ack.wait()
            while not (await self.state()).get("last_gps"):
                await asyncio.sleep(.1)
        async with step("SOS 시작"):
            await self.tool("a", "startSOS", userStatement="누가 따라오는 것 같아. 도와줘.")
            inc = await self.until(lambda i: bool(i.get("incident_id")))
            self.incident_id = inc["incident_id"]
            print(f"      {self.incident_id}", flush=True)
        async with step("첫 사진 업로드 및 카드 판독", 20):
            inc = await self.until(lambda i: i.get("capture_status") in ("analyzed", "failed"))
            require(inc["capture_status"] == "analyzed", "첫 사진 판독 실패")
            first_id = inc["card"]["visual"]["request_id"]
            while first_id not in glasses.captures:
                await asyncio.sleep(.05)
            require(glasses.captures[first_id] == ("initial", True), "첫 카드가 이번 업로드와 다릅니다.")
        async with step("B가 같은 사진의 상황 카드 수신"):
            card = await self.check_card(first_id)
            version = card["session_version"]
        async with step("B 건물번호 요청 → A 착용자 동의"):
            await self.tool("b", "requestEvidence", kind="building_number")
            asked = await self.until(lambda i: any(e["kind"] == "building_number" and e["status"] == "asked_wearer"
                                                   for e in i["evidence"]))
            request = next(e for e in reversed(asked["evidence"]) if e["status"] == "asked_wearer")
            require(len(glasses.captures) == 1, "착용자가 동의하기 전에 추가 촬영했습니다.")
            glasses.photo = "addr"
            await self.tool("a", "answerEvidenceRequest", consent=True)
        async with step("새 주소판 사진 → 카드 버전 증가 → B 재조회", 20):
            def answered(i):
                return any(e["request_id"] == request["request_id"] and e["status"] in
                           ("answered", "failed", "declined", "expired") for e in i["evidence"])

            inc = await self.until(answered)
            evidence = next(e for e in inc["evidence"] if e["request_id"] == request["request_id"])
            require(evidence["status"] == "answered", "역질의가 사진 관측으로 완료되지 않았습니다.")
            fresh = inc["card"]["visual"]
            fresh_id = fresh["request_id"]
            while fresh_id not in glasses.captures:
                await asyncio.sleep(.05)
            require(fresh_id != first_id and fresh["purpose"] == "evidence"
                    and fresh_id == evidence["observation_request_id"]
                    and glasses.captures.get(fresh_id) == ("evidence", True), "새 촬영과 역질의 ID가 다릅니다.")
            card = await self.check_card(fresh_id)
            require(card["session_version"] > version, "관측 후 카드 버전이 증가하지 않았습니다.")
            require(fresh["readable"], "훈련 주소판을 읽지 못했습니다.")
        if call:
            async with step("동의된 테스트 통화 요청"):
                await self.tool("a", "requestTestCall", consent=True)
                inc = await self.until(lambda i: i["call"]["status"] != "none")
                require(inc["call"]["status"] in ("requested", "queued", "initiated", "ringing", "in-progress", "completed"),
                        "테스트 통화 요청 실패")
        else:
            print("SKIP              전화 요청 (--call 미지정)", flush=True)
        async with step("첫 목적지 HUD 및 가상 보행", 20):
            places = (await self.tool("a", "findHelpPlace"))["places"]
            require(places, "길안내 후보 없음")
            # 기본 좌표의 가장 가까운 두 시설은 이미 도착 반경 안이다.
            first = next((p for p in places if p["distance_m"] > 40), places[0])
            first_target = await self.navigate(glasses, first)
            for _ in range(4):
                await glasses.walk(first_target)
                await asyncio.sleep(.2)
        async with step("다른 건물의 목적지 선택 → 카드·HUD 교체", 20):
            places = (await self.tool("a", "findHelpPlace", excludeCurrent=True))["places"]
            require(places and all(p["placeId"] != first_target["id"] for p in places), "현재 목적지를 제외한 후보 필요")
            # 가능하면 도착 전 보행을 볼 수 있는 후보를 선택한다.
            candidate = next((p for p in places if p["distance_m"] > 40), places[0])
            second = await self.navigate(glasses, candidate)
            require(second["road_address"].split(",")[0].strip() != first_target["road_address"].split(",")[0].strip(),
                    "두 목적지가 같은 건물입니다.")
        async with step("10m씩 가상 보행 → 도착 확인 대기", 70):
            while True:
                inc = await self.incident()
                if inc["nav"]["status"] == "arrived_pending_confirm":
                    break
                require(inc["nav"]["status"] != "confirmed", "착용자 응답 없이 도착을 확정했습니다.")
                await glasses.walk(second)
                await asyncio.sleep(.2)
            require(inc["card"]["destination_place_id"] == second["id"], "새 목적지에 대한 도착이어야 합니다.")
        async with step("착용자의 도착 확인"):
            await self.tool("a", "confirmArrival", arrived=True)
            inc = await self.until(lambda i: i["nav"]["status"] == "confirmed")
            if not call:
                require(inc["call"]["status"] == "none", "무발신 실행 중 통화 상태가 변경됐습니다.")

    async def navigate(self, glasses, place):
        since = glasses.hud_seq
        place_id = place["placeId"]
        await self.tool("a", "startNavigation", placeId=place_id)
        inc = await self.until(lambda i: (i["nav"]["target"] or {}).get("id") == place_id
                               and i["card"]["destination_place_id"] == place_id)
        target = inc["nav"]["target"]
        # §5의 16자 제한으로 시설명 끝이 잘린 경우도 확인한다.
        def matches(line):
            offset = line.find(target["name"][:1])
            if offset == -1:
                return False
            visible = line[offset:].removesuffix("…").rstrip()
            truncated = len(line) == 16 or line.endswith("…")
            return target["name"] in line or (truncated and len(visible) >= 5 and target["name"].startswith(visible))

        while not any(n > since and any(matches(line) for line in lines) for n, lines, _ in glasses.huds):
            await asyncio.sleep(.05)
        return target


async def run(server, token, secret, call=False):
    async with httpx.AsyncClient(base_url=server, headers={**HEADERS, "X-Tool-Secret": secret}, timeout=10) as http:
        scenario = Scenario(http)
        async with step("새 시험 서버 상태"):
            state = await scenario.state()
            require(not state.get("glasses_connected") and not state.get("incident"),
                    "기존 안경 또는 인시던트가 있습니다. 빈 시험 세션에서 실행하세요.")
            if not call:
                require(not state["settings"].get("auto_call"), "무발신 시나리오에는 AUTO_CALL=0이 필요합니다.")
            require(state["settings"]["evidence_enabled"], "역질의가 꺼져 있습니다.")
            if state["settings"]["gps_mode"] != "live":
                print("INFO              고정 모의 GPS 사용 중 · 보행 좌표가 멈추면 GPS_MODE=live로 시험하세요.")
        async with step("가짜 안경 WebSocket 세션", 160):
            async with connected(server, token, http, display=False) as (glasses, workers):
                await monitored(scenario.exercise(glasses, call), workers)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", default=LOCAL_SERVER)
    parser.add_argument("--call", action="store_true", help="수신·녹음 동의가 있는 테스트 통화 요청을 포함")
    args = parser.parse_args()
    try:
        asyncio.run(run(args.server, settings.GLASSES_TOKEN, settings.TOOL_SECRET, args.call))
    except (KeyboardInterrupt, Exception):
        return 1
    print("PASS  전체 시나리오")
    return 0


if __name__ == "__main__":
    sys.exit(main())
