"""Three-line, extractive summary of the telephone agent's conversation history."""

import re

from server.services.card import sanitize

_SEPARATOR = " · "
_QA_SEPARATOR = " / "
_SENTENCE_BREAK = re.compile(r"(?<=[.!?。？！])(?=\s|[가-힣])|[\r\n]+")
_TRAILING_PUNCTUATION = " \t.!?。？！…"
_NOTICE = re.compile(
    r"해커톤 모의 신고입니다|실제 긴급\s*상황이 아닙니다|"
    r"this is a hackathon drill call(?:,? not a real emergency)?|it(?: is|'s) not a real emergency",
    re.IGNORECASE,
)
_FILLER = re.compile(
    r"안녕하세요|여보세요|네|예|음|감사합니다|고맙습니다|네,? 고맙습니다|네,? 감사합니다|"
    r"hello|hi|yes|okay|ok|thank you|thanks|yes,? thank you",
    re.IGNORECASE,
)
_QUESTION_END = re.compile(r"(?:나요|인가요|습니까|는요|할까요|주세요)$")
_QUESTION_START_EN = re.compile(
    r"^(?:where|what|who|when|why|how|can you|could you|do you|does |is |are |did |has |have )\b",
    re.IGNORECASE,
)
_QUESTION_WORD_KO = re.compile(r"어디|어떻|무슨|무엇|누구|언제|왜|몇|얼마|어느|어떤")
_PENDING = re.compile(r"잠깐만|확인해\s*볼게요|기다리는\s*중|hold on|i(?:'ll| will) check|still waiting", re.IGNORECASE)
_REPORT_PATTERNS = (
    re.compile(r"위치|주소|근처|부근|좌표|\b(?:location|near|address|gps)\b", re.IGNORECASE),
    re.compile(r"사진|간판|표지|건물\s*번호|\b(?:photo|sign|building number|image)\b", re.IGNORECASE),
    re.compile(r"착용자|본인|진술|따라오|따라오는|도움.*요청|\b(?:wearer|followed|following|reported|said)\b", re.IGNORECASE),
)


def _phrases(text: str) -> list[str]:
    return [phrase.strip() for phrase in _SENTENCE_BREAK.split(text) if phrase.strip()]


def _is_question(phrase: str) -> bool:
    if "?" in phrase or "？" in phrase:
        return True
    text = phrase.rstrip(_TRAILING_PUNCTUATION)
    return bool(_QUESTION_WORD_KO.search(text) or _QUESTION_END.search(text) or _QUESTION_START_EN.search(text))


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def _question_line(question: str, answer: str) -> str:
    if not question or not answer:
        return question or answer
    budget = 60 - len(_QA_SEPARATOR)
    question_budget = min(len(question), max(budget // 2, budget - len(answer)))
    return _shorten(question, question_budget) + _QA_SEPARATOR + _shorten(answer, budget - question_budget)


def summarize_call(turns: list[dict], dispatch_note: str | None, lang: str = "ko") -> list[str]:
    """Use only spoken material and the recorded dispatch statement."""
    en = lang == "en"
    if not turns:
        return ["There is no call content yet." if en else "아직 통화 내용이 없어요", "", ""]

    reported: dict[int, str] = {}
    question = answer = ""
    reply_open = False
    waiting_answer = False

    for turn in turns:
        content = turn.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        if turn.get("role") == "user":
            latest = next((part for part in reversed(_phrases(content)) if _is_question(part)), None)
            reply_open = latest is not None
            if latest is not None:
                question = sanitize(latest.rstrip(_TRAILING_PUNCTUATION))
                answer = ""
                waiting_answer = False
        elif turn.get("role") == "assistant":
            reply_parts = []
            for phrase in _phrases(content):
                phrase = _NOTICE.sub("", phrase).strip(_TRAILING_PUNCTUATION + ",")
                if not phrase or _FILLER.fullmatch(phrase) or "?" in phrase or "？" in phrase:
                    continue
                clean = sanitize(phrase)
                if not clean:
                    continue
                reply_parts.append(clean)
                for index, pattern in enumerate(_REPORT_PATTERNS):
                    if pattern.search(clean):
                        reported.setdefault(index, clean)
                        break
            if reply_open and reply_parts and (not answer or waiting_answer):
                waiting_answer = all(_PENDING.search(part) for part in reply_parts)
                answer = sanitize(_SEPARATOR.join(reply_parts))

    facts = []
    for index in sorted(reported):
        phrase = reported[index]
        if phrase not in facts and len(_SEPARATOR.join([*facts, phrase])) <= 60:
            facts.append(phrase)

    if dispatch_note and dispatch_note.strip():
        dispatch = "The police said they would respond." if en else "경찰이 출동한다고 했어요"
    else:
        dispatch = "They have not said whether police will respond." if en else "출동 여부는 아직 말하지 않았어요"
    return [sanitize(_SEPARATOR.join(facts)), _question_line(question, answer), sanitize(dispatch)]
