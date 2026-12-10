import requests
from . import settings

def generate_script(prompt, model=None):
    c = settings.cfg()
    key = c.get("gemini_api_key", "").strip()
    if not key: raise RuntimeError("gemini_api_key must be set in settings.json")
    
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model or c.get('gemini_model', 'gemini-2.0-flash')}:generateContent"
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    
    r = requests.post(url, headers={"Content-Type": "application/json", "x-goog-api-key": key}, json=payload, timeout=15)
    
    # P0-5 FIX: Parse the actual API error instead of throwing a KeyError
    if r.status_code != 200:
        try:
            err = r.json().get("error", {}).get("message", r.text)
        except:
            err = r.text
        raise RuntimeError(f"Gemini API Error ({r.status_code}): {err}")
        
    try:
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError):
        raise RuntimeError(f"Unexpected Gemini API response format: {r.text}")
