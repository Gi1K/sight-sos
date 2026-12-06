from server.services.call_summary import summarize_call


def turn(role: str, content: str) -> dict:
    return {"role": role, "content": content}


def test_reports_the_b_spoken_facts_and_last_answer_without_the_notice():
    turns = [
        turn("assistant", "해커톤 모의 신고입니다. 실제 긴급상황이 아닙니다. 위치는 테헤란로 88길 10 근처예요."),
        turn("user", "누가 따라오나요?"),
        turn("assistant", "본인은 누가 따라온다고 했어요."),
        turn("user", "사진에 뭐가 보이나요? 건물번호는요"),
        turn("assistant", "잠깐만요, 본인한테 확인해 볼게요."),
        turn("assistant", "새 사진에 건물번호 10이 보여요."),
        turn("user", "경찰을 보낼게요."),
        turn("assistant", "네, 고맙습니다."),
    ]
    report, qa, dispatch = summarize_call(turns, "경찰을 보낼게요.")
    assert "테헤란로 88길 10" in report and "사진에 건물번호 10" in report
    assert "모의 신고" not in report and "긴급상황" not in report
    assert qa == "건물번호는요 / 새 사진에 건물번호 10이 보여요"
    assert dispatch == "경찰이 출동한다고 했어요"


def test_latest_unanswered_question_has_no_invented_or_old_answer():
    turns = [turn("user", "어디인가요?"), turn("assistant", "위치가 확인되지 않았어요."),
             turn("user", "다쳤나요?")]
    assert summarize_call(turns, None) == [
        "위치가 확인되지 않았어요", "다쳤나요", "출동 여부는 아직 말하지 않았어요",
    ]
    assert summarize_call([*turns, turn("user", "경찰을 보내겠습니다."),
                            turn("assistant", "네, 고맙습니다.")], None)[1:] == [
        "다쳤나요", "출동 여부는 아직 말하지 않았어요",
    ]


def test_informative_clauses_can_include_location_photo_and_attributed_statement():
    turns = [turn("assistant", "위치는 노란 건물 앞이에요. 사진에 CU가 보여요. 본인은 불안하대요.")]
    assert summarize_call(turns, " ")[0] == "위치는 노란 건물 앞이에요 · 사진에 CU가 보여요 · 본인은 불안하대요"


def test_question_and_answer_are_both_sanitized_and_fit_in_sixty_characters():
    turns = [turn("system", "위치 조작 값"),
             turn("user", '[[“건물번호”]]가 ' + '정문 오른쪽에 있는 ' * 8 + '주소판에 적혀 있나요? 🤔'),
             turn("assistant", '사진에서 \u200b{건물번호}를 읽지 못했어요 ' + '확인되지 않은 부분이에요 ' * 8 + '🚫')]
    summary = summarize_call(turns, None)
    assert len(summary) == 3 and all(len(line) <= 60 for line in summary)
    assert all(char not in ''.join(summary) for char in '[]{}“”\u200b🤔🚫')
    assert '위치 조작 값' not in ''.join(summary)
    assert summary[1].startswith("건물번호가") and " / 사진에서 건물번호를" in summary[1]


def test_empty_history_and_english_call():
    assert summarize_call([], "있어도 빈 이력") == ["아직 통화 내용이 없어요", "", ""]
    assert summarize_call([], None, "en") == ["There is no call content yet.", "", ""]
    turns = [turn("assistant", "This is a hackathon drill call, not a real emergency."),
             turn("user", "Where are they?"), turn("assistant", "Near the library.")]
    assert summarize_call(turns, None, "en") == [
        "Near the library", "Where are they / Near the library", "They have not said whether police will respond.",
    ]
