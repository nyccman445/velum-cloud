#!/usr/bin/env python3
import json, os, time, requests
from pathlib import Path
ROOT = Path(os.environ.get("VELUM_ROOT", os.getcwd())).resolve()
os.environ["VELUM_ROOT"] = str(ROOT)
os.environ.setdefault("VELUM_YOUTUBE_CLIENT_SECRETS", str(ROOT / "client_secrets.json"))
os.environ.setdefault("VELUM_YOUTUBE_TOKEN", str(ROOT / "token.json"))
from engine import settings, auth, timeline_render

def main():
    payload_path = Path("payload.json")
    if not payload_path.exists():
        raise SystemExit("payload.json missing")
    payload = json.loads(payload_path.read_text())

    name = payload.get("name") or f"cloud_{int(time.time())}"
    doc = payload.get("doc")

    if not doc and payload.get("project_url"):
        print(f"[velum] Downloading project from {payload['project_url']}")
        r = requests.get(payload["project_url"], timeout=15)
        if r.status_code != 200:
            raise RuntimeError(f"Failed to download project: {r.status_code}")
        doc = r.json()

    if not doc:
        raise SystemExit("No doc in payload and no project_url - nothing to render")

    project = settings.ensure_project(name)
    (project / "project.json").write_text(json.dumps(doc, indent=4))

    meta = doc.get("meta", {})
    print(f"[velum] rendering {name} at {meta.get('resolution', '1080p')}")
    output = timeline_render.render_timeline(name)
    if not output:
        raise SystemExit("Timeline render failed (empty timeline or missing project.json)")
    output = Path(output)
    print(f"[velum] rendered: {output}")

    session = auth.get_session(interactive=False)
    result = auth.upload_video(
        session, str(output),
        title=meta.get("title") or name,
        description=meta.get("description") or meta.get("script") or meta.get("text", "")[:4000],
        tags=meta.get("tags", []),
        privacy=meta.get("privacy", "private"),
        category_id=meta.get("categoryId", "22"),
        notify=meta.get("notifySubscribers", True)
    )
    print(f"Uploaded: {result.get('id')}")
    print(f"URL: https://youtu.be/{result.get('id')}")

if __name__ == "__main__":
    main()
