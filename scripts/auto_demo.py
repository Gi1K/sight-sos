"""One-command narrated indoor rehearsal, local PHONE_MODE=sim only."""

import argparse
import asyncio
from collections import Counter
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import webbrowser

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from scripts.e2e_fake import Scenario
from scripts.fake_glasses import HEADERS, LOCAL_SERVER, connected, monitored
from scripts.gps_replay import timed_points
from server.config import ROOT, settings
from server.services import agora_agents
from server.services.card import sanitize
from server.services.facilities import haversine_m
from server.services.phone_call import OPENING

DIR = ROOT / "runtime" / "auto_demo"
URL = LOCAL_SERVER + "/demo?mode=record&voice=1&input=training"
ORIGIN = (37.505071, 127.064157)  # 제니스타워 TMAP 입구, WS5 실측
TARGET = "f_be5ce8e4"  # 세븐일레븐 대치으뜸점


class Journal:
    def __init__(self, *, real_glasses=False):
        self.id = uuid.uuid4().hex
        self.real_glasses = real_glasses
        self.events = []
        self.glasses_captions = []
        self.write(True)

    def write(self, active):
        with tempfile.NamedTemporaryFile(dir=DIR, mode="w", encoding="utf-8", delete=False) as tmp:
            json.dump({"run": self.id, "active": active, "events": self.events}, tmp, ensure_ascii=False)
        os.replace(tmp.name, DIR / "current.json")

    def add(self, role, text):
        # Keep long replies in word order; every field follows the contract's 60-character limit.
        caption = []
        for part in re.findall(r".{1,60}(?:\s+|$)|.{1,60}", " ".join(str(text).split())):
            clean = sanitize(part)
            if clean:
                if self.real_glasses and role == "a":
                    caption.append(clean)
                    continue
                event = {"seq": len(self.events) + 1, "role": role, "text": clean}
                if self.real_glasses:
                    event["glasses"] = True
                    # Native captions stay outside the Mac audio queue, including on older open screens.
                    if not self.events:
                        event["glasses_captions"] = self.glasses_captions
                self.events.append(event)
        if caption:
            self.glasses_captions.append(" ".join(caption))
        self.write(True)
        return len(self.events)

    async def heard(self, seq, timeout=50):
        mark = DIR / f"{self.id}.played"
        async with asyncio.timeout(timeout):
            while not mark.exists() or int(mark.read_text()) < seq:
                await asyncio.sleep(0.15)


def open_player(run_id):
    url = URL + "#run=" + run_id
    mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    chrome = str(mac) if mac.is_file() else shutil.which("google-chrome") or shutil.which("chromium")
    if chrome:
        subprocess.Popen(
            [
                chrome,
                "--no-first-run",
                "--no-default-browser-check",
                "--autoplay-policy=no-user-gesture-required",
                "--disable-background-timer-throttling",
                "--start-maximized",
                f"--user-data-dir={DIR / 'chrome'}",
                "--app=" + url,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    elif not webbrowser.open(url):
        raise RuntimeError(f"브라우저에서 {URL} 열고 소리 켜기를 눌러 주세요.")


class Narration:
    def __init__(self, journal, path, offset, scenario):
        self.voice, self.path, self.offset, self.scenario = journal, path, offset, scenario
        self.history = []
        self.logged = Counter()
        self.from_history = Counter()
        self.opened = False

    def b_line(self, text, source):
        # speak receipts and Agora history may describe the same utterance.
        key = sanitize(text)
        if not key:
            return
        own, other = (
            (self.logged, self.from_history) if source == "log" else (self.from_history, self.logged)
        )
        own[key] += 1
        if own[key] > other[key]:
            self.voice.add("b", text)

    def turns(self, turns):
        lines = [
            t["content"]
            for t in turns
            if isinstance(t, dict)
            and t.get("role") == "assistant"
            and isinstance(t.get("content"), str)
            and t["content"].strip()
        ]
        if not lines:
            return
        n = min(len(self.history), len(lines))
        while n and self.history[-n:] != lines[:n]:
            n -= 1
        for line in lines[n:]:
            self.b_line(line, "history")
        self.history = lines

    def log_updates(self):
        if not self.path.exists():
            return
        with self.path.open("rb") as log:
            log.seek(self.offset)
            for raw in log:
                if not raw.endswith(b"\n"):
                    break
                self.offset += len(raw)
                e = json.loads(raw)
                name = e.get("event")
                if name == "announce":
                    self.voice.add("a", e["text"])
                elif name == "callee_said" and e.get("simulated"):
                    self.voice.add("callee", e["text"])
                elif name == "phone_opening_spoken" and not self.opened:
                    self.opened = True
                    self.b_line(OPENING["ko"], "log")
                elif name == "evidence_reply" and e.get("sent"):
                    self.b_line(e["text"], "log")
                elif name == "agent_b_history":
                    self.turns(e.get("turns", []))

    async def follow(self):
        next_history = 0
        while True:
            self.log_updates()
            if time.monotonic() >= next_history:
                i = await self.scenario.incident()
                aid = i["call"].get("agent_b_id")
                if aid and i["call"]["status"] == "in-progress":
                    try:
                        async with asyncio.timeout(2):
                            result = await agora_agents._rest(
                                "GET",
                                f"/agents/{aid}/history",
                                agora_agents.b_channel(i["seq"]),
                                agora_agents.B_UID,
                            )
                        self.turns(result.get("contents", []))
                    except (httpx.HTTPError, TimeoutError, agora_agents.AgoraError):
                        pass  # The terminal history is also written to this incident's log.
                next_history = time.monotonic() + 1.5
            await asyncio.sleep(0.18)


async def demo_input(http, route, **body):
    response = await http.post(
        f"/api/demo/{route}", json=body, headers={"X-Glasses-Token": settings.GLASSES_TOKEN}
    )
    response.raise_for_status()
    result = response.json()
    if result.get("ok") is not True:
        raise RuntimeError(f"/api/demo/{route} 거절")
    return result


async def watch_captures(scene, expected_id):
    """The physical glasses keep their socket. Use the capture IDs published by the flow."""
    submitted = set()
    while True:
        state = await scene.state()
        if not state.get("glasses_connected"):
            raise RuntimeError("실안경 연결이 끊겼습니다.")
        incident = state.get("incident")
        if incident:
            if incident["incident_id"] != expected_id:
                raise RuntimeError("실안경 시연 중 인시던트가 바뀌었습니다.")
            pending = []
            if incident["capture_status"] == "pending":
                pending.append((incident.get("capture_request_id"), "cu"))
            pending.extend(
                (e.get("observation_request_id"), "addr")
                for e in incident["evidence"]
                if e["status"] == "capturing"
            )
            for request_id, which in pending:
                if request_id and request_id not in submitted:
                    await demo_input(scene.http, "photo", request_id=request_id, which=which)
                    submitted.add(request_id)
        await asyncio.sleep(0.1)


async def send_position(glasses, scene, lat, lng):
    if glasses is None:
        await demo_input(scene.http, "gps", lat=lat, lng=lng, accuracy_m=8)
    else:
        glasses.lat, glasses.lng = lat, lng
        await glasses.send_fix()


async def walk(glasses, scene):
    async with asyncio.timeout(14):
        while True:
            result = (await scene.http.get("/api/nav/route")).raise_for_status().json()
            if (
                result["incident_id"] == scene.incident_id
                and result["place_id"] == TARGET
                and result["coordinates"]
            ):
                break
            await asyncio.sleep(0.25)
    points = tuple(tuple(p) for p in result["coordinates"])
    length = sum(
        haversine_m(lat, lng, next_lat, next_lng)
        for (lng, lat), (next_lng, next_lat) in zip(points, points[1:])
    )
    print(f"제니스타워 입구 → 세븐일레븐 대치으뜸점 · TMAP {length:.0f}m · 120초 보행 재생", flush=True)
    previous = 0
    for elapsed, (lng, lat) in timed_points(points, length / 120):
        await asyncio.sleep(elapsed - previous)
        previous = elapsed
        if haversine_m(lat, lng, points[-1][1], points[-1][0]) < 40:
            async with asyncio.timeout(45):
                await scene.until(lambda i: bool(i["call"].get("dispatch_ack_at")))
        await send_position(glasses, scene, lat, lng)


async def wearer_tool(scene, voice, name, **arguments):
    response = await scene.http.post(f"/tools/a/{name}", json=arguments)
    response.raise_for_status()
    result = response.json()
    if result.get("ok") is not True:
        raise RuntimeError(f"{name} 거절")
    if result.get("say") and voice.real_glasses:
        # demo/say calls announce, whose log supplies the caption exactly once.
        spoken = await demo_input(scene.http, "say", text=result["say"])
        if not spoken.get("agent_a"):
            raise RuntimeError("실안경 에이전트 A의 음성 세션이 없습니다.")
    elif result.get("say"):
        voice.add("a", result["say"])


async def perform(glasses, scene, voice, logfile, offset, use_open_screen):
    if glasses is not None:
        await asyncio.wait_for(glasses.ack.wait(), 7)
    await send_position(glasses, scene, *ORIGIN)
    async with asyncio.timeout(5):
        while True:
            gps = (await scene.state()).get("last_gps") or {}
            if (gps.get("lat"), gps.get("lng")) == ORIGIN:
                break
            await asyncio.sleep(0.1)
    statement = "도와줘, 누가 따라와"
    print("착용자 첫 발화 재생 대기", flush=True)
    first_line = voice.add("wearer", statement)
    if not use_open_screen:
        # Reuse a presentation screen that is already playing instead of opening a second speaker.
        try:
            await voice.heard(first_line, timeout=5)
        except TimeoutError:
            open_player(voice.id)
    await voice.heard(first_line, timeout=35)
    if (await scene.state())["settings"].get("phone_mode") != "sim":
        raise RuntimeError("SOS 직전 서버의 모의 통화 모드를 확인할 수 없습니다.")
    await wearer_tool(scene, voice, "startSOS", userStatement=statement)
    i = await scene.incident()
    scene.incident_id = i["incident_id"]
    print("SOS", scene.incident_id, flush=True)
    narration = Narration(voice, logfile, offset, scene)
    follower = asyncio.create_task(narration.follow())
    walker = None
    try:
        if (i["nav"].get("target") or {}).get("id") != TARGET:
            await scene.tool("a", "startNavigation", placeId=TARGET)
        walker = asyncio.create_task(walk(glasses, scene))
        async with asyncio.timeout(22):
            first = await scene.until(lambda i: i["capture_status"] in ("analyzed", "failed"))
            if first["capture_status"] != "analyzed":
                raise RuntimeError("CU 첫 사진 판독 실패")
        if voice.real_glasses:
            if (first["card"].get("visual") or {}).get("source") != "fixture":
                raise RuntimeError("첫 사진이 CU 훈련 표지로 반영되지 않았습니다.")
        else:
            glasses.photo = "addr"  # data/photos/sign_addr.png → JPEG
        async with asyncio.timeout(90):
            asked = await scene.until(
                lambda i: (
                    i.get("pending_question") == "evidence_consent"
                    and any(e["status"] == "asked_wearer" for e in i["evidence"])
                )
            )
        request = next(e for e in reversed(asked["evidence"]) if e["status"] == "asked_wearer")
        print("건물번호 확인 요청 · 착용자 동의 재생", flush=True)
        await voice.heard(voice.add("wearer", "응, 찍어도 돼"), timeout=42)
        await wearer_tool(scene, voice, "answerEvidenceRequest", consent=True)
        async with asyncio.timeout(22):
            answered = await scene.until(
                lambda i: any(
                    e["request_id"] == request["request_id"]
                    and e["status"] == "answered"
                    and e.get("reply_sent_at")
                    for e in i["evidence"]
                )
            )
        if voice.real_glasses:
            evidence = next(e for e in answered["evidence"] if e["request_id"] == request["request_id"])
            if not any(
                v["request_id"] == evidence["observation_request_id"] and v["source"] == "fixture"
                for v in answered["card"]["visual_history"]
            ):
                raise RuntimeError("역질의 답변에 주소판 훈련 표지가 반영되지 않았습니다.")
        print("주소판 판독 · B에 새 관측 전달", flush=True)
        await walker
        async with asyncio.timeout(10):
            await scene.until(lambda i: i["nav"]["status"] == "arrived_pending_confirm")
        await voice.heard(voice.add("wearer", "도착했어"), timeout=35)
        await wearer_tool(scene, voice, "confirmArrival", arrived=True)
        async with asyncio.timeout(25):
            final = await scene.until(
                lambda i: i["nav"]["status"] == "confirmed" and i["call"]["status"] == "completed"
            )
        if follower.done():
            follower.result()
        narration.log_updates()
        if not final["call"].get("call_id", "").startswith("SIM-"):
            raise RuntimeError("모의 통화 ID 확인 실패")
        roles = {event["role"] for event in voice.events}
        if voice.glasses_captions:
            roles.add("a")
        if roles != {"wearer", "a", "b", "callee"}:
            raise RuntimeError("네 역할의 음성 이벤트가 모두 확인되지 않았습니다.")
        await voice.heard(len(voice.events), timeout=30)
        print(
            "PASS",
            scene.incident_id,
            "· 모의 출동 확인 · 도착 확인 · 통화",
            final["call"]["status"],
            "· Mac 음성",
            len(voice.events),
            "개 재생",
            flush=True,
        )
        if voice.real_glasses:
            print(f"실안경 A 안내 자막 {len(voice.glasses_captions)}개", flush=True)
    finally:
        for task in (follower, walker):
            if task:
                task.cancel()
        await asyncio.gather(*(t for t in (follower, walker) if t), return_exceptions=True)


async def main(use_open_screen, *, real_glasses=False):
    started = time.monotonic()
    async with httpx.AsyncClient(
        base_url=LOCAL_SERVER, headers={**HEADERS, "X-Tool-Secret": settings.TOOL_SECRET}, timeout=8
    ) as http:
        scene = Scenario(http)
        state = await scene.state()
        cfg = state["settings"]
        if (
            cfg.get("phone_mode") != "sim"
            or not cfg.get("auto_call")
            or not cfg.get("dispatch_relay")
            or not cfg.get("evidence_enabled")
            or cfg.get("gps_mode") != "live"
            or cfg.get("nav_mode") != "tmap"
        ):
            raise RuntimeError(
                "서버에 sim·AUTO_CALL=1·DISPATCH_RELAY=1·EVIDENCE_ENABLED=1·GPS_MODE=live·NAV_MODE=tmap이 필요합니다."
            )
        call = ((state.get("incident") or {}).get("call") or {}).get("status")
        if real_glasses:
            if not state.get("glasses_connected"):
                raise RuntimeError("실안경을 연결한 뒤 --glasses를 실행하세요.")
            if not (state.get("agent_a") or {}).get("id"):
                raise RuntimeError("실안경의 에이전트 A 음성 세션 등록을 기다려 주세요.")
            paths = (await http.get("/openapi.json")).raise_for_status().json()["paths"]
            if any(
                "post" not in paths.get("/api/demo/" + name, {}) for name in ("gps", "say", "photo", "stop")
            ):
                raise RuntimeError("공유 서버에 실안경 시연 API가 아직 올라오지 않았습니다.")
        elif state.get("glasses_connected"):
            raise RuntimeError("안경 연결이 사용 중입니다.")
        if call in {
            "requested",
            "queued",
            "initiated",
            "ringing",
            "in-progress",
        }:
            raise RuntimeError("통화가 사용 중입니다.")
        (await http.get("/api/demo-voice")).raise_for_status()
        result = (
            (await http.post("/api/reset", headers={"X-Glasses-Token": settings.GLASSES_TOKEN}))
            .raise_for_status()
            .json()
        )
        if not result["ok"]:
            raise RuntimeError("초기화 실패")
        logfile = ROOT / "runtime" / "logs" / f"DEMO-{result['next_seq']:03}.jsonl"
        offset = logfile.stat().st_size if logfile.exists() else 0
        voice = Journal(real_glasses=real_glasses)
        try:
            print("녹화 화면", URL, flush=True)
            async with asyncio.timeout(215):
                if real_glasses:
                    camera = asyncio.create_task(watch_captures(scene, logfile.stem))
                    try:
                        await monitored(
                            perform(None, scene, voice, logfile, offset, use_open_screen), (camera,)
                        )
                    finally:
                        camera.cancel()
                        await asyncio.gather(camera, return_exceptions=True)
                else:
                    async with connected(
                        LOCAL_SERVER, settings.GLASSES_TOKEN, http, photo="cu", gps="mock", display=False
                    ) as (g, workers):
                        await monitored(perform(g, scene, voice, logfile, offset, use_open_screen), workers)
        finally:
            try:
                if real_glasses:
                    await demo_input(http, "stop")
            finally:
                voice.write(False)
        print(f"총 {time.monotonic() - started:.1f}초", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--glasses", action="store_true", help="연결된 실안경에서 HUD와 A 음성을 출력")
    parser.add_argument(
        "--use-open-screen", action="store_true", help="이미 연 로컬 OBS/브라우저의 voice=1 화면 사용"
    )
    args = parser.parse_args()
    DIR.mkdir(parents=True, exist_ok=True)
    with (DIR / "driver.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.exit(1, "자동 시연이 이미 진행 중입니다.\n")
        try:
            asyncio.run(main(args.use_open_screen, real_glasses=args.glasses))
        except KeyboardInterrupt:
            parser.exit(130, "시연 중지\n")
        except RuntimeError as exc:
            parser.exit(1, f"FAIL {exc}\n")
        except Exception as exc:
            parser.exit(1, f"FAIL {type(exc).__name__} · 자막·소리 켜기와 서버 상태를 확인하세요.\n")
