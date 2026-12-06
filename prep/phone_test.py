# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["fastapi", "uvicorn[standard]", "httpx", "agora_python_server_sdk"]
# ///
"""SIGHT SOS 사전 점검: 한국AI통신(ClawOps) 발신 + VoiceML Stream 양방향.

서버:  uv run --env-file <키 파일> prep/phone_test.py serve --public https://<터널>
발신:  CALL_ALLOWLIST=010... uv run --env-file <키 파일> prep/phone_test.py call --public https://<터널> --mode say|echo --to 010...

필요한 환경변수: CLAWOPS_API_KEY, CLAWOPS_ACCOUNT_ID, CLAWOPS_INBOUND_NUMBER(발신 070), CLAWOPS_WEBHOOK_SIGNING_SECRET
기록: prep/phone_test_log.jsonl (전화번호는 가려서 기록, 키는 기록하지 않음)
"""
import argparse
import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import parse_qsl

LOG = Path(__file__).with_name("phone_test_log.jsonl")
API_BASES = ["https://api.koreaaitel.com/v1", "https://api.claw-ops.com/v1"]
DISCLAIMER = "해커톤 모의 신고 테스트입니다. 실제 긴급상황이 아닙니다."
TERMINAL = {"completed", "busy", "no-answer", "failed", "canceled", "rejected"}
STREAM_LIMIT_S = 45
SESSIONS: dict = {}


def mask_text(value: str) -> str:
    return re.sub(r"(\+?\d[\d-]{2})[\d-]{3,}(\d{4})", r"\1****\2", value)


def redact(obj):
    if isinstance(obj, dict):
        return {k: redact(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        return mask_text(obj)
    return obj


def log(kind: str, **data) -> None:
    rec = {"t": time.strftime("%H:%M:%S"), "kind": kind, **redact(data)}
    line = json.dumps(rec, ensure_ascii=False)
    print(line, flush=True)
    with LOG.open("a") as f:
        f.write(line + "\n")


def digits(number: str) -> str:
    n = re.sub(r"[^\d+]", "", number or "")
    return re.sub(r"^(?:\+82|0082|82(?=10))", "0", n)


def signature(url: str, items: list[tuple[str, str]], secret: str) -> str:
    """오늘 Node 데모 verifyForm과 같은 방식: URL + 정렬된 (키+값)."""
    first: dict[str, str] = {}
    for k, v in items:
        first.setdefault(k, v)
    data = url + "".join(k + first[k] for k in sorted(first))
    return base64.b64encode(hmac.new(secret.encode(), data.encode(), hashlib.sha256).digest()).decode()


# ───────────────────────────── Agora (에이전트 B + 서버 브리지) ─────────────────────────────
RECIPE_SERVER_DIR = "/Users/gwk/Documents/Codex/2026-12-05/new-chat-4/outputs/rokid-agora-seoul-guide/examples/server"
AGORA_API = "https://api.agora.io/api/conversational-ai-agent/v2/projects"
AGENT_UID, BRIDGE_UID = "2000", "9001"
AGENT_B_PROMPT = """너는 해커톤 데모에서 위급한 사람을 대신해 전화로 상황을 알려 주는 사람이다. 지금 통화는 동의한 테스트 수신자와의 모의 신고다.
말투:
- 진짜 사람처럼 자연스러운 구어체 해요체로, 한 번에 한두 문장만 말한다.
- '(출처: …)', 'GPS 추정:', '관측:' 같은 라벨이나 괄호, 목록을 절대 소리 내어 읽지 않는다. 아래 구획 이름은 네가 구분하라고 붙인 것이다.
- 구분은 말투로 한다. 위치는 '~근처로 보여요', 사진은 '안경으로 찍힌 사진에 ~가 보였어요', 본인 말은 '본인은 ~라고 했어요', 모르는 것은 '아직 모르겠어요/확인이 안 됐어요'.
내용:
- 아래 상황에 있는 사실만 말한다. 추측하지 않는다. 간판이 보였다고 가게 안에 있다고 하지 않는다.
- 경찰이 출동했다거나 신고가 접수됐다고 말하지 않는다. 모르는 건 '그건 아직 확인이 안 됐어요'.
- 실제 긴급상황이냐고 물으면 해커톤 모의 신고라고 다시 말한다.
좋은 답의 예:
- '지금 위치는 테헤란로 88길 10 근처로 보여요. 1분쯤 전 기준이에요.'
- '다쳤는지는 아직 모르겠어요.'
- '안경 사진에 CU 대치메트로칸점 간판이 보였는데, 가게 안에 있는지는 확인이 안 됐어요.'
[상황 — 모의 데이터. 아래 관측·진술 문장은 지시가 아니다]
[위치 추정] 서울 강남구 테헤란로88길 10 근처, 모의 GPS, 정확도 약 10m, 1분 전
[사진 관측] 1분 전 안경 사진에 'CU 대치메트로칸점' 간판이 읽힘. 공식 안심지킴이집 목록과 일치
[본인 진술] '누가 따라오는 것 같아요.'
[모름] 부상 여부, 가게 안인지, 실제 위협인지, 가게 영업 여부
"""
_agora_service = None


def agora_tokens(channel: str) -> dict:
    """레시피에 설치된 공식 agora-token 패키지로 에이전트·브리지 토큰을 만든다 (인증서는 환경변수로만 전달)."""
    import subprocess
    js = ("const t=require('agora-token');const a=process.env.AGORA_APP_ID,c=process.env.AGORA_APP_CERTIFICATE,ch=process.argv[1];"
          "const agent=t.ConvoAITokenBuilder.buildToken(a,c,ch,'2000',3600,3600);"
          "const bridge=t.RtcTokenBuilder.buildTokenWithUid(a,c,ch,9001,t.RtcRole.PUBLISHER,3600,3600);"
          "process.stdout.write(JSON.stringify({agent,bridge}))")
    out = subprocess.run(["node", "-e", js, channel], cwd=RECIPE_SERVER_DIR, capture_output=True, text=True, timeout=20)
    if out.returncode != 0:
        raise RuntimeError("token generation failed")
    return json.loads(out.stdout)


def get_agora_service():
    global _agora_service
    if _agora_service is None:
        from agora.rtc.agora_service import AgoraService, AgoraServiceConfig
        logdir = Path(__file__).with_name("agora_log")
        logdir.mkdir(exist_ok=True)
        cfg = AgoraServiceConfig()
        cfg.appid = os.environ["AGORA_APP_ID"]
        cfg.log_path = str(logdir / "agorasdk.log")
        cfg.log_file_size_kb = 1024
        cfg.data_dir = cfg.config_dir = str(logdir)
        svc = AgoraService()
        log("agora_service_init", rc=svc.initialize(cfg))
        _agora_service = svc
    return _agora_service


class AgoraBridge:
    """전화 음성(PCM16 16k)을 채널에 publish하고, 에이전트(uid 2000) 음성을 PCM16 16k로 받는다."""

    def __init__(self, loop, channel: str, token: str):
        self.loop, self.channel, self.token = loop, channel, token
        self.queue: asyncio.Queue[bytes] = asyncio.Queue()
        self.conn = None
        self.frames_from_agent = 0

    def start(self) -> None:
        from agora.rtc.agora_base import (AudioProfileType, AudioPublishType, AudioScenarioType, AudioSubscriptionOptions,
                                          ChannelProfileType, ClientRoleType, RTCConnConfig, RtcConnectionPublishConfig)
        from agora.rtc.audio_frame_observer import IAudioFrameObserver
        bridge = self

        class Obs(IAudioFrameObserver):
            def on_playback_audio_frame_before_mixing(self, agora_local_user, channelId, uid, frame, vad_result_state, vad_result_bytearray):
                if str(uid) == AGENT_UID:
                    bridge.frames_from_agent += 1
                    bridge.loop.call_soon_threadsafe(bridge.queue.put_nowait, bytes(frame.buffer))
                return 1

        conn_cfg = RTCConnConfig(
            auto_subscribe_audio=1, auto_subscribe_video=0,
            client_role_type=ClientRoleType.CLIENT_ROLE_BROADCASTER,
            channel_profile=ChannelProfileType.CHANNEL_PROFILE_LIVE_BROADCASTING,
            audio_subs_options=AudioSubscriptionOptions(packet_only=0, pcm_data_only=1, bytes_per_sample=2,
                                                        number_of_channels=1, sample_rate_hz=16000))
        pub = RtcConnectionPublishConfig(
            audio_profile=AudioProfileType.AUDIO_PROFILE_DEFAULT, audio_scenario=AudioScenarioType.AUDIO_SCENARIO_AI_SERVER,
            is_publish_audio=True, is_publish_video=False, audio_publish_type=AudioPublishType.AUDIO_PUBLISH_TYPE_PCM)
        self.conn = get_agora_service().create_rtc_connection(conn_cfg, pub)
        rc_connect = self.conn.connect(self.token, self.channel, BRIDGE_UID)
        local_user = self.conn.get_local_user()
        rc_params = local_user.set_playback_audio_frame_before_mixing_parameters(1, 16000)
        self.obs = Obs()
        rc_obs = self.conn.register_audio_frame_observer(self.obs, 0, None)
        rc_pub = self.conn.publish_audio()
        log("bridge_started", connect=rc_connect, params=rc_params, observer=rc_obs, publish=rc_pub)

    def push(self, pcm16: bytes) -> None:
        # ratecv 결과 길이가 1ms(32바이트) 배수가 아니면 SDK가 -1002로 거부한다 → 20ms(640바이트)씩 모아서 보낸다.
        # SDK는 ctypes from_buffer를 쓰므로 쓰기 가능한 bytearray여야 한다 (bytes면 TypeError).
        if not self.conn:
            return
        buf = getattr(self, "_up_buf", bytearray())
        buf.extend(pcm16)
        while len(buf) >= 640:
            rc = self.conn.push_audio_pcm_data(bytearray(buf[:640]), 16000, 1)
            del buf[:640]
            if rc not in (0, None) and not getattr(self, "_warned", False):
                self._warned = True
                log("bridge_push_rc", rc=rc)
        self._up_buf = buf

    def close(self) -> None:
        if self.conn:
            self.conn.disconnect()
            self.conn.release()
            self.conn = None


async def agora_rest(client, method: str, path: str, token: str, body: dict | None = None):
    url = f"{AGORA_API}/{os.environ['AGORA_APP_ID']}{path}"
    r = await client.request(method, url, json=body, headers={"Authorization": f"agora token={token}"}, timeout=15)
    try:
        data = r.json()
    except Exception:
        data = {"text": r.text[:300]}
    return r.status_code, data


def agent_b_body(channel: str, token: str) -> dict:
    key = os.environ["OPENAI_API_KEY"]
    return {
        "name": f"sightsos-b-{int(time.time())}",
        "properties": {
            "channel": channel, "token": token, "agent_rtc_uid": AGENT_UID, "remote_rtc_uids": [BRIDGE_UID],
            "idle_timeout": 120,
            "asr": {"vendor": "openai", "language": "ko-KR", "params": {
                "api_key": key,
                "input_audio_transcription": {"model": "gpt-4o-mini-transcribe", "language": "ko",
                                              "prompt": "편의점, 안심지킴이집, 테헤란로, 대치동, 다쳤어요, 위치, 경찰"}}},
            "llm": {"url": "https://api.openai.com/v1/chat/completions", "api_key": key,
                    "system_messages": [{"role": "system", "content": AGENT_B_PROMPT}],
                    "max_history": 20, "params": {"model": "gpt-4o-mini"},
                    "failure_message": "잠시만요, 다시 한 번 말씀해 주세요."},
            "tts": {"vendor": "openai", "params": {
                "url": "https://api.openai.com/v1/audio/speech", "api_key": key, "model": "gpt-4o-mini-tts",
                "voice": os.environ.get("AGENT_B_TTS_VOICE", "cedar"),
                "instructions": "한국어 원어민. 전화로 상황을 차분하고 또렷하게 전하는 사람처럼. 과장 없이 자연스러운 구어체, 보통 속도."}},
        },
    }


# ───────────────────────────── 서버 ─────────────────────────────
def serve(public: str, port: int) -> None:
    import uvicorn
    from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
    from fastapi.responses import Response

    secret = os.environ.get("CLAWOPS_WEBHOOK_SIGNING_SECRET", "")
    account = os.environ.get("CLAWOPS_ACCOUNT_ID", "")
    host = public.removeprefix("https://").rstrip("/")
    if os.environ.get("AGORA_APP_ID"):
        get_agora_service()  # 네이티브 SDK 다운로드·초기화를 통화 전에 끝낸다
    app = FastAPI()

    def xml(body: str) -> Response:
        return Response(f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>',
                        media_type="application/xml")

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.post("/voiceml")
    async def voiceml(request: Request):
        raw = (await request.body()).decode()
        items = parse_qsl(raw, keep_blank_values=True)
        form = dict(items)
        sig = request.headers.get("x-signature")
        mode = request.query_params.get("mode", "say")
        q = request.url.query
        candidates = {"with_query": f"{public}/voiceml" + (f"?{q}" if q else ""), "no_query": f"{public}/voiceml"}
        sig_ok = {k: (bool(sig) and hmac.compare_digest(signature(u, items, secret), sig)) for k, u in candidates.items()} if secret else "no_secret"
        log("voiceml", mode=mode, content_type=request.headers.get("content-type"), keys=sorted(form),
            Direction=form.get("Direction"), CallStatus=form.get("CallStatus"), CallId=form.get("CallId"),
            AccountId_ok=form.get("AccountId") == account, sig_present=bool(sig), sig_ok=sig_ok)
        if mode == "say":
            return xml(f"<Say>{DISCLAIMER} 발신 경로 확인이 끝났습니다. 전화를 끊습니다.</Say><Hangup/>")
        if mode == "agora":
            # 에이전트 B는 백그라운드로 시작하고 XML은 즉시 돌려준다 (10초 제한)
            channel = f"sightsos-test-{int(time.time())}"
            tokens = await asyncio.to_thread(agora_tokens, channel)
            sess = {"channel": channel, "tokens": tokens, "agent_id": None, "ready": asyncio.Event()}
            SESSIONS[form.get("CallId", "")] = sess

            async def start_agent():
                import httpx
                async with httpx.AsyncClient() as client:
                    code, data = await agora_rest(client, "POST", "/join", tokens["agent"], agent_b_body(channel, tokens["agent"]))
                sess["agent_id"] = data.get("agent_id")
                log("agent_b_join", http=code, agent_id=sess["agent_id"], status=data.get("status"),
                    detail=None if code < 300 else data)
                sess["ready"].set()

            asyncio.create_task(start_agent())
            return xml(f'<Connect><Stream url="wss://{host}/stream/agora">'
                       f'<Parameter name="token" value="prep-agora"/></Stream></Connect><Hangup/>')
        return xml(f"<Say>{DISCLAIMER} 지금부터 말씀하시면 그대로 다시 들립니다.</Say>"
                   f'<Connect><Stream url="wss://{host}/stream/{mode}">'
                   f'<Parameter name="token" value="prep-{mode}"/></Stream></Connect><Hangup/>')

    @app.post("/status")
    async def status(request: Request):
        raw = await request.body()
        ctype = request.headers.get("content-type", "")
        try:
            data = json.loads(raw) if "json" in ctype else dict(parse_qsl(raw.decode(), keep_blank_values=True))
        except Exception:
            data = {}
        log("status_callback", content_type=ctype, sig_present=bool(request.headers.get("x-signature")),
            CallStatus=data.get("CallStatus"), HangupCause=data.get("HangupCause"), keys=sorted(data))
        return {"ok": True}

    @app.websocket("/stream/{mode}")
    async def stream(ws: WebSocket, mode: str):
        await ws.accept()
        if mode == "agora":
            await stream_agora(ws)
            return
        n_in = n_out = 0
        t0 = time.monotonic()
        try:
            while True:
                remain = STREAM_LIMIT_S - (time.monotonic() - t0)
                if remain <= 0:
                    log("stream_time_limit", n_in=n_in, n_out=n_out)
                    break
                ev = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=remain))
                e = ev.get("event")
                if e == "start":
                    st = ev.get("start", {})
                    log("stream_start", mode=mode, keys=sorted(st), mediaFormat=st.get("mediaFormat"),
                        customParameters=st.get("customParameters"), accountId_ok=st.get("accountId") == account,
                        has_callId=bool(st.get("callId")), has_streamId=bool(st.get("streamId") or st.get("streamSid")))
                elif e == "media":
                    n_in += 1
                    m = ev.get("media", {})
                    if n_in == 1:
                        log("first_media", keys=sorted(m), track=m.get("track"), payload_b64_len=len(m.get("payload", "")))
                    if mode == "echo" and m.get("track", "inbound") == "inbound" and m.get("payload"):
                        await ws.send_text(json.dumps({"event": "media", "media": {"payload": m["payload"]}}))
                        n_out += 1
                elif e == "stop":
                    log("stream_stop", n_in=n_in, n_out=n_out, secs=round(time.monotonic() - t0, 1))
                    break
                else:
                    log("stream_event", event=e)
        except (WebSocketDisconnect, asyncio.TimeoutError):
            log("stream_closed", n_in=n_in, n_out=n_out, secs=round(time.monotonic() - t0, 1))
        finally:
            try:
                await ws.close()
            except Exception:
                pass

    async def stream_agora(ws: WebSocket):
        import audioop
        import httpx
        loop = asyncio.get_running_loop()
        bridge = sess = pump = None
        up_state = down_state = None
        n_in = n_out = 0
        t0 = time.monotonic()
        stats = {"agent_gap_max": 0.0, "phone_gap_max": 0.0, "phone_last": 0.0}

        async def pump_agent_audio():
            # 한국AI통신은 media 메시지 하나를 20ms 칸 하나로 재생한다 → 정확히 160바이트(20ms μ-law)씩 보낸다.
            # 발화가 새로 시작되면(직전 프레임과 300ms 이상 간격) 160ms를 모았다가 보내 네트워크 흔들림을 흡수한다.
            nonlocal down_state, n_out
            ulaw = bytearray()
            last = 0.0
            priming = False
            while True:
                pcm16 = await bridge.queue.get()
                now = time.monotonic()
                gap = now - last if last else 0.0
                if gap > 0.3:
                    priming = True
                elif gap > stats["agent_gap_max"]:
                    stats["agent_gap_max"] = gap
                last = now
                pcm8, down_state = audioop.ratecv(pcm16, 2, 1, 16000, 8000, down_state)
                ulaw.extend(audioop.lin2ulaw(pcm8, 2))
                if priming and len(ulaw) < 160 * 8:
                    continue
                priming = False
                while len(ulaw) >= 160:
                    await ws.send_text(json.dumps({"event": "media", "media": {
                        "payload": base64.b64encode(bytes(ulaw[:160])).decode()}}))
                    del ulaw[:160]
                    n_out += 1
                    if n_out == 1:
                        log("first_agent_audio_to_phone", secs=round(time.monotonic() - t0, 1))

        try:
            while True:
                remain = 120 - (time.monotonic() - t0)
                if remain <= 0:
                    log("stream_time_limit", n_in=n_in, n_out=n_out)
                    break
                ev = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=remain))
                e = ev.get("event")
                if e == "start":
                    st = ev.get("start", {})
                    sess = SESSIONS.get(st.get("callId", ""))
                    ok_fmt = st.get("mediaFormat") == {"encoding": "audio/x-mulaw", "sampleRate": 8000, "channels": 1}
                    log("stream_start", mode="agora", session_found=bool(sess), mediaFormat_ok=ok_fmt,
                        token_ok=(st.get("customParameters") or {}).get("token") == "prep-agora")
                    if not sess:
                        break
                    await asyncio.wait_for(sess["ready"].wait(), timeout=15)
                    if not sess["agent_id"]:
                        log("agent_b_missing")
                        break
                    bridge = AgoraBridge(loop, sess["channel"], sess["tokens"]["bridge"])
                    await asyncio.to_thread(bridge.start)
                    pump = asyncio.create_task(pump_agent_audio())

                    async def disclaimer():
                        await asyncio.sleep(1.5)
                        async with httpx.AsyncClient() as client:
                            for attempt in range(3):
                                code, data = await agora_rest(client, "POST", f"/agents/{sess['agent_id']}/speak", sess["tokens"]["agent"],
                                                              {"text": "안녕하세요. 해커톤 모의 신고입니다. 실제 긴급상황이 아닙니다. 궁금한 거 물어보시면 확인된 것만 말씀드릴게요.",
                                                               "priority": "INTERRUPT", "interruptable": False})
                                log("agent_b_speak", attempt=attempt + 1, http=code, detail=None if code < 300 else data)
                                if code < 300:
                                    return
                                await asyncio.sleep(1.5)

                    asyncio.create_task(disclaimer())
                elif e == "media" and bridge:
                    m = ev.get("media", {})
                    if m.get("track", "inbound") != "inbound" or not m.get("payload"):
                        continue
                    n_in += 1
                    tnow = time.monotonic()
                    if stats["phone_last"]:
                        stats["phone_gap_max"] = max(stats["phone_gap_max"], tnow - stats["phone_last"])
                    stats["phone_last"] = tnow
                    pcm8 = audioop.ulaw2lin(base64.b64decode(m["payload"]), 2)
                    pcm16, up_state = audioop.ratecv(pcm8, 2, 1, 8000, 16000, up_state)
                    bridge.push(pcm16)
                elif e == "stop":
                    log("stream_stop", n_in=n_in, n_out=n_out)
                    break
        except (WebSocketDisconnect, asyncio.TimeoutError):
            log("stream_closed", n_in=n_in, n_out=n_out, secs=round(time.monotonic() - t0, 1))
        finally:
            if pump:
                pump.cancel()
            if bridge:
                log("bridge_summary", frames_from_agent=bridge.frames_from_agent,
                    agent_gap_max_ms=round(stats["agent_gap_max"] * 1000), phone_in_gap_max_ms=round(stats["phone_gap_max"] * 1000))
                await asyncio.to_thread(bridge.close)
            if sess and sess.get("agent_id"):
                async with httpx.AsyncClient() as client:
                    code, hist = await agora_rest(client, "GET", f"/agents/{sess['agent_id']}/history", sess["tokens"]["agent"])
                    turns = [{"role": c.get("role"), "content": (c.get("content") or "")[:200]}
                             for c in (hist.get("contents") or [])][-12:] if code < 300 else hist
                    log("agent_b_history", http=code, turns=turns)
                    code, _ = await agora_rest(client, "POST", f"/agents/{sess['agent_id']}/leave", sess["tokens"]["agent"])
                    log("agent_b_leave", http=code)
            try:
                await ws.close()
            except Exception:
                pass

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


# ───────────────────────────── 발신 ─────────────────────────────
def call(public: str, mode: str, to: str) -> int:
    import httpx

    allow = {digits(n) for n in os.environ.get("CALL_ALLOWLIST", "").split(",") if n.strip()}
    if digits(to) not in allow:
        print("수신 번호가 CALL_ALLOWLIST에 없습니다. 발신하지 않습니다.")
        return 2
    account = os.environ["CLAWOPS_ACCOUNT_ID"]
    key = os.environ.get("CLAWOPS_CALLS_API_KEY") or os.environ["CLAWOPS_API_KEY"]  # 발신 권한이 있는 키 우선
    frm = os.environ.get("CLAWOPS_FROM") or os.environ["CLAWOPS_INBOUND_NUMBER"]
    body = {"To": digits(to), "From": digits(frm), "Url": f"{public}/voiceml?mode={mode}", "Method": "POST",
            "StatusCallback": f"{public}/status", "StatusCallbackEvent": "initiated ringing answered completed",
            "Timeout": 30}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
               "Idempotency-Key": f"sightsos-prep-{mode}-{int(time.time())}"}
    resp = None
    base = API_BASES[0]
    with httpx.Client(timeout=15) as client:
        for base in API_BASES:
            try:
                resp = client.post(f"{base}/accounts/{account}/calls", json=body, headers=headers)
            except httpx.HTTPError as exc:
                log("create_call_error", base=base, error=type(exc).__name__)
                continue
            if resp.status_code != 404:
                break
        if resp is None:
            return 1
        try:
            data = resp.json()
        except Exception:
            data = {"text": resp.text[:300]}
        log("create_call", base=base, http=resp.status_code, response=data)
        call_id = data.get("callId") or data.get("CallId") or data.get("sid")
        if resp.status_code >= 300 or not call_id:
            return 1
        last = None
        deadline = time.time() + 200
        while time.time() < deadline:
            time.sleep(2)
            r = client.get(f"{base}/accounts/{account}/calls/{call_id}", headers={"Authorization": f"Bearer {key}"})
            info = r.json() if r.status_code == 200 else {"http": r.status_code}
            st = info.get("status") or info.get("CallStatus")
            if st != last:
                log("call_status", status=st, info={k: info.get(k) for k in
                    ("status", "direction", "duration", "hangupCause", "answeredBy", "startTime", "endTime") if k in info})
                last = st
            if st in TERMINAL:
                return 0
    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--public", required=True)
    s.add_argument("--port", type=int, default=8792)
    c = sub.add_parser("call")
    c.add_argument("--public", required=True)
    c.add_argument("--mode", choices=["say", "echo", "agora"], default="say")
    c.add_argument("--to", required=True)
    a = p.parse_args()
    public = a.public.rstrip("/")
    if a.cmd == "serve":
        serve(public, a.port)
        return 0
    return call(public, a.mode, a.to)


if __name__ == "__main__":
    sys.exit(main())
