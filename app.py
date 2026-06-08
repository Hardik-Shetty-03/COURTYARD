from datetime import date, datetime, time
from pathlib import Path
import sqlite3
from uuid import uuid4

from flask import Flask, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename


BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "database.db"
EVENT_UPLOAD_DIR = BASE_DIR / "static" / "uploads" / "events"
COURTS = [1, 2, 3]
START_HOUR = 6
LAST_START_HOUR = 22
ADMIN_EMAIL = "admin@picklehub.com"
ADMIN_PASSWORD = "admin123"
COURT_HOURLY_PRICE = 600
ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}

app = Flask(__name__)
app.config["SECRET_KEY"] = "replace-this-secret-key-before-deployment"
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
EVENT_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            court_number INTEGER NOT NULL,
            booking_date TEXT NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'confirmed',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS blocked_slots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            court_number INTEGER NOT NULL,
            booking_date TEXT NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            reason TEXT
        );

        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            eventName TEXT NOT NULL,
            eventDate TEXT NOT NULL,
            description TEXT,
            coverImageUrl TEXT,
            isVisible INTEGER NOT NULL DEFAULT 1,
            createdAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS event_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            eventId INTEGER NOT NULL,
            imageUrl TEXT NOT NULL,
            caption TEXT,
            uploadedAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (eventId) REFERENCES events(id)
        );

        CREATE INDEX IF NOT EXISTS idx_bookings_slot
        ON bookings (court_number, booking_date, start_time, status);

        CREATE INDEX IF NOT EXISTS idx_blocked_slot
        ON blocked_slots (court_number, booking_date, start_time);
        """
    )
    admin = db.execute("SELECT id FROM users WHERE email = ?", (ADMIN_EMAIL,)).fetchone()
    if admin is None:
        db.execute(
            "INSERT OR IGNORE INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            ("The Courtyard Admin", ADMIN_EMAIL, generate_password_hash(ADMIN_PASSWORD)),
        )
    else:
        db.execute("UPDATE users SET name = ? WHERE email = ?", ("The Courtyard Admin", ADMIN_EMAIL))
    db.commit()


@app.before_request
def ensure_database():
    init_db()


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


@app.context_processor
def inject_globals():
    return {
        "current_user": current_user(),
        "is_admin": bool(session.get("admin")),
        "today_iso": date.today().isoformat(),
    }


def login_required():
    if not session.get("user_id"):
        flash("Please sign in to continue.", "error")
        return False
    return True


def admin_required():
    if not session.get("admin"):
        flash("Admin access required.", "error")
        return False
    return True


def allowed_image(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_IMAGE_EXTENSIONS


def save_event_image(file_storage):
    if not file_storage or not file_storage.filename or not allowed_image(file_storage.filename):
        return None
    filename = secure_filename(file_storage.filename)
    suffix = filename.rsplit(".", 1)[1].lower()
    saved_name = f"{uuid4().hex}.{suffix}"
    file_storage.save(EVENT_UPLOAD_DIR / saved_name)
    return f"uploads/events/{saved_name}"


def delete_static_upload(image_url):
    if not image_url or not image_url.startswith("uploads/events/"):
        return
    path = BASE_DIR / "static" / image_url
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def normalize_hour(value):
    try:
        hour = int(str(value).split(":")[0])
    except (TypeError, ValueError):
        return None
    if START_HOUR <= hour <= LAST_START_HOUR:
        return hour
    return None


def time_label(hour):
    suffix = "AM" if hour < 12 else "PM"
    display = hour if hour <= 12 else hour - 12
    return f"{display}:00 {suffix}"


def slot_bounds(hour):
    return f"{hour:02d}:00", f"{hour + 1:02d}:00"


def is_past_slot(booking_date, start_hour):
    try:
        slot_date = datetime.strptime(booking_date, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return True
    now = datetime.now()
    return slot_date < now.date() or (slot_date == now.date() and start_hour <= now.hour)


def booking_start_has_passed(booking):
    try:
        starts_at = datetime.strptime(
            f"{booking['booking_date']} {booking['start_time']}",
            "%Y-%m-%d %H:%M",
        )
    except (KeyError, TypeError, ValueError):
        return True
    return datetime.now() >= starts_at


def has_conflict(court, booking_date, start_time, end_time):
    db = get_db()
    booking = db.execute(
        """
        SELECT id FROM bookings
        WHERE court_number = ?
          AND booking_date = ?
          AND status = 'confirmed'
          AND start_time < ?
          AND end_time > ?
        """,
        (court, booking_date, end_time, start_time),
    ).fetchone()
    if booking:
        return "booked"
    blocked = db.execute(
        """
        SELECT id FROM blocked_slots
        WHERE court_number = ?
          AND booking_date = ?
          AND start_time < ?
          AND end_time > ?
        """,
        (court, booking_date, end_time, start_time),
    ).fetchone()
    if blocked:
        return "blocked"
    return None


@app.route("/")
@app.route("/index.html")
def index():
    return render_template("index.html")


@app.route("/about")
@app.route("/about.html")
def about():
    events = get_db().execute(
        """
        SELECT e.*, COUNT(i.id) AS image_count
        FROM events e
        LEFT JOIN event_images i ON i.eventId = e.id
        WHERE e.isVisible = 1
        GROUP BY e.id
        ORDER BY e.eventDate DESC, e.createdAt DESC
        """
    ).fetchall()
    return render_template("about.html", events=events)


@app.route("/events/<int:event_id>")
def event_detail(event_id):
    event = get_db().execute("SELECT * FROM events WHERE id = ? AND isVisible = 1", (event_id,)).fetchone()
    if not event:
        flash("Event not found.", "error")
        return redirect(url_for("about"))
    images = get_db().execute(
        "SELECT * FROM event_images WHERE eventId = ? ORDER BY uploadedAt DESC",
        (event_id,),
    ).fetchall()
    return render_template("event_detail.html", event=event, images=images)


@app.route("/contact", methods=["GET", "POST"])
@app.route("/contact.html", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        flash("Message sent. Our team will rally back soon.", "success")
        return redirect(url_for("contact"))
    return render_template("contact.html")


@app.route("/login", methods=["GET", "POST"])
@app.route("/login.html", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        mode = request.form.get("mode", "login")
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        db = get_db()

        if mode == "signup":
            name = request.form.get("name", "").strip()
            if not name or not email or not password:
                flash("Please fill all sign up fields.", "error")
                return redirect(url_for("login"))
            try:
                cursor = db.execute(
                    "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
                    (name, email, generate_password_hash(password)),
                )
                db.commit()
                session.clear()
                session["user_id"] = cursor.lastrowid
                flash("Account created. Welcome to The Courtyard.", "success")
                return redirect(url_for("book"))
            except sqlite3.IntegrityError:
                flash("An account with this email already exists.", "error")
                return redirect(url_for("login"))

        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            flash("Signed in successfully.", "success")
            return redirect(url_for("book"))
        flash("Invalid email or password.", "error")
        return redirect(url_for("login"))
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/book")
@app.route("/book.html")
def book():
    if not login_required():
        return redirect(url_for("login"))
    return render_template("book.html", courts=COURTS, hours=range(START_HOUR, LAST_START_HOUR + 1), time_label=time_label)


@app.route("/api/slots")
def api_slots():
    booking_date = request.args.get("date", date.today().isoformat())
    slots = []
    for hour in range(START_HOUR, LAST_START_HOUR + 1):
        start_time, end_time = slot_bounds(hour)
        for court in COURTS:
            conflict = has_conflict(court, booking_date, start_time, end_time)
            past = is_past_slot(booking_date, hour)
            state = "past" if past else conflict or "available"
            slots.append(
                {
                    "court": court,
                    "hour": hour,
                    "start": start_time,
                    "end": end_time,
                    "label": f"{time_label(hour)} - {time_label(hour + 1)}",
                    "state": state,
                }
            )
    return jsonify({"slots": slots})


@app.route("/book/confirm", methods=["POST"])
def confirm_booking():
    if not login_required():
        return jsonify({"ok": False, "message": "Please sign in first."}), 401

    payload = request.get_json(silent=True) or {}
    booking_date = payload.get("date")
    selected = payload.get("slots", [])
    if not selected:
        return jsonify({"ok": False, "message": "Select at least one slot."}), 400

    parsed = []
    for item in selected:
        court = int(item.get("court", 0))
        hour = normalize_hour(item.get("hour"))
        if court not in COURTS or hour is None:
            return jsonify({"ok": False, "message": "Invalid slot selected."}), 400
        start_time, end_time = slot_bounds(hour)
        if is_past_slot(booking_date, hour):
            return jsonify({"ok": False, "message": "Past time slots cannot be booked."}), 400
        conflict = has_conflict(court, booking_date, start_time, end_time)
        if conflict:
            return jsonify({"ok": False, "message": f"Court {court} at {time_label(hour)} is already unavailable."}), 409
        parsed.append((court, booking_date, start_time, end_time))

    db = get_db()
    for court, day, start_time, end_time in parsed:
        db.execute(
            """
            INSERT INTO bookings (user_id, court_number, booking_date, start_time, end_time, status)
            VALUES (?, ?, ?, ?, ?, 'confirmed')
            """,
            (session["user_id"], court, day, start_time, end_time),
        )
    db.commit()
    return jsonify({"ok": True, "message": f"{len(parsed)} court slot(s) booked successfully."})


@app.route("/bookings")
@app.route("/bookings.html")
def bookings():
    if not login_required():
        return redirect(url_for("login"))
    rows = get_db().execute(
        """
        SELECT * FROM bookings
        WHERE user_id = ?
        ORDER BY booking_date DESC, start_time DESC
        """,
        (session["user_id"],),
    ).fetchall()
    cancellable_booking_ids = {
        row["id"]
        for row in rows
        if row["status"] == "confirmed" and not booking_start_has_passed(row)
    }
    return render_template("bookings.html", bookings=rows, cancellable_booking_ids=cancellable_booking_ids)


@app.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
def cancel_booking(booking_id):
    if not login_required():
        return redirect(url_for("login"))
    row = get_db().execute(
        "SELECT * FROM bookings WHERE id = ? AND user_id = ?",
        (booking_id, session["user_id"]),
    ).fetchone()
    if not row:
        flash("Booking not found.", "error")
    elif booking_start_has_passed(row):
        flash("Bookings cannot be cancelled after their start time has passed.", "error")
    else:
        get_db().execute("UPDATE bookings SET status = 'Cancelled' WHERE id = ?", (booking_id,))
        get_db().commit()
        flash("Booking cancelled.", "success")
    return redirect(url_for("bookings"))


@app.route("/admin", methods=["GET", "POST"])
@app.route("/admin_login.html", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        admin = get_db().execute("SELECT * FROM users WHERE email = ?", (ADMIN_EMAIL,)).fetchone()
        if email == ADMIN_EMAIL and admin and check_password_hash(admin["password_hash"], password):
            session.clear()
            session["admin"] = True
            flash("Admin login successful.", "success")
            return redirect(url_for("admin_dashboard"))
        flash("Invalid admin credentials.", "error")
    return render_template("admin_login.html")


@app.route("/admin/dashboard")
@app.route("/admin_dashboard")
@app.route("/admin_dashboard.html")
def admin_dashboard():
    if not admin_required():
        return redirect(url_for("admin_login"))
    db = get_db()
    stats = {
        "total_bookings": db.execute("SELECT COUNT(*) AS c FROM bookings WHERE status = 'confirmed'").fetchone()["c"],
        "today_bookings": db.execute(
            "SELECT COUNT(*) AS c FROM bookings WHERE booking_date = ? AND status = 'confirmed'",
            (date.today().isoformat(),),
        ).fetchone()["c"],
        "total_users": db.execute("SELECT COUNT(*) AS c FROM users WHERE email != ?", (ADMIN_EMAIL,)).fetchone()["c"],
        "revenue": db.execute("SELECT COUNT(*) AS c FROM bookings WHERE status = 'confirmed'").fetchone()["c"] * COURT_HOURLY_PRICE,
    }
    court_rows = db.execute(
        "SELECT court_number, COUNT(*) AS total FROM bookings WHERE status = 'confirmed' GROUP BY court_number"
    ).fetchall()
    bookings_rows = db.execute(
        """
        SELECT b.*, u.name, u.email FROM bookings b
        JOIN users u ON u.id = b.user_id
        ORDER BY b.booking_date DESC, b.start_time DESC
        """
    ).fetchall()
    users = db.execute(
        """
        SELECT u.id, u.name, u.email, u.created_at, COUNT(b.id) AS booking_count
        FROM users u
        LEFT JOIN bookings b ON b.user_id = u.id
        GROUP BY u.id
        ORDER BY u.created_at DESC
        """
    ).fetchall()
    blocked = db.execute("SELECT * FROM blocked_slots ORDER BY booking_date DESC, start_time DESC").fetchall()
    events = db.execute(
        """
        SELECT e.*, COUNT(i.id) AS image_count
        FROM events e
        LEFT JOIN event_images i ON i.eventId = e.id
        GROUP BY e.id
        ORDER BY e.eventDate DESC, e.createdAt DESC
        """
    ).fetchall()
    event_images = db.execute(
        """
        SELECT i.*, e.eventName
        FROM event_images i
        JOIN events e ON e.id = i.eventId
        ORDER BY i.uploadedAt DESC
        """
    ).fetchall()
    return render_template(
        "admin_dashboard.html",
        stats=stats,
        court_rows=court_rows,
        bookings=bookings_rows,
        users=users,
        blocked=blocked,
        events=events,
        event_images=event_images,
        courts=COURTS,
        time_label=time_label,
        hours=range(START_HOUR, LAST_START_HOUR + 1),
        admin_email=ADMIN_EMAIL,
        court_hourly_price=COURT_HOURLY_PRICE,
    )


@app.route("/admin/bookings/<int:booking_id>/cancel", methods=["POST"])
def admin_cancel_booking(booking_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    db = get_db()
    booking = db.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
    if not booking:
        flash("Booking not found.", "error")
    elif booking["status"] != "confirmed":
        flash("Booking is already cancelled.", "error")
    else:
        db.execute("UPDATE bookings SET status = 'Cancelled' WHERE id = ?", (booking_id,))
        db.commit()
        flash("Booking cancelled by admin. The court slot is available again.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/users/<int:user_id>/delete", methods=["POST"])
def admin_delete_user(user_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user:
        flash("User not found.", "error")
    elif user["email"] == ADMIN_EMAIL:
        flash("The default admin account cannot be deleted.", "error")
    else:
        db.execute("DELETE FROM bookings WHERE user_id = ?", (user_id,))
        db.execute("DELETE FROM users WHERE id = ?", (user_id,))
        db.commit()
        flash(f"{user['name']} was removed from the database.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/events/create", methods=["POST"])
def admin_create_event():
    if not admin_required():
        return redirect(url_for("admin_login"))
    event_name = request.form.get("eventName", "").strip()
    event_date = request.form.get("eventDate", "").strip()
    description = request.form.get("description", "").strip()
    cover = save_event_image(request.files.get("coverImage"))
    gallery_files = request.files.getlist("galleryImages")
    if not event_name or not event_date:
        flash("Event name and date are required.", "error")
        return redirect(url_for("admin_dashboard"))
    db = get_db()
    cursor = db.execute(
        """
        INSERT INTO events (eventName, eventDate, description, coverImageUrl, isVisible)
        VALUES (?, ?, ?, ?, 1)
        """,
        (event_name, event_date, description, cover),
    )
    event_id = cursor.lastrowid
    for image in gallery_files:
        image_url = save_event_image(image)
        if image_url:
            db.execute(
                "INSERT INTO event_images (eventId, imageUrl, caption) VALUES (?, ?, ?)",
                (event_id, image_url, ""),
            )
    db.commit()
    flash("Event created.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/events/<int:event_id>/edit", methods=["POST"])
def admin_edit_event(event_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    db = get_db()
    event = db.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    if not event:
        flash("Event not found.", "error")
        return redirect(url_for("admin_dashboard"))
    event_name = request.form.get("eventName", "").strip()
    event_date = request.form.get("eventDate", "").strip()
    description = request.form.get("description", "").strip()
    is_visible = 1 if request.form.get("isVisible") == "on" else 0
    cover_url = event["coverImageUrl"]
    new_cover = save_event_image(request.files.get("coverImage"))
    if new_cover:
        delete_static_upload(cover_url)
        cover_url = new_cover
    db.execute(
        """
        UPDATE events
        SET eventName = ?, eventDate = ?, description = ?, coverImageUrl = ?, isVisible = ?
        WHERE id = ?
        """,
        (event_name, event_date, description, cover_url, is_visible, event_id),
    )
    db.commit()
    flash("Event updated.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/events/<int:event_id>/images", methods=["POST"])
def admin_add_event_images(event_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    event = get_db().execute("SELECT id FROM events WHERE id = ?", (event_id,)).fetchone()
    if not event:
        flash("Event not found.", "error")
        return redirect(url_for("admin_dashboard"))
    caption = request.form.get("caption", "").strip()
    added = 0
    db = get_db()
    for image in request.files.getlist("galleryImages"):
        image_url = save_event_image(image)
        if image_url:
            db.execute(
                "INSERT INTO event_images (eventId, imageUrl, caption) VALUES (?, ?, ?)",
                (event_id, image_url, caption),
            )
            added += 1
    db.commit()
    flash(f"{added} image(s) uploaded.", "success" if added else "error")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/event-images/<int:image_id>/delete", methods=["POST"])
def admin_delete_event_image(image_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    db = get_db()
    image = db.execute("SELECT * FROM event_images WHERE id = ?", (image_id,)).fetchone()
    if not image:
        flash("Image not found.", "error")
    else:
        delete_static_upload(image["imageUrl"])
        db.execute("DELETE FROM event_images WHERE id = ?", (image_id,))
        db.commit()
        flash("Event image deleted.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/events/<int:event_id>/delete", methods=["POST"])
def admin_delete_event(event_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    db = get_db()
    event = db.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    if not event:
        flash("Event not found.", "error")
    else:
        images = db.execute("SELECT * FROM event_images WHERE eventId = ?", (event_id,)).fetchall()
        for image in images:
            delete_static_upload(image["imageUrl"])
        delete_static_upload(event["coverImageUrl"])
        db.execute("DELETE FROM event_images WHERE eventId = ?", (event_id,))
        db.execute("DELETE FROM events WHERE id = ?", (event_id,))
        db.commit()
        flash("Event deleted.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/block", methods=["POST"])
def admin_block_slot():
    if not admin_required():
        return redirect(url_for("admin_login"))
    court = int(request.form.get("court_number", 0))
    booking_date = request.form.get("booking_date")
    hour = normalize_hour(request.form.get("start_hour"))
    reason = request.form.get("reason", "Maintenance")
    if court not in COURTS or hour is None or is_past_slot(booking_date, hour):
        flash("Choose a valid future slot to block.", "error")
        return redirect(url_for("admin_dashboard"))
    start_time, end_time = slot_bounds(hour)
    if has_conflict(court, booking_date, start_time, end_time):
        flash("That slot is already booked or blocked.", "error")
    else:
        get_db().execute(
            "INSERT INTO blocked_slots (court_number, booking_date, start_time, end_time, reason) VALUES (?, ?, ?, ?, ?)",
            (court, booking_date, start_time, end_time, reason),
        )
        get_db().commit()
        flash("Court slot blocked.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/unblock/<int:block_id>", methods=["POST"])
def admin_unblock_slot(block_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    get_db().execute("DELETE FROM blocked_slots WHERE id = ?", (block_id,))
    get_db().commit()
    flash("Court slot unblocked.", "success")
    return redirect(url_for("admin_dashboard"))

import os

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
