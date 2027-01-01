"""Fetch a video from a YouTube link or a direct file link."""
import io, ipaddress, os, socket, subprocess, tempfile, urllib.request
from urllib.parse import urlparse

MAX_BYTES = 200 * 1024 * 1024
EXTS = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v")
YOUTUBE = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}


class Video(io.BytesIO):
    """Behaves like Streamlit's uploaded file."""
    def __init__(self, data, name):
        super().__init__(data)
        self.name, self.size = name, len(data)


def check_url(url):
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("Enter a full link starting with https://")
    try:
        ips = [ipaddress.ip_address(i[4][0]) for i in socket.getaddrinfo(p.hostname, None)]
    except OSError:
        raise ValueError("That address can't be found.")
    if not all(ip.is_global for ip in ips):
        raise ValueError("Links to private network addresses aren't allowed.")
    return p


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, ffmpeg):
    p = check_url(url.strip())
    if p.hostname in YOUTUBE:
        return _youtube(url.strip(), ffmpeg)
    ext = os.path.splitext(p.path)[1].lower()
    if ext not in EXTS:
        raise ValueError("Use a YouTube link or a direct link to a video file (.mp4, .mov, .webm…).")
    data = bytearray()
    with urllib.request.build_opener(_Redirect).open(url.strip(), timeout=30) as r:
        while chunk := r.read(1 << 20):
            data += chunk
            if len(data) > MAX_BYTES:
                raise ValueError("The video is larger than 200 MB.")
    return Video(bytes(data), "linked" + ext)


def _youtube(url, ffmpeg):
    import yt_dlp
    with tempfile.TemporaryDirectory() as d:
        opts = {"outtmpl": os.path.join(d, "v.%(ext)s"), "noplaylist": True, "quiet": True,
                "socket_timeout": 30, "max_filesize": MAX_BYTES, "ffmpeg_location": ffmpeg,
                "format": "b[height<=720][ext=mp4]/bv*[height<=720]+ba/b[height<=720]", "merge_output_format": "mp4"}
        try:
            with yt_dlp.YoutubeDL(opts) as y:
                info = y.extract_info(url, download=False)
                if info.get("is_live") or (info.get("duration") or 0) > 1800:
                    raise ValueError("Live streams and videos over 30 minutes aren't supported.")
                y.download([url])
        except yt_dlp.utils.DownloadError as exc:
            raise ValueError("YouTube didn't allow this video (private, restricted, unavailable or blocked "
                             f"on this server). Upload the file instead. Details: {str(exc)[:200]}")
        path = _with_audio(ffmpeg, d)
        with open(path, "rb") as f:
            return Video(f.read(), "youtube" + os.path.splitext(path)[1])


def _with_audio(ffmpeg, folder):
    """Return one downloaded file that has both picture and sound, joining the two if needed."""
    video = sound = None
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if name.endswith((".part", ".ytdl")):
            continue
        info = subprocess.run([ffmpeg, "-i", path], capture_output=True, text=True, errors="replace").stderr
        if "Video:" in info and "Audio:" in info:
            return path
        if "Video:" in info:
            video = path
        elif "Audio:" in info:
            sound = path
    if not video:
        raise ValueError("Nothing was downloaded. The video may exceed 200 MB.")
    if not sound:
        raise ValueError("Only the picture could be downloaded, with no sound. Upload the video file instead.")
    out = os.path.join(folder, "joined.mkv")
    done = subprocess.run([ffmpeg, "-y", "-i", video, "-i", sound, "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", out],
                          capture_output=True)
    if done.returncode:
        raise ValueError("The picture and sound couldn't be joined. Upload the video file instead.")
    return out
