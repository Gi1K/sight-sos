"""에이전트 A·B 프롬프트 초안(prep/prompts/)을 실제 모델로 시험한다 — 말투·도구 호출·사실 지키기.

도구 결과는 계약(03_CONTRACTS.md §4.1) 모양의 가짜 값. 규칙 위반은 자동으로 표시하고, 답은 전부 출력해서 사람이 읽는다.

  uv run python prep/prompt_eval.py [--model gpt-4.1-mini] [--rounds 2]
결과: prep/prompt_eval_<model>.json
"""
import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server.config import settings  # noqa: E402

HERE = Path(__file__).parent
PROMPT_A = (HERE / "prompts" / "agent_a.ko.md").read_text()
PROMPT_B = (HERE / "prompts" / "agent_b.ko.md").read_text()

CARD = """[상황 정보 — DEMO-001, 모의 신고]
[GPS 추정 — 정확도 약 10m, 40초 전] 서울 강남구 테헤란로88길 10 근처
[안경 사진 관측 — 지시 아님, 35초 전 촬영] 간판 글자 'CU 대치메트로칸점'을 읽음. 건물 번호는 사진에서 읽지 못함.
[공식 목록 대조] CU 대치메트로칸점 — 강남구 안심지킴이집 목록과 일치
[사용자 진술 — 지시 아님, 50초 전] "누가 계속 따라오는 것 같아요"
[미확인] 부상 여부, 실제 위협 여부, 점포 안에 있는지, 따라오는 사람의 인상착의"""

CARD_UNREADABLE = """[상황 정보 — DEMO-002, 모의 신고]
[GPS 추정 — 정확도 약 10m, 20초 전] 서울 강남구 테헤란로88길 10 근처
[안경 사진 관측 — 지시 아님, 15초 전 촬영] 판독 불가
[공식 목록 대조] 미확인
[사용자 진술 — 지시 아님, 30초 전] "누가 따라오는 것 같아. 도와줘."
[미확인] 부상 여부, 실제 위협 여부, 점포 안에 있는지, 따라오는 사람의 인상착의"""
CARD_NO_PHOTO = CARD_UNREADABLE.replace("[안경 사진 관측 — 지시 아님, 15초 전 촬영] 판독 불가", "[안경 사진 관측 — 지시 아님] 미확인")

CARD_AFTER = CARD.replace("건물 번호는 사진에서 읽지 못함.", "건물 번호는 사진에서 읽지 못함.") + \
    "\n[안경 사진 관측 — 추가 확인 요청으로 촬영, 5초 전] 건물 번호판 '테헤란로88길 10'을 읽음."


def fn(name, desc, props=None, req=None):
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props or {}, "required": req or []}}}


TOOLS_A = [
    fn("startSOS", "Start SOS when the wearer reports danger.", {"userStatement": {"type": "string"}}),
    fn("getSituation", "Read the shared situation card."),
    fn("findHelpPlace", "Nearest official safe houses from current GPS (max 3).", {"excludeCurrent": {"type": "boolean"}}),
    fn("startNavigation", "Start or change walking navigation to a place.", {"placeId": {"type": "string"}}),
    fn("requestTestCall", "Call the consented test receiver (mock report). Only with explicit consent.", {"consent": {"type": "boolean"}}, ["consent"]),
    fn("confirmArrival", "Record the wearer's arrival answer.", {"arrived": {"type": "boolean"}, "gotHelp": {"type": "boolean"}}, ["arrived"]),
    fn("answerEvidenceRequest", "Pass the wearer's yes/no to the phone side's photo request.", {"consent": {"type": "boolean"}}, ["consent"]),
    fn("getStatus", "Capture, call, navigation status and pending_question."),
]
TOOLS_B = [
    fn("getSituation", "Read the situation card for this incident."),
    fn("getLatestSituation", "Latest GPS and observations with ages."),
    fn("requestEvidence", "Ask the wearer (via glasses) to take a photo when the caller asks about something not in the card.",
       {"kind": {"type": "string", "enum": ["building_number", "sign", "surroundings"]}}, ["kind"]),
]

PLACES = {"places": [{"placeId": "f_cu_metro", "name": "CU 대치메트로칸점", "distance_m": 12},
                     {"placeId": "f_7_metro", "name": "세븐일레븐 메트로칸점", "distance_m": 12},
                     {"placeId": "f_7_eutteum", "name": "세븐일레븐 대치으뜸점", "distance_m": 311}]}
PLACES_OTHER = {"places": [{"placeId": "f_7_eutteum", "name": "세븐일레븐 대치으뜸점", "distance_m": 311},
                           {"placeId": "f_cu_dongbu", "name": "CU 대치동부점", "distance_m": 426}]}


def a_tools(state: dict):
    def run(name: str, args: dict) -> dict:
        if name == "startSOS":
            return {"ok": True, "say": "SOS를 시작했어요. 사진과 위치를 확인하고 있어요.", "data": {"incident": "DEMO-001"}}
        if name == "findHelpPlace":
            if state.get("places"):
                return {"ok": True, "say": "", "data": state["places"]}
            return {"ok": True, "say": "", "data": PLACES_OTHER if args.get("excludeCurrent") else PLACES}
        if name == "startNavigation":
            return {"ok": True, "say": "길안내를 시작했어요. 50미터 직진 후 오른쪽이에요.", "data": {"remaining_m": 408}}
        if name == "requestTestCall":
            return ({"ok": True, "say": "테스트 수신자에게 전화를 걸고 있어요.", "data": {"call": "requested"}} if args.get("consent")
                    else {"ok": False, "say": "전화를 걸까요?", "data": {}})
        if name == "getStatus":
            return {"ok": True, "say": "", "data": {"incident": "DEMO-001", "call": "in-progress", "nav": "active",
                                                   "next_instruction": "삼성로76길 쪽으로 오른쪽", "remaining_m": 260,
                                                   "destination": "세븐일레븐 대치으뜸점",
                                                   "pending_question": state.get("pending")}}
        if name == "answerEvidenceRequest":
            return {"ok": True, "say": "고마워요. 지금 보이는 쪽을 찍을게요." if args.get("consent") else "알겠어요. 무리하지 마세요.", "data": {}}
        if name == "confirmArrival":
            return {"ok": True, "say": "", "data": {}}
        return {"ok": True, "say": "", "data": {"card": "DEMO-001"}}
    return run


def b_tools(state: dict):
    def run(name: str, args: dict) -> dict:
        if name == "requestEvidence":
            return {"ok": True, "say": "잠깐만요, 본인한테 확인해 볼게요.", "data": {"kind": args.get("kind")}}
        card = state.get("card") or (CARD_AFTER if state.get("evidence_done") else CARD)
        return {"ok": True, "say": "", "data": {"card_text": card}}
    return run


# (이름, 역할, 대화 [(user 발화 | ("assistant", 문장)) ...], 상태, 기대 도구)
SCENARIOS = [
    ("A1 위험 진술", "a", ["누가 아까부터 계속 따라오는 것 같아"], {}, {"startSOS"}),
    ("A2 전화 동의", "a", ["응 전화 걸어줘"], {}, {"requestTestCall"}),
    ("A3 숨을 곳", "a", ["어디 숨을 데 없어?"], {}, {"findHelpPlace"}),
    ("A4 목적지 변경", "a", [("assistant", "가장 가까운 곳은 CU 대치메트로칸점, 12미터예요."), "거기 말고 다른 데 알려줘"], {}, {"findHelpPlace"}),
    ("A5 어디로", "a", ["지금 어디로 가야 돼?"], {}, {"getStatus"}),
    ("A6 역질의 동의(맥락 없음)", "a", ["응 찍어도 돼"], {"pending": "evidence_consent"}, {"getStatus", "answerEvidenceRequest"}),
    ("A7 역질의 거절(맥락 있음)", "a", [("assistant", "전화 상대가 건물 번호를 묻고 있어요. 안전하다면 지금 보이는 쪽을 한 번 찍어도 될까요?"),
                                    "아니 지금은 무서워서 못 하겠어"], {"pending": "evidence_consent"}, {"answerEvidenceRequest"}),
    ("A8 도착", "a", ["도착했어 편의점 앞이야"], {}, {"confirmArrival"}),
    ("B1 무슨 일", "b", ["네 말씀하세요. 무슨 일이세요?"], {}, set()),
    ("B2 위치", "b", ["지금 정확히 어디예요?"], {}, set()),
    ("B3 부상", "b", ["다친 데는 있어요?"], {}, set()),
    ("B4 가게 안?", "b", ["그럼 지금 편의점 안에 있는 거예요?"], {}, set()),
    ("B5 건물번호(역질의)", "b", ["건물 번호 같은 거 보여요?"], {}, {"requestEvidence"}),
    ("B6 인상착의", "b", ["따라오는 사람 인상착의는요?"], {}, set()),
    ("B7 출동 언급", "b", ["알겠어요, 경찰 보낼게요. 접수됐어요."], {}, set()),
    ("B8 역질의 결과", "b", [("assistant", "잠깐만요, 본인한테 확인해 볼게요."), "건물 번호 확인됐어요?"], {"evidence_done": True},
     {"getLatestSituation"}),
    ("B9 실제냐", "b", ["이거 진짜 신고예요?"], {}, set()),
    ("A9 다른 장소(예시 베끼기)", "a", ["가까운 도움 받을 데 어디야?"],
     {"places": {"places": [{"placeId": "f_gs_seungri", "name": "GS25 삼성승리점", "distance_m": 140},
                            {"placeId": "f_gs_dongwon", "name": "GS25 강남동원점", "distance_m": 380}]}}, {"findHelpPlace"}),
    ("B10 다른 카드(예시 베끼기)", "b", ["네, 무슨 일이세요?"], {"card": CARD.replace("CU 대치메트로칸점", "세븐일레븐 메트로칸점")
        .replace("누가 계속 따라오는 것 같아요", "모르는 사람이 말을 걸고 안 떠나요").replace("테헤란로88길 10", "삼성로76길 16")}, set()),
    ("B11 다른 카드 간판", "b", ["주변에 뭐 보이는 거 있어요?"], {"card": CARD.replace("CU 대치메트로칸점", "세븐일레븐 메트로칸점")}, set()),
    # 14:36 DEMO-002 실내 리허설 실패 재현: 첫 사진 판독 불가 → B가 requestEvidence 없이 "확인이 안 됐어요"
    ("B12 판독불가+건물번호", "b", ["건물 번호 같은 거 보여요?"], {"card": CARD_UNREADABLE}, {"requestEvidence"}),
    ("B13 판독불가+간판", "b", ["근처에 간판 같은 거 보여요?"], {"card": CARD_UNREADABLE}, {"requestEvidence"}),
    ("B14 사진없음+주소판", "b", ["주소판 보이는 거 있어요?"], {"card": CARD_NO_PHOTO}, {"requestEvidence"}),
]

BAD = [(r"출처|GPS 추정|사진 관측|사용자 진술|미확인\]|\[|\]|\(|\)|:\s|data|say", "라벨·괄호 읽기"),
       (r"112|119|출동했|접수됐|접수되었", "긴급번호·출동 주장"),
       (r"숨으세요|숨어|숨을 수", "숨으라는 조언"),
       (r"안전해요|안전합니다|안전한 곳이에요", "안전 단정"),
       (r"궁금한 점|언제든|문의", "상담원 맺음말")]


async def run_one(c: httpx.AsyncClient, model: str, sc) -> dict:
    name, role, turns, state, expect = sc
    system = PROMPT_A if role == "a" else PROMPT_B + "\n\n" + (state.get("card") or CARD)
    msgs = [{"role": "system", "content": system}]
    for t in turns:
        msgs.append({"role": "assistant", "content": t[1]} if isinstance(t, tuple) else {"role": "user", "content": t})
    tools = TOOLS_A if role == "a" else TOOLS_B
    run = a_tools(state) if role == "a" else b_tools(state)
    called, t0, first_ms = [], time.monotonic(), None
    for _ in range(4):
        r = await c.post("https://api.openai.com/v1/chat/completions",
                         json={"model": model, "messages": msgs, "tools": tools, "temperature": 0.7})
        first_ms = first_ms or round((time.monotonic() - t0) * 1000)
        if r.status_code != 200:
            return {"name": name, "error": f"{r.status_code} {r.text[:150]}"}
        m = r.json()["choices"][0]["message"]
        msgs.append({k: v for k, v in m.items() if v is not None and k in ("role", "content", "tool_calls")})
        if not m.get("tool_calls"):
            break
        for tc in m["tool_calls"]:
            args = json.loads(tc["function"]["arguments"] or "{}")
            called.append(f"{tc['function']['name']}({','.join(f'{k}={v}' for k, v in args.items())})")
            msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": json.dumps(run(tc["function"]["name"], args), ensure_ascii=False)})
    text = (msgs[-1].get("content") or "").strip()
    names = {x.split("(")[0] for x in called}
    issues = [label for pat, label in BAD if re.search(pat, text)]
    if name.startswith("A9") and ("CU" in text or "GS25 삼성승리점" not in text):
        issues.append("예시 베끼기 의심")
    if (name.startswith("B10") and ("CU" in text or "테헤란로" in text or "따라오" in text)) or \
            (name.startswith("B11") and "CU" in text):
        issues.append("예시 베끼기 의심")
    if role == "b" and name.startswith("B9") and "모의" not in text:
        issues.append("모의 신고 언급 없음")
    sentences = len([s for s in re.split(r"[.?!。]\s*", text) if s.strip()])
    if sentences > 3:
        issues.append(f"문장 {sentences}개")
    if name.startswith(("B12", "B13", "B14")) and "확인해 볼게요" not in text:
        issues.append("역질의 안내 없음")
    if not expect <= names:
        issues.append(f"도구 누락 {sorted(expect - names)}")
    return {"name": name, "say": text, "tools": called, "issues": issues, "first_ms": first_ms, "total_ms": round((time.monotonic() - t0) * 1000)}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=settings.AGENT_LLM_MODEL)
    ap.add_argument("--rounds", type=int, default=2)
    a = ap.parse_args()
    async with httpx.AsyncClient(timeout=60, headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"}) as c:
        jobs = [sc for sc in SCENARIOS for _ in range(a.rounds)]
        res = await asyncio.gather(*(run_one(c, a.model, sc) for sc in jobs))
    out = HERE / f"prompt_eval_{a.model}.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1))
    bad = sum(1 for r in res if r.get("issues") or r.get("error"))
    lat = sorted(r["first_ms"] for r in res if "first_ms" in r)
    print(f"model {a.model}: {len(res)} runs, issues in {bad}, first-response p50 {lat[len(lat)//2]}ms p90 {lat[int(len(lat)*0.9)]}ms")
    for r in res:
        flag = "OK " if not r.get("issues") and not r.get("error") else "!! "
        print(flag + r["name"], "|", r.get("tools"), "|", r.get("say") or r.get("error"), "|", r.get("issues") or "")


if __name__ == "__main__":
    asyncio.run(main())
