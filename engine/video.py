import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from . import settings, tts, audio, compile

# Supports up to 8K
RESOLUTIONS = {"480p": (854, 480), "720p": (1280, 720), "1080p": (1920, 1080), "4k": (3840, 2160), "8k": (7680, 4320), "shorts": (1080, 1920)}

def _font(size):
    p = settings.cfg().get("default_font")
    if p and Path(p).exists(): return ImageFont.truetype(str(p), size)
    try: return ImageFont.load_default(size=size)
    except TypeError: return ImageFont.load_default()

def _gradient(width, height, top, bottom):
    img = Image.new("RGB", (width, height)); draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(1, height - 1)
        draw.line([(0, y), (width, y)], fill=tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3)))
    return img

def _wrap(draw, text, font, max_width):
    words, lines, current = text.split(), [], ""
    for word in words:
        trial = (current + " " + word).strip()
        if draw.textlength(trial, font=font) <= max_width: current = trial
        else:
            if current: lines.append(current)
            current = word
    if current: lines.append(current)
    return lines

def render_frame(text, bg, out_path, job):
    width, height = bg.size
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    
    # SMART SCALING: Font size scales with resolution. Base is 72 at 1080p.
    base_font_size = int(job.get("font_size", 72))
    scale_factor = height / 1080.0
    font_size = int(base_font_size * scale_factor)
    font = _font(font_size)
    
    margin = int(job.get("margin", 120) * scale_factor)
    max_width = width - 2 * margin
    lines = _wrap(draw, text, font, max_width); line_height = int(font_size * 1.25)
    y = int(height * 0.5 - (line_height * len(lines)) / 2)
    
    for line in lines:
        draw.text((width // 2, y), line, font=font, fill="white", anchor="ma", stroke_width=max(2, int(2*scale_factor)), stroke_fill="black")
        y += line_height
        
    img = Image.alpha_composite(bg.convert("RGBA"), overlay).convert("RGB")
    img.save(out_path, "PNG")

def execute_plan(plan, project_dir):
    chunks = plan["chunks"]
    job = plan["meta"]
    
    # Support Image Backgrounds
    bg_image_path = job.get("bg_image")
    if bg_image_path and (settings.ROOT / bg_image_path.lstrip("/")).exists():
        bg = Image.open(settings.ROOT / bg_image_path.lstrip("/")).convert("RGB")
        res = RESOLUTIONS.get(str(job.get("resolution", "1080p")).lower(), (1920, 1080))
        bg = bg.resize(res, Image.LANCZOS)
    else:
        res = RESOLUTIONS.get(str(job.get("resolution", "1080p")).lower(), (1920, 1080))
        bg = _gradient(res[0], res[1], tuple(job.get("bg_top", [12, 18, 32])), tuple(job.get("bg_bottom", [32, 48, 72])))

    voice_files, durations, captions = [], [], []
    current_offset = 0.0
    
    for i, chunk in enumerate(chunks):
        voice_path = project_dir / "audio" / f"voice_{i:05d}.mp3"
        words = tts.synthesize(chunk, voice_path, voice=job.get("voice"), rate=job.get("rate", "+0%"))
        voice_files.append(voice_path)
        dur = audio.probe_duration(voice_path)
        durations.append(dur)
        
        if words:
            for w in words:
                captions.append({"start": round(current_offset + w["offset"], 3), "end": round(current_offset + w["offset"] + w["duration"], 3), "text": w["text"]})
        current_offset += dur
        
    (project_dir / "audio" / "captions.json").write_text(json.dumps(captions, indent=2))
    voice_all_wav = audio.concat_audio(voice_files, project_dir / "audio" / "voice.mp3")
    
    frames_dir = project_dir / "frames"; concat_lines = []
    for i, chunk in enumerate(chunks):
        frame_path = frames_dir / f"frame_{i:05d}.png"
        render_frame(chunk, bg, frame_path, job)
        concat_lines.append(f"file 'frames/{frame_path.name}'\nduration {durations[i]:.3f}")
        
    concat_lines.append(f"file 'frames/frame_{len(chunks)-1:05d}.png'")
    (project_dir / "concat.txt").write_text("\n".join(concat_lines) + "\n")
    
    mixed_audio = project_dir / "audio" / "mixed.m4a"
    music = job.get("music")
    if music and not Path(music).is_absolute(): music = str(settings.ROOT / music.lstrip("/"))
    audio.mix_audio(voice_all_wav, mixed_audio, music=music, bg_volume=float(job.get("bg_volume", 0.18)), duck=bool(job.get("duck", True)))
    
    output = plan["output_path"]
    
    # ENHANCED BITRATES: If maxrate is specified, use it.
    maxrate = job.get("maxrate", "50M")
    bufsize = job.get("bufsize", "100M")
    crf = str(job.get("crf", 16))
    
    cmd = [
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(project_dir / "concat.txt"), "-i", str(mixed_audio), 
        "-r", str(job.get("fps", 30)), "-c:v", "libx264", "-preset", "ultrafast", "-crf", crf, 
        "-maxrate", maxrate, "-bufsize", bufsize,
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "320k", "-shortest", "-movflags", "+faststart", 
        "-map_metadata", "-1", "-fflags", "+bitexact", str(output)
    ]
    audio.run(cmd); return output

def render_project(name, script=None, job=None, proxy=False):
    project_dir = settings.ensure_project(name)
    plan = compile.build_plan(project_dir)
    if proxy:
        plan["meta"]["resolution"] = "480p"
        plan["meta"]["fps"] = 15
    return execute_plan(plan, project_dir)
