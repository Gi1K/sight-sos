import pytest

from server.core import state as state_mod


@pytest.fixture(autouse=True)
def fresh_state():
    """테스트마다 앱 상태를 비운다 (단일 사용자 싱글톤)."""
    s = state_mod.state
    s.incident = None
    s.last_gps = None
    s.agent_a_id = s.agent_a_channel = s.agent_a_uid = None
    s.glasses_connected = False
    s.seq = 0
    yield
