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
    
    if not text: return jsonify({"error": "No text provided"}), 400
    
    try:
        filename = f"tts_{uuid.uuid4().hex[:8]}.mp3"
        filepath = ASSETS_DIR / filename
        
        # Generate the voice
        words = tts.synthesize(text, filepath, voice=voice, rate=rate, pitch=pitch)
        
        # Get duration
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
        "tracks": data.get("timeline", {"video": [], "image": [], "audio": [], "caption": [], "vocal": []})
    }
    (p / "project.json").write_text(json.dumps(doc, indent=4))
    
    if is_cloud:
        cloud.dispatch(name, doc)
        return jsonify({"status": "Dispatched to Cloud"})
    
    subprocess.Popen(["python", "-m", "engine.timeline_render", name], cwd=str(ROOT))
    return jsonify({"status": "Rendering started locally"})

if __name__ == "__main__":
    print("Starting Web Editor at http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)
