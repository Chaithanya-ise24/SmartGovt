from io import BytesIO

from PIL import Image, ImageDraw

from app import app
from services import ai_service

CONTEXT = (
    "[Page 1]\nPlants make their own food using sunlight, water and carbon dioxide. "
    "This process is called photosynthesis and it releases oxygen into the air for animals to breathe."
)

with app.app_context():
    cfg = app.config
    print("Provider  :", cfg.get("LLM_PROVIDER"))
    print("Demo mode :", cfg.get("AI_DEMO_MODE"), "(must be False to test live AI)")
    if cfg.get("LLM_PROVIDER") == "groq":
        print("Groq key  :", bool((cfg.get("GROQ_API_KEY") or "").strip()))
        print("Models    :", cfg.get("GROQ_MODEL"), "|", cfg.get("GROQ_VISION_MODEL"))
    else:
        print("Gemini key:", bool((cfg.get("GEMINI_API_KEY") or "").strip()))
        print("Models    :", cfg.get("GEMINI_MODEL"), "|", cfg.get("GEMINI_FALLBACK_MODEL"))
    print()

    img = Image.new("RGB", (400, 120), "white")
    ImageDraw.Draw(img).text((20, 50), "Plants make food using sunlight", fill="black")
    buf = BytesIO()
    img.save(buf, "PNG")
    png = buf.getvalue()

    tests = [
        ("chat English", lambda: ai_service.chat_reply([], "What is photosynthesis?", "en")),
        ("chat Kannada", lambda: ai_service.chat_reply([], "ದ್ಯುತಿಸಂಶ್ಲೇಷಣೆ ಎಂದರೇನು?", "kn")),
        ("quiz Kannada", lambda: ai_service.generate_quiz("5", "Science", "Plants", "kn", CONTEXT, n_questions=2)),
        ("flashcards  ", lambda: ai_service.generate_flashcards("5", "Science", "Plants", "en", CONTEXT)),
        ("snap image  ", lambda: ai_service.explain_image(png, "image/png", "en")),
    ]
    for name, fn in tests:
        try:
            out = fn()
            if isinstance(out, list):
                first = out[0]
                sample = first.get("question", "")
            elif isinstance(out, dict):
                sample = (out.get("summary") or [""])[0]
            else:
                sample = str(out)
            print("%s: OK -> %s" % (name, sample[:100]))
        except Exception as e:
            print("%s: FAILED -> %s" % (name, e))
            if e.__cause__:
                print("    real cause:", repr(e.__cause__))