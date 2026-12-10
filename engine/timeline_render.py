import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json, subprocess
from pathlib import Path
from engine import settings, audio, tts

def _hex_to_ffmpeg(color_str):
    return f"0x{color_str.lstrip('#')}"

def _hex_to_ass(color_str):
    c = color_str.lstrip('#')
    return f"&H00{c[4:6]}{c[2:4]}{c[0:2]}"

def render_timeline(project_name):
    p = settings.ensure_project(project_name)
    doc_path = p / "project.json"
    if not doc_path.exists(): return None
        
    doc = json.loads(doc_path.read_text())
    meta = doc.get("meta", {})
    tracks = doc.get("tracks", {})
    
    bg_color = meta.get("bg_color", "#101010")
    script_text = meta.get("text", "")
    resolution = meta.get("resolution", "4k")
    fps = int(meta.get("fps", 30))
    crf = str(meta.get("crf", 18))
    voice_model = meta.get("voice", "en-US-AriaNeural")
    font_family = meta.get("font", "DejaVuSans")
    
    res_map = {"1080p": (1920, 1080), "4k": (3840, 2160), "8k": (7680, 4320)}
    W, H = res_map.get(resolution, (3840, 2160))
    
    voice_file = None
    voice_duration = 0.0
    voice_wav = None
    
    if script_text:
        print("[1/4] Generating TTS voice...")
        voice_file = p / "audio" / "voice.mp3"
        words = tts.synthesize(script_text, voice_file, voice=voice_model, rate=meta.get("rate", "+0%"))
        
        try:
            p_probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(voice_file)], stdout=subprocess.PIPE, text=True)
            voice_duration = float(json.loads(p_probe.stdout)["format"]["duration"])
        except: pass

        voice_wav = p / "audio" / "voice.wav"
        subprocess.run(["ffmpeg", "-y", "-i", str(voice_file), str(voice_wav)], check=True, stderr=subprocess.DEVNULL)
        
        ass_path = p / "audio" / "captions.ass"
        _write_ass(words, ass_path, W, H, int(meta.get("font_size", 120)), _hex_to_ass(meta.get("text_color", "#FFFFFF")), _hex_to_ass(meta.get("stroke_color", "#000000")), font_family)
        
    print("[2/4] Mixing audio & applying Smart Ducking...")
    inputs, filter_complex, input_idx = [], [], 0
    bg_audio_labels = []
    
    if voice_wav and voice_wav.exists():
        inputs.extend(["-i", str(voice_wav)])
        filter_complex.append(f"[{input_idx}:a]volume=1.0[voice]")
        voice_label = "[voice]"
        input_idx += 1
    else:
        voice_label = None
        
    for track_name in ["audio", "vocal"]:
        for clip in tracks.get(track_name, []):
            file_path = settings.ROOT / "assets" / clip["filename"]
            if not file_path.exists(): continue
            inputs.extend(["-i", str(file_path)])
            delay_ms = int(clip['start'] * 1000)
            label = f"[a{input_idx}]"
            vol = float(clip.get("volume", 1.0))
            filter_complex.append(f"[{input_idx}:a]atrim=0:{clip['duration']},asetpts=PTS-STARTPTS,adelay={delay_ms}|{delay_ms},volume={vol}{label}")
            bg_audio_labels.append(label)
            input_idx += 1

    # Smart Ducking Logic
    if voice_label and bg_audio_labels:
        filter_complex.append(f"{''.join(bg_audio_labels)}amix=inputs={len(bg_audio_labels)}:duration=longest[bgmix]")
        filter_complex.append(f"{voice_label}asplit[voice_out][sc]")
        filter_complex.append(f"[bgmix][sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[ducked]")
        filter_complex.append(f"[voice_out][ducked]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
    elif voice_label:
        filter_complex.append(f"{voice_label}loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
    elif bg_audio_labels:
        filter_complex.append(f"{''.join(bg_audio_labels)}amix=inputs={len(bg_audio_labels)}:duration=longest,loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
    else:
        filter_complex.append("anullsrc=r=44100:cl=stereo[aout]")
        
    print("[3/4] Compiling video layers & Freeze-Frame...")
    max_visual_end = 0
    for clip in tracks.get("image", []) + tracks.get("video", []):
        max_visual_end = max(max_visual_end, clip['start'] + clip['duration'])
    
    target_duration = max(max_visual_end, voice_duration, 1.0)

    inputs.extend(["-f", "lavfi", "-i", f"color=c={_hex_to_ffmpeg(bg_color)}:s={W}x{H}:d={target_duration}"])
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
        
    # Freeze frame padding if audio is longer
    if voice_duration > max_visual_end + 0.5:
        filter_complex.append(f"{current_v}tpad=stop_mode=clone:stop_duration=10[vout_tpad]")
        current_v = "[vout_tpad]"

    ass_path = p / "audio" / "captions.ass"
    if ass_path.exists():
        filter_complex.append(f"{current_v}ass={ass_path}[vout]")
    else:
        filter_complex.append(f"{current_v}null[vout]")
        
    print("[4/4] Rendering final video...")
    output_path = p / "output" / f"{project_name}.mp4"
    
    # Enable multi-threading only if not on Termux
    threads_flag = ["-threads", "0"] if os.name != 'posix' or 'com.termux' not in os.environ.get('PREFIX', '') else ["-threads", "2"]
    
    cmd = ["ffmpeg", "-y"] + inputs + ["-filter_complex", ";".join(filter_complex), "-map", "[vout]", "-map", "[aout]"] + threads_flag + [
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", crf, "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "320k", "-shortest", "-r", str(fps), "-movflags", "+faststart", str(output_path)
    ]
    
    audio.run(cmd)
    print(f"Render complete! Saved to {output_path}")
    return output_path

def _write_ass(words, out_path, W, H, font_size, txt_color, stroke_color, font_family):
    # Fallback for font names on Linux CI
    fontname = font_family if font_family else "DejaVuSans"
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{fontname},{font_size},{txt_color},&H000000FF,{stroke_color},&H80000000,-1,0,0,0,100,100,0,0,1,4,0,2,10,10,{int(H*0.1)},1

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
    h, m, s = int(seconds // 3600), int((seconds % 3600) // 60), int(seconds % 60)
    cs = int((seconds - int(seconds)) * 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

if __name__ == "__main__":
    render_timeline(sys.argv[1])
