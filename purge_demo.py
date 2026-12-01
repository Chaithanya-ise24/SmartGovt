import shutil
from datetime import datetime

from app import app
from models import db, User, QuizResult, DoubtLog, ChatMessage, ActiveQuiz

NAMES = {"5": ["Asha", "Ravi", "Meena"], "6": ["Kiran", "Divya", "Arjun"],
         "7": ["Sneha", "Manoj", "Latha"]}
SEED = {(f"{g}-{r}", n) for g, names in NAMES.items() for r, n in enumerate(names, 1)}


def wipe_user_data(uids):
    for model in (QuizResult, DoubtLog, ChatMessage, ActiveQuiz):
        model.query.filter(model.student_id.in_(uids)).delete(synchronize_session=False)


with app.app_context():
    shutil.copy("school.db", f"school_backup_{datetime.now():%Y%m%d_%H%M%S}.db")
    print("Backup saved.")

    seeded = [u for u in User.query.filter_by(role="student").all()
              if (u.username, u.name) in SEED]
    print("Seeded demo students found:", [f"{u.name} ({u.username})" for u in seeded])
    if seeded and input("Delete them and their data? (yes/no): ").strip().lower() == "yes":
        ids = [u.id for u in seeded]
        wipe_user_data(ids)
        for u in seeded:
            db.session.delete(u)
        db.session.commit()
        print("Seeded students deleted.")

    n = QuizResult.query.filter_by(chapter="Demo chapter").delete()
    db.session.commit()
    print(f"Removed {n} leftover 'Demo chapter' results.")

    if input("Also reset ALL quiz results, doubts and stars for a clean start? (yes/no): ").strip().lower() == "yes":
        for model in (QuizResult, DoubtLog, ChatMessage, ActiveQuiz):
            model.query.delete()
        User.query.filter_by(role="student").update({"total_stars": 0})
        db.session.commit()
        print("All activity reset. Real students and documents are kept.")