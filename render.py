import os, subprocess, json, asyncio, textwrap
from pathlib import Path
from requests_oauthlib import OAuth2Session
import edge_tts
from PIL import Image, ImageDraw, ImageFont

event_path = os.environ['GITHUB_EVENT_PATH']
with open(event_path) as f:
    payload = json.load(f)['client_payload']
job = payload['job']
script = payload['script']

RESOLUTIONS = {"720p": (1280, 720), "1080p": (1920, 1080), "4k": (3840, 2160), "shorts": (1080, 1920)}
W, H = RESOLUTIONS.get(job.get("resolution", "1080p"), (1920, 1080))
fps = int(job.get("fps", 30))
voice = job.get("voice", "en-US-AriaNeural")
privacy = job.get("privacy", "private")
title = job.get("title", "Untitled")
desc = job.get("description", "")
tags = job.get("tags", [])

async def gen_audio():
    comm = edge_tts.Communicate(script, voice)
    words = []
    with open("audio.mp3", "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio": f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                words.append({"start": chunk["offset"]/10_000_000, "end": (chunk["offset"]+chunk["duration"])/10_000_000, "text": chunk["text"]})
    return words

words = asyncio.run(gen_audio())
subprocess.run(["ffmpeg", "-y", "-i", "audio.mp3", "-ar", "48000", "-ac", "2", "audio.wav"], check=True, stderr=subprocess.DEVNULL)
dur = float(subprocess.run(["ffprobe", "-v", "quiet", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", "audio.wav"], capture_output=True, text=True).stdout)

ff = subprocess.Popen([
    "ffmpeg", "-y", "-f", "image2pipe", "-framerate", str(fps), "-i", "pipe:0", "-i", "audio.wav",
    "-c:v", "libx264", "-preset", "ultrafast", "-crf", str(job.get("crf", 18)), "-pix_fmt", "yuv420p", 
    "-c:a", "aac", "-b:a", "384k", "-shortest", "-threads", "0", "output.mp4"
], stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)

font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", int(job.get("caption_size", 48)))
bg = Image.new("RGB", (W, H), "#101010")

total_frames = int(dur * fps)
for i in range(total_frames):
    t = i / fps
    frame = bg.copy()
    active = [c for c in words if c["start"] <= t <= c["end"]]
    if active:
        text = active[0]["text"]
        lines = textwrap.wrap(text, width=max(20, int(W / 40)))
        draw = ImageDraw.Draw(frame)
        y_offset = int(H * 0.82)
        for line in lines:
            bbox = draw.textbbox((0, 0), line, font=font)
            x = (W - (bbox[2] - bbox[0])) // 2
            draw.rectangle([bbox[0]+x-10, bbox[1]+y_offset-10, bbox[2]+x+10, bbox[3]+y_offset+10], fill=(0,0,0,180))
            draw.text((x, y_offset), line, font=font, fill="white")
            y_offset += bbox[3] - bbox[1] + 20
    frame.save(ff.stdin, "PNG")
ff.stdin.close(); ff.wait()

secrets = json.loads(open("client_secrets.json").read())["installed"]
token = json.loads(open("token.json").read())
s = OAuth2Session(secrets["client_id"], token=token, auto_refresh_url="https://oauth2.googleapis.com/token", auto_refresh_kwargs={"client_id": secrets["client_id"], "client_secret": secrets["client_secret"]})
body = {"snippet": {"title": title[:100], "description": desc, "tags": tags, "categoryId": "22"}, "status": {"privacyStatus": privacy}}
headers = {"X-Upload-Content-Length": str(Path("output.mp4").stat().st_size), "X-Upload-Content-Type": "video/mp4"}
res = s.post("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status", json=body, headers=headers)
with open("output.mp4", "rb") as f:
    resp = s.put(res.headers["Location"], data=f)
    print(f"SUCCESS: https://youtu.be/{resp.json()['id']}")
