import sys, os
# Fix the ImportError
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json, subprocess
from pathlib import Path
from engine import settings, audio, tts

def _hex_to_ffmpeg(color_str):
    c = color_str.lstrip('#')
    return f"0x{c}"

def render_timeline(project_name):
    p = settings.ensure_project(project_name)
    doc_path = p / "project.json"
    
    if not doc_path.exists():
        print("Error: No project.json found.")
        return
        
    doc = json.loads(doc_path.read_text())
    meta = doc.get("meta", {})
    tracks = doc.get("tracks", {})
    
    # Check for empty timeline
    has_video = len(tracks.get("video", [])) > 0 or len(tracks.get("image", [])) > 0
    has_audio = len(tracks.get("audio", [])) > 0 or len(tracks.get("vocal", [])) > 0
    
    if not has_video and not has_audio:
        print("Error: Cannot render an empty timeline. Add some clips first!")
        return
        
    bg_color = meta.get("bg_color", "#101010")
    script_text = meta.get("script", "")
    resolution = meta.get("resolution", "4k")
    fps = int(meta.get("fps", 30))
    
    res_map = {"1080p": (1920, 1080), "4k": (3840, 2160), "8k": (7680, 4320)}
    W, H = res_map.get(resolution, (3840, 2160))
    
    voice_file = None
    if script_text:
        print("[1/4] Generating TTS voice and word timings...")
        voice_file = p / "audio" / "voice.mp3"
        words = tts.synthesize(script_text, voice_file)
        ass_path = p / "audio" / "captions.ass"
        _write_ass(words, ass_path, W, H)
        
    print("[2/4] Mixing audio tracks...")
    inputs = []
    filter_complex = []
    input_idx = 0
    
    if voice_file and voice_file.exists():
        voice_wav = p / "audio" / "voice.wav"
        subprocess.run(["ffmpeg", "-y", "-i", str(voice_file), str(voice_wav)], check=True, stderr=subprocess.DEVNULL)
        inputs.extend(["-i", str(voice_wav)])
        filter_complex.append(f"[{input_idx}:a]volume=1.0[voice]")
        audio_mix_labels = ["[voice]"]
        input_idx += 1
    else:
        audio_mix_labels = []
        
    for track_name in ["audio", "vocal"]:
        for clip in tracks.get(track_name, []):
            file_path = settings.ROOT / "assets" / clip["filename"]
            if not file_path.exists(): continue
            inputs.extend(["-i", str(file_path)])
            delay_ms = int(clip['start'] * 1000)
            label = f"[a{input_idx}]"
            
            # CapCut feature: Volume control
            vol = float(clip.get("volume", 1.0))
            filter_complex.append(f"[{input_idx}:a]atrim=0:{clip['duration']},asetpts=PTS-STARTPTS,adelay={delay_ms}|{delay_ms},volume={vol}{label}")
            audio_mix_labels.append(label)
            input_idx += 1
            
    if audio_mix_labels:
        filter_complex.append(f"{''.join(audio_mix_labels)}amix=inputs={len(audio_mix_labels)}:duration=longest[aout]")
        map_audio = ["-map", "[aout]"]
    else:
        map_audio = ["-an"]
        
    print("[3/4] Compiling video layers...")
    inputs.extend(["-f", "lavfi", "-i", f"color=c={_hex_to_ffmpeg(bg_color)}:s={W}x{H}:d=60"])
    filter_complex.append(f"[{input_idx}:v]null[bg]")
    current_v = "[bg]"
    input_idx += 1
    
    all_visual = tracks.get("image", []) + tracks.get("video", [])
    all_visual.sort(key=lambda x: x['start'])
    
    for clip in all_visual:
        file_path = settings.ROOT / "assets" / clip["filename"]
        if not file_path.exists(): continue
        duration = clip["duration"]
        
        if clip["type"] == "image":
            inputs.extend(["-loop", "1", "-t", str(duration), "-i", str(file_path)])
            filter_complex.append(f"[{input_idx}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black@0,setsar=1[v{input_idx}]")
        else:
            inputs.extend(["-i", str(file_path)])
            filter_complex.append(f"[{input_idx}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black@0,setsar=1,trim=0:{duration},setpts=PTS-STARTPTS[v{input_idx}]")
            
        filter_complex.append(f"{current_v}[v{input_idx}]overlay=enable='between(t,{clip['start']},{clip['start']+duration})'[out{input_idx}]")
        current_v = f"[out{input_idx}]"
        input_idx += 1
        
    ass_path = p / "audio" / "captions.ass"
    if ass_path.exists():
        filter_complex.append(f"{current_v}ass={ass_path}[vout]")
    else:
        filter_complex.append(f"{current_v}null[vout]")
        
    print("[4/4] Rendering final video...")
    output_path = p / "output" / f"{project_name}.mp4"
    
    cmd = ["ffmpeg", "-y"] + inputs + ["-filter_complex", ";".join(filter_complex), "-map", "[vout]"] + map_audio + [
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest", "-r", str(fps), str(output_path)
    ]
    
    audio.run(cmd)
    print(f"Render complete! Saved to {output_path}")

def _write_ass(words, out_path, W, H):
    font_size = int(H * 0.06)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVuSans,{font_size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,0,2,10,10,{int(H*0.1)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    for w in words:
        start = _fmt_ass_time(w["offset"])
        end = _fmt_ass_time(w["offset"] + w["duration"])
        text = w["text"].replace("{", "\\{").replace("}", "\\}")
        lines.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{text}")
    out_path.write_text("\n".join(lines))

def _fmt_ass_time(seconds):
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    cs = int((seconds - int(seconds)) * 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

if __name__ == "__main__":
    render_timeline(sys.argv[1])
