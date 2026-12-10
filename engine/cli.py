import argparse, json, sys, shutil
from pathlib import Path
import requests
from engine import settings, auth, tts, video, cloud, ai, manifest, audio

DEFAULT_JOB = {"resolution": "1080p", "fps": 30, "voice": "en-US-AriaNeural", "privacy": "private", "title": "", "tags": []}

def cmd_init(args):
    p = settings.ensure_project(args.name)
    if not (p / "job.json").exists(): (p / "job.json").write_text(json.dumps(DEFAULT_JOB, indent=2))
    if not (p / "script.txt").exists(): (p / "script.txt").write_text("Your script goes here.\n")
    print(f"Project ready: {p}")

def cmd_auth_setup(args): auth.get_session(interactive=True); print("YouTube token saved.")
def cmd_auth_channel(args):
    s = auth.get_session(interactive=True)
    r = requests.get("https://www.googleapis.com/youtube/v3/channels?part=snippet,statistics&mine=true", headers={"Authorization": f"Bearer {s.token['access_token']}"}, timeout=15)
    if r.status_code == 200 and r.json().get("items"):
        ch = r.json()["items"][0]; print(f"Channel: {ch['snippet']['title']}")

def cmd_script(args):
    text = ai.generate_script(args.prompt); (settings.ensure_project(args.name) / "script.txt").write_text(text); print("Script written.")

def cmd_render(args):
    p = settings.project_dir(args.name)
    if not p.exists(): raise SystemExit(f"No such project: {args.name}")
    job = json.loads((p / "job.json").read_text())
    
    if args.cloud: 
        cloud.dispatch(args.name, job, (p / "script.txt").read_text())
        return
        
    print(f"Rendering {args.name}...")
    out_path = video.render_project(args.name, job=job, proxy=args.proxy)
    
    duration = 0
    manifest.record_render(args.name, out_path, job.get("resolution", "1080p"), duration)
    print(f"Video: {out_path}")

def cmd_publish(args):
    p = settings.project_dir(args.name)
    if not p.exists(): raise SystemExit(f"No such project: {args.name}")
    
    job_path = p / "job.json"
    job = json.loads(job_path.read_text()) if job_path.exists() else {}
    
    video_path = p / "output" / f"{args.name}.mp4"
    if not video_path.exists(): raise SystemExit(f"Video not found: {video_path}")

    title = args.title or job.get("title") or args.name
    privacy = args.privacy or job.get("privacy", "private")
    desc = job.get("description", "")
    tags = args.tags.split(",") if args.tags else job.get("tags", [])

    session = auth.get_session(interactive=True)
    print(f"Uploading {video_path}...")
    result = auth.upload_video(session, str(video_path), title=title, description=desc, tags=tags, privacy=privacy)
    
    video_id = result.get('id')
    print(f"Uploaded: {video_id}\nURL: https://youtu.be/{video_id}")
    
    # P3-18: Upload Captions if they exist
    captions_json = p / "audio" / "captions.json"
    if captions_json.exists():
        print("Uploading English captions...")
        srt_path = p / "output" / f"{args.name}.srt"
        audio.generate_srt(captions_json, srt_path)
        auth.upload_captions(session, video_id, srt_path)
        print("Captions uploaded successfully.")
    
    file_hash = manifest.hash_file(video_path)
    manifest.record_publish(args.name, file_hash, video_id)

def cmd_stats(args):
    data = manifest.load_manifest()
    publishes = data.get("publishes", [])
    if not publishes: return print("No videos published yet.")
    ids = [p["video_id"] for p in publishes]
    print(f"Fetching stats for {len(ids)} videos...")
    stats = auth.fetch_stats(ids)
    for item in stats:
        vid = item["id"]
        views = item["statistics"].get("viewCount", "0")
        likes = item["statistics"].get("likeCount", "0")
        print(f"Video: https://youtu.be/{vid} | Views: {views} | Likes: {likes}")

def cmd_list(args):
    for p in sorted((settings.ROOT / "jobs").iterdir()):
        if p.is_dir(): print(p.name)

def cmd_clean(args):
    p = settings.project_dir(args.name)
    if not p.exists(): raise SystemExit(f"No such project: {args.name}")
    for folder in ["frames", "audio"]:
        target = p / folder
        if target.exists(): shutil.rmtree(target)
    print(f"Cleaned intermediates for {args.name}")

def cmd_cloud_status(args): print(cloud.get_status())

def main():
    parser = argparse.ArgumentParser(prog="velum")
    sub = parser.add_subparsers(dest="cmd", required=True)
    
    commands = [
        ("init", cmd_init), ("auth-setup", cmd_auth_setup), ("auth-channel", cmd_auth_channel), 
        ("script", cmd_script), ("render", cmd_render), ("publish", cmd_publish),
        ("stats", cmd_stats), ("list", cmd_list), ("clean", cmd_clean), ("cloud-status", cmd_cloud_status)
    ]
    
    for name, func in commands:
        p = sub.add_parser(name); p.set_defaults(func=func)
        if name in ["init", "script", "render", "publish", "clean"]: p.add_argument("name")
        if name == "script": p.add_argument("--prompt", required=True)
        if name == "render": 
            p.add_argument("--cloud", action="store_true")
            p.add_argument("--proxy", action="store_true") # P3-20
        if name == "publish":
            p.add_argument("--privacy", choices=["public", "private", "unlisted"])
            p.add_argument("--title"); p.add_argument("--tags")
            
    args = parser.parse_args(); args.func(args)

if __name__ == "__main__": main()
