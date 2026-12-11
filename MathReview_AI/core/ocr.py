import base64
import io
import os
import subprocess
import tempfile
from pathlib import Path
from dotenv import load_dotenv
from PIL import Image, ImageOps

_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
_WIN_OCR_SCRIPT = Path(__file__).resolve().parent / "win_ocr.ps1"


def _local_windows_ocr(image_bytes):
    if os.name != "nt" or not _WIN_OCR_SCRIPT.exists():
        return None
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            rgb = img.convert("RGB")
            if rgb.width < 600 or rgb.height < 200:
                scale = max(2, 800 // max(1, rgb.width))
                rgb = rgb.resize((rgb.width * scale, rgb.height * scale))
            padded = ImageOps.expand(rgb, border=32, fill="white")
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_png = Path(tmpdir) / "ocr_input.png"
                padded.save(tmp_png, format="PNG")
                proc = subprocess.run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(_WIN_OCR_SCRIPT),
                        str(tmp_png),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=20,
                )
        if proc.returncode == 0:
            text = proc.stdout.strip()
            return text
    except Exception:
        return None
    return None


def read_handwritten_solution(image_bytes, mime_type="image/png", api_key=None):
    load_dotenv(_ENV_PATH, override=True)
    key = (api_key or os.getenv("OPENAI_API_KEY") or "").strip()
    if key:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=key)
            encoded = base64.b64encode(image_bytes).decode("utf-8")
            response = client.chat.completions.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": "Read the mathematical question or working in this image. Preserve equations and line breaks. Do not solve it. If uncertain, mark [unclear].",
                            },
                            {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{encoded}"}},
                        ],
                    }
                ],
                temperature=0,
            )
            return response.choices[0].message.content, "OCR extraction complete. Please confirm the text before solving."
        except Exception as exc:
            return None, f"OCR failed: {exc}"

    local_text = _local_windows_ocr(image_bytes)
    if local_text:
        return (
            local_text,
            "Extracted using local Windows OCR (no OPENAI_API_KEY configured). Please review any symbols before solving.",
        )
    if local_text == "":
        return (
            "",
            "Local Windows OCR did not detect clear text (handwritten notes usually need an OPENAI_API_KEY). You can type the question below or enter an API key above.",
        )
    return (
        "",
        "Image OCR requires an OPENAI_API_KEY in .env (or entered above). You can type the question manually below.",
    )
