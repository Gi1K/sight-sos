import csv
import hashlib

import pytest

from scripts.build_facilities import build_registry, read_rows
from server.config import settings
from server.core import flow
from server.core.models import CallState, Facility, Incident, SituationCard
from server.core.state import state
from server.services import facilities

CU = "CU 대치메트로칸점"
SEVEN = "세븐일레븐 메트로칸점"
MOCK_LAT = 37.50685148
MOCK_LNG = 127.05979309


def test_registry_contains_both_demo_stores():
    registry = facilities.load_facilities()
    assert facilities.load_facilities() is registry
    assert len({place.id for place in registry}) == len(registry)
    for name in (CU, SEVEN):
        place = next(place for place in registry if place.name == name)
        assert "테헤란로88길 10" in place.road_address
        sha = hashlib.sha1((name + place.road_address).encode()).hexdigest()
        assert place.id == "f_" + sha[:8]


def test_cp949_seoul_coordinates_and_operating_filter(tmp_path):
    csv_path = tmp_path / "facilities.csv"
    fields = ("점포명", "시도명", "소재지도로명주소", "위도", "경도", "운영여부")
    with csv_path.open("w", encoding="cp949", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(fields)
        writer.writerows([
            ("운영점", "서울특별시", "테스트로 1", "37.5", "127.0", "운영 중"),
            ("미운영점", "서울특별시", "테스트로 2", "37.5", "127.0", "N"),
            ("미확인점", "서울특별시", "테스트로 3", "37.5", "127.0", "확인 전"),
            ("좌표없음", "서울특별시", "테스트로 4", "", "127.0", "Y"),
            ("타지역", "인천광역시", "테스트로 5", "37.5", "127.0", "Y"),
        ])
    registry = build_registry(read_rows(csv_path), "test-source")
    assert [(row["name"], row["operating"]) for row in registry] == [
        ("운영점", True), ("미운영점", False), ("미확인점", None),
    ]


def test_nearest_uses_haversine_and_excludes_closed(monkeypatch):
    def place(name, lat, operating):
        return Facility(id=name, name=name, lat=lat, lng=127.0, road_address="테스트로", source="test", operating=operating)

    open_place = place("운영점", 37.501, True)
    unknown = place("미확인점", 37.5005, None)
    closed = place("미운영점", 37.5, False)
    monkeypatch.setattr(facilities, "load_facilities", lambda: [open_place, closed, unknown])

    matches = facilities.nearest(37.5, 127.0)
    assert [facility for facility, _ in matches] == [unknown, open_place]
    assert [distance for _, distance in matches] == pytest.approx([55.6, 111.2], abs=0.1)
    assert facilities.nearest(37.5, 127.0, max_m=50) == []
    assert facilities.nearest(37.5, 127.0, k=1) == matches[:1]


async def test_flow_excludes_both_stores_in_current_building(monkeypatch):
    monkeypatch.setattr(settings, "GPS_MODE", "mock")
    monkeypatch.setattr(settings, "MOCK_LAT", MOCK_LAT)
    monkeypatch.setattr(settings, "MOCK_LNG", MOCK_LNG)
    target = next(place for place in facilities.load_facilities() if place.name == CU)
    state.incident = Incident(
        incident_id="DEMO-001", seq=1, started_at=1, trigger="manual",
        card=SituationCard(incident_id="DEMO-001", created_at=1, updated_at=1),
        call=CallState(mode="browser"),
    )
    state.incident.nav.target = target

    normal = await flow.find_help_places()
    assert {place.name for place, _ in normal[:2]} == {CU, SEVEN}
    assert normal[0][1] == pytest.approx(12, abs=1)
    alternate = await flow.find_help_places(exclude_current=True)
    assert len(alternate) == 3
    assert all("테헤란로88길 10," not in place.road_address for place, _ in alternate)
    assert alternate[0][0].name == "세븐일레븐 대치으뜸점"
