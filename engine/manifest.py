import json
import hashlib
import datetime
from . import settings

def get_manifest_path():
    return settings.ROOT / "manifest.json"

def load_manifest():
    p = get_manifest_path()
    return json.loads(p.read_text()) if p.exists() else {"renders": [], "publishes": []}

def save_manifest(data):
    get_manifest_path().write_text(json.dumps(data, indent=2))

def hash_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def record_render(name, path, resolution, duration):
    # P2-15 FIX: Manifest tracking
    data = load_manifest()
    file_hash = hash_file(path)
    
    # P2-15: Deduplication warning
    for r in data["renders"]:
        if r["artifact_sha256"] == file_hash:
            print(f"[velum] WARNING: Identical video already rendered as '{r['name']}'")

    data["renders"].append({
        "name": name, "artifact_sha256": file_hash, "resolution": resolution, 
        "duration": duration, "finished": datetime.datetime.now().isoformat()
    })
    save_manifest(data)
    return file_hash

def record_publish(name, file_hash, video_id):
    data = load_manifest()
    data["publishes"].append({
        "name": name, "artifact_sha256": file_hash, "video_id": video_id,
        "finished": datetime.datetime.now().isoformat()
    })
    save_manifest(data)
