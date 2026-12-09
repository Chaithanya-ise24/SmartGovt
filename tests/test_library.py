import io
import os
import secrets
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
from pypdf import PdfWriter

from auth_utils import load_user
from blueprints.admin import bp as admin_bp
from blueprints.ai import bp as ai_bp
from blueprints.auth import bp as auth_bp
from blueprints.library import bp as library_bp
from blueprints.dashboards import bp as dashboards_bp
from blueprints.overview import bp as overview_bp
from blueprints.oversight import bp as oversight_bp
from blueprints.student import bp as student_bp
from extensions import csrf
from migrations.add_library_metadata import migrate
from models import Resource, ResourceChunk, User, db
from PIL import Image


def _pdf_bytes():
    stream = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.write(stream)
    return stream.getvalue()


def _text_pdf_bytes(text):
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = "BT /F1 12 Tf 40 700 Td ({}) Tj ET".format(escaped).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n"
        + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(
            "{} 0 obj\n".format(number).encode("ascii")
            + body
            + b"\nendobj\n"
        )
    xref_offset = len(pdf)
    pdf.extend("xref\n0 {}\n".format(len(offsets)).encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend("{:010d} 00000 n \n".format(offset).encode("ascii"))
    pdf.extend(
        "trailer\n<< /Size {} /Root 1 0 R >>\nstartxref\n{}\n%%EOF\n".format(
            len(offsets), xref_offset
        ).encode("ascii")
    )
    return bytes(pdf)


def _png_bytes():
    stream = io.BytesIO()
    Image.new("RGB", (4, 4), "blue").save(stream, format="PNG")
    return stream.getvalue()


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.pdf_dir = os.path.join(self.temp_dir.name, "pdfs")
        self.cover_dir = os.path.join(self.temp_dir.name, "covers")
        os.makedirs(self.pdf_dir)
        os.makedirs(self.cover_dir)

        self.app = Flask(
            __name__,
            template_folder=os.path.join(os.path.dirname(__file__), "..", "templates"),
        )
        self.app.config.update(
            SECRET_KEY="library-test",
            SQLALCHEMY_DATABASE_URI="sqlite://",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            UPLOAD_FOLDER=self.pdf_dir,
            COVER_UPLOAD_FOLDER=self.cover_dir,
            MAX_CONTENT_LENGTH=25 * 1024 * 1024,
            WTF_CSRF_ENABLED=False,
            TESTING=True,
        )
        db.init_app(self.app)
        csrf.init_app(self.app)
        self.app.before_request(load_user)
        self.app.register_blueprint(auth_bp)
        self.app.register_blueprint(admin_bp)
        self.app.register_blueprint(ai_bp)
        self.app.register_blueprint(library_bp)
        self.app.register_blueprint(student_bp)
        self.app.register_blueprint(dashboards_bp)
        self.app.register_blueprint(overview_bp)
        self.app.register_blueprint(oversight_bp)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.client = self.app.test_client()
        self.student = self._user("student", "5")
        self.teacher = self._user("teacher")
        self.other_teacher = self._user("teacher")
        self.admin = self._user("admin")
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()
        self.temp_dir.cleanup()

    def _user(self, role, class_name=None):
        user = User(
            username="{}-{}".format(role, secrets.token_hex(4)),
            name=role.title(),
            role=role,
            class_name=class_name,
        )
        user.set_password("test-password")
        db.session.add(user)
        db.session.flush()
        return user

    def _login(self, user):
        with self.client.session_transaction() as session:
            session["user_id"] = user.id

    def _status(self, method, path, **kwargs):
        response = getattr(self.client, method)(path, **kwargs)
        status = response.status_code
        response.get_data()
        response.close()
        return status

    def _resource(self, title, grade="5", subject="Mathematics", chapter=None,
                  category="Notes", uploader=None):
        filename = "{}.pdf".format(secrets.token_hex(4))
        with open(os.path.join(self.pdf_dir, filename), "wb") as file:
            file.write(_pdf_bytes())
        resource = Resource(
            title=title,
            category=category,
            class_name=grade,
            subject=subject,
            chapter=chapter,
            file_path=filename,
            uploaded_by=(uploader or self.teacher).id,
        )
        db.session.add(resource)
        db.session.commit()
        return resource

    def test_student_search_filters_and_class_access(self):
        matching = self._resource("Practice Notes", chapter="Fractions")
        self._resource("Science Notes", subject="Science", chapter="Plants")
        self._resource("Science Worksheet", subject="Science", chapter="Leaves", category="Worksheet")
        self._resource("Other Class Notes", grade="6", chapter="Fractions")
        self._login(self.student)

        response = self.client.get("/library?q=Fractions")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Practice Notes", response.data)
        self.assertNotIn(b"Other Class Notes", response.data)
        response.close()

        response = self.client.get("/library?subject=Science&category=Notes")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Science Notes", response.data)
        self.assertNotIn(b"Science Worksheet", response.data)
        self.assertNotIn(b"Practice Notes", response.data)
        response.close()

        other_class_resource = self._resource("Class Six Notes", grade="6")
        self.assertEqual(
            self._status("get", "/library/view/{}".format(other_class_resource.id)),
            403,
        )
        self.assertEqual(
            self._status("get", "/library/download/{}".format(matching.id)),
            200,
        )

    def test_teacher_upload_view_download_and_edit(self):
        self._login(self.teacher)
        data = {
            "title": "Learning notes",
            "category": "Notes",
            "class_name": "5",
            "subject": "Science",
            "chapter": "Plants",
            "description": "A short resource description.",
            "pdf_file": (io.BytesIO(_pdf_bytes()), "lesson.pdf"),
            "cover_file": (io.BytesIO(_png_bytes()), "cover.png"),
        }
        with patch("blueprints.library.index_resource"):
            response = self.client.post(
                "/library/upload", data=data, content_type="multipart/form-data"
            )
        self.assertEqual(response.status_code, 302)
        resource = Resource.query.filter_by(title="Learning notes").one()
        self.assertEqual(resource.chapter, "Plants")
        self.assertEqual(resource.description, "A short resource description.")
        self.assertTrue(os.path.isfile(os.path.join(self.cover_dir, resource.cover_path)))

        self.assertEqual(self._status("get", "/library/view/{}".format(resource.id)), 200)
        self.assertEqual(self._status("get", "/library/file/{}".format(resource.id)), 200)
        self.assertEqual(self._status("get", "/library/download/{}".format(resource.id)), 200)
        self.assertEqual(self._status("get", "/library/cover/{}".format(resource.id)), 200)
        self.assertEqual(self._status("get", "/library/edit/{}".format(resource.id)), 200)

        with patch("blueprints.library.index_resource"):
            response = self.client.post(
                "/library/edit/{}".format(resource.id),
                data={
                    "title": "Updated notes",
                    "category": "Textbook",
                    "class_name": "6",
                    "subject": "English",
                    "chapter": "Reading",
                    "description": "Updated description",
                },
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(resource.title, "Updated notes")
        self.assertEqual(resource.class_name, "6")
        self.assertEqual(resource.chapter, "Reading")

    def test_teacher_cannot_manage_another_teachers_resource_student_cannot_upload(self):
        resource = self._resource("Owned by another teacher", uploader=self.other_teacher)
        self._login(self.teacher)
        self.assertEqual(
            self._status("get", "/library/edit/{}".format(resource.id)), 403
        )
        self.assertEqual(
            self._status("post", "/library/delete/{}".format(resource.id)), 403
        )
        self.assertEqual(
            self._status("post", "/library/reindex/{}".format(resource.id)), 403
        )

        self._login(self.student)
        self.assertEqual(self._status("post", "/library/upload"), 403)

    def test_textbook_upload_indexes_text_and_marks_empty_pdf_failed(self):
        self._login(self.teacher)
        data = {
            "title": "Science textbook",
            "category": "Textbook",
            "class_name": "5",
            "subject": "Science",
            "chapter": "Plants",
            "description": "Class five science",
            "pdf_file": (io.BytesIO(_pdf_bytes()), "science.pdf"),
        }
        data["pdf_file"] = (
            io.BytesIO(_text_pdf_bytes(
                "Green plants use sunlight, water and carbon dioxide "
                "to make food by photosynthesis. " * 8
            )),
            "science.pdf",
        )
        response = self.client.post(
            "/library/upload",
            data=data,
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        science = Resource.query.filter_by(title="Science textbook").one()
        self.assertEqual(science.index_status, "indexed")
        science_chunks = ResourceChunk.query.filter_by(resource_id=science.id).count()
        self.assertGreater(science_chunks, 0)
        self.assertGreater(
            ResourceChunk.query.filter_by(
                resource_id=science.id,
                page=1,
                class_name="5",
                subject="Science",
            ).count(),
            0
        )
        from services.rag import index_resource
        self.assertEqual(index_resource(science.id), science_chunks)
        self.assertEqual(
            ResourceChunk.query.filter_by(resource_id=science.id).count(),
            science_chunks
        )
        documents = self.client.get("/library/documents")
        self.assertIn(b"Indexed", documents.data)
        self.assertIn(b"Re-index PDF", documents.data)
        documents.close()
        self.assertEqual(
            self.client.post("/library/reindex/{}".format(science.id)).status_code,
            302
        )

        data.update({
            "title": "Mathematics textbook",
            "subject": "Mathematics",
            "chapter": "Fractions",
            "pdf_file": (
                io.BytesIO(_text_pdf_bytes(
                    "A fraction represents part of a whole. "
                    "The numerator counts equal parts. " * 8
                )),
                "mathematics.pdf",
            ),
        })
        response = self.client.post(
            "/library/upload",
            data=data,
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        mathematics = Resource.query.filter_by(title="Mathematics textbook").one()
        self.assertEqual(mathematics.index_status, "indexed")
        from services.rag import retrieve_resource_chunks
        math_context = retrieve_resource_chunks(
            mathematics.id, "5", "Mathematics", "Fractions", "What is a fraction?"
        )
        self.assertTrue(math_context)
        self.assertIn("fraction represents part of a whole", math_context[0]["text"].lower())
        self.assertEqual(
            retrieve_resource_chunks(
                mathematics.id, "5", "Science", "Fractions", "fraction"
            ),
            []
        )

        data.update({
            "title": "Scanned mathematics textbook",
            "subject": "Mathematics",
            "chapter": "Fractions",
            "pdf_file": (io.BytesIO(_pdf_bytes()), "math.pdf"),
        })
        response = self.client.post(
            "/library/upload",
            data=data,
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        math = Resource.query.filter_by(title="Scanned mathematics textbook").one()
        self.assertEqual(math.index_status, "failed")
        self.assertIn("No readable text", math.index_error)
        self.assertEqual(ResourceChunk.query.filter_by(resource_id=math.id).count(), 0)

    def test_upload_rejects_malformed_or_missing_pdf(self):
        self._login(self.teacher)
        base = {
            "title": "Invalid PDF",
            "category": "Textbook",
            "class_name": "5",
            "subject": "Science",
            "chapter": "Plants",
        }
        malformed = dict(base)
        malformed["pdf_file"] = (io.BytesIO(b"%PDF-not a valid document"), "broken.pdf")
        response = self.client.post(
            "/library/upload",
            data=malformed,
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(Resource.query.filter_by(title="Invalid PDF").first())

        response = self.client.post(
            "/library/upload",
            data=base,
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(Resource.query.filter_by(title="Invalid PDF").first())

        missing_subject = dict(base)
        missing_subject["subject"] = ""
        missing_subject["pdf_file"] = (
            io.BytesIO(_text_pdf_bytes("A valid textbook would have readable text.")),
            "textbook.pdf",
        )
        response = self.client.post(
            "/library/upload",
            data=missing_subject,
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(Resource.query.filter_by(title="Invalid PDF").first())

    def test_staff_can_filter_by_class_subject_and_resource_type(self):
        self._resource("Class Five Notes", grade="5", subject="English", category="Notes")
        self._resource(
            "Class Six Worksheet", grade="6", subject="Science",
            chapter="Materials", category="Worksheet"
        )
        self._resource("Class Six Notes", grade="6", subject="Science", category="Notes")
        self._login(self.teacher)

        response = self.client.get(
            "/library/documents?class_name=6&subject=Science&category=Worksheet"
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Class Six Worksheet", response.data)
        self.assertNotIn(b"Class Five Notes", response.data)
        self.assertNotIn(b"Class Six Notes", response.data)
        response.close()

    def test_admin_can_manage_any_resource(self):
        resource = self._resource("Teacher resource")
        self._login(self.admin)
        response = self.client.post(
            "/library/edit/{}".format(resource.id),
            data={
                "title": "Admin edit",
                "category": "Notes",
                "class_name": "7",
                "subject": "",
                "chapter": "",
                "description": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(resource.title, "Admin edit")
        self.assertEqual(self._status("post", "/library/delete/{}".format(resource.id)), 302)
        self.assertIsNone(db.session.get(Resource, resource.id))


class LibraryMigrationTests(unittest.TestCase):
    def test_migration_backs_up_adds_columns_and_preserves_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            database = os.path.join(directory, "school.db")
            connection = sqlite3.connect(database)
            try:
                connection.execute(
                    "CREATE TABLE resource (id INTEGER PRIMARY KEY, title TEXT NOT NULL)"
                )
                connection.execute(
                    "CREATE TABLE resource_chunk "
                    "(id INTEGER PRIMARY KEY, resource_id INTEGER NOT NULL)"
                )
                connection.execute(
                    "INSERT INTO resource (id, title) VALUES (1, 'Existing resource')"
                )
                connection.execute(
                    "INSERT INTO resource_chunk (id, resource_id) VALUES (1, 1)"
                )
                connection.commit()
            finally:
                connection.close()

            backup = migrate(database)
            self.assertTrue(backup.is_file())
            self.assertFalse(os.path.exists(str(backup) + "-wal"))
            self.assertFalse(os.path.exists(str(backup) + "-shm"))
            second_backup = migrate(database)
            self.assertTrue(second_backup.is_file())
            connection = sqlite3.connect(database)
            try:
                columns = {
                    row[1] for row in connection.execute("PRAGMA table_info(resource)")
                }
                self.assertTrue({
                    "description", "chapter", "cover_path",
                    "index_status", "index_error", "indexed_at"
                }.issubset(columns))
                self.assertEqual(
                    connection.execute("SELECT id, title FROM resource").fetchall(),
                    [(1, "Existing resource")],
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT index_status, indexed_at FROM resource WHERE id=1"
                    ).fetchone()[0],
                    "indexed",
                )
            finally:
                connection.close()
            connection = sqlite3.connect(backup)
            try:
                self.assertEqual(
                    connection.execute("SELECT id, title FROM resource").fetchall(),
                    [(1, "Existing resource")],
                )
            finally:
                connection.close()


if __name__ == "__main__":
    unittest.main()