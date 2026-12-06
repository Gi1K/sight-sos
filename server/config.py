"""환경변수 (docs/03_CONTRACTS.md §2). 사용: `from server.config import settings`."""
import re
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent

TTS_INSTRUCTIONS = {
    ("a", "ko"): "한국어 원어민. 바로 옆에서 침착하게 안심시키는 친구처럼, 부드럽고 따뜻하게. 속삭이지 말고 또렷하게, 보통 속도로.",
    ("b", "ko"): "한국어 원어민. 전화로 상황을 차분하고 또렷하게 전하는 사람처럼. 과장 없이 자연스러운 구어체, 보통 속도.",
    ("a", "en"): "Like a calm friend right beside them: soft, warm and reassuring. Clear, not whispering, at a normal pace.",
    ("b", "en"): "Like a calm person reporting a situation on the phone: clear and steady, natural and conversational, no drama, normal pace.",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    # 서버
    PUBLIC_BASE_URL: str = ""
    RECIPE_SERVER_URL: str = "http://127.0.0.1:8787"
    TOOL_SECRET: str = ""
    GLASSES_TOKEN: str = ""

    # OpenAI (Agora 에이전트 A·B + VLM)
    OPENAI_API_KEY: str = ""
    VLM_MODEL: str = "gpt-6-luna"
    AGENT_LLM_MODEL: str = "gpt-4.1"  # 12/6 프롬프트 시험 80/80, 첫 응답 p50 약 1초 (prep/prompt_eval.py)
    # 목소리: 12/6 실측으로 고름 (prep/voice_samples.py·voice_judge.py·voice_agora_check.py, 04_VERIFIED_FACTS)
    AGENT_A_TTS_VOICE: str = "marin"  # 착용자 곁의 동행자 — 가장 자연스럽고 따뜻함
    AGENT_B_TTS_VOICE: str = "cedar"  # 전화로 알리는 사람 — 전화 음질에서도 또렷, A와 구분되는 목소리

    # Agora
    AGORA_APP_ID: str = ""
    AGORA_APP_CERTIFICATE: str = ""

    # 한국AI통신 (전화망만)
    KAT_API_KEY: str = ""
    KAT_ACCOUNT_ID: str = ""
    KAT_FROM: str = ""
    KAT_WEBHOOK_SECRET: str = ""
    CALL_ALLOWLIST: str = ""

    # TMAP
    TMAP_APP_KEY: str = ""
    TMAP_SEARCH_OPTION: str = "0"

    # 예비안 스위치
    GPS_MODE: str = "live"
    MOCK_LAT: float | None = None
    MOCK_LNG: float | None = None
    MOCK_ACCURACY_M: float = 10.0
    GLASSES_AUDIO: str = "whip"
    PHONE_MODE: str = "agora_bridge"
    NAV_MODE: str = "tmap"
    EVIDENCE_ENABLED: bool = True
    AUTO_CALL: bool = False          # 1이면 SOS 뒤 카운트다운 후 자동 테스트 신고 (취소 가능)
    AUTO_CALL_DELAY_S: int = 10
    DISPATCH_RELAY: bool = False      # 1(야외 시연)이면 수신자가 출동을 말했을 때 착용자에게 전달
    DISPATCH_SAY: str = "경찰이 출동한대요. 안심지킴이집으로 계속 갈게요."
    NAV_VOICE: bool = True
    NAV_WRONG_WAY: bool = False        # 1이면 출발 반대 방향 감지(ws5). 야외 오탐으로 기본 끔
    NAV_MAX_ACCURACY_M: float = 80.0  # 이 정확도까지 정상 안내, ~150m는 HUD 유지+오차 표시(ws5)           # 0이면 길안내 음성 안내만 끔 (HUD는 그대로)
    DEMO_LANG: str = "ko"
    DEBUG_TONE: bool = False

    @field_validator("MOCK_LAT", "MOCK_LNG", mode="before")
    @classmethod
    def _empty_to_none(cls, v):
        return None if v in ("", None) else v

    @property
    def allowlist(self) -> list[str]:
        """수신 허용 번호 (숫자만, +82/0082 → 0)."""
        out = []
        for n in self.CALL_ALLOWLIST.split(","):
            d = re.sub(r"[^\d+]", "", n)
            d = re.sub(r"^(?:\+82|0082|82(?=10))", "0", d)
            if d:
                out.append(d)
        return out

    def tts_voice(self, role: str) -> str:
        return self.AGENT_A_TTS_VOICE if role == "a" else self.AGENT_B_TTS_VOICE

    def tts_instructions(self, role: str) -> str:
        """OpenAI TTS `instructions` (역할 a|b × DEMO_LANG). 한국어판은 실측에 쓴 문장 그대로."""
        return TTS_INSTRUCTIONS[(role, "en" if self.DEMO_LANG == "en" else "ko")]

    @property
    def public_host(self) -> str:
        return self.PUBLIC_BASE_URL.removeprefix("https://").removeprefix("http://").rstrip("/")

    def public_view(self) -> dict:
        """비밀값을 뺀 설정 (/api/state 용)."""
        return {"public_base_url": self.PUBLIC_BASE_URL, "vlm_model": self.VLM_MODEL, "gps_mode": self.GPS_MODE,
                "glasses_audio": self.GLASSES_AUDIO, "phone_mode": self.PHONE_MODE, "nav_mode": self.NAV_MODE,
                "evidence_enabled": self.EVIDENCE_ENABLED, "demo_lang": self.DEMO_LANG,
                "auto_call": self.AUTO_CALL, "nav_voice": self.NAV_VOICE,
                "dispatch_relay": self.DISPATCH_RELAY}


settings = Settings()
