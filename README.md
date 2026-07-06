# Central Campus Library — Library Management System

A full-featured Library Management System built in **Python (Flask)** with a
**Blue & White academic "Card Catalog" theme**.

## How to run

```bash
python -m pip install flask
python app.py
```

Then open **http://127.0.0.1:5000** in your browser.

The database (`library.db`, SQLite) is created automatically on first run,
seeded with a demo admin account and 6 sample books.

**Default admin login:** `admin` / `admin123`

> If `pip install` is blocked by a corporate policy (e.g. Windows Device
> Guard), try `python -m pip install flask` instead of `pip install flask`,
> or check whether Flask is already installed with
> `python -c "import flask"`.

## Features

- **Separate login systems** for Admin (Librarian) and Students, with
  session-based access control — students can never reach admin pages.
- **Automatic ID generation**: every student and book gets a unique,
  sequential Library ID (e.g. `LIB-STU-0001`, `LIB-BK-0001`) the moment
  they're added — no manual entry needed.
- **Barcode-based automatic verification**: each student's ID card renders
  a real scannable CODE128 barcode. On the Issue/Return screens, typing or
  scanning an ID instantly looks it up and shows a live confirmation
  (name, status, availability) before any transaction is confirmed — this
  works with any USB barcode scanner, since those act like a keyboard.
- **Book catalog management**: add/edit/delete, search & filter by
  category/title/author/ISBN, multi-copy tracking, rack location.
- **Student management**: register/edit/suspend students, printable
  library ID cards.
- **Issue / Return workflow** with automatic due dates and automatic
  overdue fine calculation (configurable ₹ per day).
- **Reservation queue**: students can reserve a book that's fully on loan;
  it's auto-offered to the next person in line when a copy is returned.
- **Fines management**: track pending/paid fines, mark as paid.
- **Full activity logging**: every login, issue, return, fine, and profile
  change is logged — visible to admins (per student) and to each student
  (their own activity tab).
- **Admin dashboard** with live stats (titles, students, issued, overdue,
  pending fines) and a recent activity feed.
- **Student dashboard** with current loans, due dates, and fines.

## Project structure

```
library_system/
│
├── app.py                          # Main Flask app: all routes, auth, business logic
├── database.py                     # SQLite schema, seed data, ID generator, activity logger
├── library.db                      # SQLite database (auto-created on first run)
├── README.md                       # This file
│
├── static/
│   └── css/
│       └── style.css               # Blue & white "card catalog" theme (colors, layout, components)
│
└── templates/
    ├── base.html                   # Shared layout: sidebar nav, topbar, flash messages
    ├── index.html                  # Landing page — choose Admin or Student login
    │
    ├── admin_login.html            # Admin login form
    ├── admin_dashboard.html        # Admin dashboard: live stats, recent activity/circulation
    │
    ├── admin_books.html            # Book catalog list, search & filter
    ├── admin_book_form.html        # Add / edit book form
    │
    ├── admin_students.html         # Student list, search
    ├── admin_student_form.html     # Register / edit student form
    ├── admin_student_activity.html # One student's full history, fines & activity log (admin view)
    ├── student_id_card.html        # Printable library ID card with generated barcode
    │
    ├── admin_issue.html            # Issue-a-book screen with live ID verification
    ├── admin_return.html           # Return-a-book screen with live ID verification & fine calc
    ├── admin_transactions.html     # All circulation transactions, filterable by status
    ├── admin_fines.html            # Fines list, mark as paid
    ├── admin_reservations.html     # Reservation queue overview
    │
    ├── student_login.html          # Student login form
    ├── student_dashboard.html      # Student dashboard: current loans, fines, quick stats
    ├── student_browse.html         # Browse/search catalog, reserve unavailable books
    ├── student_history.html        # Student's own borrowing history
    ├── student_fines.html          # Student's own fines
    ├── student_activity.html       # Student's own activity timeline
    └── student_profile.html        # Edit contact info & change password
```

## Key routes (for reference)

| Route                              | Who   | Purpose                                 |
|-------------------------------------|-------|------------------------------------------|
| `/`                                  | Guest | Landing page                             |
| `/admin/login`, `/student/login`     | Guest | Separate login forms                     |
| `/api/lookup/<code>`                 | Admin | Automatic ID verification (AJAX)         |
| `/admin/dashboard`                   | Admin | Live stats & activity feed               |
| `/admin/books`, `/admin/books/add`   | Admin | Book catalog management                  |
| `/admin/students`, `/admin/students/add` | Admin | Student registration & management    |
| `/admin/students/card/<id>`          | Admin | Printable barcode ID card                |
| `/admin/students/activity/<id>`      | Admin | Full per-student history & activity      |
| `/admin/issue`, `/admin/return`      | Admin | Circulation with live ID verification    |
| `/admin/transactions`                | Admin | All loan records, filterable             |
| `/admin/fines`                       | Admin | Fine tracking & payment                  |
| `/admin/reservations`                | Admin | Reservation queue                        |
| `/student/dashboard`                 | Student | Current loans & fines                  |
| `/student/browse`                    | Student | Search catalog & reserve books          |
| `/student/history`, `/student/fines`, `/student/activity` | Student | Personal records |
| `/student/profile`                   | Student | Update contact info / password           |

## Notes on customizing

- Loan period (default 14 days) and fine-per-day (default ₹5) are stored in
  the `settings` table inside `library.db`, or edit the seed values in
  `database.py`.
- To reset all data, delete `library.db` and restart the app — it will be
  recreated with fresh demo data.
