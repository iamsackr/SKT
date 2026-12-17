import os
import re
import json
import http.cookiejar
import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import yt_dlp
from youtube_transcript_api import YouTubeTranscriptApi
from bs4 import BeautifulSoup

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

PROXY_URL = (os.environ.get("PROXY_URL") or "").strip()

# ---------------------------------------------------------------------------
# YouTube Bot-Detection & Cookies Resolver
# ---------------------------------------------------------------------------
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_WRITABLE_COOKIES_COPY = "/tmp/youtube_cookies.txt"

def _resolve_youtube_cookies_file():
    candidates = [
        os.environ.get("YOUTUBE_COOKIES_FILE"),
        "/etc/secrets/cookies.txt",
        "/etc/secrets/youtube_cookies.txt",
        os.path.join(_APP_DIR, "cookies.txt"),
        os.path.join(_APP_DIR, "youtube_cookies.txt"),
        os.path.join(os.getcwd(), "cookies.txt"),
        os.path.join(os.getcwd(), "youtube_cookies.txt"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            import shutil
            try:
                shutil.copyfile(path, _WRITABLE_COOKIES_COPY)
                return _WRITABLE_COOKIES_COPY
            except Exception:
                return path
    # Support pasting raw Netscape cookies.txt content directly into an env var
    for env_key in ("YOUTUBE_COOKIES", "YOUTUBE_COOKIES_CONTENT", "YOUTUBE_COOKIES_FILE", "cookies.txt", "COOKIES_TXT"):
        raw = os.environ.get(env_key, "")
        if raw and ("\n" in raw or "\t" in raw or "Netscape" in raw or ".youtube.com" in raw):
            try:
                with open(_WRITABLE_COOKIES_COPY, "w", encoding="utf-8") as f:
                    f.write(raw.strip() + "\n")
                return _WRITABLE_COOKIES_COPY
            except Exception:
                pass
    return None

YOUTUBE_COOKIES_FILE = _resolve_youtube_cookies_file()
_HAS_YT_COOKIES = YOUTUBE_COOKIES_FILE is not None

# ---------------------------------------------------------------------------
# Douyin Bot-Detection & Cookies Resolver
# ---------------------------------------------------------------------------
_WRITABLE_DOUYIN_COOKIES_COPY = "/tmp/douyin_cookies.txt"

def _resolve_douyin_cookies_file():
    candidates = [
        os.environ.get("DOUYIN_COOKIES_FILE"),
        "/etc/secrets/douyin_cookies.txt",
        os.path.join(_APP_DIR, "douyin_cookies.txt"),
        os.path.join(os.getcwd(), "douyin_cookies.txt"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            import shutil
            try:
                shutil.copyfile(path, _WRITABLE_DOUYIN_COOKIES_COPY)
                return _WRITABLE_DOUYIN_COOKIES_COPY
            except Exception:
                return path
    return None

DOUYIN_COOKIES_FILE = _resolve_douyin_cookies_file()
_HAS_DOUYIN_COOKIES = DOUYIN_COOKIES_FILE is not None

# ---------------------------------------------------------------------------
# TikTok Bot-Detection & Cookies Resolver
# ---------------------------------------------------------------------------
_WRITABLE_TIKTOK_COOKIES_COPY = "/tmp/tiktok_cookies.txt"

def _resolve_tiktok_cookies_file():
    candidates = [
        os.environ.get("TIKTOK_COOKIES_FILE"),
        "/etc/secrets/tiktok_cookies.txt",
        os.path.join(_APP_DIR, "tiktok_cookies.txt"),
        os.path.join(os.getcwd(), "tiktok_cookies.txt"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            import shutil
            try:
                shutil.copyfile(path, _WRITABLE_TIKTOK_COOKIES_COPY)
                return _WRITABLE_TIKTOK_COOKIES_COPY
            except Exception:
                return path
    return None

TIKTOK_COOKIES_FILE = _resolve_tiktok_cookies_file()
_HAS_TIKTOK_COOKIES = TIKTOK_COOKIES_FILE is not None

YOUTUBE_PLAYER_CLIENTS = ["android_vr", "ios", "tv_embedded", "tv", "android", "mweb", "web"]

def _extract_youtube_id(url):
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([0-9A-Za-z_-]{11})", url)
    return m.group(1) if m else None

def _youtube_public_fallback(url, type_):
    """Public oEmbed + i.ytimg fallback for metadata/thumbnails when yt-dlp is rate-limited or format-restricted."""
    vid = _extract_youtube_id(url)
    if not vid:
        return None
    title = "YouTube Video"
    author = ""
    thumb = f"https://i.ytimg.com/vi/{vid}/maxresdefault.jpg"
    try:
        r = requests.get(
            f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={vid}&format=json",
            timeout=10,
            headers={"User-Agent": "Mozilla/5.0"}
        )
        if r.status_code == 200:
            data = r.json()
            title = data.get("title") or title
            author = data.get("author_name") or ""
            thumb = data.get("thumbnail_url") or thumb
    except Exception:
        pass
    if type_ in ("thumbnail", "text", "transcript"):
        desc = f"Channel: {author}" if author else ""
        return {
            "id": vid,
            "title": title,
            "description": desc,
            "thumbnail": thumb,
            "formats": []
        }
    return None

def build_youtube_ydl_opts(type_, use_cookies=True):
    opts = {
        'quiet': True,
        'no_warnings': True,
        'extract_flat': False,
        'skip_download': True,
        'geo_bypass': True,
        'nocheckcertificate': True,
        'socket_timeout': 8,
        'js_runtimes': {'node': {}, 'deno': {}},
        'http_headers': {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'}
    }
    if type_ in ('transcript', 'text', 'thumbnail'):
        opts['ignore_no_formats_error'] = True
    if use_cookies and _HAS_YT_COOKIES:
        opts['cookiefile'] = YOUTUBE_COOKIES_FILE
    return opts

def extract_youtube_with_fallback(url, type_):
    last_error = None
    best_fallback_info = None
    if _HAS_YT_COOKIES:
        attempts = [
            (["default", "tv_embedded"], True),
        ]
    else:
        attempts = [
            (["default", "android_vr"], False),
        ]

    if PROXY_URL:
        attempts.append((["android_vr", "ios"], False, True))
    elif _HAS_YT_COOKIES:
        attempts.append((["android_vr", "tv_embedded"], False))

    for attempt in attempts:
        clients, use_cookies = attempt[0], attempt[1]
        use_proxy = attempt[2] if len(attempt) > 2 else False
        opts = build_youtube_ydl_opts(type_, use_cookies=use_cookies)
        if use_proxy and PROXY_URL:
            opts['proxy'] = PROXY_URL
        opts['extractor_args'] = {'youtube': {'player_client': clients}}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if not info:
                    continue
                if type_ in ('text', 'transcript', 'thumbnail'):
                    return info
                formats = info.get('formats') or []
                valid_formats = [
                    f for f in formats
                    if f.get('url') and '.m3u8' not in f.get('url') and f.get('protocol') not in ['m3u8', 'm3u8_native']
                ]
                has_muxed = any(f.get('vcodec', 'none') != 'none' and f.get('acodec', 'none') != 'none' for f in valid_formats)
                has_audio = any(f.get('acodec', 'none') != 'none' for f in valid_formats)
                if (type_ == 'audio' and has_audio) or (type_ != 'audio' and has_muxed):
                    return info
                if valid_formats and not best_fallback_info:
                    best_fallback_info = info
                elif info.get('url') and not best_fallback_info:
                    best_fallback_info = info
        except Exception as e:
            last_error = e
            continue
    if best_fallback_info:
        return best_fallback_info
    pub_info = _youtube_public_fallback(url, type_)
    if pub_info:
        return pub_info
    raise Exception(f"All YouTube clients failed. Last Error: {str(last_error)}")

# ---------------------------------------------------------------------------

def format_timestamp(seconds):
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int(round(seconds % 1, 3) * 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"

def _parse_json3_subtitles(raw_json):
    events = raw_json.get("events", []) if isinstance(raw_json, dict) else []
    out = []
    for ev in events:
        segs = ev.get("segs")
        if not segs:
            continue
        txt = "".join(s.get("utf8", "") for s in segs).replace("\n", " ").strip()
        if not txt:
            continue
        start = float(ev.get("tStartMs", 0)) / 1000.0
        dur = float(ev.get("dDurationMs", 2000)) / 1000.0
        out.append({"text": txt, "start": start, "duration": dur})
    return out

def _parse_vtt_subtitles(vtt_text):
    out = []
    blocks = re.split(r"\r?\n\r?\n", vtt_text.strip())
    for blk in blocks:
        lines = [l.strip() for l in blk.splitlines() if l.strip()]
        ts_idx = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if ts_idx is None:
            continue
        ts_parts = lines[ts_idx].split("-->")
        def _to_sec(s):
            s = s.strip().split(" ")[0].replace(",", ".")
            parts = s.split(":")
            if len(parts) == 3:
                return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
            if len(parts) == 2:
                return float(parts[0]) * 60 + float(parts[1])
            return 0.0
        start = _to_sec(ts_parts[0])
        end = _to_sec(ts_parts[1])
        txt = re.sub(r"<[^>]+>", "", " ".join(lines[ts_idx + 1:])).strip()
        if txt:
            out.append({"text": txt, "start": start, "duration": max(0.5, end - start)})
    return out

def handle_youtube_transcript(url):
    video_id = _extract_youtube_id(url)
    if not video_id:
         raise Exception("Invalid YouTube URL")
    try:
        transcript_list = None
        # 1. Try YouTubeTranscriptApi across ANY available language (manual or auto)
        try:
            if hasattr(YouTubeTranscriptApi, "list_transcripts"):
                kwargs = {'cookies': YOUTUBE_COOKIES_FILE} if _HAS_YT_COOKIES else {}
                tlist = YouTubeTranscriptApi.list_transcripts(video_id, **kwargs)
                picked = None
                try:
                    picked = tlist.find_transcript(['en', 'en-US', 'en-GB'])
                except Exception:
                    for tr in tlist:
                        picked = tr
                        break
                if picked:
                    transcript_list = picked.fetch()
            else:
                ytt_api = YouTubeTranscriptApi()
                try:
                    tlist = ytt_api.list(video_id)
                    picked = None
                    try:
                        picked = tlist.find_transcript(['en', 'en-US', 'en-GB'])
                    except Exception:
                        for tr in tlist:
                            picked = tr
                            break
                    fetched = picked.fetch() if picked else ytt_api.fetch(video_id)
                except Exception:
                    fetched = ytt_api.fetch(video_id)
                transcript_list = fetched.to_raw_data() if hasattr(fetched, "to_raw_data") else [
                    {"text": getattr(item, "text", ""), "start": getattr(item, "start", 0.0), "duration": getattr(item, "duration", 0.0)}
                    for item in fetched
                ]
        except Exception:
            transcript_list = None

        # 1b. Retry YouTubeTranscriptApi via PROXY_URL only if direct failed
        if not transcript_list and PROXY_URL:
            try:
                if hasattr(YouTubeTranscriptApi, "list_transcripts"):
                    tlist = YouTubeTranscriptApi.list_transcripts(video_id, proxies={"http": PROXY_URL, "https": PROXY_URL})
                    picked = None
                    try:
                        picked = tlist.find_transcript(['en', 'en-US', 'en-GB'])
                    except Exception:
                        for tr in tlist:
                            picked = tr
                            break
                    if picked:
                        transcript_list = picked.fetch()
                else:
                    from youtube_transcript_api.proxies import GenericProxyConfig
                    ytt_proxy = YouTubeTranscriptApi(proxy_config=GenericProxyConfig(http_url=PROXY_URL, https_url=PROXY_URL))
                    fetched = ytt_proxy.fetch(video_id)
                    transcript_list = fetched.to_raw_data() if hasattr(fetched, "to_raw_data") else [
                        {"text": getattr(item, "text", ""), "start": getattr(item, "start", 0.0), "duration": getattr(item, "duration", 0.0)}
                        for item in fetched
                    ]
            except Exception:
                transcript_list = None

        # 2. Fallback: fetch subtitles / automatic_captions via yt-dlp info
        if not transcript_list:
            sub_attempts = [
                (["default", "tv_embedded"], True, False),
                (["android_vr", "mweb"], False, False),
            ] if _HAS_YT_COOKIES else [
                (["default", "android_vr"], False, False),
            ]
            if PROXY_URL:
                sub_attempts.append((["default", "web_safari"], True, True))
                sub_attempts.append((["android_vr", "tv_embedded"], False, True))
            for clients, use_ck, use_px in sub_attempts:
                opts = build_youtube_ydl_opts("transcript", use_cookies=use_ck)
                if use_px and PROXY_URL:
                    opts['proxy'] = PROXY_URL
                opts['extractor_args'] = {'youtube': {'player_client': clients}}
                opts['writesubtitles'] = True
                opts['writeautomaticsub'] = True
                opts['ignore_no_formats_error'] = True
                try:
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        info = ydl.extract_info(url, download=False) or {}
                    subs = info.get('subtitles') or {}
                    autos = info.get('automatic_captions') or {}
                    pool = subs if subs else autos
                    if not pool:
                        continue
                    lang_key = next((k for k in ('en', 'en-US', 'en-GB', 'en-orig') if k in pool), next(iter(pool.keys())))
                    tracks = pool.get(lang_key) or []
                    track = next((t for t in tracks if t.get('ext') == 'json3'), None) or next((t for t in tracks if t.get('ext') == 'vtt'), None) or (tracks[0] if tracks else None)
                    if track and track.get('url'):
                        r = requests.get(track['url'], timeout=12, headers={'User-Agent': 'Mozilla/5.0'})
                        if r.status_code == 200 and r.text:
                            if track.get('ext') == 'json3' or r.text.lstrip().startswith('{'):
                                transcript_list = _parse_json3_subtitles(r.json())
                            else:
                                transcript_list = _parse_vtt_subtitles(r.text)
                            if transcript_list:
                                break
                except Exception:
                    continue

        if not transcript_list:
            return {"status": "error", "message": "No subtitles or closed captions were found for this YouTube video."}

        full_text = " ".join([t['text'] for t in transcript_list])
        srt_text = ""
        for i, t in enumerate(transcript_list):
            start = t['start']
            end = start + t['duration']
            srt_text += f"{i+1}\n{format_timestamp(start)} --> {format_timestamp(end)}\n{t['text']}\n\n"
        return {"status": "success", "title": "YouTube Transcript", "caption": full_text, "srt": srt_text}
    except Exception as e:
        return {"status": "error", "message": str(e)}

def handle_facebook_fallback(url, req_type):
    """Fallback HTML/OG parser for public Facebook links when yt-dlp hits a soft login/registered check."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9"
    }
    resp = requests.get(url, headers=headers, timeout=15, allow_redirects=True)
    html_text = resp.text or ""
    soup = BeautifulSoup(html_text, "html.parser")

    def og(prop):
        tag = soup.find("meta", property=prop) or soup.find("meta", attrs={"name": prop})
        return tag.get("content", "").strip() if tag and tag.get("content") else ""

    title = og("og:title") or og("twitter:title") or "Facebook Media"
    desc = og("og:description") or og("description") or ""
    thumb = og("og:image") or og("twitter:image") or None

    if req_type == "text":
        full_text = f"{title}\n\n{desc}".strip() if desc else title
        if full_text and full_text != "Log in or sign up to view" and "Log into Facebook" not in full_text:
            return {"status": "success", "title": full_text, "caption": full_text}
        raise Exception("This Facebook post is private or requires a Facebook login. Only public posts can be processed.")

    def _clean_fb_url(raw):
        return raw.replace("\\/", "/").replace("\\u0025", "%").replace("&amp;", "&")

    hd_match = re.search(r'"(?:browser_native_hd_url|playable_url_quality_hd)"\s*:\s*"([^"]+)"', html_text)
    sd_match = re.search(r'"(?:browser_native_sd_url|playable_url)"\s*:\s*"([^"]+)"', html_text)
    og_vid = og("og:video:url") or og("og:video")

    formats = []
    if hd_match:
        formats.append({"quality": "HD Video", "ext": "mp4", "url": _clean_fb_url(hd_match.group(1))})
    if sd_match:
        formats.append({"quality": "SD Video", "ext": "mp4", "url": _clean_fb_url(sd_match.group(1))})
    if not formats and og_vid:
        formats.append({"quality": "Video", "ext": "mp4", "url": og_vid})

    if formats:
        return {
            "status": "success",
            "type": req_type,
            "title": title,
            "url": formats[0]["url"],
            "thumbnail": thumb,
            "formats": formats
        }
    if req_type == "thumbnail" and thumb and "fbcdn.net" in thumb:
        return {"status": "success", "type": "thumbnail", "title": title, "url": thumb, "thumbnail": thumb, "formats": [{"quality": "Thumbnail", "ext": "jpg", "url": thumb}]}
    raise Exception("This Facebook video is private or available only to logged-in users. Only public posts can be processed.")

INSTAGRAM_COOKIES_FILE = None
_WRITABLE_IG_COOKIES_COPY = "/tmp/instagram_cookies.txt"

def _resolve_instagram_cookies_file():
    candidates = [
        os.environ.get("INSTAGRAM_COOKIES_FILE"),
        "/etc/secrets/instagram_cookies.txt",
        os.path.join(_APP_DIR, "instagram_cookies.txt"),
        os.path.join(os.getcwd(), "instagram_cookies.txt"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            import shutil
            try:
                shutil.copyfile(path, _WRITABLE_IG_COOKIES_COPY)
                return _WRITABLE_IG_COOKIES_COPY
            except Exception:
                return path
    for env_key in ("INSTAGRAM_COOKIES", "INSTAGRAM_COOKIES_CONTENT"):
        raw = os.environ.get(env_key, "")
        if raw and ("\n" in raw or "\t" in raw or "instagram.com" in raw):
            try:
                with open(_WRITABLE_IG_COOKIES_COPY, "w", encoding="utf-8") as f:
                    f.write(raw.strip() + "\n")
                return _WRITABLE_IG_COOKIES_COPY
            except Exception:
                pass
    return None

INSTAGRAM_COOKIES_FILE = _resolve_instagram_cookies_file()
_HAS_IG_COOKIES = INSTAGRAM_COOKIES_FILE is not None

def _ig_session(headers):
    s = requests.Session()
    s.headers.update(headers)
    if _HAS_IG_COOKIES and INSTAGRAM_COOKIES_FILE:
        loaded = False
        try:
            cj = http.cookiejar.MozillaCookieJar(INSTAGRAM_COOKIES_FILE)
            cj.load(ignore_discard=True, ignore_expires=True)
            if len(cj) > 0:
                s.cookies.update(cj)
                loaded = True
        except Exception:
            pass
        if not loaded:
            try:
                with open(INSTAGRAM_COOKIES_FILE, "r", encoding="utf-8", errors="ignore") as f:
                    raw = f.read().strip()
                if raw.startswith("[") or raw.startswith("{"):
                    data = json.loads(raw)
                    items = data if isinstance(data, list) else data.get("cookies", [])
                    for c in items:
                        if isinstance(c, dict) and c.get("name") and c.get("value") is not None:
                            s.cookies.set(c["name"], str(c["value"]), domain=c.get("domain", ".instagram.com"), path=c.get("path", "/"))
                else:
                    for line in raw.splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        if line.startswith("#HttpOnly_"):
                            line = line[len("#HttpOnly_"):]
                        elif line.startswith("#"):
                            continue
                        parts = line.split("\t")
                        if len(parts) >= 7:
                            s.cookies.set(parts[5], parts[6], domain=parts[0], path=parts[2])
            except Exception:
                pass
        csrf = s.cookies.get("csrftoken")
        if csrf:
            s.headers["X-CSRFToken"] = csrf
    return s

def _shortcode_to_media_id(shortcode):
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    media_id = 0
    for ch in shortcode[:11]:
        idx = alphabet.find(ch)
        if idx == -1:
            return None
        media_id = media_id * 64 + idx
    return str(media_id)

def _extract_ig_json_object(text, key):
    for m in re.finditer(rf'"{re.escape(key)}"\s*:\s*\{{', text):
        start = m.end() - 1
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[start:])
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None

def _extract_ig_with_ytdlp(url, req_type):
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": False,
        "skip_download": True,
        "ignore_no_formats_error": True,
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            "Referer": "https://www.instagram.com/",
        },
    }
    if _HAS_IG_COOKIES:
        opts["cookiefile"] = INSTAGRAM_COOKIES_FILE
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        return None
    entries = info.get("entries") or [info]
    def _is_ig_dash_url(u):
        if not u:
            return False
        if "/m366/" in u or "/m367/" in u:
            return True
        m_efg = re.search(r"[?&]efg=([^&]+)", u)
        if m_efg:
            try:
                import base64
                from urllib.parse import unquote
                b64 = unquote(m_efg.group(1))
                b64 += "=" * (-len(b64) % 4)
                decoded = base64.b64decode(b64).decode("utf-8", errors="ignore").lower()
                if "dash_" in decoded:
                    return True
            except Exception:
                pass
        return False

    def _pick_ig_video(v_vers):
        if not v_vers:
            return None
        for vv in v_vers:
            u = vv.get("url")
            if u and not _is_ig_dash_url(u):
                return u
        return v_vers[0].get("url")

    def _extract_dash_audio(manifest_xml):
        if not manifest_xml:
            return None
        for m_set in re.finditer(r"<AdaptationSet[^>]*contentType=\"audio\"[^>]*>(.*?)</AdaptationSet>", manifest_xml, re.DOTALL | re.IGNORECASE):
            m_b = re.search(r"<BaseURL>([^<]+)</BaseURL>", m_set.group(1))
            if m_b:
                return m_b.group(1).replace("&amp;", "&")
        return None

    slides = []
    audio_only_url = None
    audio_only_ext = "m4a"
    for entry in entries:
        if not entry:
            continue
        fmts = entry.get("formats") or []
        if req_type == "audio" and not audio_only_url:
            for f in fmts:
                if f.get("url") and f.get("acodec", "none") != "none" and f.get("vcodec", "none") == "none":
                    audio_only_url = f["url"]
                    audio_only_ext = f.get("ext") or "m4a"
                    break
        v_url = entry.get("url")
        if not v_url and fmts:
            muxed = [f for f in fmts if f.get("url") and f.get("vcodec", "none") != "none"]
            if muxed:
                v_url = muxed[-1]["url"]
        thumb_u = entry.get("thumbnail")
        is_vid = bool(v_url and (entry.get("vcodec", "none") != "none" or ".mp4" in v_url))
        target_u = thumb_u if (req_type in ("images", "thumbnail") and thumb_u and not is_vid) else (v_url or thumb_u)
        if target_u:
            slides.append({
                "url": target_u,
                "thumbnail": thumb_u or target_u,
                "video_url": v_url if is_vid else None,
                "is_video": is_vid,
            })
    return {
        "slides": slides,
        "caption": info.get("description") or info.get("title") or "",
        "thumbnail": info.get("thumbnail"),
        "title": info.get("title"),
        "audio_only_url": audio_only_url,
        "audio_only_ext": audio_only_ext,
    }

def handle_instagram(url, req_type):
    """Extract Instagram photos, carousels, Reels/videos, audio, and /reels/audio/ original audio."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.instagram.com/",
    }
    sess = _ig_session(headers)

    # 1. Handle Instagram Original Audio pages: /reels/audio/<audio_id>/
    audio_page_match = re.search(r"/reels/audio/([0-9]+)", url)
    if audio_page_match:
        audio_id = audio_page_match.group(1)
        audio_url = None
        title = f"Instagram Original Audio ({audio_id})"
        thumb = None
        targets = [
            ("POST", "https://www.instagram.com/api/v1/clips/music/", {"audio_cluster_id": audio_id}, {"X-IG-App-ID": "936619743392459", "X-Requested-With": "XMLHttpRequest", "Referer": f"https://www.instagram.com/reels/audio/{audio_id}/"}),
            ("POST", "https://i.instagram.com/api/v1/clips/music/", {"audio_cluster_id": audio_id}, {"X-IG-App-ID": "936619743392459", "User-Agent": "Instagram 275.0.0.27.98 Android (33/13; 420dpi; 1080x2400; samsung; SM-G991B; o1s; exynos2100; en_US; 458229237)"}),
            ("GET", f"https://www.instagram.com/api/v1/clips/music/?audio_cluster_id={audio_id}", None, {"X-IG-App-ID": "936619743392459", "X-Requested-With": "XMLHttpRequest"}),
            ("GET", f"https://i.instagram.com/api/v1/clips/music/?audio_cluster_id={audio_id}", None, {"X-IG-App-ID": "936619743392459", "User-Agent": "Instagram 275.0.0.27.98 Android (33/13; 420dpi; 1080x2400; samsung; SM-G991B; o1s; exynos2100; en_US; 458229237)"}),
            ("GET", f"https://www.instagram.com/reels/audio/{audio_id}/?__a=1&__d=dis", None, {"X-IG-App-ID": "936619743392459", "X-Requested-With": "XMLHttpRequest"}),
            ("GET", f"https://www.instagram.com/reels/audio/{audio_id}/", None, {}),
            ("GET", f"https://www.instagram.com/reels/audio/{audio_id}/", None, {"User-Agent": "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"}),
        ]
        for method, target, form_data, extra_hdrs in targets:
            try:
                req_headers = dict(sess.headers)
                req_headers.update(extra_hdrs)
                if method == "POST":
                    r = sess.post(target, data=form_data, headers=req_headers, timeout=15, allow_redirects=True)
                else:
                    r = sess.get(target, headers=req_headers, timeout=15, allow_redirects=True)
                body = r.text or ""
                m_prog = re.search(r'"(?:progressive_download_url|fast_start_progressive_download_url|audio_url|audio_src)"\s*:\s*"([^"]+)"', body)
                if m_prog:
                    audio_url = m_prog.group(1).replace("\\/", "/").replace("\\u0026", "&").replace("\\u0025", "%")
                m_title = re.search(r'"(?:original_audio_title|title)"\s*:\s*"([^"]+)"', body)
                if m_title:
                    title = m_title.group(1)
                m_thumb = re.search(r'"(?:cover_artwork_uri|cover_artwork_thumbnail_uri)"\s*:\s*"([^"]+)"', body)
                if m_thumb:
                    thumb = m_thumb.group(1).replace("\\/", "/").replace("\\u0026", "&")
                if audio_url:
                    break
            except Exception:
                continue
        if audio_url:
            return {
                "status": "success",
                "type": "audio",
                "title": title,
                "url": audio_url,
                "thumbnail": thumb,
                "formats": [{"quality": "Original Audio", "ext": "mp3", "url": audio_url}],
            }
        raise Exception("Instagram requires fresh logged-in cookies for /reels/audio/ pages. Paste a Reel link that uses this audio instead.")

    # 2. Post / Reel / Carousel extraction
    sc_match = re.search(r"/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", url)
    if not sc_match:
        raise Exception("Unsupported Instagram URL. Paste a public post, Reel, or carousel link.")
    shortcode = sc_match.group(1)

    def _unescape_ig(s):
        return (
            s.replace("\\/", "/")
             .replace("\\u0026", "&")
             .replace("\\u0025", "%")
             .replace("&amp;", "&")
        )

    def _is_ig_dash_url(u):
        if not u:
            return False
        if "/m366/" in u or "/m367/" in u:
            return True
        m_efg = re.search(r"[?&]efg=([^&]+)", u)
        if m_efg:
            try:
                import base64
                from urllib.parse import unquote
                b64 = unquote(m_efg.group(1))
                b64 += "=" * (-len(b64) % 4)
                decoded = base64.b64decode(b64).decode("utf-8", errors="ignore").lower()
                if "dash_" in decoded:
                    return True
            except Exception:
                pass
        return False

    def _pick_ig_video(v_vers):
        if not v_vers:
            return None
        for vv in v_vers:
            u = vv.get("url")
            if u and not _is_ig_dash_url(u):
                return u
        return v_vers[0].get("url")

    def _extract_dash_audio(manifest_xml):
        if not manifest_xml:
            return None
        for m_set in re.finditer(r"<AdaptationSet[^>]*contentType=\"audio\"[^>]*>(.*?)</AdaptationSet>", manifest_xml, re.DOTALL | re.IGNORECASE):
            m_b = re.search(r"<BaseURL>([^<]+)</BaseURL>", m_set.group(1))
            if m_b:
                return m_b.group(1).replace("&amp;", "&")
        return None

    slides = []
    caption = ""
    thumb = None
    audio_only_url = None
    audio_only_ext = "m4a"

    # Authenticated Mobile/Web API v1 endpoints (for carousels & posts when cookies are loaded)
    if len(sess.cookies) > 0:
        media_id = _shortcode_to_media_id(shortcode) if len(shortcode) <= 15 else None
        api_urls = []
        if media_id:
            api_urls.append(f"https://www.instagram.com/api/v1/media/{media_id}/info/")
            api_urls.append(f"https://i.instagram.com/api/v1/media/{media_id}/info/")
        api_urls.append(f"https://www.instagram.com/p/{shortcode}/?__a=1&__d=dis")
        for api_u in api_urls:
            try:
                api_hdrs = {
                    "X-IG-App-ID": "936619743392459",
                    "X-Requested-With": "XMLHttpRequest",
                }
                if "i.instagram.com" in api_u:
                    api_hdrs["User-Agent"] = "Instagram 275.0.0.27.98 Android (33/13; 420dpi; 1080x2400; samsung; SM-G991B; o1s; exynos2100; en_US; 458229237)"
                ar = sess.get(api_u, headers=api_hdrs, timeout=15)
                if ar.status_code == 200 and ar.text.strip().startswith("{"):
                    aj = ar.json()
                    items = aj.get("items") or ([aj.get("graphql", {}).get("shortcode_media")] if aj.get("graphql", {}).get("shortcode_media") else [])
                    if items and isinstance(items[0], dict):
                        item0 = items[0]
                        cap_obj = item0.get("caption")
                        if isinstance(cap_obj, dict) and cap_obj.get("text"):
                            caption = cap_obj["text"]
                        cands = (item0.get("image_versions2") or {}).get("candidates") or []
                        if cands:
                            thumb = cands[0].get("url")
                        car = item0.get("carousel_media") or []
                        if car:
                            for cm in car:
                                v_vers = cm.get("video_versions") or []
                                i_cands = (cm.get("image_versions2") or {}).get("candidates") or []
                                v_u = _pick_ig_video(v_vers)
                                i_u = i_cands[0].get("url") if i_cands else None
                                if not audio_only_url and cm.get("video_dash_manifest"):
                                    audio_only_url = _extract_dash_audio(cm.get("video_dash_manifest"))
                                if v_u or i_u:
                                    slides.append({
                                        "url": i_u if req_type in ("images", "thumbnail") and i_u else (v_u or i_u),
                                        "thumbnail": i_u or thumb,
                                        "video_url": v_u,
                                        "is_video": bool(v_u) and req_type not in ("images", "thumbnail"),
                                    })
                        else:
                            v_vers = item0.get("video_versions") or []
                            v_u = _pick_ig_video(v_vers)
                            if not audio_only_url and item0.get("video_dash_manifest"):
                                audio_only_url = _extract_dash_audio(item0.get("video_dash_manifest"))
                            if not audio_only_url:
                                cm_meta = item0.get("clips_metadata") or {}
                                orig_snd = cm_meta.get("original_sound_info") or {}
                                mus_info = (cm_meta.get("music_info") or {}).get("music_asset_info") or {}
                                audio_only_url = orig_snd.get("progressive_download_url") or mus_info.get("progressive_download_url") or mus_info.get("fast_start_progressive_download_url")
                            i_u = thumb
                            if v_u or i_u:
                                slides.append({
                                    "url": i_u if req_type in ("images", "thumbnail") and i_u else (v_u or i_u),
                                    "thumbnail": i_u,
                                    "video_url": v_u,
                                    "is_video": bool(v_u) and req_type not in ("images", "thumbnail"),
                                })
                        if slides:
                            break
            except Exception:
                continue

    # Try embed endpoints (only accept if it actually contains media markers)
    html_text = ""
    if not slides:
        for embed_url in (
            f"https://www.instagram.com/p/{shortcode}/embed/captioned/",
            f"https://www.instagram.com/p/{shortcode}/embed/",
        ):
            try:
                r = sess.get(embed_url, timeout=15, allow_redirects=True)
                if r.status_code == 200 and r.text:
                    if any(k in r.text for k in ("shortcode_media", "EmbeddedMediaImage", "display_url", "video_url")):
                        html_text = r.text
                        break
                    if not html_text:
                        html_text = r.text
            except Exception:
                continue

    media_obj = None
    if not slides and html_text:
        media_obj = _extract_ig_json_object(html_text, "shortcode_media") or _extract_ig_json_object(html_text, "xdt_shortcode_media")

    # GraphQL fallback if embed didn't return structured media (or if we only got a silent DASH video)
    if (not slides and not media_obj) or (req_type == "video" and slides and _is_ig_dash_url(slides[0].get("url")) and not audio_only_url):
        try:
            gql_r = sess.post(
                "https://www.instagram.com/graphql/query",
                data={"variables": json.dumps({"shortcode": shortcode}), "doc_id": "8845758582119845"},
                headers={"X-IG-App-ID": "936619743392459", "X-Requested-With": "XMLHttpRequest"},
                timeout=8,
            )
            if gql_r.status_code == 200 and gql_r.text:
                gql_json = gql_r.json()
                media_obj = (gql_json.get("data") or {}).get("xdt_shortcode_media") or (gql_json.get("data") or {}).get("shortcode_media")
        except Exception:
            pass

    # Logged-in post page fallback (resolves 39-char /share/ shortcodes via media_id or embedded JSON)
    if not slides and not media_obj and len(sess.cookies) > 0:
        for post_page_url in (url, f"https://www.instagram.com/p/{shortcode}/"):
            try:
                pr = sess.get(post_page_url, timeout=12, allow_redirects=True)
                if pr.status_code == 200 and pr.text:
                    web_info = _extract_ig_json_object(pr.text, "xdt_api__v1__media__shortcode__web_info")
                    if web_info and isinstance(web_info.get("items"), list) and web_info["items"]:
                        item0 = web_info["items"][0]
                        cap_obj = item0.get("caption")
                        if isinstance(cap_obj, dict) and cap_obj.get("text"):
                            caption = cap_obj["text"]
                        cands = (item0.get("image_versions2") or {}).get("candidates") or []
                        if cands:
                            thumb = cands[0].get("url")
                        car = item0.get("carousel_media") or []
                        for cm in (car if car else [item0]):
                            v_vers = cm.get("video_versions") or []
                            i_cands = (cm.get("image_versions2") or {}).get("candidates") or []
                            v_u = v_vers[0].get("url") if v_vers else None
                            i_u = i_cands[0].get("url") if i_cands else thumb
                            if v_u or i_u:
                                slides.append({
                                    "url": i_u if req_type in ("images", "thumbnail") and i_u else (v_u or i_u),
                                    "thumbnail": i_u or thumb,
                                    "video_url": v_u,
                                    "is_video": bool(v_u) and req_type not in ("images", "thumbnail"),
                                })
                        if slides:
                            break
                    media_obj = _extract_ig_json_object(pr.text, "shortcode_media") or _extract_ig_json_object(pr.text, "xdt_shortcode_media")
                    if media_obj:
                        break
                    m_mid = re.search(r'"media_id"\s*:\s*"(\d{10,})"', pr.text) or re.search(r'instagram://media\?id=(\d{10,})', pr.text)
                    if m_mid:
                        ar = sess.get(f"https://www.instagram.com/api/v1/media/{m_mid.group(1)}/info/", headers={"X-IG-App-ID": "936619743392459", "X-Requested-With": "XMLHttpRequest"}, timeout=12)
                        if ar.status_code == 200 and ar.text.strip().startswith("{"):
                            items = ar.json().get("items") or []
                            if items and isinstance(items[0], dict):
                                item0 = items[0]
                                cap_obj = item0.get("caption")
                                if isinstance(cap_obj, dict) and cap_obj.get("text"):
                                    caption = cap_obj["text"]
                                cands = (item0.get("image_versions2") or {}).get("candidates") or []
                                if cands:
                                    thumb = cands[0].get("url")
                                car = item0.get("carousel_media") or []
                                for cm in (car if car else [item0]):
                                    v_vers = cm.get("video_versions") or []
                                    i_cands = (cm.get("image_versions2") or {}).get("candidates") or []
                                    v_u = v_vers[0].get("url") if v_vers else None
                                    i_u = i_cands[0].get("url") if i_cands else thumb
                                    if v_u or i_u:
                                        slides.append({
                                            "url": i_u if req_type in ("images", "thumbnail") and i_u else (v_u or i_u),
                                            "thumbnail": i_u or thumb,
                                            "video_url": v_u,
                                            "is_video": bool(v_u) and req_type not in ("images", "thumbnail"),
                                        })
                                if slides:
                                    break
            except Exception:
                continue

    if media_obj:
        edges = (media_obj.get("edge_media_to_caption") or {}).get("edges") or []
        if edges:
            caption = (edges[0].get("node") or {}).get("text", "")
        thumb = media_obj.get("display_url")
        children = (media_obj.get("edge_sidecar_to_children") or {}).get("edges") or []
        if children:
            for ch in children:
                node = ch.get("node") or {}
                v_url = node.get("video_url")
                d_url = node.get("display_url")
                is_vid = bool(v_url)
                if v_url or d_url:
                    slides.append({
                        "url": d_url if req_type in ("images", "thumbnail") and d_url else (v_url or d_url),
                        "thumbnail": d_url or thumb,
                        "video_url": v_url,
                        "is_video": is_vid and req_type not in ("images", "thumbnail"),
                    })
        else:
            v_url = media_obj.get("video_url")
            d_url = media_obj.get("display_url")
            if v_url or d_url:
                new_slide = {
                    "url": d_url if req_type in ("images", "thumbnail") and d_url else (v_url or d_url),
                    "thumbnail": d_url,
                    "video_url": v_url,
                    "is_video": bool(v_url) and req_type not in ("images", "thumbnail"),
                }
                if req_type == "video" and v_url and not _is_ig_dash_url(v_url):
                    slides = [new_slide]
                elif not slides:
                    slides.append(new_slide)

    # Regex / HTML fallback if JSON didn't parse cleanly
    if not slides and html_text:
        raw_displays = re.findall(r'"display_url"\s*:\s*"([^"]+)"', html_text)
        raw_videos = re.findall(r'"video_url"\s*:\s*"([^"]+)"', html_text)
        seen = set()
        if req_type in ("images", "thumbnail"):
            for d in raw_displays:
                u = _unescape_ig(d)
                if u not in seen:
                    seen.add(u)
                    slides.append({"url": u, "thumbnail": u, "video_url": None, "is_video": False})
        else:
            for v in raw_videos:
                u = _unescape_ig(v)
                if u not in seen:
                    seen.add(u)
                    slides.append({"url": u, "thumbnail": _unescape_ig(raw_displays[0]) if raw_displays else None, "video_url": u, "is_video": True})
            if not slides:
                for d in raw_displays:
                    u = _unescape_ig(d)
                    if u not in seen:
                        seen.add(u)
                        slides.append({"url": u, "thumbnail": u, "video_url": None, "is_video": False})

    if not slides and html_text:
        soup = BeautifulSoup(html_text, "html.parser")
        for img in soup.select("img.EmbeddedMediaImage, img[src*='cdninstagram.com'], img[src*='fbcdn.net']"):
            src = img.get("src") or ""
            if src and "150x150" not in src and "s150x150" not in src:
                slides.append({"url": src, "thumbnail": src, "video_url": None, "is_video": False})
        if not caption:
            cap_el = soup.select_one(".Caption")
            if cap_el:
                caption = cap_el.get_text(" ", strip=True)

    # yt-dlp fallback (also used for audio-only track extraction if needed)
    if not slides or req_type == "audio" or (req_type == "video" and _is_ig_dash_url(slides[0]["url"]) and not audio_only_url):
        try:
            ytd_res = _extract_ig_with_ytdlp(f"https://www.instagram.com/p/{shortcode}/", "audio" if (slides and req_type == "video") else req_type)
            if ytd_res:
                if not slides and ytd_res.get("slides"):
                    slides = ytd_res["slides"]
                elif req_type == "video" and ytd_res.get("slides") and not _is_ig_dash_url(ytd_res["slides"][0].get("url")):
                    slides = ytd_res["slides"]
                if not caption and ytd_res.get("caption"):
                    caption = ytd_res["caption"]
                if not thumb and ytd_res.get("thumbnail"):
                    thumb = ytd_res["thumbnail"]
                if ytd_res.get("audio_only_url"):
                    audio_only_url = ytd_res["audio_only_url"]
                    audio_only_ext = ytd_res.get("audio_only_ext") or "m4a"
        except Exception:
            pass

    if req_type == "text":
        return {"status": "success", "title": caption or "Instagram Caption", "caption": caption or "No caption found."}

    if not slides:
        raise Exception("Could not extract media from this Instagram link. The post may be private or age-restricted.")

    title = (caption[:60] + "...") if len(caption) > 60 else (caption or "Instagram Media")
    thumb = thumb or slides[0].get("thumbnail") or slides[0].get("url")

    if req_type in ("images", "video") and len(slides) > 1:
        return {
            "status": "success",
            "type": "carousel",
            "title": title,
            "thumbnail": thumb,
            "items": [
                {
                    "url": s["url"],
                    "thumbnail": s.get("thumbnail") or s["url"],
                    "is_video": bool(s.get("is_video")),
                }
                for s in slides
            ],
        }

    if req_type == "audio":
        video_slides = [s for s in slides if s.get("video_url")]
        if not audio_only_url and not video_slides:
            raise Exception("This Instagram post only contains photos (no video or audio track).")
        audio_formats = []
        if audio_only_url:
            audio_formats.append({"quality": "Original Audio", "ext": audio_only_ext or "mp3", "url": audio_only_url})
        for idx, vs in enumerate(video_slides, 1):
            q_lbl = f"Slide {idx} Audio" if len(video_slides) > 1 else "Original Audio"
            if vs["video_url"] != audio_only_url:
                audio_formats.append({"quality": q_lbl, "ext": "mp3", "url": vs["video_url"]})
        v_target = audio_formats[0]["url"]
        return {
            "status": "success",
            "type": "audio",
            "title": title,
            "url": v_target,
            "audio": v_target,
            "thumbnail": thumb,
            "formats": audio_formats,
        }

    primary_url = slides[0]["url"]
    ext = "jpg" if req_type in ("images", "thumbnail") else "mp4"
    label = "HD Image" if ext == "jpg" else "HD Video"
    fmt_entry = {"quality": label, "ext": ext, "url": primary_url}
    if req_type == "video" and _is_ig_dash_url(primary_url) and audio_only_url:
        fmt_entry.update({"vcodec": "h264", "acodec": "aac", "merge": True, "v_url": primary_url, "a_url": audio_only_url})
    return {
        "status": "success",
        "type": req_type,
        "title": title,
        "url": primary_url,
        "thumbnail": thumb,
        "formats": [fmt_entry],
    }

def handle_twitter(url, req_type):
    if "status/" not in url:
        username = url.split("x.com/")[-1].split("twitter.com/")[-1].split("?")[0].split("/")[0].replace("@", "")
        if req_type == "images":
            pfp_url = f"https://unavatar.io/twitter/{username}"
            return {"status": "success", "title": f"@{username} Profile Picture", "url": pfp_url, "thumbnail": pfp_url}
            
        user_id, name, followers, following, joined, bio = "N/A", username, 0, 0, "N/A", f"Twitter Profile for @{username}"
        pfp = f"https://unavatar.io/twitter/{username}"
        try:
            user_res = requests.get(f"https://api.vxtwitter.com/user/{username}").json()
            if "user" not in user_res:
                user_res = requests.get(f"https://api.fxtwitter.com/user/{username}").json()
            if "user" in user_res:
                u = user_res["user"]
                user_id, name = str(u.get('id', 'N/A')), u.get('name', username)
                followers, following = u.get('followers', 0), u.get('following', 0)
                joined, bio = u.get('joined', 'N/A'), u.get('description', '')
                pfp = u.get('profile_image_url') or u.get('avatar_url') or pfp
        except Exception:
            pass
            
        if user_id == "N/A":
            try:
                syn_res = requests.get(f"https://cdn.syndication.twimg.com/widgets/followbutton/info.json?screen_names={username}").json()
                if syn_res and len(syn_res) > 0:
                    user_id, name, followers = str(syn_res[0].get('id', 'N/A')), syn_res[0].get('name', name), syn_res[0].get('followers_count', followers)
            except Exception:
                pass
                
        if "_normal" in pfp:
            pfp = pfp.replace("_normal", "_400x400")
        if joined != "N/A":
            joined = joined.split("T")[0]
            
        return {
            "status": "success", "type": "twitter_card", "card_type": "profile",
            "user_name": name, "screen_name": username, "user_id": user_id, "pfp": pfp,
            "text": bio, "followers": followers, "following": following, "date": f"Joined: {joined}" if joined != "N/A" else ""
        }

    match = re.search(r"status/(\d+)", url)
    if not match:
        return {"status": "error", "message": "Invalid Twitter URL."}
    tweet_id = match.group(1)
    
    try:
        res = requests.get(f"https://api.vxtwitter.com/Twitter/status/{tweet_id}").json()
    except Exception:
        return {"status": "error", "message": "Failed to connect to Twitter API."}

    user_name = res.get("user_name", "Twitter User")
    screen_name = res.get("user_screen_name", "user")
    pfp = res.get("user_profile_image_url", f"https://unavatar.io/twitter/{screen_name}")
    tweet_text = res.get("text", "")
    media = res.get("media_extended", [])

    if req_type == "text" or "viewer" in url or "id-finder" in url:
        media_items = [
            {"type": m.get("type", "image"), "url": m.get("url"), "thumbnail": m.get("thumbnail_url") or m.get("url")}
            for m in media if m.get("url")
        ]
        return {
            "status": "success", "type": "twitter_card", "card_type": "tweet",
            "user_name": user_name, "screen_name": screen_name, "user_id": tweet_id, "pfp": pfp,
            "text": tweet_text, "media_items": media_items,
            "likes": res.get("likes", 0), "retweets": res.get("retweets", 0),
            "replies": res.get("replies", 0), "date": res.get("date", "")
        }

    if not media:
        return {
            "status": "success", "type": "twitter_card", "card_type": "tweet",
            "user_name": user_name, "screen_name": screen_name, "user_id": tweet_id, "pfp": pfp,
            "text": tweet_text + "\n\n(No downloadable media found)", "likes": res.get("likes", 0),
            "retweets": res.get("retweets", 0), "replies": res.get("replies", 0), "date": res.get("date", "")
        }

    if req_type == "audio":
        return {
            "status": "success", "type": "audio", "title": f"Twitter Audio Extract - @{screen_name}",
            "thumbnail": media[0].get("thumbnail_url"),
            "formats": [{"quality": "Audio Extract", "ext": "mp3", "url": media[0].get("url")}]
        }

    if len(media) > 1:
        return {
            "status": "success", "type": "carousel",
            "title": tweet_text[:60] if tweet_text else f"Tweet by @{screen_name}",
            "items": [{"url": m.get("url"), "thumbnail": m.get("thumbnail_url")} for m in media]
        }

    media_url = media[0].get("url")
    thumb_url = media[0].get("thumbnail_url")
    t_title = tweet_text[:60] if tweet_text else f"Tweet by @{screen_name}"
    if req_type == "audio":
        return {
            "status": "success", "type": "audio", "title": t_title,
            "url": media_url, "audio": media_url, "thumbnail": thumb_url,
            "formats": [{"quality": "Original Audio", "ext": "mp3", "url": media_url}],
        }
    return {
        "status": "success", "type": "video", "title": t_title,
        "url": media_url, "thumbnail": thumb_url,
        "formats": [{"quality": "HD Video", "ext": "mp4", "url": media_url}],
    }

def handle_snapchat_dp(url):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }
    r = requests.get(url, headers=headers, timeout=15, allow_redirects=True)
    html = r.text
    soup = BeautifulSoup(html, "html.parser")
    og_image = soup.find("meta", property="og:image")
    if og_image and og_image.get("content"):
        return {"status": "success", "type": "images", "title": "Snapchat Profile Picture", "url": og_image["content"], "thumbnail": og_image["content"]}
    m_bitmoji = re.search(r'https://(?:sdk\.bitmoji\.com|cf-st\.sc-cdn\.net|app\.snapchat\.com)[^"\'\\<>\s]+', html)
    if m_bitmoji:
        u = m_bitmoji.group(0).replace("\\u002F", "/").replace("\\/", "/")
        return {"status": "success", "type": "images", "title": "Snapchat Profile Picture", "url": u, "thumbnail": u}
    raise Exception("Could not extract Snapchat Display Picture")

def handle_snapchat_fallback(url, req_type):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }
    r = requests.get(url, headers=headers, timeout=15, allow_redirects=True)
    r.raise_for_status()
    html = r.text
    soup = BeautifulSoup(html, "html.parser")
    og_title = soup.find("meta", property="og:title")
    og_img = soup.find("meta", property="og:image")
    og_vid = soup.find("meta", property="og:video") or soup.find("meta", property="og:video:secure_url")
    title = (og_title["content"].strip() if og_title and og_title.get("content") else "") or "Snapchat Media"
    thumb = og_img["content"].strip() if og_img and og_img.get("content") else None
    vid_url = og_vid["content"].strip() if og_vid and og_vid.get("content") else None

    if not vid_url:
        m_v = re.search(r'"(?:contentUrl|videoUrl|mediaUrl)"\s*:\s*"(https://[^"]+)"', html)
        if m_v:
            vid_url = m_v.group(1).replace("\\u002F", "/").replace("\\/", "/")
    if not vid_url:
        m_sc = re.search(r'https://cf-st\.sc-cdn\.net/[^"\'\\<>\s]+\.mp4[^"\'\\<>\s]*', html)
        if m_sc:
            vid_url = m_sc.group(0)
    if not thumb:
        m_t = re.search(r'"(?:thumbnailUrl|previewUrl)"\s*:\s*"(https://[^"]+)"', html)
        if m_t:
            thumb = m_t.group(1).replace("\\u002F", "/").replace("\\/", "/")

    if req_type == "images":
        if thumb:
            return {"status": "success", "type": "images", "title": title, "url": thumb, "thumbnail": thumb}
        raise Exception("Could not find a thumbnail for this Snapchat link.")
    if req_type == "audio":
        if vid_url:
            return {
                "status": "success", "type": "audio", "title": title, "thumbnail": thumb,
                "audio": vid_url, "url": vid_url,
                "formats": [{"quality": "Original Audio", "ext": "mp3", "url": vid_url}],
            }
        raise Exception("Could not find audio for this Snapchat link.")
    if vid_url:
        return {
            "status": "success", "type": "video", "title": title, "thumbnail": thumb,
            "url": vid_url, "formats": [{"quality": "HD Video", "ext": "mp4", "url": vid_url}],
        }
    raise Exception("Could not extract media from this Snapchat link. Ensure the Spotlight/Story link is public.")

def _normalize_tikwm_url(u):
    if not u:
        return u
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("/"):
        return "https://www.tikwm.com" + u
    return u

def _cffi_request(method, url, use_proxy=False, **kwargs):
    if use_proxy and PROXY_URL:
        kwargs["proxies"] = {"http": PROXY_URL, "https": PROXY_URL}
    try:
        from curl_cffi import requests as cffi_requests
        kwargs.setdefault("impersonate", "chrome")
        return cffi_requests.request(method, url, **kwargs)
    except Exception:
        return requests.request(method, url, **kwargs)

def handle_tiktok(url, req_type, use_proxy=False):
    """
    TikTok/Douyin CDN blocks requests from datacenter IPs like Render's
    outright (HTTP 403), regardless of headers. This uses tikwm.com
    (with Chrome TLS impersonation via curl_cffi) to resolve watermark-free
    video, audio, images, thumbnail, and captions.
    Raises on failure so the caller can fall back to yt-dlp.
    """
    res_raw = _cffi_request(
        "POST",
        "https://www.tikwm.com/api/",
        use_proxy=use_proxy,
        data={"url": url, "hd": "1"},
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Referer": "https://www.tikwm.com/",
            "Origin": "https://www.tikwm.com",
        },
        timeout=8,
    )
    if not res_raw.text.strip():
        raise Exception(f"tikwm.com returned an empty body (HTTP {res_raw.status_code}) - likely blocking this server's IP.")
    try:
        res = res_raw.json()
    except Exception:
        raise Exception(f"tikwm.com returned non-JSON (HTTP {res_raw.status_code}): {res_raw.text[:200]!r}")

    if not res or res.get("code") != 0 or "data" not in res:
        raise Exception((res or {}).get("msg", "TikTok/Douyin resolver returned no data"))

    d = res["data"]
    title = d.get("title") or "TikTok Video"
    thumbnail = _normalize_tikwm_url(d.get("cover") or d.get("origin_cover"))

    if req_type == "text":
        return {"status": "success", "title": title, "caption": title, "thumbnail": thumbnail}

    if req_type == "images":
        imgs = d.get("images")
        if isinstance(imgs, list) and len(imgs) > 0:
            items = [{"url": _normalize_tikwm_url(img), "thumbnail": _normalize_tikwm_url(img)} for img in imgs if img]
            if items:
                return {"status": "success", "type": "carousel", "title": title, "items": items}
        if thumbnail:
            return {"status": "success", "type": "images", "title": title, "url": thumbnail, "thumbnail": thumbnail}
        raise Exception("No images or thumbnail found for this link.")

    if req_type == "audio":
        music_url = _normalize_tikwm_url(d.get("music"))
        if not music_url:
            raise Exception("No separate audio track available for this video.")
        return {"status": "success", "type": "audio", "title": title, "thumbnail": thumbnail, "audio": music_url}

    # Default: video, no watermark, prefer HD
    video_url = _normalize_tikwm_url(d.get("hdplay") or d.get("play"))
    if not video_url:
        raise Exception("No video stream found for this link.")
    return {"status": "success", "type": "video", "title": title, "thumbnail": thumbnail, "url": video_url}

def handle_pinterest(url, req_type):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }
    resp = requests.get(url, headers=headers, timeout=15, allow_redirects=True)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    og_title = soup.find("meta", property="og:title")
    og_desc = soup.find("meta", property="og:description") or soup.find("meta", attrs={"name": "description"})
    og_img = soup.find("meta", property="og:image")
    og_vid = soup.find("meta", property="og:video") or soup.find("meta", property="og:video:secure_url")

    title = (og_title["content"].strip() if og_title and og_title.get("content") else "") or (soup.title.string.strip() if soup.title and soup.title.string else "Pinterest Pin")
    desc = og_desc["content"].strip() if og_desc and og_desc.get("content") else ""
    img_url = og_img["content"].strip() if og_img and og_img.get("content") else None

    if img_url and "i.pinimg.com/" in img_url:
        img_url = re.sub(r"/(236x|474x|564x|736x)/", "/originals/", img_url)

    gif_match = re.search(r"https://i\.pinimg\.com/originals/[^\"'\s<>]+\.gif", resp.text)
    if gif_match:
        img_url = gif_match.group(0)

    if req_type == "text":
        full_text = f"{title}\n\n{desc}".strip() if desc and desc != title else title
        return {"status": "success", "title": title, "caption": full_text or "No description found.", "thumbnail": img_url}

    if req_type == "images":
        if not img_url:
            raise Exception("Could not find an image or GIF for this Pinterest link.")
        return {"status": "success", "type": "images", "title": title, "url": img_url, "thumbnail": img_url}

    video_url = og_vid["content"].strip() if og_vid and og_vid.get("content") else None
    if not video_url:
        mp4_match = re.search(r"https://v\d*\.pinimg\.com/videos/[^\"'\s<>\\]+\.mp4", resp.text)
        if mp4_match:
            video_url = mp4_match.group(0)
    if req_type == "audio":
        if video_url:
            return {
                "status": "success", "type": "audio", "title": title, "thumbnail": img_url,
                "audio": video_url, "url": video_url,
                "formats": [{"quality": "Original Audio", "ext": "mp3", "url": video_url}],
            }
        raise Exception("No audio track found for this Pinterest link (make sure it is a Pinterest video Pin).")
    if video_url:
        return {"status": "success", "type": "video", "title": title, "thumbnail": img_url, "url": video_url, "formats": [{"quality": "HD Video", "ext": "mp4", "url": video_url}]}
    raise Exception("No video stream found for this Pinterest link.")

_REFERER_RULES = [
    (("tikwm.com",), "https://www.tikwm.com/"),
    (("tiktok.com", "tiktokcdn", "tiktokv.com", "byteoversea.com", "byteimg.com", "ibyteimg.com", "muscdn.com"), "https://www.tiktok.com/"),
    (("douyin.com", "iesdouyin.com", "douyinvod.com", "bytegecko.com"), "https://www.douyin.com/"),
    (("cdninstagram.com", "fbcdn.net", "instagram.com"), "https://www.instagram.com/"),
    (("pinimg.com", "pinterest.com"), "https://www.pinterest.com/"),
]

def _guess_referer(url: str) -> str:
    lower = url.lower()
    for domains, referer in _REFERER_RULES:
        if any(d in lower for d in domains):
            return referer
    return ""

def _fetch_with_header_fallbacks(url: str, range_header: str = None):
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    guessed = _guess_referer(url)
    candidates = []
    if guessed:
        candidates.append({"User-Agent": ua, "Referer": guessed, "Origin": guessed.rstrip("/"), "Accept": "*/*"})
    candidates.append({"User-Agent": ua, "Accept": "*/*"})
    if guessed != "https://www.tikwm.com/":
        candidates.append({"User-Agent": ua, "Referer": "https://www.tikwm.com/", "Accept": "*/*"})
    if guessed != "https://www.tiktok.com/":
        candidates.append({"User-Agent": ua, "Referer": "https://www.tiktok.com/", "Accept": "*/*"})
    if range_header:
        for c in candidates:
            c["Range"] = range_header

    last_exc = None
    for hdrs in candidates:
        try:
            resp = requests.get(url, headers=hdrs, stream=True, timeout=60, allow_redirects=True)
            if resp.status_code in (401, 403):
                resp.close()
                try:
                    from curl_cffi import requests as cffi_requests
                    cffi_resp = cffi_requests.get(url, headers=hdrs, impersonate="chrome", stream=True, timeout=60, allow_redirects=True)
                    if cffi_resp.status_code < 400:
                        return cffi_resp
                    cffi_resp.close()
                except Exception:
                    pass
                last_exc = requests.exceptions.HTTPError(response=resp)
                continue
            resp.raise_for_status()
            return resp
        except requests.exceptions.HTTPError as e:
            last_exc = e
            if e.response is not None and e.response.status_code in (401, 403):
                continue
            raise
    if PROXY_URL and not any(d in url.lower() for d in ("douyin", "iesdouyin")):
        try:
            proxy_hdrs = candidates[0] if candidates else {"User-Agent": ua, "Accept": "*/*"}
            resp = _cffi_request("GET", url, use_proxy=True, headers=proxy_hdrs, stream=True, timeout=60, allow_redirects=True)
            if resp.status_code < 400:
                return resp
            resp.close()
        except Exception:
            pass
    if last_exc:
        raise last_exc
    raise Exception("Failed to fetch upstream media")

@app.get("/")
def root_ok():
    return {"status": "ok"}

@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "yt_cookies": _HAS_YT_COOKIES,
        "douyin_cookies": _HAS_DOUYIN_COOKIES,
        "tiktok_cookies": _HAS_TIKTOK_COOKIES,
        "ig_cookies": _HAS_IG_COOKIES,
        "ig_cookie_count": len(_ig_session({}).cookies),
        "proxy_configured": bool(PROXY_URL),
        "yt_dlp_version": getattr(getattr(yt_dlp, "version", None), "__version__", "unknown"),
    }

@app.get("/proxy")
def proxy_download(request: Request, url: str, filename: str = "download"):
    """
    Streams a remote media file back through our own server with the
    correct Referer/User-Agent headers attached, retrying with fallback
    headers if an upstream CDN returns 401/403.
    """
    range_hdr = None if filename.lower().endswith(".mp3") else request.headers.get("range")
    try:
        upstream = _fetch_with_header_fallbacks(url, range_header=range_hdr)
    except requests.exceptions.HTTPError as e:
        code = e.response.status_code if e.response is not None else 502
        raise HTTPException(status_code=502, detail=f"CDN rejected the request (upstream HTTP {code}). The link may have expired, or the CDN is blocking this server's IP.")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Proxy fetch failed: {str(e)}")

    content_type = upstream.headers.get("Content-Type", "application/octet-stream")

    # Guard against a CDN returning a small HTML/JSON error page with a
    # misleading 200 status - without this check, that error page would get
    # saved to the user's device as if it were the actual media file.
    if "text/html" in content_type or "application/json" in content_type:
        raise HTTPException(status_code=502, detail=f"Upstream returned an error page instead of media content (Content-Type: {content_type}).")

    # Convert non-MP3 audio streams (e.g. YouTube m4a/webm or FB/Pinterest/IG/TikTok mp4) to real MP3 when requested
    import shutil, subprocess, tempfile
    if filename.lower().endswith(".mp3") and "mpeg" not in content_type.lower() and shutil.which("ffmpeg"):
        tmp_fd, tmp_in = tempfile.mkstemp(suffix=".media")
        os.close(tmp_fd)
        tmp_out_fd, tmp_out = tempfile.mkstemp(suffix=".mp3")
        os.close(tmp_out_fd)
        total_bytes = 0
        max_bytes = 60 * 1024 * 1024
        try:
            with open(tmp_in, "wb") as f_out:
                for chunk in upstream.iter_content(chunk_size=65536):
                    if chunk:
                        total_bytes += len(chunk)
                        if total_bytes > max_bytes:
                            raise HTTPException(status_code=413, detail="Media file too large for on-the-fly MP3 conversion.")
                        f_out.write(chunk)
        finally:
            try:
                upstream.close()
            except Exception:
                pass
        try:
            res = subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", tmp_in, "-vn", "-c:a", "libmp3lame", "-b:a", "128k", "-f", "mp3", tmp_out],
                timeout=45,
                capture_output=True,
            )
            if res.returncode != 0 or not os.path.exists(tmp_out) or os.path.getsize(tmp_out) == 0:
                raise HTTPException(status_code=400, detail="This video has no audio track to extract.")
        finally:
            try:
                if os.path.exists(tmp_in):
                    os.remove(tmp_in)
            except Exception:
                pass

        def iter_mp3():
            try:
                with open(tmp_out, "rb") as f_mp3:
                    while True:
                        chunk = f_mp3.read(65536)
                        if not chunk:
                            break
                        yield chunk
            finally:
                try:
                    if os.path.exists(tmp_out):
                        os.remove(tmp_out)
                except Exception:
                    pass
        return StreamingResponse(
            iter_mp3(),
            media_type="audio/mpeg",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'}
        )

    def iterfile():
        for chunk in upstream.iter_content(chunk_size=65536):
            if chunk:
                yield chunk

    resp_headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    for h_key in ("Content-Range", "Accept-Ranges", "Content-Length"):
        if h_key in upstream.headers:
            resp_headers[h_key] = upstream.headers[h_key]
    if "Accept-Ranges" not in resp_headers:
        resp_headers["Accept-Ranges"] = "bytes"

    return StreamingResponse(
        iterfile(),
        status_code=upstream.status_code if upstream.status_code in (200, 206) else 200,
        media_type=content_type,
        headers=resp_headers,
    )

@app.get("/merge")
def merge_video_audio(v_url: str, a_url: str, filename: str = "video.mp4"):
    """
    Merges separate DASH video and audio streams on the fly using ffmpeg
    without re-encoding the video stream (-c:v copy), streaming fragmented MP4.
    """
    import shutil, subprocess
    if not shutil.which("ffmpeg"):
        raise HTTPException(status_code=500, detail="ffmpeg is not available on this server.")
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    v_ref = _guess_referer(v_url)
    a_ref = _guess_referer(a_url)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "2", "-user_agent", ua]
    if v_ref:
        cmd.extend(["-headers", f"Referer: {v_ref}\r\n"])
    cmd.extend(["-i", v_url, "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "2", "-user_agent", ua])
    if a_ref:
        cmd.extend(["-headers", f"Referer: {a_ref}\r\n"])
    cmd.extend([
        "-i", a_url,
        "-c:v", "copy",
        "-c:a", "aac",
        "-movflags", "frag_keyframe+empty_moov",
        "-f", "mp4",
        "pipe:1",
    ])
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    def iter_merged():
        try:
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                proc.stdout.close()
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
    return StreamingResponse(
        iter_merged(),
        media_type="video/mp4",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

@app.get("/extract")
def extract_media(url: str, type: str = "video"):
    try:
        # Instagram URL Cleaners & /share/ redirect resolver
        if "instagram.com" in url or "instagr.am" in url:
            if "/stories/" not in url:
                url = url.split("?")[0]
            if "/share/" in url:
                from urllib.parse import urlparse, parse_qs, unquote
                share_url = url.rstrip("/") + "/"
                def _clean_ig_target(cand):
                    if not cand or "/share/" in cand:
                        return None
                    if "/accounts/login" in cand and "next=" in cand:
                        try:
                            qs = parse_qs(urlparse(cand).query)
                            if qs.get("next"):
                                cand = unquote(qs["next"][0])
                        except Exception:
                            return None
                    if any(seg in cand for seg in ("/p/", "/reel/", "/reels/", "/tv/", "/stories/", "/reels/audio/")):
                        return cand.split("?")[0] if "/stories/" not in cand else cand
                    return None
                for share_ua in (
                    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
                    "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
                ):
                    try:
                        sr = requests.get(share_url, headers={"User-Agent": share_ua}, timeout=10, allow_redirects=False)
                        resolved = _clean_ig_target(sr.headers.get("Location") or "")
                        if resolved:
                            url = resolved
                            break
                        sr2 = requests.get(share_url, headers={"User-Agent": share_ua}, timeout=10, allow_redirects=True)
                        resolved2 = _clean_ig_target(sr2.url or "")
                        if resolved2:
                            url = resolved2
                            break
                    except Exception:
                        continue
            
        # Threads URL Cleaners
        if "threads.com" in url or "threads.net" in url:
            url = url.split("?")[0].replace("threads.com", "threads.net")
            share_match = re.search(r"/share/([A-Za-z0-9_-]+)", url)
            if share_match:
                url = f"https://www.threads.net/t/{share_match.group(1)}/"
            if "pfp" in type or "dp" in type or "picture" in type:
                match = re.search(r"@([a-zA-Z0-9_.-]+)", url)
                if match:
                    username = match.group(1)
                    pfp_url = f"https://unavatar.io/instagram/{username}"
                    return {"status": "success", "title": f"@{username} Profile Picture", "url": pfp_url, "thumbnail": pfp_url}

        # Pinterest shortlink resolver
        if "pin.it" in url:
            try:
                res = requests.get(url, allow_redirects=True, timeout=5)
                url = res.url
            except Exception:
                pass

        if ("youtube.com" in url or "youtu.be" in url) and type == "transcript":
            return handle_youtube_transcript(url)

        if "twitter.com" in url or "x.com" in url:
            return handle_twitter(url, type)

        if "snapchat.com" in url and ("dp" in type or type == "images" and "/add/" in url):
            if "/add/" in url:
                return handle_snapchat_dp(url)

        # TikTok & Douyin - CDN/bot-detection blocks Render's IP directly, so
        # resolve via tikwm.com first for video, audio, images, and text,
        # falling back to yt-dlp if needed.
        if ("tiktok.com" in url or "douyin.com" in url) and type in ("video", "audio", "images", "text"):
            try:
                return handle_tiktok(url, type, use_proxy=False)
            except Exception as e:
                print(f"[TikTok/Douyin resolver] tikwm.com direct failed: {str(e)}")
                if PROXY_URL and "tiktok.com" in url:
                    try:
                        return handle_tiktok(url, type, use_proxy=True)
                    except Exception as pe:
                        print(f"[TikTok/Douyin resolver] tikwm.com via PROXY_URL failed: {str(pe)}")

        if "pinterest." in url and type in ("images", "text"):
            return handle_pinterest(url, type)

        if ("instagram.com" in url or "instagr.am" in url) and "/stories/" not in url:
            return handle_instagram(url, type)

        is_youtube = ("youtube.com" in url or "youtu.be" in url)

        # Execute yt-dlp
        if is_youtube:
            info = extract_youtube_with_fallback(url, type)
        else:
            fmt = 'bestaudio/best' if type == 'audio' else 'best[ext=mp4]/best'
            ydl_opts = {
                'quiet': True, 'no_warnings': True, 'extract_flat': False, 'format': fmt, 'skip_download': True,
                'socket_timeout': 8,
                'http_headers': {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'}
            }
            if "douyin.com" in url and _HAS_DOUYIN_COOKIES:
                ydl_opts['cookiefile'] = DOUYIN_COOKIES_FILE
            if "tiktok.com" in url and _HAS_TIKTOK_COOKIES:
                ydl_opts['cookiefile'] = TIKTOK_COOKIES_FILE
            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(url, download=False)
            except Exception as e:
                if "tiktok.com" in url and PROXY_URL:
                    try:
                        return handle_tiktok(url, type, use_proxy=True)
                    except Exception:
                        pass
                    try:
                        px_opts = dict(ydl_opts)
                        px_opts['proxy'] = PROXY_URL
                        with yt_dlp.YoutubeDL(px_opts) as ydl:
                            info = ydl.extract_info(url, download=False)
                    except Exception:
                        pass
                if "info" not in locals() and "tiktok.com" in url:
                    try:
                        tt_opts = dict(ydl_opts)
                        tt_opts['extractor_args'] = {'tiktok': {'api_hostname': ['api22-normal-c-useast2a.tiktokv.com']}}
                        if PROXY_URL:
                            tt_opts['proxy'] = PROXY_URL
                        with yt_dlp.YoutubeDL(tt_opts) as ydl:
                            info = ydl.extract_info(url, download=False)
                    except Exception:
                        raise e
                if "info" not in locals():
                    if "pinterest." in url:
                        return handle_pinterest(url, type)
                    elif "facebook.com" in url or "fb.watch" in url or "fb.com" in url:
                        fb_m = re.search(r"(\d{6,})", url)
                        if fb_m and "/watch/" not in url:
                            try:
                                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                                    info = ydl.extract_info(f"https://www.facebook.com/watch/?v={fb_m.group(1)}", download=False)
                            except Exception:
                                return handle_facebook_fallback(url, type)
                        else:
                            return handle_facebook_fallback(url, type)
                    elif "instagram.com" in url or "instagr.am" in url:
                        return handle_instagram(url, type)
                    elif "snapchat.com" in url:
                        return handle_snapchat_fallback(url, type)
                    else:
                        raise e

        if type == "text":
            title = info.get('title') or ""
            desc = info.get('description') or ""
            full_text = f"{title}\n\n{desc}".strip()
            if not full_text: 
                full_text = "No content description found."
            return {"status": "success", "title": full_text, "caption": full_text}

        if 'entries' in info and info['entries']:
            items = []
            for entry in info['entries']:
                item_url = entry.get('url') or (entry.get('formats')[-1].get('url') if entry.get('formats') else None) or entry.get('webpage_url')
                items.append({"url": item_url, "thumbnail": entry.get('thumbnail')})
            return {"status": "success", "type": "carousel", "title": info.get('title', 'Carousel Media'), "items": items}

        extracted_formats = []
        target_url = info.get('url')

        if 'formats' in info and info['formats']:
            seen_qualities = set()
            
            if type == 'audio':
                pure_audio_formats = []
                mixed_formats = []
                for f in info['formats']:
                    f_url = f.get('url')
                    if not f_url or '.m3u8' in f_url or f.get('protocol') in ['m3u8', 'm3u8_native']:
                        continue

                    vcodec = f.get('vcodec', 'none')
                    acodec = f.get('acodec', 'none')
                    ext = f.get('ext', 'm4a')
                    abr = int(f.get('abr') or f.get('tbr') or 128)

                    if acodec != 'none' or 'audio' in f.get('format_id', '').lower():
                        if vcodec == 'none':
                            qual_str = f"{abr}kbps" if abr > 0 else "High Quality Audio"
                            pure_audio_formats.append({"quality": qual_str, "abr": abr, "ext": ext if ext in ["m4a", "mp3", "aac", "wav"] else "m4a", "url": f_url})
                        else:
                            mixed_formats.append({"quality": "Audio Extract", "abr": abr, "ext": ext if ext in ["mp4", "webm"] else "mp4", "url": f_url, "audio_fallback": True})

                if pure_audio_formats:
                    pure_audio_formats = sorted(pure_audio_formats, key=lambda x: x['abr'], reverse=True)
                    for af in pure_audio_formats:
                        if af['quality'] not in seen_qualities:
                            seen_qualities.add(af['quality'])
                            extracted_formats.append(af)
                elif mixed_formats:
                    mixed_formats = sorted(mixed_formats, key=lambda x: x['abr'])
                    extracted_formats.append(mixed_formats[0])

            elif type == 'video':
                raw_fmts = info['formats']
                if "tiktok.com" in url or "douyin.com" in url:
                    no_wm = [
                        f for f in raw_fmts
                        if "watermark" not in (f.get('format_id', '') + ' ' + f.get('format_note', '')).lower()
                        and "download" not in f.get('format_id', '').lower()
                    ]
                    if no_wm:
                        raw_fmts = no_wm
                for f in raw_fmts:
                    f_url = f.get('url')
                    if not f_url or '.m3u8' in f_url or f.get('protocol') in ['m3u8', 'm3u8_native']:
                        continue

                    vcodec = f.get('vcodec', 'none')
                    acodec = f.get('acodec', 'none')
                    ext = f.get('ext', 'mp4')
                    height = f.get('height')

                    if height and height >= 144 and vcodec != 'none' and acodec != 'none':
                        qual_str = f"{height}p"
                        if qual_str not in seen_qualities:
                            seen_qualities.add(qual_str)
                            extracted_formats.append({"quality": qual_str, "height": height, "ext": ext if ext in ['mp4','webm'] else 'mp4', "vcodec": vcodec, "acodec": acodec, "url": f_url})

                extracted_formats = sorted(extracted_formats, key=lambda x: x['height'], reverse=True)

                # For YouTube (and similar DASH platforms), add higher qualities (1080p, 720p, 480p...)
                # by pairing H.264/MP4 video-only streams with the best audio stream via /merge
                import shutil
                if shutil.which("ffmpeg"):
                    audio_only_cands = [
                        f for f in raw_fmts
                        if f.get('url') and '.m3u8' not in f.get('url')
                        and f.get('protocol') not in ['m3u8', 'm3u8_native']
                        and f.get('acodec', 'none') != 'none'
                        and f.get('vcodec', 'none') == 'none'
                    ]
                    if not audio_only_cands:
                        audio_only_cands = [
                            f for f in raw_fmts
                            if f.get('url') and f.get('acodec', 'none') != 'none'
                        ]
                    audio_only_cands.sort(
                        key=lambda f: (1 if f.get('ext') == 'm4a' else 0, 1 if '.m3u8' not in (f.get('url') or '') else 0, f.get('abr') or f.get('tbr') or 0),
                        reverse=True
                    )
                    best_audio_url = audio_only_cands[0]['url'] if audio_only_cands else None
                    if best_audio_url:
                        dash_videos = [
                            f for f in raw_fmts
                            if f.get('url') and '.m3u8' not in f.get('url')
                            and f.get('protocol') not in ['m3u8', 'm3u8_native']
                            and f.get('vcodec', 'none') != 'none'
                            and f.get('acodec', 'none') == 'none'
                            and (f.get('height') or 0) >= 144
                        ]
                        # Prefer MP4/H.264 first so -c:v copy into MP4 works natively
                        dash_videos.sort(
                            key=lambda f: (
                                1 if f.get('ext') == 'mp4' else 0,
                                1 if 'avc1' in (f.get('vcodec') or '').lower() else 0,
                                f.get('height') or 0,
                                f.get('tbr') or 0,
                            ),
                            reverse=True,
                        )
                        for f in dash_videos:
                            h = f.get('height')
                            qual_str = f"{h}p"
                            if qual_str not in seen_qualities and f.get('ext') == 'mp4':
                                seen_qualities.add(qual_str)
                                extracted_formats.append({
                                    "quality": qual_str,
                                    "height": h,
                                    "ext": "mp4",
                                    "vcodec": f.get('vcodec', 'avc1'),
                                    "acodec": "aac",
                                    "merge": True,
                                    "v_url": f['url'],
                                    "a_url": best_audio_url,
                                    "url": f['url'],
                                })
                        extracted_formats = sorted(extracted_formats, key=lambda x: x['height'], reverse=True)

                if not extracted_formats:
                    # Fallback for platforms (e.g. YouTube Shorts/DASH) where only separate video streams exist
                    for f in info['formats']:
                        f_url = f.get('url')
                        if not f_url or '.m3u8' in f_url or f.get('protocol') in ['m3u8', 'm3u8_native']:
                            continue
                        if f.get('vcodec', 'none') != 'none' and f.get('height'):
                            h = f.get('height')
                            ext = f.get('ext', 'mp4')
                            extracted_formats.append({"quality": f"{h}p", "height": h, "ext": ext if ext in ['mp4', 'webm'] else 'mp4', "url": f_url})
                    extracted_formats = sorted(extracted_formats, key=lambda x: x['height'], reverse=True)

        if not extracted_formats and target_url:
            label = "Audio File" if type == 'audio' else "HD Video"
            if type == 'video':
                actual_ext = "mp4" if ".mp4" in target_url else "webm" if ".webm" in target_url else "mp4"
            else:
                actual_ext = "m4a" if ".m4a" in target_url else "mp3" if ".mp3" in target_url else "mp4"
                
            extracted_formats.append({"quality": label, "ext": actual_ext, "url": target_url})

        if extracted_formats:
            direct_muxed = next((f['url'] for f in extracted_formats if not f.get('merge')), None)
            target_url = direct_muxed or extracted_formats[0]['url']

        if is_youtube and type in ("video", "audio") and not extracted_formats and not target_url:
            raise Exception("YouTube blocked video/audio stream extraction from this server IP. Add YouTube cookies (YOUTUBE_COOKIES_FILE) on Render to enable video/audio downloads.")

        return {
            "status": "success", "type": type, "title": info.get('title', 'Extracted Media'),
            "url": target_url, "thumbnail": info.get('thumbnail'), "formats": extracted_formats
        }

    except Exception as e:
        return {"status": "error", "message": str(e)}
