import os, json
from pathlib import Path
from dotenv import load_dotenv

_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(_ENV_PATH)

def _client():
    load_dotenv(_ENV_PATH, override=True)
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        return None
    try:
        from openai import OpenAI
        return OpenAI(api_key=key)
    except Exception:
        return None

def ask_text(system_prompt, user_prompt):
    client = _client()
    if not client:
        return None
    try:
        response = client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL","gpt-4o-mini"),
            messages=[{"role":"system","content":system_prompt},{"role":"user","content":user_prompt}],
            temperature=0.2)
        return response.choices[0].message.content
    except Exception:
        return None

def ask_json(system_prompt, user_prompt):
    text = ask_text(system_prompt + "\nReturn valid JSON only.", user_prompt)
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        return None
