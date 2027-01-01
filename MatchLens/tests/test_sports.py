import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import pytest, sources, sports


def test_football():
    seg = [{"start": 3, "end": 6, "text": "Goal! What a strike."}, {"start": 30, "end": 33, "text": "That was almost a goal."}]
    assert [e["event"] for e in sports.find_events("Football", seg)] == ["Goal"]
    assert sports.parse_score("Football", "ARS 2 - 1 CHE 67:10")["teams"] == ("ARS", "CHE")


def test_every_sport_summarises():
    for name in sports.SPORTS:
        assert sports.summary(name, [], 60, [], False)


def test_private_links_blocked():
    with pytest.raises(ValueError):
        sources.check_url("http://127.0.0.1/a.mp4")


def test_separate_picture_and_sound_are_joined(tmp_path):
    import subprocess, imageio_ffmpeg
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    for args in (["testsrc=d=2", "v.f1.mp4"], ["sine=d=2", "v.f2.m4a"]):
        subprocess.run([ff, "-f", "lavfi", "-i", args[0], str(tmp_path / args[1])], capture_output=True, check=True)
    out = sources._with_audio(ff, str(tmp_path))
    info = subprocess.run([ff, "-i", out], capture_output=True, text=True).stderr
    assert "Video:" in info and "Audio:" in info


@pytest.mark.parametrize("text", ["MEX 1|2 ENG", "MEX 1 2 ENG", "MEX12ENG", "MEX 112 ENG", "MEX 1 | 2 ENG"])
def test_boxed_football_score(text):
    p = sports.parse_score("Football", text)
    assert (p["runs"], p["wickets"], p["teams"]) == (1, 2, ("MEX", "ENG"))


def test_goal_saving_is_not_a_goal():
    assert not sports.find_events("Football", [{"start": 1, "end": 3, "text": "What a goal-saving challenge that was."}])
