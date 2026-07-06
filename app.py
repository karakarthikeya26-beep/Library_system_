"""
Library Management System
--------------------------
A full-featured library management system built with Flask + SQLite.

Features:
  - Separate Admin and Student login systems
  - Automatic ID generation for students & books (with barcode support)
  - Barcode-based / manual "scan to verify" identity & book lookup
  - Book catalog management (add/edit/delete/search)
  - Issue / Return workflow with due dates & automatic fine calculation
  - Reservation queue for unavailable books
  - Full activity logging per student (logins, issues, returns, fines)
  - Admin dashboard with live stats
  - Student dashboard with borrowed books, fines, history

Run with:  python app.py
Default admin login -> username: admin   password: admin123
"""

from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from datetime import datetime, timedelta
from functools import wraps

from database import get_db, init_db, next_code, log_activity, get_setting
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "dev-secret-key-change-in-production"


# ---------------------------------------------------------------------------
# Helpers & decorators
# ---------------------------------------------------------------------------

def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("admin_id"):
            flash("Please log in as admin to continue.", "warning")
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrapper


def student_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("student_id"):
            flash("Please log in to continue.", "warning")
            return redirect(url_for("student_login"))
        return f(*args, **kwargs)
    return wrapper


def today_str():
    return datetime.now().strftime("%Y-%m-%d")


def parse_date(s):
    return datetime.strptime(s, "%Y-%m-%d")


# ---------------------------------------------------------------------------
# Public routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


# ---------------------------------------------------------------------------
# Admin auth
# ---------------------------------------------------------------------------

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        conn = get_db()
        admin = conn.execute("SELECT * FROM admins WHERE username = ?", (username,)).fetchone()
        if admin and check_password_hash(admin["password_hash"], password):
            session.clear()
            session["admin_id"] = admin["id"]
            session["admin_name"] = admin["name"]
            log_activity(conn, "admin", admin["id"], "login", "Admin logged in")
            conn.close()
            return redirect(url_for("admin_dashboard"))
        conn.close()
        flash("Invalid admin username or password.", "danger")
    return render_template("admin_login.html")


@app.route("/student/login", methods=["GET", "POST"])
def student_login():
    if request.method == "POST":
        code = request.form.get("student_code", "").strip().upper()
        password = request.form.get("password", "")
        conn = get_db()
        student = conn.execute("SELECT * FROM students WHERE student_code = ?", (code,)).fetchone()
        if student and check_password_hash(student["password_hash"], password):
            if student["status"] != "active":
                flash("Your account is suspended. Please contact the library desk.", "danger")
                conn.close()
                return render_template("student_login.html")
            session.clear()
            session["student_id"] = student["id"]
            session["student_name"] = student["name"]
            session["student_code"] = student["student_code"]
            log_activity(conn, "student", student["id"], "login", "Student logged in")
            conn.close()
            return redirect(url_for("student_dashboard"))
        conn.close()
        flash("Invalid student ID or password.", "danger")
    return render_template("student_login.html")


@app.route("/logout")
def logout():
    conn = get_db()
    if session.get("admin_id"):
        log_activity(conn, "admin", session["admin_id"], "logout", "Admin logged out")
    if session.get("student_id"):
        log_activity(conn, "student", session["student_id"], "logout", "Student logged out")
    conn.close()
    session.clear()
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# Automatic ID verification (used by scan boxes on issue/return & login-assist)
# ---------------------------------------------------------------------------

@app.route("/api/lookup/<code>")
def api_lookup(code):
    """Given a scanned/typed code, auto-detect whether it's a student or a
    book and return verification details as JSON. This powers the
    'automatic ID verification' scan boxes throughout the admin UI."""
    code = code.strip().upper()
    conn = get_db()

    if "STU" in code:
        row = conn.execute("SELECT * FROM students WHERE student_code = ?", (code,)).fetchone()
        if row:
            active_loans = conn.execute(
                "SELECT COUNT(*) FROM transactions WHERE student_id=? AND status='issued'",
                (row["id"],)
            ).fetchone()[0]
            pending_fines = conn.execute(
                "SELECT COALESCE(SUM(amount),0) FROM fines WHERE student_id=? AND status='pending'",
                (row["id"],)
            ).fetchone()[0]
            conn.close()
            return jsonify({
                "found": True, "type": "student",
                "id": row["id"], "code": row["student_code"], "name": row["name"],
                "course": row["course"], "status": row["status"],
                "active_loans": active_loans, "pending_fines": pending_fines
            })
        conn.close()
        return jsonify({"found": False, "type": "student", "message": "No student found with that ID."})

    if "BK" in code:
        row = conn.execute("SELECT * FROM books WHERE book_code = ?", (code,)).fetchone()
        if row:
            conn.close()
            return jsonify({
                "found": True, "type": "book",
                "id": row["id"], "code": row["book_code"], "title": row["title"],
                "author": row["author"], "available_copies": row["available_copies"],
                "total_copies": row["total_copies"]
            })
        conn.close()
        return jsonify({"found": False, "type": "book", "message": "No book found with that ID."})

    conn.close()
    return jsonify({"found": False, "type": "unknown", "message": "Unrecognized code format."})


# ---------------------------------------------------------------------------
# Admin: Dashboard
# ---------------------------------------------------------------------------

@app.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    conn = get_db()
    total_books = conn.execute("SELECT COALESCE(SUM(total_copies),0) FROM books").fetchone()[0]
    total_titles = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
    total_students = conn.execute("SELECT COUNT(*) FROM students").fetchone()[0]
    issued_count = conn.execute("SELECT COUNT(*) FROM transactions WHERE status='issued'").fetchone()[0]
    overdue_rows = conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE status='issued' AND due_date < ?", (today_str(),)
    ).fetchone()[0]
    pending_fines = conn.execute("SELECT COALESCE(SUM(amount),0) FROM fines WHERE status='pending'").fetchone()[0]

    recent_activity = conn.execute("""
        SELECT * FROM activity_log ORDER BY created_at DESC LIMIT 10
    """).fetchall()

    recent_transactions = conn.execute("""
        SELECT t.*, s.name AS student_name, s.student_code, b.title, b.book_code
        FROM transactions t
        JOIN students s ON s.id = t.student_id
        JOIN books b ON b.id = t.book_id
        ORDER BY t.id DESC LIMIT 8
    """).fetchall()

    conn.close()
    return render_template("admin_dashboard.html",
                            total_books=total_books, total_titles=total_titles,
                            total_students=total_students, issued_count=issued_count,
                            overdue_rows=overdue_rows, pending_fines=pending_fines,
                            recent_activity=recent_activity, recent_transactions=recent_transactions)


# ---------------------------------------------------------------------------
# Admin: Books
# ---------------------------------------------------------------------------

@app.route("/admin/books")
@admin_required
def admin_books():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    conn = get_db()
    sql = "SELECT * FROM books WHERE 1=1"
    params = []
    if q:
        sql += " AND (title LIKE ? OR author LIKE ? OR book_code LIKE ? OR isbn LIKE ?)"
        like = f"%{q}%"
        params += [like, like, like, like]
    if category:
        sql += " AND category = ?"
        params.append(category)
    sql += " ORDER BY id DESC"
    books = conn.execute(sql, params).fetchall()
    categories = conn.execute("SELECT DISTINCT category FROM books WHERE category IS NOT NULL").fetchall()
    conn.close()
    return render_template("admin_books.html", books=books, q=q, category=category, categories=categories)


@app.route("/admin/books/add", methods=["GET", "POST"])
@admin_required
def admin_books_add():
    if request.method == "POST":
        conn = get_db()
        code = next_code(conn, "books", "LIB-BK")
        copies = int(request.form.get("total_copies", 1))
        conn.execute("""
            INSERT INTO books (book_code, isbn, title, author, category, publisher,
                                total_copies, available_copies, rack_location, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (code, request.form.get("isbn"), request.form.get("title"),
              request.form.get("author"), request.form.get("category"),
              request.form.get("publisher"), copies, copies,
              request.form.get("rack_location"), datetime.now().isoformat()))
        conn.commit()
        log_activity(conn, "admin", session["admin_id"], "add_book", f"Added book {code}")
        conn.close()
        flash(f"Book added successfully with ID {code}.", "success")
        return redirect(url_for("admin_books"))
    return render_template("admin_book_form.html", book=None)


@app.route("/admin/books/edit/<int:book_id>", methods=["GET", "POST"])
@admin_required
def admin_books_edit(book_id):
    conn = get_db()
    book = conn.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
    if not book:
        conn.close()
        flash("Book not found.", "danger")
        return redirect(url_for("admin_books"))
    if request.method == "POST":
        new_total = int(request.form.get("total_copies", book["total_copies"]))
        diff = new_total - book["total_copies"]
        new_available = max(0, book["available_copies"] + diff)
        conn.execute("""
            UPDATE books SET isbn=?, title=?, author=?, category=?, publisher=?,
                              total_copies=?, available_copies=?, rack_location=?
            WHERE id=?
        """, (request.form.get("isbn"), request.form.get("title"), request.form.get("author"),
              request.form.get("category"), request.form.get("publisher"),
              new_total, new_available, request.form.get("rack_location"), book_id))
        conn.commit()
        log_activity(conn, "admin", session["admin_id"], "edit_book", f"Edited book {book['book_code']}")
        conn.close()
        flash("Book updated successfully.", "success")
        return redirect(url_for("admin_books"))
    conn.close()
    return render_template("admin_book_form.html", book=book)


@app.route("/admin/books/delete/<int:book_id>", methods=["POST"])
@admin_required
def admin_books_delete(book_id):
    conn = get_db()
    active = conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE book_id=? AND status='issued'", (book_id,)
    ).fetchone()[0]
    if active > 0:
        flash("Cannot delete a book that currently has copies issued.", "danger")
    else:
        book = conn.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
        conn.execute("DELETE FROM books WHERE id=?", (book_id,))
        conn.commit()
        if book:
            log_activity(conn, "admin", session["admin_id"], "delete_book", f"Deleted book {book['book_code']}")
        flash("Book deleted.", "success")
    conn.close()
    return redirect(url_for("admin_books"))


# ---------------------------------------------------------------------------
# Admin: Students
# ---------------------------------------------------------------------------

@app.route("/admin/students")
@admin_required
def admin_students():
    q = request.args.get("q", "").strip()
    conn = get_db()
    sql = "SELECT * FROM students WHERE 1=1"
    params = []
    if q:
        sql += " AND (name LIKE ? OR student_code LIKE ? OR email LIKE ?)"
        like = f"%{q}%"
        params += [like, like, like]
    sql += " ORDER BY id DESC"
    students = conn.execute(sql, params).fetchall()
    conn.close()
    return render_template("admin_students.html", students=students, q=q)


@app.route("/admin/students/add", methods=["GET", "POST"])
@admin_required
def admin_students_add():
    if request.method == "POST":
        conn = get_db()
        code = next_code(conn, "students", "LIB-STU")
        raw_password = request.form.get("password") or "student123"
        try:
            conn.execute("""
                INSERT INTO students (student_code, name, email, phone, course, year,
                                       password_hash, status, photo_seed, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
            """, (code, request.form.get("name"), request.form.get("email"),
                  request.form.get("phone"), request.form.get("course"),
                  request.form.get("year"), generate_password_hash(raw_password),
                  code, datetime.now().isoformat()))
            conn.commit()
            log_activity(conn, "admin", session["admin_id"], "add_student", f"Added student {code}")
            conn.close()
            flash(f"Student registered with ID {code} and temporary password '{raw_password}'.", "success")
            return redirect(url_for("admin_students"))
        except Exception as e:
            conn.close()
            flash(f"Could not register student (duplicate email?). {e}", "danger")
    return render_template("admin_student_form.html", student=None)


@app.route("/admin/students/edit/<int:student_id>", methods=["GET", "POST"])
@admin_required
def admin_students_edit(student_id):
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id=?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "danger")
        return redirect(url_for("admin_students"))
    if request.method == "POST":
        status = request.form.get("status", "active")
        conn.execute("""
            UPDATE students SET name=?, email=?, phone=?, course=?, year=?, status=?
            WHERE id=?
        """, (request.form.get("name"), request.form.get("email"), request.form.get("phone"),
              request.form.get("course"), request.form.get("year"), status, student_id))
        new_password = request.form.get("password", "").strip()
        if new_password:
            conn.execute("UPDATE students SET password_hash=? WHERE id=?",
                         (generate_password_hash(new_password), student_id))
        conn.commit()
        log_activity(conn, "admin", session["admin_id"], "edit_student", f"Edited student {student['student_code']}")
        conn.close()
        flash("Student updated successfully.", "success")
        return redirect(url_for("admin_students"))
    conn.close()
    return render_template("admin_student_form.html", student=student)


@app.route("/admin/students/card/<int:student_id>")
@admin_required
def admin_student_card(student_id):
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id=?", (student_id,)).fetchone()
    conn.close()
    if not student:
        flash("Student not found.", "danger")
        return redirect(url_for("admin_students"))
    return render_template("student_id_card.html", student=student)


@app.route("/admin/students/activity/<int:student_id>")
@admin_required
def admin_student_activity(student_id):
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id=?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "danger")
        return redirect(url_for("admin_students"))
    activity = conn.execute(
        "SELECT * FROM activity_log WHERE actor_type='student' AND actor_id=? ORDER BY created_at DESC",
        (student_id,)
    ).fetchall()
    transactions = conn.execute("""
        SELECT t.*, b.title, b.book_code FROM transactions t
        JOIN books b ON b.id=t.book_id WHERE t.student_id=? ORDER BY t.id DESC
    """, (student_id,)).fetchall()
    fines = conn.execute("SELECT * FROM fines WHERE student_id=? ORDER BY id DESC", (student_id,)).fetchall()
    conn.close()
    return render_template("admin_student_activity.html", student=student, activity=activity,
                            transactions=transactions, fines=fines)


# ---------------------------------------------------------------------------
# Admin: Issue / Return
# ---------------------------------------------------------------------------

@app.route("/admin/issue", methods=["GET", "POST"])
@admin_required
def admin_issue():
    conn = get_db()
    if request.method == "POST":
        student_code = request.form.get("student_code", "").strip().upper()
        book_code = request.form.get("book_code", "").strip().upper()

        student = conn.execute("SELECT * FROM students WHERE student_code=?", (student_code,)).fetchone()
        book = conn.execute("SELECT * FROM books WHERE book_code=?", (book_code,)).fetchone()

        if not student:
            flash("Student ID not recognized. Please verify and try again.", "danger")
        elif student["status"] != "active":
            flash("This student account is suspended and cannot borrow books.", "danger")
        elif not book:
            flash("Book ID not recognized. Please verify and try again.", "danger")
        elif book["available_copies"] < 1:
            flash("No copies of this book are currently available.", "danger")
        else:
            already = conn.execute(
                "SELECT COUNT(*) FROM transactions WHERE student_id=? AND book_id=? AND status='issued'",
                (student["id"], book["id"])
            ).fetchone()[0]
            if already:
                flash("This student already has this exact book issued.", "warning")
            else:
                loan_days = int(get_setting(conn, "loan_period_days", "14"))
                issue_date = datetime.now()
                due_date = issue_date + timedelta(days=loan_days)
                conn.execute("""
                    INSERT INTO transactions (student_id, book_id, issue_date, due_date, status, issued_by)
                    VALUES (?, ?, ?, ?, 'issued', ?)
                """, (student["id"], book["id"], issue_date.strftime("%Y-%m-%d"),
                      due_date.strftime("%Y-%m-%d"), session["admin_id"]))
                conn.execute("UPDATE books SET available_copies = available_copies - 1 WHERE id=?", (book["id"],))
                conn.commit()
                log_activity(conn, "student", student["id"], "book_issued",
                             f"Issued '{book['title']}' ({book['book_code']}), due {due_date.strftime('%Y-%m-%d')}")
                flash(f"'{book['title']}' issued to {student['name']}. Due back {due_date.strftime('%d %b %Y')}.", "success")
        conn.close()
        return redirect(url_for("admin_issue"))
    conn.close()
    return render_template("admin_issue.html")


@app.route("/admin/return", methods=["GET", "POST"])
@admin_required
def admin_return():
    conn = get_db()
    if request.method == "POST":
        book_code = request.form.get("book_code", "").strip().upper()
        student_code = request.form.get("student_code", "").strip().upper()

        book = conn.execute("SELECT * FROM books WHERE book_code=?", (book_code,)).fetchone()
        student = conn.execute("SELECT * FROM students WHERE student_code=?", (student_code,)).fetchone()

        if not book or not student:
            flash("Could not verify student or book ID.", "danger")
            conn.close()
            return redirect(url_for("admin_return"))

        txn = conn.execute("""
            SELECT * FROM transactions WHERE student_id=? AND book_id=? AND status='issued'
            ORDER BY id DESC LIMIT 1
        """, (student["id"], book["id"])).fetchone()

        if not txn:
            flash("No active loan found for this student/book combination.", "danger")
            conn.close()
            return redirect(url_for("admin_return"))

        return_date = datetime.now()
        due_date = parse_date(txn["due_date"])
        days_late = max(0, (return_date - due_date).days)

        conn.execute("UPDATE transactions SET status='returned', return_date=? WHERE id=?",
                     (return_date.strftime("%Y-%m-%d"), txn["id"]))
        conn.execute("UPDATE books SET available_copies = available_copies + 1 WHERE id=?", (book["id"],))

        fine_msg = ""
        if days_late > 0:
            fine_per_day = float(get_setting(conn, "fine_per_day", "5"))
            amount = round(days_late * fine_per_day, 2)
            conn.execute("""
                INSERT INTO fines (transaction_id, student_id, amount, days_late, status, created_at)
                VALUES (?, ?, ?, ?, 'pending', ?)
            """, (txn["id"], student["id"], amount, days_late, datetime.now().isoformat()))
            fine_msg = f" Returned {days_late} day(s) late \u2014 fine of \u20b9{amount:.2f} recorded."

        conn.commit()
        log_activity(conn, "student", student["id"], "book_returned",
                     f"Returned '{book['title']}' ({book['book_code']}).{fine_msg}")
        flash(f"'{book['title']}' marked as returned for {student['name']}.{fine_msg}",
              "warning" if days_late > 0 else "success")

        # Auto-fulfill oldest reservation if one exists
        reservation = conn.execute("""
            SELECT * FROM reservations WHERE book_id=? AND status='waiting' ORDER BY reserved_at ASC LIMIT 1
        """, (book["id"],)).fetchone()
        if reservation:
            conn.execute("UPDATE reservations SET status='fulfilled' WHERE id=?", (reservation["id"],))
            conn.commit()
            log_activity(conn, "student", reservation["student_id"], "reservation_ready",
                         f"Reserved copy of '{book['title']}' is now available for pickup.")

        conn.close()
        return redirect(url_for("admin_return"))
    conn.close()
    return render_template("admin_return.html")


# ---------------------------------------------------------------------------
# Admin: Transactions, Fines, Reservations
# ---------------------------------------------------------------------------

@app.route("/admin/transactions")
@admin_required
def admin_transactions():
    status = request.args.get("status", "")
    conn = get_db()
    sql = """
        SELECT t.*, s.name AS student_name, s.student_code, b.title, b.book_code
        FROM transactions t
        JOIN students s ON s.id = t.student_id
        JOIN books b ON b.id = t.book_id
        WHERE 1=1
    """
    params = []
    if status == "overdue":
        sql += " AND t.status='issued' AND t.due_date < ?"
        params.append(today_str())
    elif status:
        sql += " AND t.status = ?"
        params.append(status)
    sql += " ORDER BY t.id DESC"
    transactions = conn.execute(sql, params).fetchall()
    conn.close()
    return render_template("admin_transactions.html", transactions=transactions, status=status, today=today_str())


@app.route("/admin/fines")
@admin_required
def admin_fines():
    conn = get_db()
    fines = conn.execute("""
        SELECT f.*, s.name AS student_name, s.student_code, b.title
        FROM fines f
        JOIN students s ON s.id = f.student_id
        JOIN transactions t ON t.id = f.transaction_id
        JOIN books b ON b.id = t.book_id
        ORDER BY f.status ASC, f.id DESC
    """).fetchall()
    conn.close()
    return render_template("admin_fines.html", fines=fines)


@app.route("/admin/fines/pay/<int:fine_id>", methods=["POST"])
@admin_required
def admin_fines_pay(fine_id):
    conn = get_db()
    fine = conn.execute("SELECT * FROM fines WHERE id=?", (fine_id,)).fetchone()
    if fine:
        conn.execute("UPDATE fines SET status='paid', paid_at=? WHERE id=?",
                     (datetime.now().isoformat(), fine_id))
        conn.commit()
        log_activity(conn, "student", fine["student_id"], "fine_paid", f"Paid fine of \u20b9{fine['amount']:.2f}")
        flash("Fine marked as paid.", "success")
    conn.close()
    return redirect(url_for("admin_fines"))


@app.route("/admin/reservations")
@admin_required
def admin_reservations():
    conn = get_db()
    reservations = conn.execute("""
        SELECT r.*, s.name AS student_name, s.student_code, b.title, b.book_code, b.available_copies
        FROM reservations r
        JOIN students s ON s.id = r.student_id
        JOIN books b ON b.id = r.book_id
        ORDER BY r.status ASC, r.reserved_at ASC
    """).fetchall()
    conn.close()
    return render_template("admin_reservations.html", reservations=reservations)


# ---------------------------------------------------------------------------
# Student: Dashboard & self-service
# ---------------------------------------------------------------------------

@app.route("/student/dashboard")
@student_required
def student_dashboard():
    conn = get_db()
    sid = session["student_id"]
    student = conn.execute("SELECT * FROM students WHERE id=?", (sid,)).fetchone()
    current_loans = conn.execute("""
        SELECT t.*, b.title, b.author, b.book_code FROM transactions t
        JOIN books b ON b.id=t.book_id WHERE t.student_id=? AND t.status='issued'
        ORDER BY t.due_date ASC
    """, (sid,)).fetchall()
    pending_fines = conn.execute(
        "SELECT COALESCE(SUM(amount),0) FROM fines WHERE student_id=? AND status='pending'", (sid,)
    ).fetchone()[0]
    total_borrowed = conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE student_id=?", (sid,)
    ).fetchone()[0]
    conn.close()
    return render_template("student_dashboard.html", student=student, current_loans=current_loans,
                            pending_fines=pending_fines, total_borrowed=total_borrowed, today=today_str())


@app.route("/student/browse")
@student_required
def student_browse():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    conn = get_db()
    sql = "SELECT * FROM books WHERE 1=1"
    params = []
    if q:
        sql += " AND (title LIKE ? OR author LIKE ?)"
        like = f"%{q}%"
        params += [like, like]
    if category:
        sql += " AND category = ?"
        params.append(category)
    sql += " ORDER BY title ASC"
    books = conn.execute(sql, params).fetchall()
    categories = conn.execute("SELECT DISTINCT category FROM books WHERE category IS NOT NULL").fetchall()

    my_reservations = {r["book_id"] for r in conn.execute(
        "SELECT book_id FROM reservations WHERE student_id=? AND status='waiting'", (session["student_id"],)
    ).fetchall()}
    conn.close()
    return render_template("student_browse.html", books=books, q=q, category=category,
                            categories=categories, my_reservations=my_reservations)


@app.route("/student/reserve/<int:book_id>", methods=["POST"])
@student_required
def student_reserve(book_id):
    conn = get_db()
    book = conn.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
    if book:
        conn.execute("""
            INSERT INTO reservations (student_id, book_id, reserved_at, status)
            VALUES (?, ?, ?, 'waiting')
        """, (session["student_id"], book_id, datetime.now().isoformat()))
        conn.commit()
        log_activity(conn, "student", session["student_id"], "reserve_book", f"Reserved '{book['title']}'")
        flash(f"You're on the waiting list for '{book['title']}'.", "success")
    conn.close()
    return redirect(url_for("student_browse"))


@app.route("/student/history")
@student_required
def student_history():
    conn = get_db()
    transactions = conn.execute("""
        SELECT t.*, b.title, b.author, b.book_code FROM transactions t
        JOIN books b ON b.id=t.book_id WHERE t.student_id=? ORDER BY t.id DESC
    """, (session["student_id"],)).fetchall()
    conn.close()
    return render_template("student_history.html", transactions=transactions, today=today_str())


@app.route("/student/fines")
@student_required
def student_fines():
    conn = get_db()
    fines = conn.execute("""
        SELECT f.*, b.title FROM fines f
        JOIN transactions t ON t.id = f.transaction_id
        JOIN books b ON b.id = t.book_id
        WHERE f.student_id=? ORDER BY f.id DESC
    """, (session["student_id"],)).fetchall()
    conn.close()
    return render_template("student_fines.html", fines=fines)


@app.route("/student/activity")
@student_required
def student_activity():
    conn = get_db()
    activity = conn.execute(
        "SELECT * FROM activity_log WHERE actor_type='student' AND actor_id=? ORDER BY created_at DESC",
        (session["student_id"],)
    ).fetchall()
    conn.close()
    return render_template("student_activity.html", activity=activity)


@app.route("/student/profile", methods=["GET", "POST"])
@student_required
def student_profile():
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id=?", (session["student_id"],)).fetchone()
    if request.method == "POST":
        conn.execute("UPDATE students SET phone=?, email=? WHERE id=?",
                     (request.form.get("phone"), request.form.get("email"), session["student_id"]))
        new_password = request.form.get("new_password", "").strip()
        if new_password:
            conn.execute("UPDATE students SET password_hash=? WHERE id=?",
                         (generate_password_hash(new_password), session["student_id"]))
            flash("Password updated.", "success")
        conn.commit()
        log_activity(conn, "student", session["student_id"], "update_profile", "Updated profile details")
        flash("Profile updated.", "success")
        conn.close()
        return redirect(url_for("student_profile"))
    conn.close()
    return render_template("student_profile.html", student=student)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="0.0.0.0", port=5000)
