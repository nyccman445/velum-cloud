import json
from pathlib import Path

def build_plan(project_dir):
    project_file = project_dir / "project.json"
    job_file = project_dir / "job.json"
    
    if project_file.exists():
        doc = json.loads(project_file.read_text())
        meta = doc.get("meta", {})
        script = doc.get("script", {})
    else:
        doc = json.loads(job_file.read_text()) if job_file.exists() else {}
        meta = doc
        script = {"text": (project_dir / "script.txt").read_text() if (project_dir / "script.txt").exists() else ""}

    chunks = [p.strip() for p in script.get("text", "").replace("\r", "").split("\n") if p.strip()]
    if not chunks:
        chunks = [script.get("text", "").strip() or " "]

    return {
        "meta": meta,
        "chunks": chunks,
        "output_path": project_dir / "output" / f"{project_dir.name}.mp4"
    }
