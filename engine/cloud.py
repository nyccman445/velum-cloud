import requests, json, base64
from pathlib import Path
from . import settings

def _collect_asset_filenames(doc):
    tracks = doc.get("tracks", {})
    filenames = set()
    for track_name in ["video", "image", "audio", "vocal"]:
        for clip in tracks.get(track_name, []):
            fn = clip.get("filename")
            if fn:
                filenames.add(fn)
    return filenames

def _upload_asset(repo, pat, filename):
    asset_path = settings.ROOT / "assets" / filename
    if not asset_path.exists():
        print(f"[velum] WARNING: asset missing locally: {filename}")
        return
    size = asset_path.stat().st_size
    if size > 70_000_000:
        raise RuntimeError(
            f"Asset {filename} is {size // 1_000_000} MB - above 70 MB safe limit "
            "for GitHub Contents API. Trim or compress it before cloud render."
        )
    content = base64.b64encode(asset_path.read_bytes()).decode("ascii")
    url = f"https://api.github.com/repos/{repo}/contents/assets/{filename}"
    headers = {
        "Authorization": f"token {pat}",
        "Accept": "application/vnd.github.v3+json",
    }
    r = requests.get(url, headers=headers, timeout=15)
    payload = {"message": f"Upload asset {filename}", "content": content}
    if r.status_code == 200:
        payload["sha"] = r.json()["sha"]
    r = requests.put(url, headers=headers, json=payload, timeout=15)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"Asset upload failed {filename}: {r.status_code} {r.text[:300]}")

def dispatch(name, doc, pat=None):
    c = settings.cfg()
    repo = c.get("github_repo", "").strip()
    pat = c.get("github_pat", "").strip()
    if not repo or not pat:
        raise RuntimeError("github_repo and github_pat must be set in settings.json")

    for filename in _collect_asset_filenames(doc):
        print(f"[velum] Uploading asset to repo: {filename}")
        _upload_asset(repo, pat, filename)

    payload = {"event_type": "render-video", "client_payload": {"name": name, "doc": doc}}
    payload_size = len(json.dumps(payload))

    if payload_size > 60000:
        print("[velum] Payload too large. Uploading project to repo...")
        url = f"https://api.github.com/repos/{repo}/contents/jobs/{name}_project.json"
        headers = {"Authorization": f"token {pat}", "Accept": "application/vnd.github.v3+json"}
        content = base64.b64encode(json.dumps(doc).encode()).decode()
        r = requests.get(url, headers=headers, timeout=15)
        data = {"message": f"Update project for {name}", "content": content}
        if r.status_code == 200:
            data["sha"] = r.json()["sha"]
        r = requests.put(url, headers=headers, json=data, timeout=15)
        if r.status_code not in (200, 201):
            raise RuntimeError(f"Failed to upload project: {r.text}")
        payload["client_payload"]["doc"] = None
        payload["client_payload"]["project_url"] = f"https://raw.githubusercontent.com/{repo}/main/jobs/{name}_project.json"

    url = f"https://api.github.com/repos/{repo}/dispatches"
    headers = {"Authorization": f"token {pat}", "Accept": "application/vnd.github.v3+json"}
    r = requests.post(url, headers=headers, json=payload, timeout=15)
    print("Job dispatched." if r.status_code == 204 else f"Error: {r.status_code} {r.text}")

def get_status():
    c = settings.cfg()
    repo = c.get("github_repo", "").strip()
    pat = c.get("github_pat", "").strip()
    if not repo or not pat:
        return "Error: GitHub repo/PAT missing."
    url = f"https://api.github.com/repos/{repo}/actions/runs?per_page=1"
    headers = {"Authorization": f"token {pat}", "Accept": "application/vnd.github.v3+json"}
    try:
        r = requests.get(url, headers=headers, timeout=15)
        if r.status_code != 200:
            return f"GitHub API Error: {r.status_code}"
        runs = r.json().get("workflow_runs", [])
        if not runs:
            return "No workflow runs found."
        run = runs[0]
        status = run['status'].upper()
        result = run['conclusion'].upper() if run['conclusion'] else 'IN PROGRESS'
        return f"Status: {status}\nResult: {result}\nTime:   {run['created_at']}"
    except Exception as e:
        return f"Network Error: {e}"
