import os, json, subprocess, uuid, traceback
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

# NEW LOGGING ROUTE
@app.route("/api/log", methods=["POST"])
def api_log():
    data = request.json
    msg = data.get("msg", "")
    print(f"\n[BROWSER LOG] -> {msg}\n", flush=True)
    return jsonify({"status": "ok"})

# NEW FORM UPLOAD ROUTE WITH PRINTS
@app.route("/api/upload_form", methods=["POST"])
def upload_form():
    print("\n=====================================", flush=True)
    print("[SERVER] Received a POST request to /api/upload_form!", flush=True)
    
    if 'file' not in request.files:
        print("[SERVER ERROR] No 'file' key in request.files", flush=True)
        return "<script>parent.uploadSuccess('ERROR: No file key');</script>"
        
    file = request.files['file']
    if file.filename == '':
        print("[SERVER ERROR] File name is empty.", flush=True)
        return "<script>parent.uploadSuccess('ERROR: Empty filename');</script>"
        
    try:
        ext = Path(file.filename).suffix.lower()
        filename = f"{uuid.uuid4().hex[:8]}{ext}"
        filepath = ASSETS_DIR / filename
        
        print(f"[SERVER] Attempting to save file as: {filename}", flush=True)
        file.save(filepath)
        print(f"[SERVER] Successfully saved to: {filepath}", flush=True)
        
        ftype = "audio"
        if ext in ['.png','.jpg','.jpeg','.gif','.webp']: ftype = "image"
        elif ext in ['.mp4','.webm','.mov']: ftype = "video"
            
        data = {"filename": filename, "url": f"/assets/{filename}", "type": ftype}
        print("[SERVER] Sending success back to browser.", flush=True)
        return f"<script>parent.uploadSuccess({json.dumps(data)});</script>"
        
    except Exception as e:
        print(f"[SERVER CRASH] Error saving file: {str(e)}", flush=True)
        traceback.print_exc()
        return f"<script>parent.uploadSuccess('ERROR SAVING: {str(e)}');</script>"

@app.route("/api/tts", methods=["POST"])
def api_tts():
    data = request.json
    text = data.get("text", "").strip()
    voice = data.get("voice", "en-US-AriaNeural")
    rate = data.get("rate", "+0%")
    
    if not text: return jsonify({"error": "No text provided"}), 400
    
    try:
        filename = f"tts_{uuid.uuid4().hex[:8]}.mp3"
        filepath = ASSETS_DIR / filename
        
        words = tts.synthesize(text, filepath, voice=voice, rate=rate)
        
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

if __name__ == "__main__":
    print("Starting Web Editor at http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)
