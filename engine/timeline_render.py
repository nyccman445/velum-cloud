import sys, json, subprocess
from pathlib import Path
from . import settings, audio

def render_timeline(project_name):
    p = settings.ensure_project(project_name)
    job = json.loads((p / "job.json").read_text())
    timeline = job.get("timeline", {"video": [], "audio": []})
    
    if not timeline["video"]:
        print("Error: No video or images in timeline.")
        return
        
    inputs = []
    filter_complex = []
    
    # 1. Process Video/Images
    # For a simple stitcher, we assume each image lasts 5 seconds
    for i, clip in enumerate(timeline["video"]):
        file_path = settings.ROOT / "assets" / clip["filename"]
        inputs.extend(["-loop", "1", "-t", "5", "-i", str(file_path)])
        filter_complex.append(f"[{i}:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1[v{i}]")
    
    # 2. Concat Video
    concat_inputs = "".join([f"[v{i}]" for i in range(len(timeline["video"]))])
    filter_complex.append(f"{concat_inputs}concat=n={len(timeline['video'])}:v=1:a=0[vout]")
    
    # 3. Process Audio (Simple mix of all audio clips)
    audio_inputs = []
    start_index = len(timeline["video"])
    for i, clip in enumerate(timeline["audio"]):
        file_path = settings.ROOT / "assets" / clip["filename"]
        inputs.extend(["-i", str(file_path)])
        audio_inputs.append(f"[{start_index + i}:a]")
    
    if audio_inputs:
        filter_complex.append(f"{''.join(audio_inputs)}amix=inputs={len(audio_inputs)}:duration=longest[aout]")
        map_audio = "-map", "[aout]"
    else:
        map_audio = "-an"
        
    # 4. Add Text Overlay (if script provided)
    script_text = job.get("script", "")
    if script_text:
        # Escape text for ffmpeg
        text_escaped = script_text.replace("'", "").replace(":", "\\:").replace(",", "\\,")
        filter_complex.append(f"[vout]drawtext=text='{text_escaped}':fontcolor=white:fontsize=72:x=(w-text_w)/2:y=h-200:box=1:boxcolor=black@0.5[vtext]")
        map_video = "-map", "[vtext]"
    else:
        map_video = "-map", "[vout]"
        
    output_path = p / "output" / f"{project_name}.mp4"
    
    cmd = ["ffmpeg", "-y"] + inputs + ["-filter_complex", ";".join(filter_complex)] + list(map_video) + list(map_audio) + [
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest", str(output_path)
    ]
    
    print(f"Rendering timeline to {output_path}...")
    audio.run(cmd)
    print("Render complete!")

if __name__ == "__main__":
    render_timeline(sys.argv[1])
