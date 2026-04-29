import json
import os
import shutil
import sqlite3
from datetime import date, datetime
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


BASE_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "public"
DATA_DIR = BASE_DIR / "data"
BACKUP_DIR = BASE_DIR / "backups"
EXPORT_DIR = BASE_DIR / "exports"
DB_PATH = DATA_DIR / "parish.db"
PORT = int(os.getenv("PORT", "8787"))
HOST = os.getenv("HOST", "0.0.0.0" if "PORT" in os.environ else "127.0.0.1")
ADMIN_PIN = os.getenv("ADMIN_PIN", "1234")


def ensure_dirs() -> None:
    for path in (DATA_DIR, BACKUP_DIR, EXPORT_DIR):
        path.mkdir(parents=True, exist_ok=True)


def db_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    ensure_dirs()
    with db_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                author TEXT NOT NULL,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                details TEXT NOT NULL DEFAULT '',
                event_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'planned',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS prayer_intentions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                contact TEXT NOT NULL,
                intention TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS visit_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                contact TEXT NOT NULL,
                preferred_date TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            """
        )


def seed_initial_data() -> None:
    with db_connection() as conn:
        has_messages = conn.execute("SELECT COUNT(*) AS count FROM messages").fetchone()["count"]
        has_events = conn.execute("SELECT COUNT(*) AS count FROM events").fetchone()["count"]

        if not has_messages:
            now = datetime.now().isoformat(timespec="seconds")
            conn.executemany(
                "INSERT INTO messages(author, text, created_at) VALUES (?, ?, ?)",
                [
                    ("Настоятель", "Ласкаво просимо до спільної кімнати молитви.", now),
                    ("Парафія", "Початок спільної молитви сьогодні о 19:00.", now),
                ],
            )

        if not has_events:
            today = date.today()
            now = datetime.now().isoformat(timespec="seconds")
            conn.executemany(
                "INSERT INTO events(title, details, event_date, status, created_at) VALUES (?, ?, ?, ?, ?)",
                [
                    ("Вечірня молитва", "Спільна молитва в онлайн-кімнаті.", today.isoformat(), "planned", now),
                    ("Допомога парафіянам", "Відвідини та доставка просфор.", today.isoformat(), "in_progress", now),
                ],
            )


def json_bytes(payload: dict | list) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def parse_json_body(handler: "ParishHandler") -> dict:
    length = int(handler.headers.get("Content-Length", "0"))
    raw = handler.rfile.read(length) if length else b"{}"
    return json.loads(raw.decode("utf-8") or "{}")


def admin_authorized(handler: "ParishHandler") -> bool:
    return handler.headers.get("X-Admin-Pin") == ADMIN_PIN


class ParishHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PUBLIC_DIR), **kwargs)

    def _send_json(self, payload: dict | list, status: int = HTTPStatus.OK) -> None:
        data = json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_no_content(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()

    def _not_found(self) -> None:
        self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def _bad_request(self, message: str) -> None:
        self._send_json({"error": message}, HTTPStatus.BAD_REQUEST)

    def _forbidden(self) -> None:
        self._send_json({"error": "Invalid admin PIN"}, HTTPStatus.FORBIDDEN)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path

        if route == "/api/today":
            today = date.today()
            self._send_json(
                {
                    "date": today.isoformat(),
                    "display": today.strftime("%d.%m.%Y"),
                    "liturgyDate": today.strftime("%Y%m%d"),
                }
            )
            return

        if route == "/api/chat":
            with db_connection() as conn:
                rows = conn.execute(
                    """
                    SELECT id, author, text, created_at
                    FROM messages
                    ORDER BY id DESC
                    LIMIT 30
                    """
                ).fetchall()
            messages = [dict(row) for row in reversed(rows)]
            self._send_json(messages)
            return

        if route == "/api/events":
            query = parse_qs(parsed.query)
            filters = []
            params: list[str] = []
            status = query.get("status", ["all"])[0]
            if status != "all":
                filters.append("status = ?")
                params.append(status)
            sql = "SELECT id, title, details, event_date, status, created_at FROM events"
            if filters:
                sql += " WHERE " + " AND ".join(filters)
            sql += " ORDER BY event_date ASC, id DESC"
            with db_connection() as conn:
                rows = conn.execute(sql, params).fetchall()
            self._send_json([dict(row) for row in rows])
            return

        if route == "/api/admin/requests":
            if not admin_authorized(self):
                self._forbidden()
                return
            with db_connection() as conn:
                intentions = [
                    dict(row)
                    for row in conn.execute("SELECT * FROM prayer_intentions ORDER BY id DESC").fetchall()
                ]
                visits = [
                    dict(row)
                    for row in conn.execute("SELECT * FROM visit_requests ORDER BY id DESC").fetchall()
                ]
            self._send_json({"intentions": intentions, "visits": visits})
            return

        return super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path

        if route == "/api/chat":
            body = parse_json_body(self)
            author = (body.get("author") or "").strip()
            text = (body.get("text") or "").strip()
            if not author or not text:
                self._bad_request("Author and text are required")
                return
            created_at = datetime.now().isoformat(timespec="seconds")
            with db_connection() as conn:
                cursor = conn.execute(
                    "INSERT INTO messages(author, text, created_at) VALUES (?, ?, ?)",
                    (author[:80], text[:1000], created_at),
                )
                message_id = cursor.lastrowid
            self._send_json(
                {"id": message_id, "author": author[:80], "text": text[:1000], "created_at": created_at},
                HTTPStatus.CREATED,
            )
            return

        if route == "/api/events":
            body = parse_json_body(self)
            title = (body.get("title") or "").strip()
            details = (body.get("details") or "").strip()
            event_date = (body.get("event_date") or "").strip()
            status = (body.get("status") or "planned").strip()
            if not title or not event_date:
                self._bad_request("Title and event date are required")
                return
            created_at = datetime.now().isoformat(timespec="seconds")
            with db_connection() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO events(title, details, event_date, status, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (title[:120], details[:1000], event_date, status, created_at),
                )
                event_id = cursor.lastrowid
            self._send_json(
                {
                    "id": event_id,
                    "title": title[:120],
                    "details": details[:1000],
                    "event_date": event_date,
                    "status": status,
                    "created_at": created_at,
                },
                HTTPStatus.CREATED,
            )
            return

        if route == "/api/contact/intention":
            body = parse_json_body(self)
            name = (body.get("name") or "").strip()
            contact = (body.get("contact") or "").strip()
            intention = (body.get("intention") or "").strip()
            if not name or not contact or not intention:
                self._bad_request("All fields are required")
                return
            created_at = datetime.now().isoformat(timespec="seconds")
            with db_connection() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO prayer_intentions(name, contact, intention, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (name[:120], contact[:120], intention[:2000], created_at),
                )
                record_id = cursor.lastrowid
            self._send_json({"id": record_id, "saved": True}, HTTPStatus.CREATED)
            return

        if route == "/api/contact/visit":
            body = parse_json_body(self)
            name = (body.get("name") or "").strip()
            contact = (body.get("contact") or "").strip()
            preferred_date = (body.get("preferred_date") or "").strip()
            notes = (body.get("notes") or "").strip()
            if not name or not contact or not preferred_date:
                self._bad_request("Name, contact and preferred date are required")
                return
            created_at = datetime.now().isoformat(timespec="seconds")
            with db_connection() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO visit_requests(name, contact, preferred_date, notes, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (name[:120], contact[:120], preferred_date, notes[:2000], created_at),
                )
                record_id = cursor.lastrowid
            self._send_json({"id": record_id, "saved": True}, HTTPStatus.CREATED)
            return

        if route == "/api/admin/export-json":
            if not admin_authorized(self):
                self._forbidden()
                return
            export_path = EXPORT_DIR / f"parish-export-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
            with db_connection() as conn:
                payload = {
                    "messages": [dict(row) for row in conn.execute("SELECT * FROM messages ORDER BY id ASC").fetchall()],
                    "events": [dict(row) for row in conn.execute("SELECT * FROM events ORDER BY id ASC").fetchall()],
                    "intentions": [dict(row) for row in conn.execute("SELECT * FROM prayer_intentions ORDER BY id ASC").fetchall()],
                    "visits": [dict(row) for row in conn.execute("SELECT * FROM visit_requests ORDER BY id ASC").fetchall()],
                }
            export_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            self._send_json({"saved": True, "path": str(export_path)})
            return

        if route == "/api/admin/backup":
            if not admin_authorized(self):
                self._forbidden()
                return
            backup_path = BACKUP_DIR / f"parish-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db"
            shutil.copy2(DB_PATH, backup_path)
            self._send_json({"saved": True, "path": str(backup_path)})
            return

        self._not_found()

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/api/events/"):
            self._not_found()
            return
        try:
            event_id = int(parsed.path.rsplit("/", 1)[-1])
        except ValueError:
            self._bad_request("Invalid event id")
            return
        body = parse_json_body(self)
        title = (body.get("title") or "").strip()
        details = (body.get("details") or "").strip()
        event_date = (body.get("event_date") or "").strip()
        status = (body.get("status") or "planned").strip()
        if not title or not event_date:
            self._bad_request("Title and event date are required")
            return
        with db_connection() as conn:
            conn.execute(
                """
                UPDATE events
                SET title = ?, details = ?, event_date = ?, status = ?
                WHERE id = ?
                """,
                (title[:120], details[:1000], event_date, status, event_id),
            )
        self._send_json({"updated": True, "id": event_id})

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/api/events/"):
            self._not_found()
            return
        try:
            event_id = int(parsed.path.rsplit("/", 1)[-1])
        except ValueError:
            self._bad_request("Invalid event id")
            return
        with db_connection() as conn:
            conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
        self._send_no_content()

    def log_message(self, format: str, *args) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        message = "%s - - [%s] %s\n" % (self.client_address[0], timestamp, format % args)
        print(message, end="")


def main() -> None:
    init_db()
    seed_initial_data()
    server = ThreadingHTTPServer((HOST, PORT), ParishHandler)
    print(f"Parish app running at http://{HOST}:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
