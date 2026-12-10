import sys, json, subprocess
from pathlib import Path
from . import settings, audio

def render_timeline(project_name):
    p = settings.ensure_project(project_name)
    state_path = p / "project_state.json"
    
    if not state_path.exists():
        print("Error: No project state found.")
        return
        
    state = json.loads(state_path.read_text())
    timeline = state.get("timeline", {"video": [], "image": [], "audio": []})
    settings_data = state.get("settings", {})
    
    bg_color = settings_data.get("bg_color", "#101010")
    text_overlay = settings_data.get("text", "")
    
    resolution = settings_data.get("resolution", "4k")
    res_map = {"1080p": (1920, 1080), "4k": (3840, 2160), "8k": (7680, 4320)}
    W, H = res_map.get(resolution, (3840, 2160))
    
    inputs = []
    filter_complex = []
    
    # 1. Base Background
    c = bg_color.lstrip('#')
    color_str = f"0x{c}"
    inputs.extend(["-f", "lavfi", "-i", f"color=c={color_str}:s={W}x{H}:d=60"])
    filter_complex.append(f"[0:v]null[bg]")

    current_v = "[bg]"
    input_idx = 1
    
    # 2. Overlay Clips (Image and Video)
    all_visual_clips = timeline.get("image", []) + timeline.get("video", [])
    all_visual_clips.sort(key=lambda x: x['start']) # Sort by time
    
    for clip in all_visual_clips:
        file_path = settings.ROOT / "assets" / clip["filename"]
        duration = clip["duration"]
        
        if clip["type"] == "image":
            inputs.extend(["-loop", "1", "-t", str(duration), "-i", str(file_path)])
            filter_complex.append(f"[{input_idx}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black@0,setsar=1[v{input_idx}]")
        else:
            inputs.extend(["-i", str(file_path)])
            filter_complex.append(f"[{input_idx}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black@0,setsar=1,trim=0:{duration},setpts=PTS-STARTPTS[v{input_idx}]")
            
        # Enable this overlay only during its start/end time
        filter_complex.append(f"{current_v}[v{input_idx}]overlay=enable='between(t,{clip['start']},{clip['start']+duration})'[out{input_idx}]")
        current_v = f"[out{input_idx}]"
        input_idx += 1

    # 3. Text Overlay
    if text_overlay:
        text_escaped = text_overlay.replace("'", "").replace(":", "\\:").replace(",", "\\,")
        font_size = int(H * 0.06)
        filter_complex.append(f"{current_v}drawtext=text='{text_escaped}':fontcolor=white:fontsize={font_size}:x=(w-text_w)/2:y=h-{int(H*0.15)}:box=1:boxcolor=black@0.5:boxborderw=20[vout]")
    else:
        filter_complex.append(f"{current_v}null[vout]")

    # 4. Audio Track
    audio_inputs = []
    audio_clips = timeline.get("audio", [])
    audio_clips.sort(key=lambda x: x['start'])
    
    for clip in audio_clips:
        file_path = settings.ROOT / "assets" / clip["filename"]
        inputs.extend(["-i", str(file_path)])
        delay_ms = int(clip['start'] * 1000)
        filter_complex.append(f"[{input_idx}:a]atrim=0:{clip['duration']},asetpts=PTS-STARTPTS,adelay={delay_ms}|{delay_ms}[a{input_idx}]")
        audio_inputs.append(f"[a{input_idx}]")
        input_idx += 1
        
    if audio_inputs:
        filter_complex.append(f"{''.join(audio_inputs)}amix=inputs={len(audio_inputs)}:duration=longest[aout]")
        map_audio = ["-map", "[aout]"]
    else:
        map_audio = ["-an"]

    output_path = p / "output" / f"{project_name}.mp4"
    
    # Compile Command
    cmd = ["ffmpeg", "-y"] + inputs + ["-filter_complex", ";".join(filter_complex), "-map", "[vout]"] + map_audio + [
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest", str(output_path)
    ]
    
    print(f"Rendering timeline to {output_path}...")
    audio.run(cmd)
    print("Render complete! Check the output folder.")

if __name__ == "__main__":
    render_timeline(sys.argv[1])
