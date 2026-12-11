import os, json, subprocess, uuid
from pathlib import Path
from flask import Flask, render_template, request, jsonify, send_from_directory
from engine import settings, cloud, tts

app = Flask(__name__, template_folder=str(settings.ROOT / "ui"))
ROOT = settings.ROOT
ASSETS_DIR = ROOT / "assets"
ASSETS_DIR.mkdir(exist_ok=True)

@app.route("/")
def index(): return render_template("index.html")

@app.route("/assets/<path:filename>")
def serve_asset(filename): return send_from_directory(ASSETS_DIR, filename)

@app.route("/api/upload", methods=["POST"])
def upload_file():
    if 'file' not in request.files: return jsonify({"error": "No file"}), 400
    file = request.files['file']
    ext = Path(file.filename).suffix
    filename = f"{uuid.uuid4().hex[:8]}{ext}"
    filepath = ASSETS_DIR / filename
    file.save(filepath)
    return jsonify({"filename": filename, "url": f"/assets/{filename}", "type": file.content_type})

@app.route("/api/tts", methods=["POST"])
def api_tts():
    data = request.json
    text = data.get("text", "").strip()
    voice = data.get("voice", "en-US-AriaNeural")
    rate = data.get("rate", "+0%")
    pitch = data.get("pitch", "+0Hz")
    pitch = data.get("pitch", "+0Hz")
    
    if not text: return jsonify({"error": "No text provided"}), 400
    
    try:
        filename = f"tts_{uuid.uuid4().hex[:8]}.mp3"
        filepath = ASSETS_DIR / filename
        
        words = tts.synthesize(text, filepath, voice=voice, rate=rate, pitch=pitch)
        
        # Boost volume safely
        temp_path = filepath.with_suffix(".temp.mp3")
        res = subprocess.run(["ffmpeg", "-y", "-i", str(filepath), "-af", "volume=2.5", str(temp_path)], capture_output=True)
        if res.returncode == 0:
            filepath.unlink()
            temp_path.rename(filepath)
        elif temp_path.exists():
            temp_path.unlink()

        p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(filepath)], capture_output=True, text=True)
        dur = float(p.stdout.strip()) if p.stdout else 5.0
        
        return jsonify({"filename": filename, "url": f"/assets/{filename}", "type": "audio/mpeg", "duration": dur, "words": words})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/render", methods=["POST"])
def render():
    data = request.json
    name = data.get("name", "my_project")
    is_cloud = data.get("cloud", False)
    p = settings.ensure_project(name)
    
    doc = {
        "meta": data.get("settings", {}),
        "tracks": data.get("timeline", {"video": [], "image": [], "audio": [], "vocal": []})
    }
    (p / "project.json").write_text(json.dumps(doc, indent=4))
    
    if is_cloud:
        cloud.dispatch(name, doc)
        return jsonify({"status": "Dispatched to Cloud"})
    
    subprocess.Popen(["python", "-m", "engine.timeline_render", name], cwd=str(ROOT))
    return jsonify({"status": "Rendering started locally"})

@app.route("/api/cloud-status")
def api_cloud_status():
    return jsonify({"status": cloud.get_status()})

@app.route("/api/cloud-logs")
def api_cloud_logs():
    import requests, zipfile, io
    c = settings.cfg()
    repo, pat = c.get("github_repo", "").strip(), c.get("github_pat", "").strip()
    if not repo or not pat: return jsonify({"error": "Missing github_repo/github_pat"})
    headers = {"Authorization": f"token {pat}", "Accept": "application/vnd.github.v3+json"}
    try:
        r = requests.get(f"https://api.github.com/repos/{repo}/actions/runs?per_page=1", headers=headers, timeout=15)
        runs = r.json().get("workflow_runs", [])
        if not runs: return jsonify({"logs": "No workflow runs found."})
        run_id = runs[0]["id"]
        r = requests.get(f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/logs", headers=headers, timeout=30)
        if r.status_code != 200: return jsonify({"logs": f"Log fetch failed: HTTP {r.status_code}"})
        z = zipfile.ZipFile(io.BytesIO(r.content))
        parts = []
        for nm in z.namelist():
            if "Run Render" in nm or "payload" in nm:
                content = z.read(nm).decode("utf-8", errors="ignore")
                parts.append(f"--- {nm} ---\n" + "\n".join(content.splitlines()[-30:]))
        return jsonify({"logs": "\n\n".join(parts) or "No relevant logs."})
    except Exception as e:
        return jsonify({"logs": f"Error: {e}"})

if __name__ == "__main__":
    print("Starting Web Editor at http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)
