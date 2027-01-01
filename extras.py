"""Scoreboard reading, written summaries and highlight reels (no Streamlit imports)."""
from __future__ import annotations

import os
import time
import re
import subprocess
import math
from collections import Counter

import matchlens_core as mc

_SCORE = re.compile(r"(?<![\d.])(\d{1,3})\s*[/\-]\s*(10|\d)(?![\d.])")
_OVERS = re.compile(r"(?<![\d.])(\d{1,3})\.([0-6])(?![\d.])")
_BATTER = re.compile(r"(?<![\d.])(\d{1,3})\*?\s*\((\d{1,3})\)")
_NON_ENGLISH_OCR = re.compile(r"[^A-Za-z0-9\s.,:/|()*+\-\u2013\u2014']")


def clean_ocr_text(text: str) -> str:
    """Keep English/ASCII scoreboard text and remove non-English-script OCR output."""
    return " ".join(_NON_ENGLISH_OCR.sub(" ", text).split())


def positioned_ocr_layout(result, image_shape):
    """Group OCR text boxes into top-to-bottom rows and left-to-right cells."""
    boxes, texts = getattr(result, "boxes", None), result.txts or ()
    if boxes is None or len(boxes) != len(texts):
        return None
    height, width = image_shape[:2]
    if height <= 0 or width <= 0:
        return None

    tokens = []
    for box, text in zip(boxes, texts):
        text = clean_ocr_text(text)
        if not text:
            continue
        try:
            points = [(float(point[0]), float(point[1])) for point in box]
        except (TypeError, ValueError, IndexError):
            continue
        if not points:
            continue
        left, right = min(p[0] for p in points), max(p[0] for p in points)
        top, bottom = min(p[1] for p in points), max(p[1] for p in points)
        if right <= left or bottom <= top:
            continue
        tokens.append({
            "text": text,
            "bounds": [left / width, top / height, right / width, bottom / height],
            "_pixels": (left, top, right, bottom),
        })

    grouped = []
    for token in sorted(tokens, key=lambda item: (item["_pixels"][1], item["_pixels"][0])):
        left, top, right, bottom = token["_pixels"]
        best_row, best_overlap = None, 0.0
        for row in grouped:
            row_top = min(item["_pixels"][1] for item in row)
            row_bottom = max(item["_pixels"][3] for item in row)
            overlap = max(0.0, min(bottom, row_bottom) - max(top, row_top))
            ratio = overlap / max(min(bottom - top, row_bottom - row_top), 1.0)
            if ratio >= 0.4 and ratio > best_overlap:
                best_row, best_overlap = row, ratio
        if best_row is None:
            grouped.append([token])
        else:
            best_row.append(token)

    rows = []
    for row in sorted(grouped, key=lambda cells: min(item["_pixels"][1] for item in cells)):
        cells = []
        for token in sorted(row, key=lambda item: item["_pixels"][0]):
            cells.append({"text": token["text"], "bounds": token["bounds"]})
        rows.append({"cells": cells})
    return {"rows": rows}


def parse_positioned_scoreboard(sport: str | None, layout):
    """Interpret only clear positional score/table patterns; preserve raw cell values."""
    if not sport or sport == "Cricket" or not layout:
        return None

    layout_rows = layout["rows"]
    rows = [[cell["text"].strip() for cell in row["cells"]] for row in layout_rows]

    def numeric_cells(row):
        return [(index, int(cell)) for index, cell in enumerate(row)
                if re.fullmatch(r"\d{1,3}", cell)]

    if sport == "Volleyball":
        teams = []
        for row in rows:
            scores = [value for _, value in numeric_cells(row)]
            name = " ".join(cell for cell in row if not re.fullmatch(r"\d{1,3}", cell))
            if name and scores:
                teams.append({"name": name, "set_scores": scores})
        if len(teams) == 2 and len(teams[0]["set_scores"]) == len(teams[1]["set_scores"]):
            return {"format": "sets", "teams": teams}

    if sport in ("Football", "Basketball", "Hockey", "Rugby", "Badminton", "Kabaddi", "Other sport", "Volleyball"):
        paired = []
        for index, row in enumerate(rows):
            scores = numeric_cells(row)
            labels = [cell for cell in row if re.search(r"[A-Za-z]", cell)]
            if len(scores) == 1 and labels:
                paired.append((index, labels, scores[0][1]))
        if len(paired) == 2 and len(rows) == 2:
            teams = []
            for row_index, _, _ in paired:
                row = layout_rows[row_index]["cells"]
                score_index = numeric_cells(rows[row_index])[0][0]
                candidates = [i for i, cell in enumerate(row) if i != score_index and
                              re.search(r"[A-Za-z]", cell["text"])]
                if candidates:
                    score_x = sum(row[score_index]["bounds"][::2]) / 2
                    nearest = min(candidates, key=lambda i: abs(
                        sum(row[i]["bounds"][::2]) / 2 - score_x
                    ))
                    teams.append(row[nearest]["text"])
                else:
                    teams.append(None)
            return {"format": "score_pair", "scores": [paired[0][2], paired[1][2]], "teams": tuple(teams)}

        for row_index, row in enumerate(rows):
            scores = numeric_cells(row)
            if len(scores) != 2:
                continue
            cells = layout_rows[row_index]["cells"]
            first_score_index, second_score_index = scores[0][0], scores[1][0]

            def nearest_label(score_index, candidates):
                score_x = sum(cells[score_index]["bounds"][::2]) / 2
                labels = [i for i in candidates if re.search(r"[A-Za-z]", cells[i]["text"])
                          and cells[i]["text"].strip().casefold() not in ("nan", "none")]
                if not labels:
                    return None
                best = min(labels, key=lambda i: abs(sum(cells[i]["bounds"][::2]) / 2 - score_x))
                return cells[best]["text"]

            team_a = nearest_label(first_score_index, range(first_score_index))
            between = range(first_score_index + 1, second_score_index)
            after = range(second_score_index + 1, len(row))
            team_b = nearest_label(second_score_index, between) or nearest_label(second_score_index, after)
            if team_a or team_b:
                return {"format": "score_pair", "scores": [scores[0][1], scores[1][1]],
                        "teams": (team_a or None, team_b or None)}

    if sport == "Tennis":
        players = []
        for row in rows:
            scores = [value for _, value in numeric_cells(row)]
            name = " ".join(cell for cell in row if not re.fullmatch(r"\d{1,3}", cell))
            if name and len(scores) >= 2:
                players.append({"name": name, "set_scores": scores})
        if len(players) == 2 and len(players[0]["set_scores"]) == len(players[1]["set_scores"]):
            return {"format": "sets", "players": players}

    if sport == "Baseball":
        for header_index, header in enumerate(rows):
            upper = [cell.upper() for cell in header]
            inning_columns = [i for i, cell in enumerate(upper) if re.fullmatch(r"\d{1,2}", cell)]
            if not inning_columns or not all(column in upper for column in ("R", "H", "E")):
                continue
            teams = []
            for row in rows[header_index + 1:]:
                if len(row) != len(header) or not re.search(r"[A-Za-z]", row[0]):
                    continue
                values = row[1:]
                if all(re.fullmatch(r"\d{1,3}", value) for value in values):
                    teams.append({"name": row[0], "values": [int(value) for value in values]})
            if len(teams) == 2:
                return {"format": "innings", "columns": header[1:], "teams": teams}

    if sport in ("Formula 1", "Athletics"):
        standings = []
        for row in rows:
            if len(row) < 3 or not re.fullmatch(r"\d{1,2}", row[0]):
                continue
            result = row[-1]
            if not re.fullmatch(r"(?:\d{1,2}:)?\d{1,3}(?:\.\d+)?", result):
                continue
            name = " ".join(row[1:-1])
            if name:
                standings.append({"position": int(row[0]), "name": name, "result": result})
        if len(standings) >= 2:
            return {"format": "standings", "rows": standings}

    return None


def parse_scoreboard(text: str):
    """Return {'runs','wickets','balls','batters'} or None. Expects runs/wickets order."""
    m = _SCORE.search(text)
    if not m:
        return None
    o = _OVERS.search(text)
    return {"runs": int(m[1]), "wickets": int(m[2]),
            "balls": int(o[1]) * 6 + int(o[2]) if o else None,
            "batters": tuple(int(b[0]) for b in _BATTER.findall(text))}


def crop(frame, box):
    """box = (left, top, right, bottom) as fractions of the frame."""
    h, w = frame.shape[:2]
    return frame[int(box[1] * h):int(box[3] * h), int(box[0] * w):int(box[2] * w)]


def field_box_frame_fraction(score_box, field_box):
    """Return a marked field's area as a fraction of the full video frame."""
    score_area = (score_box[2] - score_box[0]) * (score_box[3] - score_box[1])
    field_area = (field_box[2] - field_box[0]) * (field_box[3] - field_box[1])
    return score_area * field_area


def preview_frame(video_path: str):
    import cv2
    cap = cv2.VideoCapture(video_path)
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) // 2))
    ok, frame = cap.read()
    cap.release()
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) if ok else None


def read_scoreboard(video_path: str, box, every: float = 2.0, progress_cb=None, parse=None, max_seconds: float = 150, snapshots: list | None = None, sport: str | None = None, field_boxes: dict | None = None, status: dict | None = None):
    """OCR the cropped score graphic about once every `every` seconds."""
    import cv2
    from rapidocr import RapidOCR
    engine = RapidOCR()
    started, last_img, parsed, layout, field_values = time.monotonic(), None, None, None, None
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    total = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 1
    step = max(int(round(fps * every)), 1)
    readings, i = [], 0
    while cap.grab():
        if time.monotonic() - started >= max_seconds:
            if status is not None:
                status["stopped_at"] = i / fps
            break
        if i % step == 0:
            ok, frame = cap.retrieve()
            if ok:
                img = crop(frame, box)
                snapshot_img = img
                if img.shape[0] < 120:  # small text reads better enlarged
                    img = cv2.resize(img, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                # OCR is slow, so reuse the last reading while the graphic looks the same
                if last_img is None or (cv2.absdiff(img, last_img) > 50).mean() > 0.001:
                    if field_boxes:
                        field_values = {}
                        for name, field_box in field_boxes.items():
                            if (len(field_box) != 4 or
                                    not (0 <= field_box[0] < field_box[2] <= 1 and
                                         0 <= field_box[1] < field_box[3] <= 1)):
                                raise ValueError(f"Invalid marked box for {name}.")
                            field_img = crop(img, field_box)
                            if field_img.size == 0:
                                raise ValueError(f"The marked box for {name} has no image area.")
                            if field_img.shape[0] < 120:
                                field_img = cv2.resize(field_img, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                            result = engine(field_img)
                            field_values[name] = clean_ocr_text(" ".join(result.txts or ())) or None
                        text = " ".join(value for value in field_values.values() if value)
                        parsed = (parse or parse_scoreboard)(text) if text else None
                        layout = None
                        layout_values = {"format": "manual_fields", "fields": dict(field_values)}

                        def score_number(value):
                            if isinstance(value, int):
                                return value
                            if isinstance(value, str) and re.fullmatch(r"\d{1,3}", value.strip()):
                                return int(value)
                            return None

                        score_a, score_b = score_number(field_values.get("score_a")), score_number(field_values.get("score_b"))
                        if parsed is None and score_a is not None and score_b is not None:
                            teams = (field_values.get("team_a"), field_values.get("team_b"))
                            parsed = {
                                "runs": score_a, "wickets": score_b,
                                "teams": teams if any(teams) else None,
                                "balls": None, "batters": (), "text": text,
                            }
                        confirmed_a = score_number(parsed.get("runs")) if parsed else None
                        confirmed_b = score_number(parsed.get("wickets")) if parsed else None
                        if confirmed_a is not None and confirmed_b is not None:
                            parsed = {
                                **parsed,
                                "runs": confirmed_a,
                                "wickets": confirmed_b,
                                "teams": parsed.get("teams") or tuple(
                                    field_values.get(key) for key in ("team_a", "team_b")
                                ),
                                "clock": parsed.get("clock") or field_values.get("clock"),
                                "period": field_values.get("period"),
                                "text": text,
                                "field_values": dict(field_values),
                                "layout_values": layout_values,
                                "status": "confirmed",
                            }
                        else:
                            teams = tuple(field_values.get(key) for key in ("team_a", "team_b"))
                            parsed = {
                                "runs": None, "wickets": None, "teams": teams if any(teams) else None,
                                "balls": None, "batters": (), "clock": field_values.get("clock"),
                                "period": field_values.get("period"), "text": text,
                                "field_values": dict(field_values), "layout_values": layout_values,
                                "status": "unreadable",
                            }
                    else:
                        result = engine(img)
                        text = clean_ocr_text(" ".join(result.txts or ()))
                        parsed = (parse or parse_scoreboard)(text)
                        layout = positioned_ocr_layout(result, img.shape)
                        layout_values = parse_positioned_scoreboard(sport, layout)
                        if parsed is None and layout_values and layout_values["format"] == "score_pair":
                            parsed = {
                                "runs": layout_values["scores"][0],
                                "wickets": layout_values["scores"][1],
                                "teams": layout_values["teams"],
                                "text": text,
                                "balls": None,
                                "batters": (),
                                "layout_values": layout_values,
                            }
                        elif parsed and layout_values:
                            parsed = {**parsed, "layout_values": layout_values}
                    last_img = img
                if parsed:
                    # Keep snapshots only when the cropped frame contains a readable score.
                    if snapshots is not None and (not snapshots or i / fps - snapshots[-1][0] >= total / fps / 60):
                        jpg_ok, jpg = cv2.imencode(".jpg", snapshot_img, [cv2.IMWRITE_JPEG_QUALITY, 60])
                        if jpg_ok:
                            snapshots.append((i / fps, jpg.tobytes()))
                    reading = {"time": i / fps, **parsed}
                    if layout is not None:
                        reading["ocr_layout"] = layout
                    # keep a picture only when the score differs, to save memory
                    if (not readings or _score(readings[-1]) != _score(reading)
                            or (field_values is not None and readings[-1].get("field_values") != field_values)):
                        jpg_ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
                        if jpg_ok:
                            reading["image"] = jpg.tobytes()
                    readings.append(reading)
            if progress_cb:
                progress_cb(min(i / total, 1.0))
        i += 1
    cap.release()
    return readings


def _score(r):
    return r["runs"], r["wickets"]


def score_changes(states, readings):
    """First confirmed score, then one row per change, each with its scoreboard picture."""
    rows = []
    for s in states:
        if rows and _score(rows[-1]) == _score(s):
            continue
        image = next((r["image"] for r in reversed(readings)
                      if r.get("image") and r["time"] <= s["time"] and _score(r) == _score(s)), None)
        rows.append({**s, "image": image})
    return rows


def stable_states(readings, need: int = 2):
    """Keep a score only once it is read `need` times in a row."""
    states, run = [], []
    for r in readings:
        if r.get("status") == "unreadable":
            run = []
            continue
        if run and (r["runs"], r["wickets"], r["batters"]) != (run[0]["runs"], run[0]["wickets"], run[0]["batters"]):
            run = []
        run.append(r)
        if len(run) == need:
            states.append(run[0])
    return states


def _layout_names(reading):
    fields = reading.get("field_values") or {}
    if fields.get("team_a") or fields.get("team_b"):
        return fields.get("team_a"), fields.get("team_b")

    layout_values = reading.get("layout_values") or {}
    if layout_values.get("format") == "score_pair":
        names = layout_values.get("teams") or ()
        return tuple(names[:2]) if len(names) >= 2 else (None, None)

    entries = layout_values.get("players") or layout_values.get("teams") or []
    if entries and isinstance(entries[0], dict):
        names = [entry.get("name") for entry in entries[:2]]
        if len(names) == 1:
            names.append(None)
        return tuple(names[:2])

    standings = layout_values.get("rows") or []
    if standings and isinstance(standings[0], dict):
        names = [entry.get("name") for entry in standings[:2]]
        if len(names) == 1:
            names.append(None)
        return tuple(names[:2])

    names = reading.get("teams") or ()
    return tuple(names[:2]) if len(names) >= 2 else (None, None)


def _name_bounds(layout, name):
    target = " ".join(str(name).casefold().split())
    if not target or target in ("nan", "none") or not layout:
        return None
    for row in layout.get("rows", ()):
        cells = row.get("cells", ())
        for start in range(len(cells)):
            parts = []
            bounds = []
            for cell in cells[start:]:
                parts.append(cell["text"])
                bounds.append(cell["bounds"])
                candidate = " ".join(" ".join(parts).casefold().split())
                if candidate == target:
                    return (
                        min(box[0] for box in bounds), min(box[1] for box in bounds),
                        max(box[2] for box in bounds), max(box[3] for box in bounds),
                    )
                if len(candidate) > len(target):
                    break
    return None


def stable_team_names(readings, field_boxes=None):
    """Return names repeated in stable OCR positions, or neutral labels."""
    needed = max(2, math.ceil(len(readings) * 0.6))
    result = []
    for side, field_name, fallback in ((0, "team_a", "Team A"), (1, "team_b", "Team B")):
        observations = []
        for index, reading in enumerate(readings):
            names = _layout_names(reading)
            name = names[side]
            if not name or str(name).strip().casefold() in ("nan", "none"):
                continue
            bounds = _name_bounds(reading.get("ocr_layout"), name)
            if bounds is None and field_boxes and field_name in field_boxes:
                bounds = field_boxes[field_name]
            if bounds is not None:
                observations.append((index, str(name).strip(), (bounds[0] + bounds[2]) / 2,
                                     (bounds[1] + bounds[3]) / 2))

        stable = []
        for observation in observations:
            same = [candidate for candidate in observations
                    if candidate[1].casefold() == observation[1].casefold()
                    and abs(candidate[2] - observation[2]) <= 0.05
                    and abs(candidate[3] - observation[3]) <= 0.05]
            if len({candidate[0] for candidate in same}) >= needed:
                stable.append(same)
        if stable:
            preferred = max(stable, key=lambda group: len({item[0] for item in group}))
            result.append(Counter(item[1] for item in preferred).most_common(1)[0][0])
        else:
            result.append(fallback)
    return tuple(result)


def scoreboard_table_rows(readings, team_names=("Team A", "Team B"), marked_fields: bool = False):
    """Build readable scoreboard rows, omitting columns with no observed values."""
    def display(value):
        if value is None or (isinstance(value, str) and value.strip().casefold() in ("", "nan", "none")):
            return "—"
        if isinstance(value, (list, tuple)):
            return " · ".join(display(item) for item in value)
        return str(value)

    table = []
    for reading in readings:
        fields = reading.get("field_values") or {} if marked_fields else {}
        values = reading.get("layout_values") or {}
        score_a = score_b = None
        if marked_fields:
            score_a = fields.get("score_a") or fields.get("score")
            score_b = fields.get("score_b")
        if values.get("format") == "score_pair":
            scores = values.get("scores") or ()
            if len(scores) >= 2:
                score_a, score_b = scores[:2]
        elif values.get("format") == "sets":
            entries = values.get("players") or values.get("teams") or []
            if len(entries) >= 2:
                score_a = entries[0].get("set_scores")
                score_b = entries[1].get("set_scores")
        elif values.get("format") == "innings":
            entries = values.get("teams") or []
            if len(entries) >= 2:
                score_a = entries[0].get("values")
                score_b = entries[1].get("values")
        elif values.get("format") == "standings":
            entries = values.get("rows") or []
            if len(entries) >= 2:
                score_a = entries[0].get("result")
                score_b = entries[1].get("result")
        if score_a is None and score_b is None and reading.get("status") != "unreadable":
            runs, wickets = reading.get("runs"), reading.get("wickets")
            if isinstance(runs, (int, float)) and isinstance(wickets, (int, float)):
                score_a, score_b = runs, wickets

        row = {
            "Time": mc.stamp(reading["time"]),
            "Team A": display(team_names[0]),
            "Score A": display(score_a),
            "Score B": display(score_b),
            "Team B": display(team_names[1]),
            "Period": display(fields.get("period") if marked_fields else reading.get("period")),
            "Clock": display(fields.get("clock") if marked_fields else reading.get("clock")),
        }
        table.append(row)

    if not table:
        return []
    columns = ["Time"] + [column for column in ("Team A", "Score A", "Score B", "Team B", "Period", "Clock")
                          if any(row[column] != "—" for row in table)]
    return [{column: row[column] for column in columns} for row in table]


def score_events(states):
    events = []

    def add(state, label, old):
        events.append({"time": state["time"], "event": label, "confidence": 0.9,
                       "source": "scoreboard", "crowd_z": None,
                       "commentary": f"Score changed from {old['runs']}/{old['wickets']} "
                                     f"to {state['runs']}/{state['wickets']}."})

    for a, b in zip(states, states[1:]):
        dr, dw = b["runs"] - a["runs"], b["wickets"] - a["wickets"]
        # big jumps mean a new innings, a long break or a misread
        if not (0 <= dr <= 7 and 0 <= dw <= 1):
            continue
        one_ball = a["balls"] is None or b["balls"] is None or 0 <= b["balls"] - a["balls"] <= 1
        if dw == 1:
            add(b, "Wicket", a)
        elif one_ball and dr in (4, 6):
            add(b, "Four" if dr == 4 else "Six", a)
        for mark, label in ((50, "Fifty"), (100, "Century")):
            if any(p < mark <= n and n - p <= 7 for p, n in zip(a["batters"], b["batters"])):
                add(b, label, a)
    return events


def merge_scoreboard(events, score_evs, states, lag: float = 12.0, readings=None):
    """Confirm audio events with score changes, add missed ones, flag unsupported ones."""
    out = [dict(e) for e in events]
    used = set()
    for s in score_evs:
        near = [i for i, e in enumerate(out) if i not in used and -3 <= s["time"] - e["time"] <= lag
                and e["event"] in (s["event"], mc.CROWD_LABEL)]
        if near:
            i = min(near, key=lambda i: (out[i]["event"] != s["event"], abs(s["time"] - out[i]["time"])))
            e = out[i]
            used.add(i)
            if e["event"] == mc.CROWD_LABEL:
                e["event"] = s["event"]
            e.update(source="confirmed by scoreboard", confidence=0.99)
        else:
            used.add(len(out))
            out.append({**s, "time": max(s["time"] - 4, 0)})
    for i, e in enumerate(out):
        if i in used or e["event"] not in ("Six", "Four", "Wicket"):
            continue
        covered = (any(x["time"] <= e["time"] for x in states)
                   and any(x["time"] >= e["time"] + lag and x.get("status") != "unreadable"
                           for x in (readings or states)))
        if covered:
            e.update(source="not on scoreboard", confidence=round(max(e["confidence"] - 0.3, 0.4), 2))
    return sorted(out, key=lambda e: e["time"])


_WORDS = {"Six": ("six", "sixes"), "Four": ("four", "fours"), "Wicket": ("wicket", "wickets"),
          "Fifty": ("fifty", "fifties"), "Century": ("century", "centuries")}
_PHRASE = {"Six": "a six was hit", "Four": "a four was hit", "Wicket": "a wicket fell",
           "Fifty": "a batter reached fifty", "Century": "a batter reached a century",
           mc.CROWD_LABEL: "the crowd reacted loudly"}


def _join(bits):
    return bits[0] if len(bits) == 1 else ", ".join(bits[:-1]) + " and " + bits[-1]


def write_summary(events, duration, states=(), detailed=False):
    if not events and not states:
        return "No key moments were detected in this clip."
    counts = {k: sum(e["event"] == k for e in events) for k in _WORDS}
    bits = [f"{n} {_WORDS[k][n != 1]}" for k, n in counts.items() if n]
    text = [f"This {mc.stamp(duration)} clip features {_join(bits)}." if bits
            else f"No boundaries, wickets or milestones were identified in this {mc.stamp(duration)} clip."]
    if states:
        a, b = states[0], states[-1]
        text.append(f"The scoreboard read {a['runs']}/{a['wickets']} at the first reading "
                    f"and {b['runs']}/{b['wickets']} at the last.")
    if not detailed:
        key = [e for e in events if e["event"] in ("Wicket", "Six", "Century")]
        if key:
            best = max(key, key=lambda e: e["confidence"])
            text.append(f"A highlight came at {mc.stamp(best['time'])}, when {_PHRASE[best['event']]}.")
        return " ".join(text)
    lines = [f"At {mc.stamp(e['time'])}, {_PHRASE[e['event']]}." for e in events]
    return " ".join(text) + "\n\n" + " ".join(lines)


def clip_ranges(events, duration, before=6.0, after=5.0):
    ranges = []
    for e in sorted(events, key=lambda e: e["time"]):
        a, b = max(e["time"] - before, 0), min(e["time"] + after, duration)
        if ranges and a <= ranges[-1][1]:
            ranges[-1][1] = max(ranges[-1][1], b)
        elif b > a:
            ranges.append([a, b])
    return ranges


def make_reel(ffmpeg, video_path, ranges, workdir):
    """Cut each range, join them and return the MP4 path."""
    if not ranges:
        raise ValueError("There are no moments to put in the reel.")

    def run(args):
        p = subprocess.run([ffmpeg, "-y", *args], capture_output=True, text=True, errors="replace")
        if p.returncode:
            raise RuntimeError("Could not build the reel: " + p.stderr[-400:])

    names = []
    for i, (a, b) in enumerate(ranges):
        names.append(f"clip{i:03d}.mp4")
        run(["-ss", f"{a:.2f}", "-i", video_path, "-t", f"{b - a:.2f}",
             "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "veryfast",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", os.path.join(workdir, names[-1])])
    listing, out = os.path.join(workdir, "list.txt"), os.path.join(workdir, "highlights.mp4")
    with open(listing, "w") as f:
        f.writelines(f"file '{n}'\n" for n in names)
    run(["-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", out])
    return out
