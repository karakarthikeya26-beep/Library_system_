"""
database.py
Handles all SQLite database setup, connections, and seed data
for the Library Management System.
"""

import sqlite3
import os
from datetime import datetime
from werkzeug.security import generate_password_hash

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "library.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(reset=False):
    """Create all tables. If reset=True, drop existing tables first."""
    conn = get_db()
    cur = conn.cursor()

    if reset:
        cur.executescript("""
            DROP TABLE IF EXISTS activity_log;
            DROP TABLE IF EXISTS fines;
            DROP TABLE IF EXISTS reservations;
            DROP TABLE IF EXISTS transactions;
            DROP TABLE IF EXISTS books;
            DROP TABLE IF EXISTS students;
            DROP TABLE IF EXISTS admins;
            DROP TABLE IF EXISTS settings;
        """)

    cur.executescript("""
    CREATE TABLE IF NOT EXISTS admins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        admin_code TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS students (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_code TEXT UNIQUE NOT NULL,      -- e.g. LIB-STU-0001 (also barcode value)
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        phone TEXT,
        course TEXT,
        year TEXT,
        password_hash TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'active',  -- active / suspended
        photo_seed TEXT,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS books (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        book_code TEXT UNIQUE NOT NULL,         -- e.g. LIB-BK-0001 (also barcode value)
        isbn TEXT,
        title TEXT NOT NULL,
        author TEXT NOT NULL,
        category TEXT,
        publisher TEXT,
        total_copies INTEGER NOT NULL DEFAULT 1,
        available_copies INTEGER NOT NULL DEFAULT 1,
        rack_location TEXT,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS transactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL REFERENCES students(id),
        book_id INTEGER NOT NULL REFERENCES books(id),
        issue_date TEXT NOT NULL,
        due_date TEXT NOT NULL,
        return_date TEXT,
        status TEXT NOT NULL DEFAULT 'issued',  -- issued / returned / overdue
        issued_by INTEGER REFERENCES admins(id)
    );

    CREATE TABLE IF NOT EXISTS fines (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        transaction_id INTEGER NOT NULL REFERENCES transactions(id),
        student_id INTEGER NOT NULL REFERENCES students(id),
        amount REAL NOT NULL,
        days_late INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending', -- pending / paid
        created_at TEXT NOT NULL,
        paid_at TEXT
    );

    CREATE TABLE IF NOT EXISTS reservations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL REFERENCES students(id),
        book_id INTEGER NOT NULL REFERENCES books(id),
        reserved_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'waiting'  -- waiting / fulfilled / cancelled
    );

    CREATE TABLE IF NOT EXISTS activity_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        actor_type TEXT NOT NULL,   -- student / admin
        actor_id INTEGER NOT NULL,
        action TEXT NOT NULL,
        details TEXT,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    );
    """)

    conn.commit()

    # Seed default settings
    cur.execute("SELECT COUNT(*) FROM settings")
    if cur.fetchone()[0] == 0:
        cur.executemany("INSERT INTO settings (key, value) VALUES (?, ?)", [
            ("loan_period_days", "14"),
            ("fine_per_day", "5"),   # in rupees
            ("library_name", "Central Campus Library"),
        ])
        conn.commit()

    # Seed a default admin if none exist
    cur.execute("SELECT COUNT(*) FROM admins")
    if cur.fetchone()[0] == 0:
        cur.execute("""
            INSERT INTO admins (admin_code, name, username, password_hash, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (
            "LIB-ADM-0001",
            "Library Administrator",
            "admin",
            generate_password_hash("admin123"),
            datetime.now().isoformat()
        ))
        conn.commit()

    # Seed a few demo books if none exist
    cur.execute("SELECT COUNT(*) FROM books")
    if cur.fetchone()[0] == 0:
        demo_books = [
            ("LIB-BK-0001", "9780132350884", "Clean Code", "Robert C. Martin", "Computer Science", "Prentice Hall", 3, "A1-01"),
            ("LIB-BK-0002", "9780262033848", "Introduction to Algorithms", "Thomas H. Cormen", "Computer Science", "MIT Press", 2, "A1-02"),
            ("LIB-BK-0003", "9780451524935", "1984", "George Orwell", "Fiction", "Secker & Warburg", 4, "B2-05"),
            ("LIB-BK-0004", "9780545010221", "Harry Potter and the Deathly Hallows", "J.K. Rowling", "Fiction", "Bloomsbury", 5, "B2-10"),
            ("LIB-BK-0005", "9780199535569", "Pride and Prejudice", "Jane Austen", "Classics", "Oxford", 3, "B3-02"),
            ("LIB-BK-0006", "9780073523323", "Database System Concepts", "Abraham Silberschatz", "Computer Science", "McGraw-Hill", 2, "A1-08"),
        ]
        now = datetime.now().isoformat()
        for code, isbn, title, author, cat, pub, copies, rack in demo_books:
            cur.execute("""
                INSERT INTO books (book_code, isbn, title, author, category, publisher,
                                    total_copies, available_copies, rack_location, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (code, isbn, title, author, cat, pub, copies, copies, rack, now))
        conn.commit()

    conn.close()


def next_code(conn, table, prefix):
    """Generate the next sequential code like LIB-STU-0007."""
    cur = conn.cursor()
    col = "student_code" if table == "students" else "book_code" if table == "books" else "admin_code"
    cur.execute(f"SELECT {col} FROM {table} ORDER BY id DESC LIMIT 1")
    row = cur.fetchone()
    if row is None:
        n = 1
    else:
        last = row[0]
        try:
            n = int(last.split("-")[-1]) + 1
        except (ValueError, IndexError):
            n = 1
    return f"{prefix}-{n:04d}"


def log_activity(conn, actor_type, actor_id, action, details=""):
    conn.execute(
        "INSERT INTO activity_log (actor_type, actor_id, action, details, created_at) VALUES (?, ?, ?, ?, ?)",
        (actor_type, actor_id, action, details, datetime.now().isoformat())
    )
    conn.commit()


def get_setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default
