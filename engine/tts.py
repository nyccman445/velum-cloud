import asyncio
from pathlib import Path
import edge_tts
from . import settings

async def _run(text, voice, rate, volume, pitch):
    communicate = edge_tts.Communicate(text, voice, rate=rate, volume=volume, pitch=pitch)
    audio, words = bytearray(), []
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio": audio.extend(chunk["data"])
        elif chunk.get("type") == "WordBoundary":
            words.append({"offset": chunk["offset"] / 10_000_000, "duration": chunk["duration"] / 10_000_000, "text": chunk["text"]})
    return bytes(audio), words

def synthesize(text, out_path, voice=None, rate="+0%", volume="+0%", pitch="+0Hz", timeout=15):
    voice = voice or settings.cfg()["default_voice"]
    out_path = Path(out_path)
    
    # P1-9 FIX: Proportional timeout based on text length (min 15s, +0.1s per char)
    calc_timeout = max(timeout, int(len(text) * 0.1))
    
    try:
        audio_bytes, words = asyncio.run(asyncio.wait_for(_run(text, voice, rate, volume, pitch), timeout=calc_timeout))
    except asyncio.TimeoutError:
        raise RuntimeError(f"TTS timed out after {calc_timeout}s")
        
    if not audio_bytes or len(audio_bytes) < 2048: raise RuntimeError("TTS returned empty audio")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(audio_bytes)
    return words
