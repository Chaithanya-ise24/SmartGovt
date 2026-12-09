"""Checks whether a PDF has readable text before you upload it as a textbook.
Usage (project folder, venv on):  python check_pdf.py path\\to\\book.pdf
"""
import sys

from pypdf import PdfReader


def readable(text):
    if not text:
        return False
    good = sum(1 for ch in text if ch.isalpha() or ch.isdigit() or "\u0C80" <= ch <= "\u0CFF")
    return good >= 20 and good / max(1, len(text)) >= 0.30


if len(sys.argv) != 2:
    sys.exit("Usage: python check_pdf.py path\\to\\book.pdf")

reader = PdfReader(sys.argv[1])
total = len(reader.pages)
ok = 0
sample = ""
for number, page in enumerate(reader.pages, 1):
    try:
        text = page.extract_text() or ""
    except Exception:
        text = ""
    if readable(text):
        ok += 1
        if not sample:
            sample = "page %d: %s" % (number, " ".join(text.split())[:160])

share = round(ok / total * 100) if total else 0
print("Pages: %d | readable pages: %d (%d%%)" % (total, ok, share))
print("Sample ->", sample or "nothing readable")
if share >= 70:
    print("RESULT: GOOD. Upload it, then check that the sample text is real Kannada or English words.")
elif share >= 30:
    print("RESULT: PARTLY readable. Quizzes may only use some pages.")
else:
    print("RESULT: NOT READABLE (scanned or old-font PDF). Use a text-based PDF instead.")