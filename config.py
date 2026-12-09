import os
from dotenv import load_dotenv

basedir = os.path.abspath(os.path.dirname(__file__))
load_dotenv(dotenv_path=os.path.join(basedir, ".env"))


def _flag(name, default="false"):
    return os.getenv(name, default).strip().casefold() in {"1", "true", "yes", "on"}


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "change-me")
    SQLALCHEMY_DATABASE_URI = "sqlite:///" + os.path.join(basedir, "school.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    UPLOAD_FOLDER = os.path.join(basedir, "uploads", "pdfs")
    COVER_UPLOAD_FOLDER = os.path.join(basedir, "uploads", "covers")
    MAX_CONTENT_LENGTH = 25 * 1024 * 1024  # 25 MB uploads

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    # AI provider: "groq" or "gemini"
    LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
    AI_DEMO_MODE = _flag("AI_DEMO_MODE", "false")

    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-2.5-flash-lite")

    GROQ_API_KEY = os.getenv("GROQ_API_KEY")
    GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
    GROQ_VISION_MODEL = os.getenv("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct")

    ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "headmaster")
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "ChangeMe123!")

    DEFAULT_PIN = "1234"
    MAX_FAILED_LOGINS = 5
    LOCKOUT_MINUTES = 5