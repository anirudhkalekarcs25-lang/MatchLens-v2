import matchlens_core as mc
import sports, extras, auth


def test_cricket_phrases():
    assert "Six" in mc.analyse_sentence("What a beauty for six!")
    for text in ["LBW appeal, but not out", "He bowled a good yorker", "Great atmosphere in the crowd today",
                 "That's not a six", "Can he hit a six here?"]:
        assert not mc.analyse_sentence(text), text


def test_other_sports_phrases():
    def names(sport, text):
        return [e["event"] for e in sports.find_events(sport, [{"start": 0, "end": 5, "text": text}])]
    assert names("Football", "What a goal, no chance for the keeper") == ["Goal"]
    assert names("Football", "That's not a goal") == []
    assert names("Football", "They have booked their place in the final") == []
    assert names("Basketball", "We have waited for three minutes") == []


def test_unchanged_score_flags_event():
    readings = [{"time": t, "runs": 10, "wickets": 0, "balls": 6, "batters": ()} for t in range(0, 120, 2)]
    events = [{"time": 40, "event": "Six", "confidence": 0.92, "source": "commentary"}]
    states = extras.stable_states(readings)
    assert extras.merge_scoreboard(events, [], states, readings=readings)[0]["source"] == "not on scoreboard"


def test_ai_allow_list(monkeypatch):
    monkeypatch.delenv("MATCHLENS_AI_USERS", raising=False)
    assert not auth.can_use_ai("alice")
    monkeypatch.setenv("MATCHLENS_AI_USERS", "Alice, bob")
    assert auth.can_use_ai("alice") and not auth.can_use_ai("eve")
