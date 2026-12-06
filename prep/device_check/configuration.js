// 자리표시 — 실제 값은 `uv run python prep/device_check/make_config.py`가 configuration.local.js로 만든다 (git 제외).
// build.sh가 패키징·미리보기 때 configuration.local.js를 이 자리로 복사한다.
export default {
  backendURL: 'https://YOUR-NGROK-DOMAIN',
  glassesToken: 'REPLACE_WITH_GLASSES_TOKEN',
  camera: true,
};
