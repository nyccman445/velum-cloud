import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json, subprocess, textwrap
from pathlib import Path
from engine import settings, audio, tts

def _hex_to_ffmpeg(color_str):
    return f"0x{color_str.lstrip('#')}"

def _hex_to_ass(color_str, alpha="00"):
    c = color_str.lstrip('#')
    return f"&H{alpha}{c[4:6]}{c[2:4]}{c[0:2]}"

def render_timeline(project_name):
    p = settings.ensure_project(project_name)
    doc_path = p / "project.json"
    if not doc_path.exists(): return None
        
    doc = json.loads(doc_path.read_text())
    meta = doc.get("meta", {})
    tracks = doc.get("tracks", {})
    
    bg_color = meta.get("bg_color", "#000000")
    script_text = meta.get("text", "")
    resolution = meta.get("resolution", "4k")
    fps = int(meta.get("fps", 30))
    crf = str(meta.get("crf", 18))
    voice_model = meta.get("voice", "en-US-AriaNeural")
    voice_fx = meta.get("voice_fx", "none")
    bg_blur = int(meta.get("bg_blur", 20))
    
    res_map = {"1080p": (1920, 1080), "4k": (3840, 2160), "8k": (7680, 4320)}
    W, H = res_map.get(resolution, (3840, 2160))
    
    voice_duration = 0.0
    words = []
    
    tts_clip = next((c for c in tracks.get("vocal", []) if "words" in c), None)
    
    if tts_clip:
        voice_duration = tts_clip['start'] + tts_clip['duration']
        stretch = tts_clip['duration'] / (tts_clip.get('rawDuration') or tts_clip['duration'])
        words = [{"offset": w["offset"] * stretch, "duration": w["duration"] * stretch, "text": w["text"]} for w in tts_clip["words"]]
        ass_path = p / "audio" / "captions.ass"
        _generate_ass(words, ass_path, W, H, meta)
    elif script_text:
        print("[1/4] Generating TTS voice...")
        voice_file = p / "audio" / "voice.mp3"
        words = tts.synthesize(script_text, voice_file, voice=voice_model, rate=meta.get("rate", "+0%"))
        
        try:
            p_probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(voice_file)], stdout=subprocess.PIPE, text=True)
            voice_duration = float(json.loads(p_probe.stdout)["format"]["duration"])
        except: pass
        
        import shutil
        shutil.copy(voice_file, settings.ROOT / "assets" / "generated_voice.mp3")
        tracks.setdefault("vocal", []).append({"filename": "generated_voice.mp3", "duration": voice_duration, "start": 0, "volume": 1.0})
        
        ass_path = p / "audio" / "captions.ass"
        _generate_ass(words, ass_path, W, H, meta)
        
    print("[2/4] Mixing audio & applying Smart Ducking...")
    inputs, filter_complex, input_idx = [], [], 0
    bg_audio_labels = []
    
    for track_name in ["audio", "vocal"]:
        for clip in tracks.get(track_name, []):
            file_path = settings.ROOT / "assets" / clip["filename"]
            if not file_path.exists(): continue
            
            raw_dur = audio.probe_duration(file_path)
            if raw_dur <= 0: continue
            stretch = clip.get('duration', raw_dur) / raw_dur
            
            tempo_filter = ""
            if 0.95 > stretch or stretch > 1.05:
                temp_stretch = stretch
                filters = []
                while temp_stretch > 2.0:
                    filters.append("atempo=2.0")
                    temp_stretch /= 2.0
                while temp_stretch < 0.5:
                    filters.append("atempo=0.5")
                    temp_stretch /= 0.5
                filters.append(f"atempo={temp_stretch}")
                tempo_filter = "," + ",".join(filters)
                
            if track_name == "vocal" and voice_fx != "none":
                fx_map = {
                    "studio": "highpass=f=80,lowpass=f=12000,acompressor=threshold=-12dB:ratio=2",
                    "deep": "asetrate=44100*0.85,aresample=44100,atempo=1.0/0.85",
                    "whisper": "highpass=f=300,aecho=0.8:0.88:40:0.2"
                }
                if voice_fx in fx_map:
                    fx_file = p / "audio" / f"fx_{clip['filename']}.wav"
                    subprocess.run(["ffmpeg", "-y", "-i", str(file_path), "-af", fx_map[voice_fx], str(fx_file)], check=True, stderr=subprocess.DEVNULL)
                    file_path = fx_file

            inputs.extend(["-i", str(file_path)])
            delay_ms = int(clip['start'] * 1000)
            label = f"[a{input_idx}]"
            vol = float(clip.get("volume", 1.0))
            fade_in = float(clip.get("fade_in", 0))
            fade_out = float(clip.get("fade_out", 0))
            dur = clip.get('duration', raw_dur)
            
            f = f"[{input_idx}:a]atrim=0:{raw_dur},asetpts=PTS-STARTPTS,adelay={delay_ms}|{delay_ms},volume={vol}{tempo_filter}"
            if fade_in > 0: f += f",afade=t=in:st=0:d={fade_in}"
            if fade_out > 0: f += f",afade=t=out:st={max(0, dur - fade_out)}:d={fade_out}"
            
            filter_complex.append(f"{f}{label}")
            bg_audio_labels.append(label)
            input_idx += 1

    if bg_audio_labels:
        filter_complex.append(f"{''.join(bg_audio_labels)}amix=inputs={len(bg_audio_labels)}:duration=longest,loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
    else:
        filter_complex.append("anullsrc=r=44100:cl=stereo[aout]")
        
    print("[3/4] Compiling video layers (with Blur support)...")
    max_visual_end = 0
    for clip in tracks.get("image", []) + tracks.get("video", []):
        max_visual_end = max(max_visual_end, clip['start'] + clip['duration'])
    
    target_duration = max(max_visual_end, voice_duration, 1.0)

    # Base Background Color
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
            in_stream = f"[{input_idx}:v]"
        else:
            inputs.extend(["-stream_loop", "-1", "-i", str(file_path)])
            in_stream = f"[{input_idx}:v]"

        # If blur is enabled, generate a blurred fill, then overlay the centered video
        if bg_blur > 0:
            # 1. Blurred background (scale up, crop to fill, blur)
            filter_complex.append(f"{in_stream}scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur={bg_blur}:5[bgblur{input_idx}]")
            # 2. Sharp foreground (scale down to fit, pad to center)
            filter_complex.append(f"{in_stream}scale={W}:{H}:force_original_aspect_ratio=decrease[fg{input_idx}]")
            # 3. Overlay
            if clip["type"] == "video":
                 filter_complex.append(f"[bgblur{input_idx}][fg{input_idx}]overlay=(W-w)/2:(H-h)/2:shortest=1[comp{input_idx}]")
            else:
                 filter_complex.append(f"[bgblur{input_idx}][fg{input_idx}]overlay=(W-w)/2:(H-h)/2[comp{input_idx}]")
        else:
            # Just fit without blur
            if clip["type"] == "video":
                filter_complex.append(f"{in_stream}scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color={_hex_to_ffmpeg(bg_color)}[comp{input_idx}]")
            else:
                filter_complex.append(f"{in_stream}scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color={_hex_to_ffmpeg(bg_color)}[comp{input_idx}]")

        # Trim and setpts to ensure perfect timing
        if clip["type"] == "video":
             filter_complex.append(f"[comp{input_idx}]trim=0:{duration},setpts=PTS-STARTPTS[v{input_idx}]")
        else:
             filter_complex.append(f"[comp{input_idx}]setpts=PTS-STARTPTS[v{input_idx}]")

        filter_complex.append(f"{current_v}[v{input_idx}]overlay=enable='between(t,{clip['start']},{clip['start']+duration})'[out{input_idx}]")
        current_v = f"[out{input_idx}]"
        input_idx += 1
        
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
    
    threads_flag = ["-threads", "0"] if os.name != 'posix' or 'com.termux' not in os.environ.get('PREFIX', '') else ["-threads", "2"]
    
    cmd = ["ffmpeg", "-y"] + inputs + ["-filter_complex", ";".join(filter_complex), "-map", "[vout]", "-map", "[aout]"] + threads_flag + [
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", crf, "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "320k", "-shortest", "-r", str(fps), "-movflags", "+faststart", str(output_path)
    ]
    
    audio.run(cmd)
    print(f"Render complete! Saved to {output_path}")
    return output_path

def _generate_ass(words, out_path, W, H, meta):
    txt_color = _hex_to_ass(meta.get("text_color", "#FFFFFF"))
    highlight_color = _hex_to_ass(meta.get("highlight_color", "#FFD700"))
    
    box_opacity = int((1 - float(meta.get("box_opacity", 0.5))) * 255)
    stroke_color = _hex_to_ass(meta.get("stroke_color", "#000000"), alpha=f"{box_opacity:02X}")
    
    font_size = int(meta.get("font_size", 120))
    font_family = meta.get("font", "DejaVuSans")
    style = meta.get("caption_style", "line")
    
    align_str = meta.get("text_align", "center")
    align_val = 2
    if align_str == 'left': align_val = 1
    elif align_str == 'right': align_val = 3
    
    bold_val = -1 if meta.get("bold", False) else 0
    italic_val = -1 if meta.get("italic", False) else 0

    cx = float(meta.get("caption_x", 50))
    cy = float(meta.get("caption_y", 80))
    pos_x = int((cx / 100.0) * W)
    pos_y = int((cy / 100.0) * H)
    pos_tag = f"\\an{align_val}\\pos({pos_x},{pos_y})"
    
    spacing = int(meta.get("letter_spacing", 0))
    angle = float(meta.get("rotation", 0))
    bg_box = meta.get("box_enabled", False)
    shadow = meta.get("shadow_enabled", True)
    stroke_thickness = int(meta.get("stroke_thickness", 4))
    
    border_style = 3 if bg_box else 1
    outline_w = stroke_thickness 
    shadow_w = 2 if shadow else 0
    
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_family},{font_size},{txt_color},{highlight_color},{stroke_color},&H80000000,{bold_val},{italic_val},0,0,100,100,{spacing},{angle},{border_style},{outline_w},{shadow_w},5,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    
    chunks, current_chunk = [], []
    for i, w in enumerate(words):
        current_chunk.append(w)
        if i < len(words) - 1:
            gap = words[i+1]["offset"] - (w["offset"] + w["duration"])
            if gap > 0.5 or len(current_chunk) >= 10:
                chunks.append(current_chunk); current_chunk = []
    if current_chunk: chunks.append(current_chunk)

    for chunk in chunks:
        if style == "word":
            start_s = _fmt_ass_time(chunk[0]["offset"])
            end_s = _fmt_ass_time(chunk[-1]["offset"] + chunk[-1]["duration"])
            text_parts = []
            for i, w in enumerate(chunk):
                dur = w["duration"]
                if i < len(chunk) - 1: dur += chunk[i+1]["offset"] - (w["offset"] + w["duration"])
                text_parts.append(f"{{\\k{int(dur * 100)}}}{w['text'].replace('{', '\\{').replace('}', '\\}')}")
            lines.append(f"Dialogue: 0,{start_s},{end_s},Default,,0,0,0,,{{{pos_tag}}}{' '.join(text_parts)}")
            
        elif style == "reveal":
            for i, w in enumerate(chunk):
                start_s = _fmt_ass_time(w["offset"])
                next_offset = chunk[i+1]["offset"] if i < len(chunk)-1 else chunk[-1]["offset"] + chunk[-1]["duration"]
                end_s = _fmt_ass_time(next_offset)
                text = " ".join([x["text"] for x in chunk[:i+1]]).replace("{", "\\{").replace("}", "\\}")
                lines.append(f"Dialogue: 0,{start_s},{end_s},Default,,0,0,0,,{{{pos_tag}}}{text}")
                
        elif style == "pop":
            for w in chunk:
                start_s = _fmt_ass_time(w["offset"])
                end_s = _fmt_ass_time(w["offset"] + w["duration"])
                text = w["text"].replace("{", "\\{").replace("}", "\\}")
                lines.append(f"Dialogue: 0,{start_s},{end_s},Default,,0,0,0,,{{{pos_tag}}}{text}")
                
        else:
            start_s = _fmt_ass_time(chunk[0]["offset"])
            end_s = _fmt_ass_time(chunk[-1]["offset"] + chunk[-1]["duration"])
            raw_text = " ".join([w["text"] for w in chunk]).replace("{", "\\{").replace("}", "\\}")
            wrapped_text = "\\N".join(textwrap.wrap(raw_text, width=40))
            lines.append(f"Dialogue: 0,{start_s},{end_s},Default,,0,0,0,,{{{pos_tag}}}{wrapped_text}")
            
    out_path.write_text("\n".join(lines))

def _fmt_ass_time(seconds):
    h, m, s = int(seconds // 3600), int((seconds % 3600) // 60), int(seconds % 60)
    cs = int((seconds - int(seconds)) * 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

if __name__ == "__main__":
    render_timeline(sys.argv[1])
