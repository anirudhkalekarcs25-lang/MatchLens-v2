import os, sys, types
import numpy as np
import pytest
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import extras


def st(t, r, w, b=(), balls=None):
    return {"time": t, "runs": r, "wickets": w, "batters": b, "balls": balls}


def positioned_layout(rows):
    texts, boxes = [], []
    for row_index, row in enumerate(rows):
        x, y = 5, 10 + row_index * 24
        for text in row:
            width = max(len(text) * 7, 12)
            texts.append(text)
            boxes.append([[x, y], [x + width, y], [x + width, y + 10], [x, y + 10]])
            x += width + 8
    result = types.SimpleNamespace(boxes=np.array(boxes), txts=tuple(texts))
    return extras.positioned_ocr_layout(result, (100, 300, 3))


def test_parse():
    p = extras.parse_scoreboard("IND 186/4 (18.2) Kohli 49 (30)")
    assert (p["runs"], p["wickets"], p["balls"], p["batters"]) == (186, 4, 110, (49,))


def test_non_english_ocr_text_is_removed():
    assert extras.clean_ocr_text("MEX \u901a 1|2 ENG") == "MEX 1|2 ENG"


def test_field_box_frame_fraction_uses_outer_score_crop():
    assert extras.field_box_frame_fraction((0, 0, 1, 0.2), (0, 0, 1, 1)) == 0.2
    assert extras.field_box_frame_fraction((0, 0, 0.5, 0.5), (0, 0, 0.5, 0.5)) == 0.0625


@pytest.mark.parametrize(("sport", "rows"), [
    ("Football", [["ARS", "2", "CHE", "1"]]),
    ("Basketball", [["LAKERS", "88", "CELTICS", "92"]]),
    ("Cricket", [["IND", "186/4", "18.2"]]),
    ("Tennis", [["PLAYER A", "6", "4", "7"], ["PLAYER B", "4", "6", "5"]]),
    ("Baseball", [["TEAM", "1", "2", "R", "H", "E"], ["BOS", "1", "0", "3", "6", "1"]]),
    ("Volleyball", [["BRA", "24", "20"], ["USA", "25", "22"]]),
    ("Formula 1", [["1", "VER", "1:22.3"], ["2", "NOR", "1:22.4"]]),
    ("Athletics", [["POS", "ATHLETE", "TIME"], ["1", "ATHLETE A", "10.21"], ["2", "ATHLETE B", "10.34"]]),
])
def test_positioned_ocr_layout_preserves_sample_sport_rows(sport, rows):
    layout = positioned_layout(rows)

    assert [[cell["text"] for cell in row["cells"]] for row in layout["rows"]] == rows, sport
    assert all(len(cell["bounds"]) == 4 for row in layout["rows"] for cell in row["cells"])


@pytest.mark.parametrize(("sport", "rows", "expected"), [
    ("Football", [["ARS", "2", "CHE", "1"]],
     {"format": "score_pair", "scores": [2, 1], "teams": ("ARS", "CHE")}),
    ("Basketball", [["LAL", "88"], ["BOS", "92"]],
     {"format": "score_pair", "scores": [88, 92], "teams": ("LAL", "BOS")}),
    ("Tennis", [["PLAYER A", "6", "4", "7"], ["PLAYER B", "4", "6", "5"]],
     {"format": "sets", "players": [
         {"name": "PLAYER A", "set_scores": [6, 4, 7]},
         {"name": "PLAYER B", "set_scores": [4, 6, 5]},
     ]}),
    ("Baseball", [["TEAM", "1", "2", "R", "H", "E"], ["BOS", "1", "0", "3", "6", "1"],
                  ["NYM", "0", "2", "2", "5", "0"]],
     {"format": "innings", "columns": ["1", "2", "R", "H", "E"], "teams": [
         {"name": "BOS", "values": [1, 0, 3, 6, 1]},
         {"name": "NYM", "values": [0, 2, 2, 5, 0]},
     ]}),
    ("Volleyball", [["BRA", "24", "20"], ["USA", "25", "22"]],
     {"format": "sets", "teams": [
         {"name": "BRA", "set_scores": [24, 20]},
         {"name": "USA", "set_scores": [25, 22]},
     ]}),
    ("Formula 1", [["1", "VER", "1:22.3"], ["2", "NOR", "1:22.4"]],
     {"format": "standings", "rows": [
         {"position": 1, "name": "VER", "result": "1:22.3"},
         {"position": 2, "name": "NOR", "result": "1:22.4"},
     ]}),
    ("Athletics", [["POS", "ATHLETE", "TIME"], ["1", "ATHLETE A", "10.21"],
                   ["2", "ATHLETE B", "10.34"]],
     {"format": "standings", "rows": [
         {"position": 1, "name": "ATHLETE A", "result": "10.21"},
         {"position": 2, "name": "ATHLETE B", "result": "10.34"},
     ]}),
])
def test_positioned_scoreboard_parses_clear_sport_layouts(sport, rows, expected):
    values = extras.parse_positioned_scoreboard(sport, positioned_layout(rows))
    assert values == expected, sport


def test_positioned_scoreboard_does_not_override_cricket_parser():
    assert extras.parse_positioned_scoreboard("Cricket", positioned_layout([["IND", "186/4"]])) is None


def test_stable_team_names_use_nearby_positioned_text_not_advert_text():
    layout = positioned_layout([["NORTHWIND", "2", "1", "SOUTHSTAR", "BUY NOW"]])
    values = extras.parse_positioned_scoreboard("Football", layout)
    assert values["teams"] == ("NORTHWIND", "SOUTHSTAR")

    readings = [
        {"time": t, "runs": 2, "wickets": 1, "teams": values["teams"],
         "layout_values": values, "ocr_layout": layout}
        for t in (0, 2, 4)
    ]
    assert extras.stable_team_names(readings) == ("NORTHWIND", "SOUTHSTAR")


def test_unstable_or_missing_team_names_use_neutral_labels():
    layout = positioned_layout([["NORTHWIND", "2", "1", "SOUTHSTAR"]])
    values = extras.parse_positioned_scoreboard("Football", layout)
    reading = {"time": 0, "teams": values["teams"], "layout_values": values, "ocr_layout": layout}
    assert extras.stable_team_names([reading]) == ("Team A", "Team B")


def test_scoreboard_table_omits_empty_columns_and_maps_marked_fields():
    reading = {
        "time": 12, "runs": 2, "wickets": 1, "teams": ("NORTHWIND", "SOUTHSTAR"),
        "clock": "01:25",
    }
    table = extras.scoreboard_table_rows([reading], ("NORTHWIND", "SOUTHSTAR"))
    assert list(table[0]) == ["Time", "Team A", "Score A", "Score B", "Team B", "Clock"]
    assert table[0]["Score A"] == "2" and table[0]["Score B"] == "1"
    assert "Marked fields" not in table[0]

    marked = {
        **reading,
        "field_values": {
            "team_a": "NORTHWIND", "score_a": "3", "team_b": "SOUTHSTAR",
            "score_b": "1", "period": "Second", "clock": "00:47",
        },
        "layout_values": {"format": "manual_fields"},
    }
    table = extras.scoreboard_table_rows([marked], ("NORTHWIND", "SOUTHSTAR"), marked_fields=True)
    assert table[0]["Score A"] == "3" and table[0]["Score B"] == "1"
    assert table[0]["Period"] == "Second" and table[0]["Clock"] == "00:47"
    assert "Marked fields" not in table[0]


def test_read_scoreboard_uses_positioned_score_fallback(monkeypatch):
    class Capture:
        def __init__(self):
            self.read = False

        def get(self, _):
            return 1

        def grab(self):
            if self.read:
                return False
            self.read = True
            return True

        def retrieve(self):
            return True, np.zeros((120, 300, 3), dtype=np.uint8)

        def release(self):
            pass

    ocr_result = types.SimpleNamespace(
        boxes=np.array([
            [[5, 10], [26, 10], [26, 20], [5, 20]],
            [[34, 10], [48, 10], [48, 20], [34, 20]],
            [[56, 10], [77, 10], [77, 20], [56, 20]],
            [[85, 10], [99, 10], [99, 20], [85, 20]],
        ]),
        txts=("ARS", "2", "CHE", "1"),
    )
    cv2 = types.SimpleNamespace(
        CAP_PROP_FPS=1, CAP_PROP_FRAME_COUNT=2, IMWRITE_JPEG_QUALITY=3,
        VideoCapture=lambda _: Capture(),
        imencode=lambda *args: (True, np.array([1, 2, 3], dtype=np.uint8)),
    )
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    monkeypatch.setitem(sys.modules, "rapidocr", types.SimpleNamespace(RapidOCR=lambda: lambda _: ocr_result))

    readings = extras.read_scoreboard(
        "video.mp4", (0, 0, 1, 1), parse=lambda _: None, sport="Football",
    )

    assert len(readings) == 1
    assert (readings[0]["runs"], readings[0]["wickets"], readings[0]["teams"]) == (2, 1, ("ARS", "CHE"))
    assert readings[0]["layout_values"]["format"] == "score_pair"


def read_marked_fields(monkeypatch, outputs, field_boxes):
    class Capture:
        def __init__(self):
            self.read = False

        def get(self, _):
            return 1

        def grab(self):
            if self.read:
                return False
            self.read = True
            return True

        def retrieve(self):
            return True, np.zeros((120, 300, 3), dtype=np.uint8)

        def release(self):
            pass

    responses = iter(outputs)
    engine = lambda _: types.SimpleNamespace(txts=(next(responses),), boxes=None)
    cv2 = types.SimpleNamespace(
        CAP_PROP_FPS=1, CAP_PROP_FRAME_COUNT=2, IMWRITE_JPEG_QUALITY=3,
        VideoCapture=lambda _: Capture(),
        imencode=lambda *args: (True, np.array([1, 2, 3], dtype=np.uint8)),
    )
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    monkeypatch.setitem(sys.modules, "rapidocr", types.SimpleNamespace(RapidOCR=lambda: engine))
    return extras.read_scoreboard(
        "video.mp4", (0, 0, 1, 1), parse=lambda _: None, sport="Football",
        field_boxes=field_boxes,
    )


def test_marked_fields_are_ocrd_separately_and_parsed_without_guessing(monkeypatch):
    fields = {
        "team_a": (0, 0, 0.2, 1),
        "score_a": (0.2, 0, 0.4, 1),
        "team_b": (0.4, 0, 0.6, 1),
        "score_b": (0.6, 0, 0.8, 1),
    }
    readings = read_marked_fields(monkeypatch, ["ARS", "2", "CHE", "1"], fields)

    assert len(readings) == 1
    assert readings[0]["field_values"] == {
        "team_a": "ARS", "score_a": "2", "team_b": "CHE", "score_b": "1",
    }
    assert (readings[0]["runs"], readings[0]["wickets"]) == (2, 1)
    assert readings[0]["status"] == "confirmed"


def test_unreadable_marked_fields_keep_image_but_do_not_become_score(monkeypatch):
    readings = read_marked_fields(
        monkeypatch, ["ARS"], {"team_a": (0, 0, 0.3, 1)},
    )

    assert len(readings) == 1
    assert readings[0]["status"] == "unreadable"
    assert readings[0]["runs"] is None and readings[0]["wickets"] is None
    assert readings[0]["image"]
    assert extras.stable_states(readings) == []


def test_score_events():
    s = [st(0, 180, 3, (45,)), st(10, 186, 3, (51,)), st(20, 186, 4), st(30, 0, 0)]
    assert [e["event"] for e in extras.score_events(s)] == ["Six", "Fifty", "Wicket"]


def test_unsupported_event_flagged():
    ev = [{"time": 5, "event": "Six", "confidence": 0.9, "source": "commentary"}]
    out = extras.merge_scoreboard(ev, [], [st(0, 1, 0), st(30, 1, 0)])
    assert out[0]["source"] == "not on scoreboard"


def test_clip_ranges_merge():
    assert extras.clip_ranges([{"time": 10}, {"time": 14}], 60) == [[4, 19]]


def test_score_changes_skip_batter_only_updates():
    readings = [{**st(0, 0, 0), "image": b"a"}, st(2, 0, 0), {**st(4, 1, 0), "image": b"b"}, st(6, 1, 0, (1,))]
    rows = extras.score_changes([readings[0], readings[2], readings[3]], readings)
    assert [(r["time"], r["image"]) for r in rows] == [(0, b"a"), (4, b"b")]


def test_snapshots_require_a_readable_score(monkeypatch):
    class Capture:
        def __init__(self):
            self.read = False

        def get(self, prop):
            return 1 if prop == 1 else 1

        def grab(self):
            if self.read:
                return False
            self.read = True
            return True

        def retrieve(self):
            return True, np.zeros((120, 160, 3), dtype=np.uint8)

        def release(self):
            pass

    cv2 = types.SimpleNamespace(
        CAP_PROP_FPS=1,
        CAP_PROP_FRAME_COUNT=2,
        IMWRITE_JPEG_QUALITY=3,
        VideoCapture=lambda _: Capture(),
        imencode=lambda *args: (True, np.array([1, 2, 3], dtype=np.uint8)),
    )
    engine = lambda _: types.SimpleNamespace(txts=[])
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    monkeypatch.setitem(sys.modules, "rapidocr", types.SimpleNamespace(RapidOCR=lambda: engine))

    snapshots = []
    assert extras.read_scoreboard("video.mp4", (0, 0, 1, 1), parse=lambda _: None, snapshots=snapshots) == []
    assert snapshots == []

    snapshots = []
    readings = extras.read_scoreboard(
        "video.mp4", (0, 0, 1, 1),
        parse=lambda _: {"runs": 1, "wickets": 0, "balls": None, "batters": ()},
        snapshots=snapshots,
    )
    assert len(readings) == len(snapshots) == 1
