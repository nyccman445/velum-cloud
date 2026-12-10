import json, time
from pathlib import Path
import requests
from requests_oauthlib import OAuth2Session
from . import settings

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly", "https://www.googleapis.com/auth/youtube.force-ssl"]
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"

def _paths():
    c = settings.cfg()
    cs, tok = Path(c["youtube_client_secrets"]), Path(c["youtube_token"])
    if not cs.is_absolute(): cs = settings.ROOT / cs
    if not tok.is_absolute(): tok = settings.ROOT / tok
    return cs, tok

def get_session(interactive=False):
    cs, token_path = _paths()
    if not cs.exists(): raise RuntimeError(f"Missing OAuth client file: {cs}")
    data = json.loads(cs.read_text())
    client = data.get("installed") or data.get("web") or data
    cid, csec = client["client_id"], client["client_secret"]
    
    # FIX: Force the Out-of-Band flow so Google shows a code instead of redirecting to localhost
    redirect = "urn:ietf:wg:oauth:2.0:oob"
    
    token = json.loads(token_path.read_text()) if token_path.exists() else None
    session = OAuth2Session(cid, redirect_uri=redirect, scope=SCOPES, token=token)
    
    if token and token.get("expires_at", 0) < time.time() + 120:
        if token.get("refresh_token"):
            try:
                token = session.refresh_token(TOKEN_URL, client_id=cid, client_secret=csec, timeout=15)
                token_path.write_text(json.dumps(token))
            except Exception:
                if not interactive: raise
                token = None
                session = OAuth2Session(cid, redirect_uri=redirect, scope=SCOPES)
                
    if not token:
        if not interactive: raise RuntimeError("No valid token. Run: velum auth-setup")
        auth_url, _ = session.authorization_url(AUTH_URL, access_type="offline", prompt="consent")
        print(f"Open: {auth_url}")
        code = input("Paste Code: ").strip()
        token = session.fetch_token(TOKEN_URL, code=code, client_id=cid, client_secret=csec, timeout=15)
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(json.dumps(token))
    return session

# [The rest of auth.py remains the same, just append the upload functions back]
def upload_video(session, path, title, description="", tags=None, privacy="private", category_id="22", notify=True):
    path = Path(path); size = path.stat().st_size; access_token = session.token["access_token"]
    metadata = {"snippet": {"title": title[:100], "description": description[:5000], "tags": tags or [], "categoryId": category_id}, "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"}
    url = f"https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status&notifySubscribers={str(notify).lower()}"
    r = requests.post(url, headers=headers, json=metadata, timeout=15)
    if r.status_code not in (200, 201): raise RuntimeError(f"Init upload failed: {r.status_code} {r.text[:500]}")
    upload_url = r.headers["Location"]
    chunk_size = 4 * 1024 * 1024; start = 0
    with path.open("rb") as f:
        while start < size:
            f.seek(start); chunk = f.read(min(chunk_size, size - start)); end = start + len(chunk) - 1
            put_headers = {"Content-Range": f"bytes {start}-{end}/{size}", "Content-Type": "video/mp4"}
            max_retries = 5
            for attempt in range(max_retries):
                try:
                    rr = requests.put(upload_url, data=chunk, headers=put_headers, timeout=30)
                    if rr.status_code in (200, 201): return rr.json()
                    if rr.status_code == 308:
                        rng = rr.headers.get("Range", "")
                        start = int(rng.split("-")[1]) + 1 if rng and "-" in rng else end + 1
                        break
                    if rr.status_code == 401:
                        session.refresh_token(TOKEN_URL); put_headers["Authorization"] = f"Bearer {session.token['access_token']}"; continue
                    if rr.status_code >= 500: raise requests.exceptions.RequestException(f"Server error {rr.status_code}")
                    rr.raise_for_status()
                except requests.exceptions.RequestException as e:
                    if attempt == max_retries - 1: raise RuntimeError(f"Upload failed: {e}")
                    time.sleep(2 ** attempt)
    raise RuntimeError("Upload did not complete")

def upload_captions(session, video_id, srt_path):
    metadata = {"snippet": {"videoId": video_id, "language": "en", "name": "English"}}
    url = "https://www.googleapis.com/upload/youtube/v3/captions?part=snippet&uploadType=multipart"
    with open(srt_path, 'rb') as f:
        files = {'metadata': (None, json.dumps(metadata), 'application/json'), 'file': (Path(srt_path).name, f, 'application/octet-stream')}
        r = session.post(url, files=files, timeout=30)
        r.raise_for_status()

def fetch_stats(video_ids):
    if not video_ids: return []
    session = get_session(interactive=True)
    ids_str = ",".join(video_ids)
    url = f"https://www.googleapis.com/youtube/v3/videos?part=statistics&id={ids_str}"
    r = session.get(url, timeout=15)
    r.raise_for_status()
    return r.json().get("items", [])
