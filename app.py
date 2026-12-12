import io
import csv
import sqlite3
from datetime import datetime, date
from functools import wraps
from flask import Flask, render_template_string, request, redirect, url_for, session, flash, send_file, g
from werkzeug.security import generate_password_hash, check_password_hash
import openpyxl

app = Flask(__name__)
app.secret_key = 'critictech-secret-key-change-in-prod'
DB_PATH = 'critictech.db'

def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(error):
    db_conn = g.pop('db', None)
    if db_conn is not None:
        db_conn.close()

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        full_name TEXT NOT NULL,
        email TEXT,
        password_hash TEXT NOT NULL,
        role TEXT DEFAULT 'EMPLOYEE',
        department TEXT DEFAULT 'Engineering',
        designation TEXT DEFAULT 'Developer',
        is_active INTEGER DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS attendance (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        date TEXT NOT NULL,
        check_in TEXT,
        check_out TEXT,
        working_hours REAL DEFAULT 0.0,
        status TEXT DEFAULT 'PRESENT',
        notes TEXT,
        FOREIGN KEY (user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS attendance_corrections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        date TEXT NOT NULL,
        requested_check_in TEXT NOT NULL,
        requested_check_out TEXT NOT NULL,
        reason TEXT NOT NULL,
        status TEXT DEFAULT 'PENDING',
        FOREIGN KEY (user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS availability (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        date TEXT NOT NULL,
        status TEXT DEFAULT 'FULL_DAY',
        expected_hours REAL DEFAULT 8.0,
        time_slot TEXT DEFAULT '09:30 AM - 06:30 PM',
        FOREIGN KEY (user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS leaves (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        start_date TEXT NOT NULL,
        end_date TEXT NOT NULL,
        leave_type TEXT DEFAULT 'FULL_DAY',
        reason TEXT NOT NULL,
        status TEXT DEFAULT 'PENDING',
        FOREIGN KEY (user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        description TEXT,
        assigned_to_id INTEGER NOT NULL,
        priority TEXT DEFAULT 'MEDIUM',
        deadline TEXT,
        status TEXT DEFAULT 'PENDING',
        FOREIGN KEY (assigned_to_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        date TEXT NOT NULL,
        summary TEXT NOT NULL,
        blockers TEXT,
        FOREIGN KEY (user_id) REFERENCES users(id)
    );
    """)
    admin = cur.execute("SELECT id FROM users WHERE username = ?", ('admin',)).fetchone()
    if not admin:
        cur.execute(
            "INSERT INTO users (username, full_name, email, password_hash, role, department, designation) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ('admin', 'Super Admin', 'admin@critictech.com', generate_password_hash('admin123'), 'SUPER_ADMIN', 'Management', 'Admin')
        )
    conn.commit()
    conn.close()

def calc_hours(in_str, out_str):
    try:
        in_dt = datetime.strptime(in_str.strip(), '%I:%M %p')
        out_dt = datetime.strptime(out_str.strip(), '%I:%M %p')
        return round(max(0.0, (out_dt - in_dt).total_seconds() / 3600.0), 2)
    except Exception:
        return 0.0

def current_user():
    uid = session.get('user_id')
    if not uid:
        return None
    return get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()

def is_privileged(u):
    return u and u['role'] in ('SUPER_ADMIN', 'MANAGER')

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        u = current_user()
        if not u or not u['is_active']:
            session.clear()
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

def manager_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        u = current_user()
        if not is_privileged(u):
            flash('Manager or Admin access required.', 'danger')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return decorated

BASE_HTML = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>CriticTech Portal</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css" rel="stylesheet">
  <style>
    body { background-color: #f4f6fb; }
    .sidebar { min-height: 100vh; background: #0f172a; color: #fff; }
    .sidebar a { color: #cbd5e1; text-decoration: none; padding: 10px 14px; display: block; border-radius: 8px; margin-bottom: 4px; }
    .sidebar a:hover, .sidebar a.active { background: #2563eb; color: #fff; }
    .card { border: none; border-radius: 12px; box-shadow: 0 2px 8px rgba(15,23,42,0.06); }
  </style>
</head>
<body>
{% if not user %}
  <div class="container d-flex justify-content-center align-items-center min-vh-100">
    <div class="card p-4" style="max-width: 400px; width: 100%;">
      <div class="text-center mb-3">
        <span class="badge bg-primary fs-5 px-3 py-2 mb-2">CT</span>
        <h4 class="fw-bold mb-0">CriticTech Solutions</h4>
        <small class="text-muted">Attendance & Work Management Portal</small>
      </div>
      {% with messages = get_flashed_messages(with_categories=true) %}
        {% for cat, msg in messages %}
          <div class="alert alert-{{ cat }} py-2">{{ msg }}</div>
        {% endfor %}
      {% endwith %}
      <form method="post" action="{{ url_for('login') }}">
        <div class="mb-3"><label class="form-label fw-semibold">Username</label><input type="text" name="username" class="form-control" required></div>
        <div class="mb-3"><label class="form-label fw-semibold">Password</label><input type="password" name="password" class="form-control" required></div>
        <button class="btn btn-primary w-100 fw-semibold">Sign In</button>
      </form>
    </div>
  </div>
{% else %}
  <div class="container-fluid">
    <div class="row">
      <nav class="col-md-3 col-lg-2 sidebar p-3">
        <div class="d-flex align-items-center gap-2 pb-3 mb-3 border-bottom border-secondary">
          <span class="badge bg-primary fs-6">CT</span>
          <div><div class="fw-bold">CriticTech</div><small class="text-secondary">{{ 'Team Workspace' if user['role'] in ('SUPER_ADMIN', 'MANAGER') else 'Employee Workspace' }}</small></div>
        </div>
        <a href="{{ url_for('dashboard') }}" class="{{ 'active' if tab=='dashboard' else '' }}"><i class="bi bi-speedometer2 me-2"></i>Dashboard</a>
        <a href="{{ url_for('attendance_page') }}" class="{{ 'active' if tab=='attendance' else '' }}"><i class="bi bi-clock me-2"></i>My Attendance</a>
        <a href="{{ url_for('availability_page') }}" class="{{ 'active' if tab=='availability' else '' }}"><i class="bi bi-calendar-check me-2"></i>My Availability</a>
        <a href="{{ url_for('leaves_page') }}" class="{{ 'active' if tab=='leaves' else '' }}"><i class="bi bi-calendar-x me-2"></i>My Leaves</a>
        <a href="{{ url_for('tasks_page') }}" class="{{ 'active' if tab=='tasks' else '' }}"><i class="bi bi-check2-square me-2"></i>My Tasks</a>
        <a href="{{ url_for('reports_page') }}" class="{{ 'active' if tab=='reports' else '' }}"><i class="bi bi-journal-text me-2"></i>My Daily Updates</a>
        {% if user['role'] in ('SUPER_ADMIN', 'MANAGER') %}
          <a href="{{ url_for('team_page') }}" class="{{ 'active' if tab=='team' else '' }}"><i class="bi bi-people me-2"></i>Team & Roles</a>
          <a href="{{ url_for('exports_page') }}" class="{{ 'active' if tab=='exports' else '' }}"><i class="bi bi-download me-2"></i>Export Reports</a>
        {% endif %}
        <a href="{{ url_for('profile_page') }}" class="{{ 'active' if tab=='profile' else '' }}"><i class="bi bi-person-gear me-2"></i>My Profile</a>
        <hr class="border-secondary">
        <a href="{{ url_for('logout') }}" class="text-danger"><i class="bi bi-box-arrow-right me-2"></i>Logout</a>
      </nav>

      <main class="col-md-9 col-lg-10 p-4">
        <div class="d-flex justify-content-between align-items-center mb-4">
          <h3 class="fw-bold mb-0 text-capitalize">{{ tab }}</h3>
          <div>
            <span class="fw-semibold me-2">{{ user['full_name'] }}</span>
            <span class="badge bg-primary">{{ user['role'] }}</span>
          </div>
        </div>
        {% with messages = get_flashed_messages(with_categories=true) %}
          {% for cat, msg in messages %}
            <div class="alert alert-{{ cat }} alert-dismissible fade show">{{ msg }}<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>
          {% endfor %}
        {% endwith %}
        {{ content|safe }}
      </main>
    </div>
  </div>
{% endif %}
<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"></script>
</body>
</html>
"""

def render_page(tab, content_html):
    return render_template_string(BASE_HTML, user=current_user(), tab=tab, content=content_html)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u = get_db().execute("SELECT * FROM users WHERE username = ? AND is_active = 1", (request.form['username'].strip(),)).fetchone()
        if u and check_password_hash(u['password_hash'], request.form['password']):
            session['user_id'] = u['id']
            return redirect(url_for('dashboard'))
        flash('Invalid username, password, or deactivated account.', 'danger')
    return render_template_string(BASE_HTML, user=None, tab='login', content='')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/')
@login_required
def dashboard():
    u = current_user()
    conn = get_db()
    today_str = str(date.today())
    my_att = conn.execute("SELECT * FROM attendance WHERE user_id = ? AND date = ? ORDER BY id DESC", (u['id'], today_str)).fetchone()

    att_info = "You haven't checked in today."
    if my_att and my_att['check_in']:
        att_info = f"Checked in at {my_att['check_in']} ({my_att['status']})"
        if my_att['check_out']:
            att_info += f" • Checked out at {my_att['check_out']} ({my_att['working_hours']} hrs)"

    if is_privileged(u):
        total_emp = conn.execute("SELECT COUNT(*) FROM users WHERE is_active = 1").fetchone()[0]
        present_today = conn.execute("SELECT COUNT(*) FROM attendance WHERE date = ?", (today_str,)).fetchone()[0]
        pending_leaves = conn.execute("SELECT COUNT(*) FROM leaves WHERE status = 'PENDING'").fetchone()[0]
        open_tasks = conn.execute("SELECT COUNT(*) FROM tasks WHERE status != 'COMPLETED'").fetchone()[0]
        stats_html = render_template_string("""
        <div class="row g-3">
          <div class="col-md-3"><div class="card p-3"><small class="text-muted">Active Team</small><h2 class="fw-bold mb-0">{{ total_emp }}</h2></div></div>
          <div class="col-md-3"><div class="card p-3"><small class="text-muted">Checked In Today</small><h2 class="fw-bold text-success mb-0">{{ present_today }}</h2></div></div>
          <div class="col-md-3"><div class="card p-3"><small class="text-muted">Pending Leaves</small><h2 class="fw-bold text-warning mb-0">{{ pending_leaves }}</h2></div></div>
          <div class="col-md-3"><div class="card p-3"><small class="text-muted">Open Tasks</small><h2 class="fw-bold text-primary mb-0">{{ open_tasks }}</h2></div></div>
        </div>
        """, total_emp=total_emp, present_today=present_today, pending_leaves=pending_leaves, open_tasks=open_tasks)
    else:
        my_open_tasks = conn.execute("SELECT COUNT(*) FROM tasks WHERE assigned_to_id = ? AND status != 'COMPLETED'", (u['id'],)).fetchone()[0]
        my_pending_leaves = conn.execute("SELECT COUNT(*) FROM leaves WHERE user_id = ? AND status = 'PENDING'", (u['id'],)).fetchone()[0]
        my_hours_today = my_att['working_hours'] if my_att else 0.0
        stats_html = render_template_string("""
        <div class="row g-3">
          <div class="col-md-4"><div class="card p-3"><small class="text-muted">Today's Logged Hours</small><h2 class="fw-bold text-success mb-0">{{ my_hours_today }}h</h2></div></div>
          <div class="col-md-4"><div class="card p-3"><small class="text-muted">My Open Tasks</small><h2 class="fw-bold text-primary mb-0">{{ my_open_tasks }}</h2></div></div>
          <div class="col-md-4"><div class="card p-3"><small class="text-muted">My Pending Leaves</small><h2 class="fw-bold text-warning mb-0">{{ my_pending_leaves }}</h2></div></div>
        </div>
        """, my_hours_today=my_hours_today, my_open_tasks=my_open_tasks, my_pending_leaves=my_pending_leaves)

    punch_html = render_template_string("""
    <div class="card p-3 mb-4">
      <div class="d-flex flex-wrap justify-content-between align-items-center gap-3">
        <div>
          <h5 class="fw-bold mb-1">My Attendance ({{ today }})</h5>
          <div class="text-muted">{{ att_info }}</div>
        </div>
        <div class="d-flex gap-2">
          <form method="post" action="{{ url_for('check_in') }}" class="d-flex gap-2">
            <select name="status" class="form-select form-select-sm"><option value="PRESENT">Office</option><option value="REMOTE">Remote / WFH</option></select>
            <input type="text" name="notes" class="form-control form-control-sm" placeholder="Work note">
            <button class="btn btn-success btn-sm px-3" {{ 'disabled' if (my_att and my_att['check_in'] and not my_att['check_out']) else '' }}>Check In</button>
          </form>
          <form method="post" action="{{ url_for('check_out') }}">
            <button class="btn btn-danger btn-sm px-3" {{ '' if (my_att and my_att['check_in'] and not my_att['check_out']) else 'disabled' }}>Check Out</button>
          </form>
        </div>
      </div>
    </div>
    """, today=today_str, att_info=att_info, my_att=my_att)

    return render_page('dashboard', punch_html + stats_html)

@app.route('/check-in', methods=['POST'])
@login_required
def check_in():
    u = current_user()
    conn = get_db()
    today_str = str(date.today())
    if conn.execute("SELECT id FROM attendance WHERE user_id = ? AND date = ? AND check_out IS NULL", (u['id'], today_str)).fetchone():
        flash('You are already checked in. Please check out first.', 'warning')
    else:
        conn.execute(
            "INSERT INTO attendance (user_id, date, check_in, status, notes) VALUES (?, ?, ?, ?, ?)",
            (u['id'], today_str, datetime.now().strftime('%I:%M %p'), request.form.get('status', 'PRESENT'), request.form.get('notes', ''))
        )
        conn.commit()
        flash('Checked in successfully!', 'success')
    return redirect(url_for('dashboard'))

@app.route('/check-out', methods=['POST'])
@login_required
def check_out():
    u = current_user()
    conn = get_db()
    today_str = str(date.today())
    att = conn.execute("SELECT * FROM attendance WHERE user_id = ? AND date = ? AND check_out IS NULL ORDER BY id DESC", (u['id'], today_str)).fetchone()
    if att and att['check_in'] and not att['check_out']:
        out_str = datetime.now().strftime('%I:%M %p')
        hours = calc_hours(att['check_in'], out_str)
        conn.execute("UPDATE attendance SET check_out = ?, working_hours = ? WHERE id = ?", (out_str, hours, att['id']))
        conn.commit()
        flash(f'Checked out! Total hours: {hours}h', 'success')
    return redirect(url_for('dashboard'))

@app.route('/attendance', methods=['GET', 'POST'])
@login_required
def attendance_page():
    u = current_user()
    conn = get_db()
    priv = is_privileged(u)
    if request.method == 'POST':
        conn.execute(
            "INSERT INTO attendance_corrections (user_id, date, requested_check_in, requested_check_out, reason) VALUES (?, ?, ?, ?, ?)",
            (u['id'], request.form['date'], request.form['requested_check_in'].strip(), request.form['requested_check_out'].strip(), request.form['reason'].strip())
        )
        conn.commit()
        flash('Time correction request submitted!', 'success')
        return redirect(url_for('attendance_page'))

    q_name = request.args.get('q', '').strip()
    q_date = request.args.get('date', '').strip()
    sql = "SELECT a.*, u.full_name FROM attendance a JOIN users u ON a.user_id = u.id WHERE 1=1"
    params = []
    if not priv:
        sql += " AND a.user_id = ?"
        params.append(u['id'])
    elif q_name:
        sql += " AND u.full_name LIKE ?"
        params.append(f"%{q_name}%")
    if q_date:
        sql += " AND a.date = ?"
        params.append(q_date)
    sql += " ORDER BY a.id DESC"
    logs = conn.execute(sql, params).fetchall()

    if priv:
        corrections = conn.execute("SELECT c.*, u.full_name FROM attendance_corrections c JOIN users u ON c.user_id = u.id ORDER BY c.id DESC").fetchall()
    else:
        corrections = conn.execute("SELECT c.*, u.full_name FROM attendance_corrections c JOIN users u ON c.user_id = u.id WHERE c.user_id = ? ORDER BY c.id DESC", (u['id'],)).fetchall()

    html = render_template_string("""
    <div class="card p-3 mb-4">
      <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
        <h5 class="fw-bold mb-0">{{ 'Team Attendance Logs' if priv else 'My Attendance Logs' }}</h5>
        <form method="get" class="d-flex gap-2">
          {% if priv %}<input type="text" name="q" value="{{ q_name }}" class="form-control form-control-sm" placeholder="Search employee...">{% endif %}
          <input type="date" name="date" value="{{ q_date }}" class="form-control form-control-sm">
          <button class="btn btn-primary btn-sm">Filter</button>
          <a href="{{ url_for('attendance_page') }}" class="btn btn-outline-secondary btn-sm">Reset</a>
        </form>
      </div>
      <div class="table-responsive">
        <table class="table table-hover align-middle">
          <thead class="table-light"><tr>{% if priv %}<th>Employee</th>{% endif %}<th>Date</th><th>Check In</th><th>Check Out</th><th>Hours</th><th>Status</th><th>Notes</th></tr></thead>
          <tbody>
            {% for a in logs %}
            <tr>
              {% if priv %}<td>{{ a['full_name'] }}</td>{% endif %}
              <td>{{ a['date'] }}</td><td>{{ a['check_in'] or '—' }}</td><td>{{ a['check_out'] or '—' }}</td>
              <td>{{ a['working_hours'] }}h</td><td><span class="badge bg-{{ 'success' if a['status']=='PRESENT' else 'warning' }}">{{ a['status'] }}</span></td><td>{{ a['notes'] or '—' }}</td>
            </tr>
            {% endfor %}
          </tbody>
        </table>
      </div>
    </div>

    <div class="row g-4">
      <div class="col-md-4">
        <div class="card p-3">
          <h5 class="fw-bold mb-3">Request Time Correction</h5>
          <form method="post">
            <div class="mb-2"><label class="form-label">Date</label><input type="date" name="date" value="{{ today }}" class="form-control" required></div>
            <div class="mb-2"><label class="form-label">Check-In (e.g. 09:30 AM)</label><input type="text" name="requested_check_in" placeholder="09:30 AM" class="form-control" required></div>
            <div class="mb-2"><label class="form-label">Check-Out (e.g. 06:30 PM)</label><input type="text" name="requested_check_out" placeholder="06:30 PM" class="form-control" required></div>
            <div class="mb-3"><label class="form-label">Reason</label><input type="text" name="reason" placeholder="Forgot to punch in" class="form-control" required></div>
            <button class="btn btn-primary w-100">Submit Request</button>
          </form>
        </div>
      </div>
      <div class="col-md-8">
        <div class="card p-3">
          <h5 class="fw-bold mb-3">{{ 'Time Correction Requests' if priv else 'My Time Correction Requests' }}</h5>
          <table class="table align-middle">
            <thead class="table-light"><tr>{% if priv %}<th>Employee</th>{% endif %}<th>Date</th><th>Requested Time</th><th>Reason</th><th>Status</th>{% if priv %}<th>Action</th>{% endif %}</tr></thead>
            <tbody>
              {% for c in corrections %}
              <tr>
                {% if priv %}<td>{{ c['full_name'] }}</td>{% endif %}
                <td>{{ c['date'] }}</td><td>{{ c['requested_check_in'] }} - {{ c['requested_check_out'] }}</td><td>{{ c['reason'] }}</td>
                <td><span class="badge bg-{{ 'success' if c['status']=='APPROVED' else ('danger' if c['status']=='REJECTED' else 'warning') }}">{{ c['status'] }}</span></td>
                {% if priv %}<td>
                  {% if c['status'] == 'PENDING' %}
                    <a href="{{ url_for('review_correction', cid=c['id'], decision='APPROVED') }}" class="btn btn-success btn-sm">Approve</a>
                    <a href="{{ url_for('review_correction', cid=c['id'], decision='REJECTED') }}" class="btn btn-danger btn-sm">Reject</a>
                  {% endif %}
                </td>{% endif %}
              </tr>
              {% endfor %}
            </tbody>
          </table>
        </div>
      </div>
    </div>
    """, logs=logs, corrections=corrections, priv=priv, today=str(date.today()), q_name=q_name, q_date=q_date)
    return render_page('attendance', html)

@app.route('/corrections/<int:cid>/<decision>')
@manager_required
def review_correction(cid, decision):
    conn = get_db()
    c = conn.execute("SELECT * FROM attendance_corrections WHERE id = ?", (cid,)).fetchone()
    if c and decision in ('APPROVED', 'REJECTED'):
        conn.execute("UPDATE attendance_corrections SET status = ? WHERE id = ?", (decision, cid))
        if decision == 'APPROVED':
            hours = calc_hours(c['requested_check_in'], c['requested_check_out'])
            existing = conn.execute("SELECT id FROM attendance WHERE user_id = ? AND date = ?", (c['user_id'], c['date'])).fetchone()
            if existing:
                conn.execute("UPDATE attendance SET check_in = ?, check_out = ?, working_hours = ?, notes = ? WHERE id = ?",
                             (c['requested_check_in'], c['requested_check_out'], hours, 'Corrected: ' + c['reason'], existing['id']))
            else:
                conn.execute("INSERT INTO attendance (user_id, date, check_in, check_out, working_hours, status, notes) VALUES (?, ?, ?, ?, ?, 'PRESENT', ?)",
                             (c['user_id'], c['date'], c['requested_check_in'], c['requested_check_out'], hours, 'Corrected: ' + c['reason']))
        conn.commit()
        flash(f'Correction {decision.lower()}.', 'success')
    return redirect(url_for('attendance_page'))

@app.route('/availability', methods=['GET', 'POST'])
@login_required
def availability_page():
    u = current_user()
    conn = get_db()
    priv = is_privileged(u)
    if request.method == 'POST':
        conn.execute("INSERT INTO availability (user_id, date, status, expected_hours, time_slot) VALUES (?, ?, ?, ?, ?)",
                     (u['id'], request.form['date'], request.form['status'], float(request.form['expected_hours'] or 8), request.form['time_slot']))
        conn.commit()
        flash('Availability saved!', 'success')
        return redirect(url_for('availability_page'))
    if priv:
        items = conn.execute("SELECT av.*, u.full_name FROM availability av JOIN users u ON av.user_id = u.id ORDER BY av.id DESC").fetchall()
    else:
        items = conn.execute("SELECT av.*, u.full_name FROM availability av JOIN users u ON av.user_id = u.id WHERE av.user_id = ? ORDER BY av.id DESC", (u['id'],)).fetchall()
    html = render_template_string("""
    <div class="row g-4">
      <div class="col-md-4"><div class="card p-3"><h5 class="fw-bold mb-3">Mark My Availability</h5>
        <form method="post">
          <div class="mb-2"><label class="form-label">Date</label><input type="date" name="date" value="{{ today }}" class="form-control" required></div>
          <div class="mb-2"><label class="form-label">Status</label><select name="status" class="form-select"><option value="FULL_DAY">Available Full Day</option><option value="HALF_DAY">Half Day</option><option value="REMOTE">Working Remotely</option><option value="NOT_AVAILABLE">Not Available</option></select></div>
          <div class="mb-2"><label class="form-label">Expected Hours</label><input type="number" step="0.5" name="expected_hours" value="8" class="form-control"></div>
          <div class="mb-3"><label class="form-label">Time Slot</label><input type="text" name="time_slot" value="09:30 AM - 06:30 PM" class="form-control"></div>
          <button class="btn btn-primary w-100">Save</button>
        </form></div></div>
      <div class="col-md-8"><div class="card p-3"><h5 class="fw-bold mb-3">{{ 'Team Availability' if priv else 'My Availability History' }}</h5>
        <table class="table"><thead class="table-light"><tr>{% if priv %}<th>Employee</th>{% endif %}<th>Date</th><th>Status</th><th>Slot</th><th>Hours</th></tr></thead>
          <tbody>{% for x in items %}<tr>{% if priv %}<td>{{ x['full_name'] }}</td>{% endif %}<td>{{ x['date'] }}</td><td><span class="badge bg-info text-dark">{{ x['status'] }}</span></td><td>{{ x['time_slot'] }}</td><td>{{ x['expected_hours'] }}h</td></tr>{% endfor %}</tbody>
        </table></div></div>
    </div>""", items=items, priv=priv, today=str(date.today()))
    return render_page('availability', html)

@app.route('/leaves', methods=['GET', 'POST'])
@login_required
def leaves_page():
    u = current_user()
    conn = get_db()
    priv = is_privileged(u)
    if request.method == 'POST':
        conn.execute("INSERT INTO leaves (user_id, start_date, end_date, leave_type, reason) VALUES (?, ?, ?, ?, ?)",
                     (u['id'], request.form['start_date'], request.form['end_date'], request.form['leave_type'], request.form['reason']))
        conn.commit()
        flash('Leave request submitted!', 'success')
        return redirect(url_for('leaves_page'))
    q_status = request.args.get('status', '').strip()
    sql = "SELECT l.*, u.full_name FROM leaves l JOIN users u ON l.user_id = u.id WHERE 1=1"
    params = []
    if not priv:
        sql += " AND l.user_id = ?"
        params.append(u['id'])
    if q_status:
        sql += " AND l.status = ?"
        params.append(q_status)
    sql += " ORDER BY l.id DESC"
    leaves = conn.execute(sql, params).fetchall()
    html = render_template_string("""
    <div class="row g-4">
      <div class="col-md-4"><div class="card p-3"><h5 class="fw-bold mb-3">Apply for Leave</h5>
        <form method="post">
          <div class="mb-2"><label class="form-label">Type</label><select name="leave_type" class="form-select"><option value="FULL_DAY">Full Day</option><option value="HALF_DAY">Half Day</option><option value="EMERGENCY">Emergency</option></select></div>
          <div class="mb-2"><label class="form-label">Start Date</label><input type="date" name="start_date" class="form-control" required></div>
          <div class="mb-2"><label class="form-label">End Date</label><input type="date" name="end_date" class="form-control" required></div>
          <div class="mb-3"><label class="form-label">Reason</label><textarea name="reason" class="form-control" rows="2" required></textarea></div>
          <button class="btn btn-primary w-100">Submit Leave</button>
        </form></div></div>
      <div class="col-md-8"><div class="card p-3">
        <div class="d-flex justify-content-between align-items-center mb-3">
          <h5 class="fw-bold mb-0">{{ 'Leave Requests' if priv else 'My Leave Requests' }}</h5>
          <form method="get" class="d-flex gap-2">
            <select name="status" class="form-select form-select-sm">
              <option value="">All Status</option><option value="PENDING" {{ 'selected' if q_status=='PENDING' else '' }}>Pending</option>
              <option value="APPROVED" {{ 'selected' if q_status=='APPROVED' else '' }}>Approved</option><option value="REJECTED" {{ 'selected' if q_status=='REJECTED' else '' }}>Rejected</option>
            </select>
            <button class="btn btn-primary btn-sm">Filter</button>
          </form>
        </div>
        <table class="table align-middle"><thead class="table-light"><tr>{% if priv %}<th>Employee</th>{% endif %}<th>Dates</th><th>Type</th><th>Reason</th><th>Status</th>{% if priv %}<th>Action</th>{% endif %}</tr></thead>
          <tbody>{% for l in leaves %}<tr>{% if priv %}<td>{{ l['full_name'] }}</td>{% endif %}<td>{{ l['start_date'] }} to {{ l['end_date'] }}</td><td>{{ l['leave_type'] }}</td><td>{{ l['reason'] }}</td>
            <td><span class="badge bg-{{ 'success' if l['status']=='APPROVED' else ('danger' if l['status']=='REJECTED' else 'warning') }}">{{ l['status'] }}</span></td>
            {% if priv %}<td>
              {% if l['status'] == 'PENDING' %}
                <a href="{{ url_for('review_leave', lid=l['id'], decision='APPROVED') }}" class="btn btn-success btn-sm">Approve</a>
                <a href="{{ url_for('review_leave', lid=l['id'], decision='REJECTED') }}" class="btn btn-danger btn-sm">Reject</a>
              {% endif %}
            </td>{% endif %}</tr>{% endfor %}</tbody>
        </table></div></div>
    </div>""", leaves=leaves, priv=priv, q_status=q_status)
    return render_page('leaves', html)

@app.route('/leaves/<int:lid>/<decision>')
@manager_required
def review_leave(lid, decision):
    if decision in ('APPROVED', 'REJECTED'):
        conn = get_db()
        conn.execute("UPDATE leaves SET status = ? WHERE id = ?", (decision, lid))
        conn.commit()
        flash(f'Leave {decision.lower()}.', 'success')
    return redirect(url_for('leaves_page'))

@app.route('/tasks', methods=['GET', 'POST'])
@login_required
def tasks_page():
    u = current_user()
    conn = get_db()
    priv = is_privileged(u)
    if request.method == 'POST' and priv:
        conn.execute("INSERT INTO tasks (title, description, assigned_to_id, priority, deadline) VALUES (?, ?, ?, ?, ?)",
                     (request.form['title'], request.form['description'], int(request.form['assigned_to']), request.form['priority'], request.form['deadline']))
        conn.commit()
        flash('Task assigned!', 'success')
        return redirect(url_for('tasks_page'))

    q_text = request.args.get('q', '').strip()
    q_status = request.args.get('status', '').strip()
    sql = "SELECT t.*, u.full_name FROM tasks t JOIN users u ON t.assigned_to_id = u.id WHERE 1=1"
    params = []
    if not priv:
        sql += " AND t.assigned_to_id = ?"
        params.append(u['id'])
    elif q_text:
        sql += " AND (t.title LIKE ? OR u.full_name LIKE ?)"
        params.extend([f"%{q_text}%", f"%{q_text}%"])
    if q_status:
        sql += " AND t.status = ?"
        params.append(q_status)
    sql += " ORDER BY t.id DESC"
    tasks = conn.execute(sql, params).fetchall()
    employees = conn.execute("SELECT * FROM users WHERE is_active = 1").fetchall()

    html = render_template_string("""
    {% if priv %}
    <div class="card p-3 mb-4"><h5 class="fw-bold mb-3">Assign Task</h5>
      <form method="post" class="row g-2">
        <div class="col-md-3"><input type="text" name="title" class="form-control" placeholder="Task title" required></div>
        <div class="col-md-3"><select name="assigned_to" class="form-select" required>{% for e in employees %}<option value="{{ e['id'] }}">{{ e['full_name'] }} ({{ e['role'] }})</option>{% endfor %}</select></div>
        <div class="col-md-2"><select name="priority" class="form-select"><option>LOW</option><option selected>MEDIUM</option><option>HIGH</option><option>URGENT</option></select></div>
        <div class="col-md-2"><input type="date" name="deadline" class="form-control" required></div>
        <div class="col-md-2"><button class="btn btn-primary w-100">Assign</button></div>
        <div class="col-12"><input type="text" name="description" class="form-control" placeholder="Task details..."></div>
      </form>
    </div>
    {% endif %}
    <div class="card p-3">
      <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
        <h5 class="fw-bold mb-0">{{ 'All Tasks' if priv else 'My Assigned Tasks' }}</h5>
        <form method="get" class="d-flex gap-2">
          {% if priv %}<input type="text" name="q" value="{{ q_text }}" class="form-control form-control-sm" placeholder="Search task or member...">{% endif %}
          <select name="status" class="form-select form-select-sm">
            <option value="">All</option><option value="PENDING" {{ 'selected' if q_status=='PENDING' else '' }}>Pending</option>
            <option value="IN_PROGRESS" {{ 'selected' if q_status=='IN_PROGRESS' else '' }}>In Progress</option><option value="COMPLETED" {{ 'selected' if q_status=='COMPLETED' else '' }}>Completed</option>
          </select>
          <button class="btn btn-primary btn-sm">Filter</button>
        </form>
      </div>
      <table class="table align-middle"><thead class="table-light"><tr><th>Task</th>{% if priv %}<th>Assigned To</th>{% endif %}<th>Priority</th><th>Deadline</th><th>Status</th><th>Update</th></tr></thead>
        <tbody>{% for t in tasks %}<tr><td><strong>{{ t['title'] }}</strong><br><small class="text-muted">{{ t['description'] }}</small></td>
          {% if priv %}<td>{{ t['full_name'] }}</td>{% endif %}
          <td><span class="badge bg-secondary">{{ t['priority'] }}</span></td><td>{{ t['deadline'] or '—' }}</td>
          <td><span class="badge bg-{{ 'success' if t['status']=='COMPLETED' else 'warning' }}">{{ t['status'] }}</span></td>
          <td><a href="{{ url_for('task_status', tid=t['id'], status='IN_PROGRESS') }}" class="btn btn-outline-primary btn-sm">In Progress</a>
              <a href="{{ url_for('task_status', tid=t['id'], status='COMPLETED') }}" class="btn btn-outline-success btn-sm">Done</a></td></tr>{% endfor %}</tbody>
      </table>
    </div>""", tasks=tasks, employees=employees, priv=priv, q_text=q_text, q_status=q_status)
    return render_page('tasks', html)

@app.route('/tasks/<int:tid>/<status>')
@login_required
def task_status(tid, status):
    if status in ('PENDING', 'IN_PROGRESS', 'COMPLETED'):
        conn = get_db()
        conn.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, tid))
        conn.commit()
        flash('Task updated.', 'success')
    return redirect(url_for('tasks_page'))

@app.route('/reports', methods=['GET', 'POST'])
@login_required
def reports_page():
    u = current_user()
    conn = get_db()
    priv = is_privileged(u)
    if request.method == 'POST':
        conn.execute("INSERT INTO reports (user_id, date, summary, blockers) VALUES (?, ?, ?, ?)",
                     (u['id'], str(date.today()), request.form['summary'], request.form['blockers']))
        conn.commit()
        flash('Daily work update submitted!', 'success')
        return redirect(url_for('reports_page'))
    if priv:
        reports = conn.execute("SELECT r.*, u.full_name FROM reports r JOIN users u ON r.user_id = u.id ORDER BY r.id DESC").fetchall()
    else:
        reports = conn.execute("SELECT r.*, u.full_name FROM reports r JOIN users u ON r.user_id = u.id WHERE r.user_id = ? ORDER BY r.id DESC", (u['id'],)).fetchall()
    html = render_template_string("""
    <div class="row g-4">
      <div class="col-md-4"><div class="card p-3"><h5 class="fw-bold mb-3">Post My Daily Update</h5>
        <form method="post">
          <div class="mb-2"><label class="form-label">Work Summary</label><textarea name="summary" class="form-control" rows="4" required></textarea></div>
          <div class="mb-3"><label class="form-label">Blockers (optional)</label><input type="text" name="blockers" class="form-control"></div>
          <button class="btn btn-primary w-100">Submit Update</button>
        </form></div></div>
      <div class="col-md-8"><div class="card p-3"><h5 class="fw-bold mb-3">{{ 'Team Work Updates' if priv else 'My Past Daily Updates' }}</h5>
        {% for r in reports %}<div class="border rounded p-3 mb-2 bg-light">
          <div class="d-flex justify-content-between"><strong class="text-primary">{{ r['full_name'] }}</strong><small class="text-muted">{{ r['date'] }}</small></div>
          <p class="mb-1 mt-1">{{ r['summary'] }}</p>{% if r['blockers'] %}<small class="text-danger">Blocker: {{ r['blockers'] }}</small>{% endif %}
        </div>{% endfor %}</div></div>
    </div>""", reports=reports, priv=priv)
    return render_page('reports', html)

@app.route('/team', methods=['GET', 'POST'])
@manager_required
def team_page():
    conn = get_db()
    if request.method == 'POST':
        uname = request.form['username'].strip()
        if conn.execute("SELECT id FROM users WHERE username = ?", (uname,)).fetchone():
            flash('Username already exists.', 'danger')
        else:
            conn.execute("INSERT INTO users (username, full_name, email, password_hash, role, department, designation) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (uname, request.form['full_name'].strip(), request.form['email'].strip(), generate_password_hash(request.form['password']),
                          request.form['role'], request.form['department'], request.form['designation']))
            conn.commit()
            flash('Employee created!', 'success')
        return redirect(url_for('team_page'))
    members = conn.execute("SELECT * FROM users").fetchall()
    html = render_template_string("""
    <div class="card p-3 mb-4"><h5 class="fw-bold mb-3">Add Employee / Intern</h5>
      <form method="post" class="row g-2">
        <div class="col-md-2"><input type="text" name="username" class="form-control" placeholder="Username" required></div>
        <div class="col-md-3"><input type="text" name="full_name" class="form-control" placeholder="Full Name" required></div>
        <div class="col-md-2"><input type="email" name="email" class="form-control" placeholder="Email"></div>
        <div class="col-md-2"><input type="password" name="password" class="form-control" placeholder="Password" required></div>
        <div class="col-md-3"><select name="role" class="form-select"><option value="EMPLOYEE">Employee</option><option value="MANAGER">Manager</option><option value="SUPER_ADMIN">Super Admin</option></select></div>
        <div class="col-md-4"><input type="text" name="department" class="form-control" value="Engineering" placeholder="Department"></div>
        <div class="col-md-4"><input type="text" name="designation" class="form-control" value="Software Developer" placeholder="Designation"></div>
        <div class="col-md-4"><button class="btn btn-primary w-100">Create Account</button></div>
      </form>
    </div>
    <div class="card p-3"><h5 class="fw-bold mb-3">Team Directory & Account Controls</h5>
      <table class="table align-middle"><thead class="table-light"><tr><th>Name</th><th>Username</th><th>Role</th><th>Dept / Designation</th><th>Status</th><th>Actions</th></tr></thead>
        <tbody>{% for m in members %}<tr>
          <td>{{ m['full_name'] }}</td><td>{{ m['username'] }}</td><td><span class="badge bg-primary">{{ m['role'] }}</span></td>
          <td>{{ m['department'] }} • {{ m['designation'] }}</td>
          <td><span class="badge bg-{{ 'success' if m['is_active'] else 'danger' }}">{{ 'Active' if m['is_active'] else 'Inactive' }}</span></td>
          <td class="d-flex gap-1">
            {% if m['username'] != 'admin' %}
              <a href="{{ url_for('toggle_user', uid=m['id']) }}" class="btn btn-outline-{{ 'danger' if m['is_active'] else 'success' }} btn-sm">{{ 'Deactivate' if m['is_active'] else 'Activate' }}</a>
              <a href="{{ url_for('reset_user_pw', uid=m['id']) }}" class="btn btn-outline-secondary btn-sm">Reset PW (pass123)</a>
            {% endif %}
          </td></tr>{% endfor %}</tbody>
      </table>
    </div>""", members=members)
    return render_page('team', html)

@app.route('/team/toggle/<int:uid>')
@manager_required
def toggle_user(uid):
    conn = get_db()
    u = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if u and u['username'] != 'admin':
        conn.execute("UPDATE users SET is_active = ? WHERE id = ?", (0 if u['is_active'] else 1, uid))
        conn.commit()
        flash('User status updated.', 'success')
    return redirect(url_for('team_page'))

@app.route('/team/reset/<int:uid>')
@manager_required
def reset_user_pw(uid):
    conn = get_db()
    u = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if u and u['username'] != 'admin':
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash('pass123'), uid))
        conn.commit()
        flash(f"Password for {u['username']} reset to pass123.", 'success')
    return redirect(url_for('team_page'))

@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile_page():
    u = current_user()
    conn = get_db()
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'info':
            conn.execute("UPDATE users SET full_name = ?, email = ?, department = ?, designation = ? WHERE id = ?",
                         (request.form['full_name'].strip(), request.form['email'].strip(), request.form['department'].strip(), request.form['designation'].strip(), u['id']))
            conn.commit()
            flash('Profile updated!', 'success')
        elif action == 'password':
            if check_password_hash(u['password_hash'], request.form['current_password']):
                conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(request.form['new_password']), u['id']))
                conn.commit()
                flash('Password changed successfully!', 'success')
            else:
                flash('Current password is incorrect.', 'danger')
        return redirect(url_for('profile_page'))
    html = render_template_string("""
    <div class="row g-4">
      <div class="col-md-6"><div class="card p-3"><h5 class="fw-bold mb-3">Update Profile</h5>
        <form method="post"><input type="hidden" name="action" value="info">
          <div class="mb-2"><label class="form-label">Full Name</label><input type="text" name="full_name" value="{{ user['full_name'] }}" class="form-control" required></div>
          <div class="mb-2"><label class="form-label">Email</label><input type="email" name="email" value="{{ user['email'] or '' }}" class="form-control"></div>
          <div class="mb-2"><label class="form-label">Department</label><input type="text" name="department" value="{{ user['department'] }}" class="form-control"></div>
          <div class="mb-3"><label class="form-label">Designation</label><input type="text" name="designation" value="{{ user['designation'] }}" class="form-control"></div>
          <button class="btn btn-primary w-100">Save Changes</button>
        </form></div></div>
      <div class="col-md-6"><div class="card p-3"><h5 class="fw-bold mb-3">Change Password</h5>
        <form method="post"><input type="hidden" name="action" value="password">
          <div class="mb-2"><label class="form-label">Current Password</label><input type="password" name="current_password" class="form-control" required></div>
          <div class="mb-3"><label class="form-label">New Password</label><input type="password" name="new_password" class="form-control" required></div>
          <button class="btn btn-dark w-100">Update Password</button>
        </form></div></div>
    </div>""", user=u)
    return render_page('profile', html)

@app.route('/exports')
@manager_required
def exports_page():
    html = """
    <div class="row g-3">
      <div class="col-md-4"><div class="card p-3"><h5>Attendance Report</h5><p class="text-muted">Export check-in/out logs & hours.</p><a href="/download/attendance/csv" class="btn btn-primary btn-sm me-2">CSV</a><a href="/download/attendance/xlsx" class="btn btn-success btn-sm">Excel</a></div></div>
      <div class="col-md-4"><div class="card p-3"><h5>Leave Report</h5><p class="text-muted">Export leave applications & status.</p><a href="/download/leaves/csv" class="btn btn-primary btn-sm me-2">CSV</a><a href="/download/leaves/xlsx" class="btn btn-success btn-sm">Excel</a></div></div>
      <div class="col-md-4"><div class="card p-3"><h5>Tasks Report</h5><p class="text-muted">Export tasks & completion progress.</p><a href="/download/tasks/csv" class="btn btn-primary btn-sm me-2">CSV</a><a href="/download/tasks/xlsx" class="btn btn-success btn-sm">Excel</a></div></div>
    </div>"""
    return render_page('exports', html)

@app.route('/download/<rtype>/<fmt>')
@manager_required
def download_report(rtype, fmt):
    conn = get_db()
    if rtype == 'attendance':
        headers = ['Employee', 'Date', 'Check In', 'Check Out', 'Hours', 'Status']
        rows = [list(r) for r in conn.execute("SELECT u.full_name, a.date, a.check_in, a.check_out, a.working_hours, a.status FROM attendance a JOIN users u ON a.user_id = u.id").fetchall()]
    elif rtype == 'leaves':
        headers = ['Employee', 'Start', 'End', 'Type', 'Reason', 'Status']
        rows = [list(r) for r in conn.execute("SELECT u.full_name, l.start_date, l.end_date, l.leave_type, l.reason, l.status FROM leaves l JOIN users u ON l.user_id = u.id").fetchall()]
    else:
        headers = ['Title', 'Assigned To', 'Priority', 'Deadline', 'Status']
        rows = [list(r) for r in conn.execute("SELECT t.title, u.full_name, t.priority, t.deadline, t.status FROM tasks t JOIN users u ON t.assigned_to_id = u.id").fetchall()]

    if fmt == 'xlsx':
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(headers)
        for r in rows:
            ws.append(r)
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name=f'critictech_{rtype}.xlsx', mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    si = io.StringIO()
    writer = csv.writer(si)
    writer.writerow(headers)
    writer.writerows(rows)
    buf = io.BytesIO(si.getvalue().encode('utf-8'))
    return send_file(buf, as_attachment=True, download_name=f'critictech_{rtype}.csv', mimetype='text/csv')

if __name__ == '__main__':
    init_db()
    app.run(debug=True, port=5000)
