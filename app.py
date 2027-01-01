import base64
import html
import io
import os
import shutil
import tempfile
import time
from collections import Counter

import imageio_ffmpeg
import numpy as np
import pandas as pd
import streamlit as st

import auth
import extras
import matchlens_core as mc
import sources
import sports
import theme

st.set_page_config(page_title="MatchLens | Match summariser", page_icon="🏆",
                   layout="wide", initial_sidebar_state="expanded")

STYLE = {
    "Six": ("🚀", "#f6c66b"),
    "Four": ("🏏", "#4de1d2"),
    "Wicket": ("🎯", "#ff6b81"),
    "Fifty": ("⭐", "#b69cff"),
    "Century": ("💯", "#7ee787"),
    mc.CROWD_LABEL: ("📣", "#8fa8bd"),
}
SCORE_FIELDS = (
    ("team_a", "Team A name"),
    ("score_a", "Team A score"),
    ("team_b", "Team B name"),
    ("score_b", "Team B score"),
    ("score", "Single score (for example, cricket runs/wickets)"),
    ("clock", "Clock"),
    ("period", "Period, innings or set"),
)

st.markdown(theme.CSS, unsafe_allow_html=True)


def log_out():
    st.session_state.clear()


# Nothing below this gate runs without a valid session.
if st.session_state.get("user") and time.time() - st.session_state.get("seen", 0) > auth.IDLE_SECONDS:
    log_out()
    st.info("You were logged out after 30 minutes without activity.")
if not st.session_state.get("user"):
    st.markdown(theme.BANNER, unsafe_allow_html=True)
    _, middle, _ = st.columns([1, 1.4, 1])
    with middle:
        login_tab, signup_tab = st.tabs(["Log in", "Sign up"])
        with login_tab, st.form("login"):
            name = st.text_input("Username", max_chars=20)
            password = st.text_input("Password", type="password", max_chars=128)
            if st.form_submit_button("Log in"):
                ok, result = auth.log_in(name, password)
                if ok:
                    st.session_state.update(user=result, seen=time.time())
                    st.rerun()
                st.error(result)
        with signup_tab, st.form("signup"):
            name = st.text_input("Choose a username", max_chars=20)
            email = st.text_input("Email", max_chars=254)
            password = st.text_input("Create a password", type="password", max_chars=128,
                                     help="10+ characters with uppercase, lowercase, a number and a symbol.")
            confirm = st.text_input("Confirm password", type="password", max_chars=128)
            if st.form_submit_button("Create account"):
                ok, message = auth.sign_up(name, email, password, confirm)
                if ok:  # go straight into the app
                    st.session_state.update(user=message, seen=time.time())
                    st.rerun()
                st.error(message)
    st.stop()
st.session_state["seen"] = time.time()


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
@st.cache_resource(show_spinner=False)
def get_whisper(name):
    return mc.load_whisper(name)


def run_pipeline(uploaded, engine, language, whisper_model, score_box=None, sport="Cricket", field_boxes=None):
    tmp = tempfile.mkdtemp(prefix="matchlens_")
    try:
        ext = os.path.splitext(uploaded.name)[1] or ".mp4"
        vpath = os.path.join(tmp, "input" + ext)
        raw, speech = os.path.join(tmp, "raw.wav"), os.path.join(tmp, "speech.wav")
        with open(vpath, "wb") as f:
            f.write(uploaded.getbuffer())

        bar = st.progress(0.0, text="Extracting audio…")
        ok, err = mc.extract_audio(imageio_ffmpeg.get_ffmpeg_exe(), vpath, raw, speech)
        if not ok:
            if "does not contain any stream" in err or "Output file #0 does not contain" in err:
                st.error("This video has no audio track, so commentary and crowd analysis are impossible.")
            else:
                st.error("Audio extraction failed. Please try another video file (MP4 works best).")
            return None

        data, rate = mc.read_wav(raw)
        duration = len(data) / rate
        if duration < 3:
            st.error("The clip is too short to analyse.")
            return None
        db, win = mc.loudness_db(data, rate)

        bar.progress(0.08, text="Listening to the commentary…")

        def cb(frac):
            bar.progress(min(0.08 + 0.9 * frac, 0.98), text=f"Transcribing commentary… {int(frac * 100)}%")

        started = time.time()
        if engine == "whisper":
            with st.spinner("Loading Whisper model (the first run downloads it, one-time)…"):
                model = get_whisper(whisper_model)
            segments = mc.transcribe_whisper(model, speech, duration, cb, prompt=mc.CRICKET_PROMPT if sport == "Cricket" else f"{sport} commentary.")
        else:
            segments = mc.transcribe_google(speech, language=language, progress_cb=cb)
        speech_secs, started = time.time() - started, time.time()
        readings, snapshots, ocr_status = [], [], {}
        st.session_state.pop("ocr_stopped", None)
        if score_box:
            bar.progress(0.0, text="Reading the scoreboard (the first run can take a few minutes)…")
            try:
                readings = extras.read_scoreboard(
                    vpath, score_box, status=ocr_status, snapshots=snapshots, sport=sport, field_boxes=field_boxes, **({"max_seconds": 900} if sport == "Cricket" else {"every": max(2.0, duration / 60), "max_seconds": 240}), parse=extras.parse_scoreboard if sport == "Cricket" else lambda t: sports.parse_score(sport, t), progress_cb=lambda f: bar.progress(f, text="Reading the scoreboard…"))
                if "stopped_at" in ocr_status:
                    st.session_state["ocr_stopped"] = ocr_status["stopped_at"]
                if not readings:
                    st.warning("No score was read. Adjust the scoreboard box so it covers the score, then analyse again.")
            except Exception as exc:  # keep the audio results if OCR fails
                st.warning(f"Scoreboard reading failed: {exc}")
        bar.progress(1.0, text="Analysis complete")
        return {"timing": (speech_secs, time.time() - started), "readings": readings, "snapshots": snapshots,
                "box": score_box, "field_boxes": field_boxes, "duration": duration, "segments": segments,
                "db": db, "win": win, "engine": engine}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def timeline_svg(db, win, events, duration):
    """Loudness timeline with event markers, returned as an <img> data-URI (theme-safe)."""
    W, H, PAD_T, PAD_B, PAD_L = 1000, 210, 34, 30, 14
    sm = np.convolve(db, np.ones(3) / 3, mode="same")
    lo, hi = float(np.percentile(sm, 2)), float(np.max(sm))
    span = max(hi - lo, 1e-6)
    n = len(sm)
    step = max(n // 500, 1)
    pts = []
    for i in range(0, n, step):
        x = PAD_L + (i * win / max(duration, 1)) * (W - 2 * PAD_L)
        y = PAD_T + (1 - (sm[i] - lo) / span) * (H - PAD_T - PAD_B)
        pts.append((x, min(max(y, PAD_T), H - PAD_B)))
    base = H - PAD_B
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"{pts[0][0]:.1f},{base} {line} {pts[-1][0]:.1f},{base}"
    tick = 10 if duration <= 90 else 15 if duration <= 180 else 30 if duration <= 480 else 60
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="Arial, sans-serif">',
           '<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4de1d2" stop-opacity=".55"/>'
           '<stop offset="1" stop-color="#4de1d2" stop-opacity=".03"/></linearGradient></defs>',
           f'<rect width="{W}" height="{H}" rx="14" fill="#111c58"/>',
           f'<polygon points="{area}" fill="url(#g)"/>',
           f'<polyline points="{line}" fill="none" stroke="#4de1d2" stroke-width="1.6"/>']
    t = 0
    while t <= duration:
        x = PAD_L + t / max(duration, 1) * (W - 2 * PAD_L)
        out.append(f'<line x1="{x:.1f}" y1="{base}" x2="{x:.1f}" y2="{base + 5}" stroke="#5d7389"/>')
        out.append(f'<text x="{x:.1f}" y="{H - 10}" fill="#8fa8bd" font-size="11" text-anchor="middle">{mc.stamp(t)}</text>')
        t += tick
    for e in events:
        color = STYLE.get(e["event"], ("", "#fff"))[1]
        x = PAD_L + e["time"] / max(duration, 1) * (W - 2 * PAD_L)
        dash = ' stroke-dasharray="4 4"' if e["event"] == mc.CROWD_LABEL else ""
        out.append(f'<line x1="{x:.1f}" y1="{PAD_T - 6}" x2="{x:.1f}" y2="{base}" stroke="{color}" stroke-width="2"{dash} opacity=".9"/>')
        out.append(f'<circle cx="{x:.1f}" cy="{PAD_T - 10}" r="6" fill="{color}"/>')
    out.append(f'<text x="{PAD_L}" y="16" fill="#8fa8bd" font-size="11">CROWD &amp; COMMENTARY LOUDNESS · markers = detected moments</text>')
    out.append("</svg>")
    b64 = base64.b64encode("".join(out).encode()).decode()
    return f'<img style="width:100%;border-radius:14px" src="data:image/svg+xml;base64,{b64}"/>'


def event_card(e):
    emoji, color = STYLE.get(e["event"], ("•", "#fff"))
    badge = {"confirmed by scoreboard": '<span class="badge b-ok">✓ SCOREBOARD</span>',
             "scoreboard": '<span class="badge b-ok">SCOREBOARD ONLY</span>',
             "not on scoreboard": '<span class="badge b-crowd">NOT ON SCOREBOARD · REVIEW</span>',
             "edited by you": '<span class="badge b-text">EDITED</span>',
             "commentary+crowd": '<span class="badge b-ok">✓ CROWD CONFIRMED</span>',
             "commentary": '<span class="badge b-text">COMMENTARY</span>',
             "crowd": '<span class="badge b-crowd">CROWD ONLY · REVIEW</span>'}[e["source"]]
    pct = int(e["confidence"] * 100)
    quote = html.escape(e["commentary"]) if e["commentary"] else "—"
    return (f'<div class="event" style="border-left-color:{color}">'
            f'<div style="display:flex;justify-content:space-between;gap:10px;align-items:center">'
            f'<span><span class="event-type" style="color:{color}">{emoji} {html.escape(e["event"])}</span>{badge}</span>'
            f'<span class="event-time">{mc.stamp(e["time"])}</span></div>'
            f'<div style="margin-top:7px;color:#d7e3ef">{quote}</div>'
            f'<div class="confbar"><div style="width:{pct}%;background:{color}"></div></div>'
            f'<div class="small-muted" style="margin-top:4px">confidence {pct}%</div></div>')


# ----------------------------------------------------------------------------
# sidebar
# ----------------------------------------------------------------------------
with st.sidebar:
    st.markdown("## 🏆 MatchLens")
    st.markdown(f"Signed in as **{st.session_state['user']}**")
    st.button("Log out", on_click=log_out)
    st.markdown("---")
    st.markdown("**Detection settings**")
    has_whisper = mc.whisper_available()
    options = (["Whisper · offline, most accurate"] if has_whisper else []) + ["Google · online, quick"]
    engine_label = st.radio("Speech engine", options, help="Whisper understands noisy cricket commentary far better.")
    engine = "whisper" if engine_label.startswith("Whisper") else "google"
    if not has_whisper:
        st.caption("Tip: run `pip install faster-whisper` for much better six detection.")
    whisper_model = "base.en"
    language = "en-IN"
    if engine == "whisper":
        whisper_model = st.selectbox("Whisper model", ["base.en", "small.en", "tiny.en"],
                                     help="small.en is more accurate but slower; tiny.en is fastest.")
    else:
        language = st.selectbox("Commentary accent", ["en-IN", "en-GB", "en-US", "en-AU", "en-ZA"])
    st.markdown("**Live filters** (no re-analysis needed)")
    min_conf = st.slider("Minimum confidence", 0.40, 0.95, 0.55, 0.05,
                         help="Lower = catches more, including uncertain moments.")
    use_crowd = st.toggle("Use crowd-roar detection", value=True,
                          help="Finds sixes/wickets from the crowd's reaction even when speech recognition fails.")
    sens = st.slider("Crowd sensitivity", 1.2, 4.0, 2.0, 0.1,
                     help="Lower = more sensitive (more crowd moments).", disabled=not use_crowd)
    crowd_only = st.toggle("Show crowd-only moments", value=True, disabled=not use_crowd)
# ----------------------------------------------------------------------------
# hero + upload
# ----------------------------------------------------------------------------
chosen = st.selectbox("Which sport is your video?", list(sports.SPORTS), index=None, placeholder="Choose a sport first")
sport = chosen or "Other sport"
STYLE = sports.style(sport, STYLE)
home_tab, sum_tab, board_tab = st.tabs(["Home", "Summariser", "Scoreboard"])
with home_tab:
    st.markdown(theme.HOME, unsafe_allow_html=True)
with sum_tab:
    left, right = st.columns([1.55, 1], gap="large")
    with left:
        st.markdown("### Upload match footage")
        mode = st.radio("Video source", ["Upload a file", "Paste a link"], horizontal=True)
        uploaded = None
        if mode == "Paste a link":
            url = st.text_input("YouTube or direct video link")
            allowed = st.checkbox("I own this video or have permission to download it")
            if st.button("Fetch video", disabled=not (url and allowed)):
                st.session_state.pop("linked", None)
                try:
                    with st.spinner("Fetching the video…"):
                        st.session_state["linked"] = (url, sources.fetch(url, imageio_ffmpeg.get_ffmpeg_exe()))
                except Exception as exc:
                    st.error(str(exc))
            linked = st.session_state.get("linked")
            if linked and linked[0] == url:
                uploaded = linked[1]
                uploaded.seek(0)
        else:
            uploaded = st.file_uploader("Choose a match video", type=["mp4", "mov", "mkv", "avi", "webm", "m4v"],
                                    label_visibility="collapsed")
        if uploaded:
            st.video(uploaded)
            st.markdown(f"<div class='small-muted'>Selected file · {html.escape(uploaded.name)} · {uploaded.size / 1024 / 1024:.1f} MB</div>",
                        unsafe_allow_html=True)
        else:
            st.markdown("<div class='panel'><div style='font-size:34px'>🎥</div><h3 style='margin:8px 0'>Drop your match clip here</h3>"
                        "<div class='small-muted'>MP4, MOV, MKV, AVI or WEBM · Works best with live commentary audio</div></div>",
                        unsafe_allow_html=True)
    with right:
        st.markdown("### How it works")
        st.markdown("<div class='panel'>1. The commentary is transcribed.<br>2. Crowd roars are detected.<br>"
                    "3. The scoreboard is read, if you switch it on.<br>4. You review the moments and download the results.</div>",
                    unsafe_allow_html=True)

    # ----------------------------------------------------------------------------
    # analysis
    # ----------------------------------------------------------------------------
    st.markdown("## Match centre")

    @st.cache_data(show_spinner=False, max_entries=2)
    def middle_frame(data, ext):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "v" + ext)
            with open(path, "wb") as f:
                f.write(data)
            return extras.preview_frame(path)


    if uploaded:
        file_key = f"{sport}:{uploaded.name}:{uploaded.size}"
        score_box = None
        field_boxes = None
        mark_fields = False
        score_preview = None
        if st.toggle("Read the on-screen scoreboard", help="Needs a score graphic such as 186/4 (18.2). Takes longer."):
            xs = st.slider("Scoreboard left and right edges (%)", 0, 100, (0, 100) if sport == "Cricket" else (0, 45), key=f"xs-{sport}")
            ys = st.slider("Scoreboard top and bottom edges (%)", 0, 100, (80, 100) if sport == "Cricket" else (0, 18), key=f"ys-{sport}")
            if xs[0] < xs[1] and ys[0] < ys[1]:
                score_box = (xs[0] / 100, ys[0] / 100, xs[1] / 100, ys[1] / 100)
                try:
                    frame = middle_frame(uploaded.getvalue(), os.path.splitext(uploaded.name)[1] or ".mp4")
                    if frame is not None:
                        score_preview = extras.crop(frame, score_box)
                        st.image(score_preview, caption="This area will be read. It should show the score.")
                except ImportError:
                    st.error("Run `pip install -r requirements.txt` to enable scoreboard reading.")
                    score_box = None
            mode = st.radio("Scoreboard mode", ["Automatic", "Mark fields"], horizontal=True, key=f"score-mode-{sport}")
            mark_fields = mode == "Mark fields"
            if mark_fields and score_box is not None:
                st.caption("Each box is positioned relative to the selected scoreboard crop.")
                field_boxes = {}
                for field_name, field_label in SCORE_FIELDS:
                    with st.expander(field_label):
                        enabled = st.checkbox(
                            f"Read {field_label.lower()}",
                            value=False,
                            key=f"mark-enabled-{file_key}-{field_name}",
                        )
                        if enabled:
                            field_x = st.slider(
                                f"{field_label} left and right (%)", 0, 100, (0, 100),
                                key=f"mark-x-{file_key}-{field_name}",
                            )
                            field_y = st.slider(
                                f"{field_label} top and bottom (%)", 0, 100, (0, 100),
                                key=f"mark-y-{file_key}-{field_name}",
                            )
                            if field_x[0] < field_x[1] and field_y[0] < field_y[1]:
                                field_box = (
                                    field_x[0] / 100, field_y[0] / 100,
                                    field_x[1] / 100, field_y[1] / 100,
                                )
                                field_boxes[field_name] = field_box
                                area = extras.field_box_frame_fraction(score_box, field_box)
                                if area > 0.15:
                                    st.warning(
                                        f"{field_label} box covers {area:.0%} of the full frame; "
                                        "narrow it to the field."
                                    )
                                if score_preview is not None:
                                    st.image(
                                        extras.crop(score_preview, field_box),
                                        caption=f"Preview: {field_label}",
                                    )
                            else:
                                st.warning(f"Set valid edges for {field_label.lower()}.")
                if not field_boxes:
                    st.info("Enable and mark at least one field before analysing.")
        if st.button("⚡ ANALYSE MATCH & GENERATE SUMMARY",
                     disabled=chosen is None or (mark_fields and not field_boxes)):
            try:
                res = run_pipeline(uploaded, engine, language, whisper_model, score_box, sport, field_boxes)
            except Exception as exc:  # friendly error, never a stack trace
                res = None
                st.error(f"Analysis stopped: {exc}")
            if res:
                res["key"] = file_key
                st.session_state["result"] = res

        res = st.session_state.get("result")
        if res and res.get("key") == file_key:
            duration, segments = res["duration"], res["segments"]
            st.caption(f"Time taken: speech-to-text {res['timing'][0]:.0f}s, scoreboard {res['timing'][1]:.0f}s. "
                       f"Commentary lines recognised: {len(segments)}.")

            if "ocr_stopped" in st.session_state:
                st.warning(f"The scoreboard was only read up to {mc.stamp(st.session_state['ocr_stopped'])}. "
                           "Later moments are not checked against it.")

            # Everything below is recomputed instantly when sidebar filters change.
            text_events = sports.find_events(sport, segments) if sport != "Cricket" else mc.find_events(segments, min_conf=min_conf,
                                         dedupe_window=3.0 if res["engine"] == "whisper" else 7.0)
            text_events = [e for e in text_events if e["confidence"] >= min_conf]
            peaks = mc.detect_crowd_peaks(res["db"], res["win"], sensitivity=sens) if use_crowd else []
            events = mc.fuse(text_events, peaks, segments, include_crowd_only=use_crowd and crowd_only)
            if use_crowd:
                events = [e for e in events if e["source"] != "crowd" or e["confidence"] >= min_conf - 0.15]
            states = extras.stable_states(res["readings"])
            if res["box"] and sport == "Cricket":
                events = extras.merge_scoreboard(events, extras.score_events(states), states, readings=res["readings"])
            elif res["box"]:
                events = sports.add_goals(sport, events, states)

            st.markdown("### ✏️ Review detected moments")
            st.caption("Untick a wrong detection or change its type. The summary, timeline, downloads and reel follow your edits. "
                       "Changing detection filters can reset them.")
            if events:
                table = pd.DataFrame([{"keep": True, "time": mc.stamp(e["time"]), "event": e["event"],
                                       "source": e["source"], "commentary": e["commentary"]} for e in events])
                edited = st.data_editor(
                    table, hide_index=True, disabled=["time", "source", "commentary"],
                    column_config={"keep": st.column_config.CheckboxColumn("Keep"),
                                   "event": st.column_config.SelectboxColumn("Type", options=list(STYLE), required=True)},
                    key=f"edit-{file_key}-{hash(table.to_csv())}")
                reviewed = []
                for e, row in zip(events, edited.to_dict("records")):
                    if row["keep"]:
                        if row["event"] != e["event"]:
                            e = {**e, "event": row["event"], "source": "edited by you", "confidence": 1.0}
                        reviewed.append(e)
                events = reviewed
            counts = Counter(e["event"] for e in events)

            if sport == "Cricket":
                st.markdown("### 📊 Analysis overview")
                cols = st.columns(5)
                cols[0].metric("Key moments", len(events))
                cols[1].metric("Sixes", counts.get("Six", 0))
                cols[2].metric("Fours", counts.get("Four", 0))
                cols[3].metric("Wickets", counts.get("Wicket", 0))
                cols[4].metric("Milestones", counts.get("Fifty", 0) + counts.get("Century", 0))
            else:
                st.markdown("### 📊 Analysis overview")
                for col, (name, n) in zip(st.columns(4), [("Key moments", len(events))] + counts.most_common(3)):
                    col.metric(name, n)

            st.markdown("### ✨ Generated match summary")
            length = st.radio("Summary length", ["Short", "Detailed"], horizontal=True)
            detailed = length == "Detailed"
            summary = (extras.write_summary(events, duration, states, detailed=detailed) if sport == "Cricket"
                       else sports.summary(sport, events, duration, states, detailed, segments))
            if os.environ.get("ANTHROPIC_API_KEY") and auth.can_use_ai(st.session_state["user"]) and st.button("Write an AI narrative"):
                score_text = [r.get("text", f"{r['runs']}/{r['wickets']}") for r in states][-10:]
                text = sports.ai_summary(sport, events, segments, score_text, detailed)
                if text:
                    st.session_state["ai"] = (f"{file_key}:{detailed}", text)
                else:
                    st.warning("The AI service didn't respond. The standard summary is shown.")
            if st.session_state.get("ai", ("",))[0] == f"{file_key}:{detailed}":
                summary = st.session_state["ai"][1]
            with st.container(border=True):
                st.write(summary)

            st.markdown("### 📈 Match timeline")
            st.markdown(timeline_svg(res["db"], res["win"], events, duration), unsafe_allow_html=True)
            legend = "".join(f"<span class='pill' style='color:{c};border-color:{c}55;background:{c}18'>{em} {name}</span>"
                             for name, (em, c) in STYLE.items())
            st.markdown(f"<div style='margin-top:8px'>{legend}</div>", unsafe_allow_html=True)

            st.markdown("### 🏆 Key moments")
            if events:
                kinds = [k for k in STYLE if counts.get(k)]
                shown = st.multiselect("Filter by type", kinds, default=kinds)
                visible = [e for e in events if e["event"] in shown]

                st.markdown("**▶ Moment player**")
                labels = [f"{mc.stamp(e['time'])} · {e['event']} ({int(e['confidence'] * 100)}%)" for e in visible]
                if visible:
                    pick = st.selectbox("Jump to a moment", range(len(visible)), format_func=lambda i: labels[i])
                    st.video(uploaded, start_time=max(int(visible[pick]["time"]) - 3, 0))
                    st.caption("Playback starts 3 seconds before the detected moment.")
                for e in visible:
                    st.markdown(event_card(e), unsafe_allow_html=True)
            else:
                st.warning("No key moments found. Lower the minimum confidence or raise crowd sensitivity in the sidebar, "
                           "or try a clip with clearer commentary.")
                visible = []

            st.markdown("### 🎬 Highlight reel")
            ranges = extras.clip_ranges(events, duration)
            reel_key = f"{file_key}:{ranges}"
            if not ranges:
                st.info("Keep at least one moment to build a reel.")
            elif st.button(f"Create highlight reel ({mc.stamp(sum(b - a for a, b in ranges))})"):
                try:
                    with st.spinner("Cutting and joining clips…"), tempfile.TemporaryDirectory() as d:
                        src = os.path.join(d, "input" + (os.path.splitext(uploaded.name)[1] or ".mp4"))
                        with open(src, "wb") as f:
                            f.write(uploaded.getbuffer())
                        out = extras.make_reel(imageio_ffmpeg.get_ffmpeg_exe(), src, ranges, d)
                        with open(out, "rb") as f:
                            st.session_state["reel"] = (reel_key, f.read())
                except Exception as exc:
                    st.error(str(exc))
            reel = st.session_state.get("reel")
            if reel and reel[0] == reel_key:
                st.video(reel[1])
                st.download_button("⬇ Download highlight reel (.mp4)", reel[1], "matchlens_highlights.mp4", "video/mp4")

            with st.expander("View recognised commentary"):
                if segments:
                    for s in segments:
                        st.write(f"**[{mc.stamp(s['start'])}]** {s['text']}")
                else:
                    st.write("No speech was recognised in this clip.")

            report = ["MATCHLENS MATCH SUMMARY", "", "SUMMARY", summary, "", "KEY MOMENTS"]
            report += [f"[{mc.stamp(e['time'])}] {e['event']} ({int(e['confidence'] * 100)}%, {e['source']}): {e['commentary']}"
                       for e in events]
            report += ["", "RECOGNISED COMMENTARY"] + [f"[{mc.stamp(s['start'])}] {s['text']}" for s in segments]
            csv = pd.DataFrame([{"time": mc.stamp(e["time"]), "seconds": round(e["time"], 1), "event": e["event"],
                                 "confidence": e["confidence"], "source": e["source"], "commentary": e["commentary"]}
                                for e in events]).to_csv(index=False)
            try:
                from fpdf import FPDF
                pdf = FPDF()
                pdf.add_page()
                pdf.set_font("Helvetica", size=11)
                pdf.multi_cell(0, 6, "\n".join(report).encode("latin-1", "replace").decode("latin-1"), wrapmode="CHAR")
                st.download_button("⬇ Download report (.pdf)", bytes(pdf.output()), "matchlens_report.pdf", "application/pdf")
            except ImportError:
                st.caption("Install fpdf2 to enable PDF export.")
            d1, d2 = st.columns(2)
            d1.download_button("⬇ Download match report (.txt)", "\n".join(report), file_name="matchlens_report.txt")
            d2.download_button("⬇ Download moments (.csv)", csv, file_name="matchlens_moments.csv")
            st.caption("Results come from speech recognition, keyword rules and crowd-noise analysis. "
                       "They can contain errors; 'crowd only' moments are unverified. Only the scoreboard area of video frames is read, when enabled.")
    else:
        st.markdown("<div class='panel'><div style='font-size:24px'>📈</div><b>Waiting for match footage</b>"
                    "<div class='small-muted'>Upload a video above to unlock the analysis dashboard.</div></div>",
                    unsafe_allow_html=True)

    # ----------------------------------------------------------------------------
    # detector playground
    # ----------------------------------------------------------------------------
    if sport == "Cricket":
      with st.expander("🧪 Test the detector on commentary text (no video needed)"):
        sample = ("And that's gone for six!\nHe's launched it into the stands\nCracked away to the boundary\n"
                  "Bowled him! What a delivery\nIndia need six runs to win\nThat's a wicketkeeper's catch")
        txt = st.text_area("One commentary line per row", sample, height=150)
        rows = []
        for line in txt.splitlines():
            if line.strip():
                found = mc.analyse_sentence(line)
                rows.append({"commentary": line, "detected": ", ".join(f"{k} ({int(v * 100)}%)" for k, v in found.items()) or "—"})
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True)

    st.markdown("---")
    st.markdown("<div style='display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap'>"
                "<span class='small-muted'>MATCHLENS · Academic prototype</span>"
                "<span class='small-muted'>Commentary, crowd audio and optional scoreboard reading · Not full video understanding</span></div>",
                unsafe_allow_html=True)

with board_tab:
    res = st.session_state.get("result")
    current = bool(res and res.get("key", "").startswith(sport + ":"))
    if current and res.get("snapshots"):
        st.markdown("### Scoreboard snapshots")
        with st.container(height=420):
            cols = st.columns(3)
            for n, (when, jpg) in enumerate(res["snapshots"]):
                cols[n % 3].image(jpg, caption=mc.stamp(when))
    if not (current and res["readings"]):
        st.info(f"No {sport.lower()} scoreboard yet. In Summariser, switch on scoreboard reading and analyse a video.")
    else:
        states = extras.stable_states(res["readings"])
        last = states[-1] if states else res["readings"][-1]
        unreadable = last.get("status") == "unreadable"
        marked_fields = bool(res.get("field_boxes"))
        team_names = extras.stable_team_names(res["readings"], res.get("field_boxes"))
        last_table_row = extras.scoreboard_table_rows([last], team_names, marked_fields)[0]
        if unreadable:
            st.warning("The marked fields did not produce a confirmed score. Adjust the boxes and analyse again.")
            if last.get("image"):
                st.image(last["image"], caption="Scoreboard area with unreadable marked fields")
        if sport == "Cricket":
            c = st.columns(3)
            c[0].metric("Runs", "Unreadable" if unreadable else last["runs"])
            c[1].metric("Wickets", "Unreadable" if unreadable else last["wickets"])
            c[2].metric("Overs", f"{last['balls'] // 6}.{last['balls'] % 6}" if last["balls"] is not None else "Unavailable")
        else:
            c = st.columns(3)
            c[0].metric(team_names[0], last_table_row.get("Score A", "—"))
            c[1].metric(team_names[1], last_table_row.get("Score B", "—"))
            c[2].metric("Clock", last_table_row.get("Clock", "—"))

        numeric_states = [r for r in states
                          if isinstance(r.get("runs"), (int, float))
                          and isinstance(r.get("wickets"), (int, float))]
        if numeric_states:
            st.markdown("### Score progression")
            names = ["Runs", "Wickets"] if sport == "Cricket" else list(team_names)
            st.line_chart(pd.DataFrame([[r["runs"], r["wickets"]] for r in numeric_states], columns=names,
                                       index=pd.Index([round(r["time"]) for r in numeric_states], name="Seconds")))

        st.markdown("### Score changes")
        rows = extras.score_changes(states, res["readings"])
        if not rows:
            st.info("No score was confirmed, so there are no changes to show.")
        else:
            with st.container(height=420):
                for r in rows:
                    row_values = extras.scoreboard_table_rows([r], team_names, marked_fields)[0]
                    t_col, pic_col, score_col = st.columns([1, 3, 4])
                    t_col.markdown(f"**{mc.stamp(r['time'])}**")
                    if r.get("image"):
                        pic_col.image(r["image"])
                    score_col.markdown(
                        f"**{team_names[0]} {row_values.get('Score A', '—')} - "
                        f"{row_values.get('Score B', '—')} {team_names[1]}**"
                    )

        st.markdown("### Scoreboard readings")
        table_rows = extras.scoreboard_table_rows(res["readings"], team_names, marked_fields)
        st.dataframe(pd.DataFrame(table_rows), hide_index=True)
        with st.expander("Raw OCR text (for debugging)", expanded=False):
            st.dataframe(pd.DataFrame([
                {"Time": mc.stamp(r["time"]), "Raw OCR text": r.get("text") or "—"}
                for r in res["readings"]
            ]), hide_index=True)
