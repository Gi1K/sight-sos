"""발표용 지표 (L8) — 인시던트 로그에서 "실제로 걸린 시간"을 뽑는다. 읽기 전용, 외부 접속 없음.

  uv run python scripts/metrics.py                 # runtime/logs/DEMO-*.jsonl 전부
  uv run python scripts/metrics.py DEMO-003        # 특정 인시던트 (이름 또는 경로)
  uv run python scripts/metrics.py --last          # 가장 최근 실행 1건만
  uv run python scripts/metrics.py --json          # 기계가 읽는 출력

서버를 다시 띄우면 DEMO-001부터 다시 세므로 한 파일에 여러 실행이 들어 있을 수 있다 → `sos` 이벤트마다 실행 1건으로 나눈다.
측정 구간 (모두 서버 시각 `t`, ms):
- SOS → 첫 카드       sos → 첫 card(purpose=initial)                 (사진 판독까지)
- SOS → 발신 요청     sos → call_requested                           (착용자 동의 포함)
- 발신 요청 → 연결    call_requested → call_status(status=in-progress)
- 역질의 왕복         evidence_done.round_trip_ms                    (B가 물은 순간 → 새 관측을 B에게 전달)
- 브리지 프레임 간격  phone_bridge_closed의 in_gap_max_ms / out_gap_max_ms (발화 중 최대, ws2 브리지)
- 브리지 안 대기      phone_bridge_closed의 queue_wait_max_ms (Agora에서 받은 뒤 전화 쪽으로 꺼낼 때까지)
- 전화 스트림         phone_stream_end의 first_out_s(스트림 시작 → B 첫 음성), frames_in/out, clears, secs,
                      backlog_max_s(전화 쪽으로 아직 못 내보낸 B 음성의 최대 길이) (ws6 /ws/phone)
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "runtime" / "logs"


def read_events(path: Path) -> list[dict]:
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue  # 쓰는 도중 잘린 줄
        if isinstance(rec, dict) and isinstance(rec.get("t"), (int, float)) and rec.get("event"):
            events.append(rec)
    return events


def split_runs(events: list[dict]) -> list[list[dict]]:
    runs: list[list[dict]] = []
    for e in events:
        if e["event"] == "sos":
            runs.append([])
        if runs:
            runs[-1].append(e)
    return runs


def _first(run: list[dict], event: str, **match) -> dict | None:
    return next((e for e in run if e["event"] == event and all(e.get(k) == v for k, v in match.items())), None)


def _delta(a: dict | None, b: dict | None) -> int | None:
    return int(b["t"] - a["t"]) if a and b and b["t"] >= a["t"] else None


def summarize(incident: str, run: list[dict]) -> dict:
    sos = run[0]
    card = _first(run, "card", purpose="initial")
    requested = _first(run, "call_requested")
    after_req = run[run.index(requested):] if requested else []
    connected = _first(after_req, "call_status", status="in-progress")
    evidence = [{"status": e.get("status"), "round_trip_ms": e.get("round_trip_ms")}
                for e in run if e["event"] == "evidence_done"]
    trips = [e["round_trip_ms"] for e in evidence if isinstance(e["round_trip_ms"], (int, float))]
    bridges = [e for e in run if e["event"] == "phone_bridge_closed"]
    streams = [e for e in run if e["event"] == "phone_stream_end"]
    stream = streams[-1] if streams else {}
    ends = [e for e in run if e["event"] == "call_status" and e.get("status") in
            ("completed", "busy", "no-answer", "failed", "canceled", "rejected")]
    return {
        "incident": incident,
        "sos_at": int(sos["t"]),
        "trigger": sos.get("trigger"),
        "sos_to_first_card_ms": _delta(sos, card),
        "first_card_readable": card.get("readable") if card else None,
        "vlm_latency_ms": card.get("latency_ms") if card else None,
        "sos_to_call_requested_ms": _delta(sos, requested),
        "call_requested_to_connected_ms": _delta(requested, connected),
        "sos_to_call_connected_ms": _delta(sos, connected),
        "call_end": ends[-1].get("status") if ends else None,
        "evidence": evidence,
        "evidence_round_trip_ms": min(trips) if trips else None,
        "bridge_in_gap_max_ms": max((b.get("in_gap_max_ms") or 0 for b in bridges), default=None),
        "bridge_out_gap_max_ms": max((b.get("out_gap_max_ms") or 0 for b in bridges), default=None),
        "bridge_queue_wait_max_ms": max((b.get("queue_wait_max_ms") or 0 for b in bridges), default=None),
        "phone_first_audio_s": stream.get("first_out_s"),
        "phone_frames_in": stream.get("frames_in"),
        "phone_frames_out": stream.get("frames_out"),
        "phone_clears": stream.get("clears"),
        "phone_stream_secs": stream.get("secs"),
        "phone_backlog_max_s": stream.get("backlog_max_s"),
        "bridge_seconds_in": sum(b.get("seconds_in") or 0 for b in bridges) if bridges else None,
        "bridge_dropped_in": sum(b.get("dropped_in") or 0 for b in bridges) if bridges else None,
    }


def collect(paths: list[Path]) -> list[dict]:
    rows = []
    for p in paths:
        for run in split_runs(read_events(p)):
            rows.append(summarize(p.stem, run))
    rows.sort(key=lambda r: r["sos_at"])
    return rows


def resolve(names: list[str], log_dir: Path) -> list[Path]:
    if not names:
        return sorted(log_dir.glob("DEMO-*.jsonl"))
    out = []
    for n in names:
        p = Path(n)
        if not p.exists():
            p = log_dir / (n if n.endswith(".jsonl") else f"{n}.jsonl")
        if not p.exists():
            raise FileNotFoundError(n)
        out.append(p)
    return out


def secs(ms) -> str:
    return "—" if ms is None else f"{ms / 1000:.1f}s"


def gap(ms) -> str:
    return "—" if ms is None else f"{ms}ms"


def table(rows: list[dict]) -> str:
    head = ["인시던트", "시각", "SOS→첫 카드", "SOS→발신 요청", "요청→연결", "B 첫 음성", "역질의 왕복",
            "브리지 간격(수신/송신)", "브리지 대기", "전화 대기열"]
    import time
    body = []
    for r in rows:
        ev = secs(r["evidence_round_trip_ms"])
        if r["evidence"] and r["evidence_round_trip_ms"] is None:
            ev = "기록 없음"
        elif len(r["evidence"]) > 1:
            ev += f" (×{len(r['evidence'])})"
        card = secs(r["sos_to_first_card_ms"]) + ("" if r["first_card_readable"] in (True, None) else " (판독 불가)")
        bridge = "—" if r["bridge_in_gap_max_ms"] is None else f"{gap(r['bridge_in_gap_max_ms'])} / {gap(r['bridge_out_gap_max_ms'])}"
        body.append([r["incident"], time.strftime("%H:%M:%S", time.localtime(r["sos_at"] / 1000)), card,
                     secs(r["sos_to_call_requested_ms"]), secs(r["call_requested_to_connected_ms"]),
                     "—" if r["phone_first_audio_s"] is None else f"{r['phone_first_audio_s']:.1f}s", ev, bridge,
                     gap(r["bridge_queue_wait_max_ms"]),
                     "—" if r["phone_backlog_max_s"] is None else f"{r['phone_backlog_max_s']:.1f}s"])

    def width(s: str) -> int:  # 한글은 두 칸
        return sum(2 if ord(c) > 0x1100 else 1 for c in s)

    cols = [max(width(row[i]) for row in [head] + body) for i in range(len(head))]
    fmt = lambda row: "  ".join(c + " " * (cols[i] - width(c)) for i, c in enumerate(row)).rstrip()
    lines = [fmt(head), "  ".join("─" * c for c in cols)] + [fmt(b) for b in body]
    best = lambda key: min((r[key] for r in rows if r[key] is not None), default=None)
    lines += ["", f"실행 {len(rows)}건 · 가장 빠른 값: 첫 카드 {secs(best('sos_to_first_card_ms'))}, "
                  f"통화 연결(SOS부터) {secs(best('sos_to_call_connected_ms'))}, 역질의 왕복 {secs(best('evidence_round_trip_ms'))}"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="SIGHT SOS 인시던트 지표")
    p.add_argument("incidents", nargs="*", help="DEMO-003 또는 jsonl 경로 (생략하면 전부)")
    p.add_argument("--dir", type=Path, default=LOG_DIR)
    p.add_argument("--last", action="store_true", help="가장 최근 실행 1건만")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        rows = collect(resolve(a.incidents, a.dir))
    except FileNotFoundError as e:
        print(f"로그를 찾을 수 없습니다: {e}", file=sys.stderr)
        return 2
    if a.last:
        rows = rows[-1:]
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    elif rows:
        print(table(rows))
    else:
        print("아직 SOS 기록이 없습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
