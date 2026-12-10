import json, os
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(os.environ.get("VELUM_ROOT", "/storage/emulated/0/velum"))
SETTINGS = ROOT / "settings.json"

DEFAULTS = {
    "github_repo": "", "github_pat": "", "gemini_api_key": "", "gemini_model": "gemini-2.0-flash",
    "youtube_client_secrets": "credentials/client_secrets.json", "youtube_token": "credentials/token.json",
    "default_voice": "en-US-AriaNeural", "default_music": "assets/music/bg.mp3",
    "default_font": "assets/fonts/DejaVuSans-Bold.ttf", "default_privacy": "private"
}

def cfg():
    data = dict(DEFAULTS)
    if SETTINGS.exists():
        try:
            data.update(json.loads(SETTINGS.read_text()))
        except json.JSONDecodeError as e:
            # P1-7 FIX: Don't silently reset, back up and warn
            backup = SETTINGS.with_suffix(".corrupt")
            import shutil
            shutil.copy(SETTINGS, backup)
            print(f"[velum] WARNING: settings.json is corrupt ({e}). Backed up to {backup.name}. Using defaults.")
    for key in list(DEFAULTS.keys()):
        env = "VELUM_" + key.upper()
        if os.environ.get(env):
            data[key] = os.environ[env]
    return data

def get_logger():
    # P1-10 FIX: Rotating logger
    logger = logging.getLogger("velum")
    if not logger.handlers:
        handler = RotatingFileHandler(ROOT / "velum.log", maxBytes=1024*1024, backupCount=2)
        handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger

def project_dir(name): return ROOT / "jobs" / name
def ensure_project(name):
    p = project_dir(name)
    (p / "frames").mkdir(parents=True, exist_ok=True)
    (p / "audio").mkdir(parents=True, exist_ok=True)
    (p / "output").mkdir(parents=True, exist_ok=True)
    return p
