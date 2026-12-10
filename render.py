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
    if not payload_path.exists(): raise SystemExit("payload.json missing")
    payload = json.loads(payload_path.read_text())
    
    doc = payload.get("doc", {})
    name = payload.get("name") or f"cloud_{int(time.time())}"
    
    if not doc and payload.get("project_url"):
        print("Downloading large project from repo...")
        doc = requests.get(payload["project_url"]).json()

    project = settings.ensure_project(name)
    (project / "project.json").write_text(json.dumps(doc, indent=4))
    
    print(f"[velum] rendering {name} at {doc['meta'].get('resolution', '1080p')}")
    
    # Run the timeline renderer
    timeline_render.render_timeline(name)
    
    output = project / "output" / f"{name}.mp4"
    print(f"[velum] rendered: {output}")
    
    session = auth.get_session(interactive=False)
    result = auth.upload_video(
        session, output, 
        title=doc['meta'].get("title") or name, 
        description=doc['meta'].get("script", "")[:4000], 
        tags=[], 
        privacy="private",
        category_id="22",
        notify=True
    )
    print(f"Uploaded: {result.get('id')}"); print(f"URL: https://youtu.be/{result.get('id')}")

if __name__ == "__main__": main()
