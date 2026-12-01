from app import app
from services import ai_service

with app.app_context():
    key = (app.config.get("GEMINI_API_KEY") or "").strip()
    print("Key set      :", bool(key), f"(starts with {key[:4]}...)" if key else "")
    print("Model        :", app.config.get("GEMINI_MODEL"))
    print("Fallback     :", app.config.get("GEMINI_FALLBACK_MODEL"))
    print("Demo mode    :", app.config.get("AI_DEMO_MODE"))
    print()

    tests = [
        ("chat (English)", lambda: ai_service.chat_reply([], "What is photosynthesis?", "en")),
        ("chat (Kannada)", lambda: ai_service.chat_reply([], "ದ್ಯುತಿಸಂಶ್ಲೇಷಣೆ ಎಂದರೇನು?", "kn")),
        ("quiz (Kannada)", lambda: ai_service.generate_quiz("5", "Science", "Plants", "kn")),
    ]
    for name, fn in tests:
        try:
            out = fn()
            sample = out[0]["question"] if isinstance(out, list) else str(out)
            print(f"{name}: OK -> {sample[:110]}")
        except Exception as e:
            print(f"{name}: FAILED -> {e!r}")
            if e.__cause__:
                print("    real cause:", repr(e.__cause__))