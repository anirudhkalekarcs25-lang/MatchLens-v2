import os, sys, wave, unittest
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import matchlens_core as mc


def labels(text):
    return set(mc.analyse_sentence(text))


class CommentaryTests(unittest.TestCase):
    SIXES = [
        "That's gone for six!", "And that is 6 runs", "SIX!", "He's launched it into the stands",
        "Maximum!", "Cleared the ropes with ease", "That's gone a long way", "Out of the ground!",
        "what a huge hit", "Gone for 6", "Sails over the boundary", "that's a flat six",
        "Smashed it over long on", "Fans catch it in the stands", "He's hit that for a sixer",
        "Over the fence and into the crowd", "6 runs, what a shot", "That is a massive hit, six more",
    ]
    FOURS = ["Four!", "That's four runs", "Cracked away for 4", "Races away to the boundary",
             "Beats the fielder to the fence", "Pierces the gap, that's four", "Gone for four"]
    WICKETS = ["Bowled him!", "He's caught at slip", "LBW! Plumb in front", "Run out!", "Stumped by the keeper",
               "That's a wicket", "He is given out", "Edged and taken behind", "Clean bowled, timber!",
               "The finger goes up", "Dismissed for ninety"]
    NEGATIVES = [
        "India need six runs to win", "Four wickets in hand", "He's not out", "Six overs remaining",
        "The wicketkeeper moves to his left", "India 186 for 4 after 30 overs", "A century partnership for the second wicket",
        "Dropped catch at gully", "Good length, no ball called", "Hundred and twenty for four",
        "Sixth ball of the over", "Two runs, great running between the wickets", "Captain has four slips in place", "They scored four hundred last time", "Hundred percent effort", "the fourth umpire", "It's a slow pitch today",
    ]

    def test_sixes(self):
        for t in self.SIXES:
            self.assertIn("Six", labels(t), t)

    def test_fours(self):
        for t in self.FOURS:
            self.assertIn("Four", labels(t), t)

    def test_wickets(self):
        for t in self.WICKETS:
            self.assertIn("Wicket", labels(t), t)

    def test_no_false_positives(self):
        for t in self.NEGATIVES:
            self.assertFalse(labels(t) & {"Six", "Four", "Wicket", "Century", "Fifty"}, f"{t} -> {labels(t)}")

    def test_six_beats_weak_four(self):
        self.assertEqual(labels("Over the boundary, that's six"), {"Six"})

    def test_milestones(self):
        self.assertIn("Fifty", labels("He brings up his fifty"))
        self.assertIn("Fifty", labels("Half century for Kohli, 50 off 38"))
        self.assertIn("Century", labels("He raises his bat, that's a century"))
        self.assertIn("Century", labels("Three figures, what a ton"))

    def test_multiple_events_in_one_chunk(self):
        segs = [{"start": 0, "end": 12, "text": "Cracked away for four. Next ball, he is bowled! Then a six over long on."}]
        got = [e["event"] for e in mc.find_events(segs)]
        self.assertEqual(sorted(got), ["Four", "Six", "Wicket"])

    def test_timestamp_inside_segment(self):
        segs = [{"start": 100, "end": 112, "text": "Quiet start to the over. " * 3 + "That's gone for six!"}]
        t = mc.find_events(segs)[0]["time"]
        self.assertTrue(106 < t <= 112, t)

    def test_overlap_dedupe(self):
        segs = [{"start": 0, "end": 12, "text": "and that's a six"}, {"start": 10, "end": 22, "text": "that's a six wow"}]
        self.assertEqual(len([e for e in mc.find_events(segs, dedupe_window=8) if e["event"] == "Six"]), 1)

    def test_two_real_sixes_kept(self):
        segs = [{"start": 5, "end": 9, "text": "six!"}, {"start": 60, "end": 64, "text": "another six!"}]
        self.assertEqual(len(mc.find_events(segs)), 2)


def synth_audio(path, secs=90, bursts=((30, 35), (62, 66)), rate=16000, seed=1):
    rng = np.random.default_rng(seed)
    t = np.arange(secs * rate) / rate
    x = rng.normal(0, 0.02, len(t)) * (1 + 0.4 * np.sin(2 * np.pi * 0.05 * t))   # ambient + commentary
    for a, b in bursts:
        m = (t >= a) & (t < b)
        x[m] += rng.normal(0, 0.25, m.sum())                                       # roar
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(rate); wf.writeframes(pcm.tobytes())


class AudioTests(unittest.TestCase):
    def test_fusion(self):
        events = [{"time": 31, "event": "Six", "commentary": "six!", "confidence": 0.9, "source": "commentary", "crowd_z": None}]
        peaks = [{"time": 30, "peak_time": 32, "z": 6.0}, {"time": 70, "peak_time": 72, "z": 4.0}]
        segs = [{"start": 68, "end": 74, "text": "what a delivery"}]
        out = mc.fuse(events, peaks, segs)
        self.assertEqual(out[0]["source"], "commentary+crowd")
        self.assertGreater(out[0]["confidence"], 0.9)
        self.assertEqual(out[1]["event"], mc.CROWD_LABEL)
        self.assertIn("what a delivery", out[1]["commentary"])
        self.assertEqual(len(mc.fuse(events, peaks, segs, include_crowd_only=False)), 1)

    def test_summary(self):
        ev = [{"time": 31, "event": "Six", "confidence": 1, "source": "commentary+crowd", "commentary": ""},
              {"time": 50, "event": "Six", "confidence": .9, "source": "commentary", "commentary": ""},
              {"time": 70, "event": "Fifty", "confidence": .9, "source": "commentary", "commentary": ""}]
        s = mc.build_summary(ev, 90)
        self.assertIn("2 sixes", s); self.assertIn("1 fifty", s)


def test_crowd_peaks_found(tmp_path):
    p = tmp_path / "synth.wav"
    synth_audio(str(p))
    data, rate = mc.read_wav(str(p))
    db, win = mc.loudness_db(data, rate)
    peaks = mc.detect_crowd_peaks(db, win, sensitivity=2.0)
    times = [round(x["time"]) for x in peaks]
    assert len(peaks) == 2, times
    assert any(27 <= t <= 33 for t in times), times
    assert any(59 <= t <= 65 for t in times), times


def test_quiet_audio_no_peaks(tmp_path):
    p = tmp_path / "synth_quiet.wav"
    synth_audio(str(p), bursts=())
    data, rate = mc.read_wav(str(p))
    db, win = mc.loudness_db(data, rate)
    assert mc.detect_crowd_peaks(db, win) == []


def test_real_ffmpeg_extraction(tmp_path):
    import imageio_ffmpeg, subprocess
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    audio = tmp_path / "a.wav"
    video = tmp_path / "v.mp4"
    raw = tmp_path / "raw.wav"
    speech = tmp_path / "speech.wav"
    synth_audio(str(audio), secs=20, bursts=((8, 11),))
    subprocess.run([ff, "-y", "-f", "lavfi", "-i", "color=c=green:s=160x120:d=20", "-i", str(audio),
                    "-shortest", "-c:v", "libx264", "-c:a", "aac", str(video)], capture_output=True)
    ok, err = mc.extract_audio(ff, str(video), str(raw), str(speech))
    assert ok, err
    d, r = mc.read_wav(str(raw)); assert r == 16000; assert len(d) > 15 * r
    d2, _ = mc.read_wav(str(speech)); assert len(d2) > 15 * r


if __name__ == "__main__":
    unittest.main(verbosity=1)
