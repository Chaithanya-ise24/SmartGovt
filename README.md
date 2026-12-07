# SmartGovt

## Library metadata migration

Before deploying the Library metadata and PDF indexing status fields, run this
from the project root:

```powershell
.\.venv\Scripts\python.exe migrations\add_library_metadata.py
```

The migration creates a timestamped SQLite backup beside `school.db`, verifies
the backup, adds only missing columns to the existing `resource` table, marks
resources with existing chunks as indexed, and checks that the database remains
consistent. Keep the backup until the application and existing records have
been verified.

Run the app and test suite from PowerShell:

```powershell
.\.venv\Scripts\python.exe app.py
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

Live Gemini flashcards and quizzes require `GEMINI_API_KEY` and
`AI_DEMO_MODE=false` in `.env`. Demo mode does not return fabricated textbook
flashcards or quiz results.