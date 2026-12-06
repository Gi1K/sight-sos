"""scripts/metrics.py — 가짜 인시던트 로그로 지표 계산 확인."""
import json

from scripts import metrics

T0 = 1_796_000_000_000


def write(path, events):
    path.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")


def full_run(t0):
    return [
        {"t": t0, "event": "sos", "trigger": "voice"},
        {"t": t0 + 1, "event": "card", "version": 1},                                   # 사진 전 카드는 세지 않는다
        {"t": t0 + 2300, "event": "card", "purpose": "initial", "readable": True, "latency_ms": 1800},
        {"t": t0 + 6000, "event": "call_requested", "mode": "agora_bridge"},
        {"t": t0 + 7000, "event": "call_status", "status": "ringing"},
        {"t": t0 + 11500, "event": "call_status", "status": "in-progress"},
        {"t": t0 + 30000, "event": "evidence_requested", "kind": "building_number", "request_id": "e1"},
        {"t": t0 + 41000, "event": "card", "purpose": "evidence", "readable": True},
        {"t": t0 + 41000, "event": "evidence_done", "request_id": "e1", "status": "answered", "round_trip_ms": 11000},
        {"t": t0 + 60000, "event": "phone_bridge_closed", "in_gap_max_ms": 83, "out_gap_max_ms": 41,
         "seconds_in": 20.5, "dropped_in": 0, "queue_wait_max_ms": 4},
        {"t": t0 + 59900, "event": "phone_stream_end", "frames_in": 2400, "frames_out": 1025, "clears": 1,
         "first_out_s": 3.4, "opened": True, "secs": 48.0, "backlog_max_s": 7.6},
        {"t": t0 + 60500, "event": "call_status", "status": "completed", "hangup_cause": "normal_clearing"},
    ]


def test_full_run_metrics(tmp_path):
    write(tmp_path / "DEMO-001.jsonl", full_run(T0))
    [r] = metrics.collect(metrics.resolve([], tmp_path))
    assert r["incident"] == "DEMO-001" and r["trigger"] == "voice"
    assert r["sos_to_first_card_ms"] == 2300 and r["vlm_latency_ms"] == 1800
    assert r["sos_to_call_requested_ms"] == 6000
    assert r["call_requested_to_connected_ms"] == 5500
    assert r["sos_to_call_connected_ms"] == 11500
    assert r["evidence_round_trip_ms"] == 11000 and r["evidence"][0]["status"] == "answered"
    assert r["bridge_in_gap_max_ms"] == 83 and r["bridge_out_gap_max_ms"] == 41
    assert r["call_end"] == "completed"
    assert r["bridge_queue_wait_max_ms"] == 4
    assert r["phone_backlog_max_s"] == 7.6
    assert r["phone_first_audio_s"] == 3.4 and r["phone_frames_out"] == 1025 and r["phone_clears"] == 1


def test_restart_reuses_incident_id_and_partial_runs(tmp_path):
    """서버를 다시 띄우면 같은 파일에 실행이 이어 붙는다. 빠진 구간은 None."""
    events = [{"t": T0 - 5, "event": "agent_a_registered"},                               # sos 앞 줄은 무시
              {"t": T0, "event": "sos", "trigger": "key"},
              {"t": T0 + 1900, "event": "card", "purpose": "initial", "readable": False, "latency_ms": 1900}]
    write(tmp_path / "DEMO-001.jsonl", events + full_run(T0 + 100_000))
    (tmp_path / "DEMO-001.jsonl").open("a").write('{"t": 1, "event": "trunc')            # 쓰다 만 줄
    write(tmp_path / "no-incident.jsonl", [{"t": T0, "event": "announce"}])                # DEMO-가 아니면 제외
    rows = metrics.collect(metrics.resolve([], tmp_path))
    assert len(rows) == 2
    first, second = rows
    assert first["sos_to_first_card_ms"] == 1900 and first["first_card_readable"] is False
    assert first["sos_to_call_requested_ms"] is None and first["evidence"] == []
    assert first["bridge_in_gap_max_ms"] is None
    assert second["sos_to_first_card_ms"] == 2300


def test_cli_table_json_and_missing(tmp_path, capsys):
    write(tmp_path / "DEMO-002.jsonl", full_run(T0))
    assert metrics.main(["--dir", str(tmp_path), "DEMO-002"]) == 0
    out = capsys.readouterr().out
    assert "DEMO-002" in out and "2.3s" in out and "11.0s" in out and "83ms / 41ms" in out and "3.4s" in out and "4ms" in out and "7.6s" in out
    assert metrics.main(["--dir", str(tmp_path), "--json", "--last"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) == 1 and data[0]["evidence_round_trip_ms"] == 11000
    assert metrics.main(["--dir", str(tmp_path), "DEMO-999"]) == 2
    empty = tmp_path / "empty"
    empty.mkdir()
    assert metrics.main(["--dir", str(empty)]) == 0
    assert "아직" in capsys.readouterr().out
