"""Look and feel: glass panels, floating 3D balls and the home page."""
import sports

CSS = """<style>
@import url('https://fonts.googleapis.com/css2?family=Sora:wght@400;600;800&display=swap');
.stApp{background:radial-gradient(circle at 15% 20%,#1c6b63 0,transparent 35%),radial-gradient(circle at 85% 10%,#6a2f8f 0,transparent 38%),radial-gradient(circle at 60% 90%,#a1532b 0,transparent 40%),#0b1420;background-attachment:fixed;font-family:'Sora',sans-serif}
.block-container{max-width:1200px;padding-top:3.5rem}h1,h2,h3{font-family:'Sora',sans-serif!important}
[data-testid="stSidebar"]{background:rgba(10,18,30,.82);backdrop-filter:blur(18px)}
.panel,.event,[data-testid="stForm"],[data-testid="stFileUploader"],div[data-testid="stMetric"]{background:rgba(255,255,255,.08);backdrop-filter:blur(16px);border:1px solid rgba(255,255,255,.18);border-radius:20px;padding:18px;box-shadow:0 18px 40px rgba(0,0,0,.28)}
.event{border-left:6px solid;margin:10px 0;padding:12px 18px}.event-time{font-weight:800;color:#ffc83d}.event-type{font-weight:800}
.stTabs [data-baseweb="tab-list"]{gap:6px;background:rgba(255,255,255,.08);border-radius:99px;padding:6px;width:fit-content}
.stTabs [data-baseweb="tab"]{border-radius:99px;padding:6px 20px}
.stButton>button,.stFormSubmitButton>button,.stDownloadButton>button{width:100%;min-height:3rem;border:0;border-radius:99px;font-weight:800;background:linear-gradient(100deg,#ffc83d,#ff8a5b);color:#14121f;transition:transform .15s}
.stButton>button:hover,.stFormSubmitButton>button:hover,.stDownloadButton>button:hover{transform:translateY(-3px);color:#14121f}
.hero{position:relative;overflow:hidden;min-height:430px;border-radius:32px;padding:56px 44px;background:linear-gradient(160deg,rgba(255,255,255,.14),rgba(255,255,255,.03));border:1px solid rgba(255,255,255,.2);margin-bottom:26px}
.hero b{display:block;position:relative;z-index:2;font-size:clamp(34px,5.4vw,66px);line-height:1.08;max-width:720px;color:#fff;text-shadow:0 8px 30px rgba(0,0,0,.5)}
.hero p{position:relative;z-index:2;max-width:480px;margin-top:20px}
.orb{position:absolute;width:var(--s);height:var(--s);right:var(--x);top:var(--y);border-radius:50%;display:grid;place-items:center;font-size:calc(var(--s)*.58);background:radial-gradient(circle at 30% 25%,rgba(255,255,255,.55),rgba(255,255,255,.08) 55%,rgba(0,0,0,.3));box-shadow:inset -10px -14px 26px rgba(0,0,0,.35),0 30px 40px rgba(0,0,0,.35);animation:float 6s ease-in-out infinite}
@keyframes float{50%{transform:translateY(-20px) rotate(12deg)}}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px;margin:10px 0 28px}.grid .panel{transition:transform .2s}.grid .panel:hover{transform:perspective(600px) rotateX(7deg) translateY(-5px)}
.badge,.pill{display:inline-block;padding:4px 11px;border-radius:99px;font-size:12px;margin:0 6px 6px 0;border:1px solid rgba(255,255,255,.3)}
.confbar{height:5px;border-radius:5px;background:rgba(255,255,255,.15);margin-top:8px;overflow:hidden}.confbar>div{height:100%}
.small-muted{color:#c3cde0;font-size:13px}
@media(max-width:700px){.hero{padding:30px 22px 190px}.orb{top:auto;bottom:20px;transform:scale(.7)}}
@media(prefers-reduced-motion:reduce){.orb{animation:none}.grid .panel{transition:none}}
</style>"""


def _orbs():
    spots = [("⚽", 130, "6%", "34px"), ("🏀", 100, "25%", "200px"), ("🏏", 86, "9%", "250px"), ("🎾", 64, "31%", "60px"), ("🏐", 60, "3%", "356px")]
    return "".join(f'<div class="orb" style="--s:{s}px;--x:{x};--y:{y};animation-delay:-{i}s">{e}</div>' for i, (e, s, x, y) in enumerate(spots))


BANNER = ('<div class="hero">' + _orbs() + '<b>Every Sport. Every Moment. One Intelligent Summary.</b>'
          '<p>MatchLens turns match videos into key moments, scores, summaries and highlight reels.</p></div>')


def _grid(items):
    return '<div class="grid">' + "".join(f'<div class="panel"><strong>{a}</strong><br><span class="small-muted">{b}</span></div>' for a, b in items) + "</div>"


HOME = (BANNER + "<h3>Supported sports</h3><div>" + "".join(f'<span class="pill">{v[0]} {k}</span>' for k, v in sports.SPORTS.items()) + "</div>"
        + "<h3>How MatchLens works</h3>" + _grid([("1. Add a video", "Upload a file or paste a link."), ("2. Analyse", "Commentary, crowd noise and the scoreboard are read."), ("3. Review", "Fix any wrong moment."), ("4. Export", "Download the report or highlight reel.")])
        + "<h3>Why use it</h3>" + _grid([("Sport-aware", "Each sport has its own event list."), ("Honest results", "Missing information is marked unavailable."), ("You stay in control", "Edit detections before exporting.")])
        + "<h3>Start your analysis</h3><p>Open the Summariser tab above to analyse your match.</p>")
