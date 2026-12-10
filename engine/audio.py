import json, subprocess
from pathlib import Path
from . import settings

def run(cmd):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode != 0:
        settings.get_logger().error(f"ffmpeg failed: {' '.join(cmd)}\n{p.stderr[-2000:]}")
        raise RuntimeError("ffmpeg failed: " + " ".join(cmd) + "\n" + p.stderr[-2000:])
    return p

def probe_duration(path):
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode != 0: raise RuntimeError(f"ffprobe failed: {p.stderr}")
    try: return float(json.loads(p.stdout)["format"]["duration"])
    except Exception as e: raise RuntimeError(f"Could not parse duration: {e}")

def concat_audio(paths, out_path):
    list_file = Path(out_path).parent / "audio_concat.txt"
    list_file.write_text("\n".join("file '" + Path(p).name + "'" for p in paths) + "\n")
    out_wav = Path(out_path).with_suffix(".wav")
    # FIX: Moved map_metadata and fflags to the output section (after input)
    run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file), 
        "-c:a", "pcm_s16le", "-map_metadata", "-1", "-fflags", "+bitexact", str(out_wav)
    ])
    return out_wav

def mix_audio(voice, out_path, music=None, bg_volume=0.18, duck=True):
    if music and Path(music).exists():
        fc = f"[0:a]loudnorm=I=-16:TP=-1.5:LRA=11[vo];[1:a]volume={bg_volume}[bg];[bg][vo]sidechaincompress=threshold=0.05:ratio=8:attack=20:release=400[duck];[vo][duck]amix=inputs=2:duration=first:normalize=0[aout]" if duck else f"[0:a]loudnorm=I=-16:TP=-1.5:LRA=11[vo];[1:a]volume={bg_volume}[bg];[vo][bg]amix=inputs=2:duration=first:normalize=0[aout]"
        run([
            "ffmpeg", "-y", "-i", str(voice), "-i", str(music), 
            "-filter_complex", fc, "-map", "[aout]", "-c:a", "aac", "-b:a", "192k", 
            "-map_metadata", "-1", "-fflags", "+bitexact", str(out_path)
        ])
    else:
        run([
            "ffmpeg", "-y", "-i", str(voice), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", 
            "-c:a", "aac", "-b:a", "192k", "-map_metadata", "-1", "-fflags", "+bitexact", str(out_path)
        ])

def generate_srt(captions_json_path, out_srt_path):
    captions = json.loads(captions_json_path.read_text())
    def fmt(t):
        h, m, s = int(t // 3600), int((t % 3600) // 60), int(t % 60)
        ms = int((t - int(t)) * 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    
    lines = []
    for i, c in enumerate(captions):
        lines.append(str(i+1))
        lines.append(f"{fmt(c['start'])} --> {fmt(c['end'])}")
        lines.append(c['text'])
        lines.append("")
    out_srt_path.write_text("\n".join(lines))
