"""
Smart Room Assistant - "The Room Bomb" 💣

Features:
- 50-student dataset with full names, 4-digit passcodes, strikes, and total ban tracking
- Automatic JSON disk persistence (roombomb_data.json) across server restarts
- Live /admin dashboard to view all 50 students' passcodes, strikes, bans, and logs
- Max 4 hours of bookings per person per day (split however you like)
- "Are you coming?" email 30 min before start (Yes / No links)
- Check-in within 15 min of start: tap "I'm here" (= cut the fuse)
- No check-in -> BOOM 💥, room is freed, strike; 3 strikes = banned for the semester
- Room left messy -> the door board compares a "before" and "after" photo and
  reports it (POST /api/rooms/<room>/inspection) -> strike for the last booker

Pages:
  http://localhost:5000              log in with username + passcode, then booking page
                                     (e.g., anna / 1001, ben / 1002, chiara / 1003, david / 1004)
  http://localhost:5000/screen/HS 1  the door screen of a room
  http://localhost:5000/admin        full 50-student tracker (strikes, bans, passcodes, log)

Run (Windows PowerShell):
  py -m pip install flask
  $env:DEMO=1; py app.py
"""

import json
import os
import re
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage
from flask import Flask, jsonify, request, redirect, render_template_string, session

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or "room-bomb-demo-key"
app.permanent_session_lifetime = timedelta(days=30)
UNI_DOMAIN = "edu.aau.at"

# ---------------- Rules ----------------
DEMO = os.environ.get("DEMO") == "1"
MAX_HOURS_PER_DAY = 4
CONFIRM_BEFORE = timedelta(seconds=60) if DEMO else timedelta(minutes=30)
CHECKIN_WINDOW = timedelta(seconds=45) if DEMO else timedelta(minutes=15)
EARLY_CHECKIN = timedelta(seconds=20) if DEMO else timedelta(minutes=10)
HURRY_AT = timedelta(seconds=20) if DEMO else timedelta(minutes=5)
FINAL_AT = timedelta(seconds=10) if DEMO else timedelta(minutes=1)
BOOM_SHOW = timedelta(seconds=12) if DEMO else timedelta(minutes=3)
CELEBRATE = timedelta(seconds=10) if DEMO else timedelta(minutes=1)
STRIKES_FOR_BAN = 3
SEMESTER_END = datetime(2027, 2, 28, 23, 59)
BUILDING_CLOSES = (22, 0)
BASE_URL = os.environ.get("BASE_URL", "http://localhost:5000")

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "roombomb_data.json")
ROOMS = ["HS 1", "HS 2", "Study Room 3"]

# ---------------- 50-Student Seed Dataset ----------------
INITIAL_STUDENTS = [
    ("Anna", "Anna Gruber", "1001"),
    ("Ben", "Ben Steiner", "1002"),
    ("Chiara", "Chiara Rossi", "1003"),
    ("David", "David Kovac", "1004"),
    ("Elena", "Elena Novak", "1005"),
    ("Felix", "Felix Wagner", "1006"),
    ("Greta", "Greta Hofer", "1007"),
    ("Hannah", "Hannah Pichler", "1008"),
    ("Ivan", "Ivan Horvat", "1009"),
    ("Julia", "Julia Moser", "1010"),
    ("Kevin", "Kevin Berger", "1011"),
    ("Lara", "Lara Leitner", "1012"),
    ("Lukas", "Lukas Bauer", "1013"),
    ("Maya", "Maya Lindner", "1014"),
    ("Niko", "Niko Zupan", "1015"),
    ("Olivia", "Olivia Maier", "1016"),
    ("Paul", "Paul Weber", "1017"),
    ("Quinn", "Quinn Fischer", "1018"),
    ("Rosa", "Rosa Brunner", "1019"),
    ("Simon", "Simon Huber", "1020"),
    ("Tina", "Tina Kralj", "1021"),
    ("Urs", "Urs Keller", "1022"),
    ("Vera", "Vera Schwarz", "1023"),
    ("William", "William Roth", "1024"),
    ("Xenia", "Xenia Fuchs", "1025"),
    ("Yannik", "Yannik Wolf", "1026"),
    ("Zara", "Zara Lang", "1027"),
    ("Adrian", "Adrian Koller", "1028"),
    ("Bianca", "Bianca Haas", "1029"),
    ("Cedric", "Cedric Vogel", "1030"),
    ("Diana", "Diana Kern", "1031"),
    ("Emil", "Emil Ortner", "1032"),
    ("Flora", "Flora Winter", "1033"),
    ("Gabriel", "Gabriel Sommer", "1034"),
    ("Helena", "Helena Frank", "1035"),
    ("Igor", "Igor Babic", "1036"),
    ("Jana", "Jana Weiss", "1037"),
    ("Kilian", "Kilian Eder", "1038"),
    ("Leonie", "Leonie Graf", "1039"),
    ("Matteo", "Matteo Conti", "1040"),
    ("Nadine", "Nadine Seidl", "1041"),
    ("Oskar", "Oskar Brandl", "1042"),
    ("Petra", "Petra Novakova", "1043"),
    ("Rafael", "Rafael Pinto", "1044"),
    ("Sarah", "Sarah Winkler", "1045"),
    ("Tobias", "Tobias Reiter", "1046"),
    ("Ulrike", "Ulrike Zauner", "1047"),
    ("Viktor", "Viktor Toth", "1048"),
    ("Wanda", "Wanda Novak", "1049"),
    ("Xaver", "Xaver Auer", "1050"),
]


def new_user(username, full_name=None, passcode="0000"):
    return {
        "username": username,
        "full_name": full_name or username.capitalize(),
        "email": f"{username}@{UNI_DOMAIN}",
        "passcode": str(passcode),
        "strikes": 0,
        "bans_count": 0,
        "banned_until": None,
        "inbox": [],
    }


users = {}
bookings = []
booms = {}
log = []
next_id = 1


# ---------------- Persistence (Saves Everything to roombomb_data.json) ----------------
def save_state():
    serializable_users = {}
    for key, u in users.items():
        serializable_users[key] = {
            **u,
            "banned_until": u["banned_until"].isoformat() if u["banned_until"] else None,
            "inbox": [
                {**m, "time": m["time"].isoformat()}
                for m in u["inbox"][:30]
            ],
        }

    serializable_bookings = []
    for b in bookings:
        serializable_bookings.append({
            **b,
            "start": b["start"].isoformat(),
            "end": b["end"].isoformat(),
            "checked_in_at": b["checked_in_at"].isoformat() if b["checked_in_at"] else None,
        })

    serializable_booms = {
        r: [ts.isoformat(), who] for r, (ts, who) in booms.items()
    }

    payload = {
        "next_id": next_id,
        "users": serializable_users,
        "bookings": serializable_bookings,
        "booms": serializable_booms,
        "log": log[:200],
    }
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


def load_state():
    global users, bookings, booms, log, next_id
    if not os.path.exists(DATA_FILE):
        users = {
            key: new_user(key.lower(), full_name, code)
            for key, full_name, code in INITIAL_STUDENTS
        }
        save_state()
        return

    with open(DATA_FILE, "r", encoding="utf-8") as f:
        payload = json.load(f)

    next_id = payload.get("next_id", 1)
    log = payload.get("log", [])

    loaded_users = {}
    for key, u in payload.get("users", {}).items():
        loaded_users[key] = {
            **u,
            "banned_until": datetime.fromisoformat(u["banned_until"]) if u.get("banned_until") else None,
            "inbox": [
                {**m, "time": datetime.fromisoformat(m["time"])}
                for m in u.get("inbox", [])
            ],
        }
    # Ensure all 50 seed students exist even if file was partial
    for key, full_name, code in INITIAL_STUDENTS:
        if key not in loaded_users:
            loaded_users[key] = new_user(key.lower(), full_name, code)
    users = loaded_users

    loaded_bookings = []
    for b in payload.get("bookings", []):
        loaded_bookings.append({
            **b,
            "start": datetime.fromisoformat(b["start"]),
            "end": datetime.fromisoformat(b["end"]),
            "checked_in_at": datetime.fromisoformat(b["checked_in_at"]) if b.get("checked_in_at") else None,
        })
    bookings = loaded_bookings

    booms = {
        r: (datetime.fromisoformat(ts), who)
        for r, (ts, who) in payload.get("booms", {}).items()
    }


def user_by_username(username):
    username = username.strip().lower().split("@")[0]
    return next((n for n, u in users.items() if u["username"] == username), None)


def now():
    return datetime.now()


def say(msg):
    log.insert(0, f"{now():%Y-%m-%d %H:%M:%S}  {msg}")
    del log[200:]
    save_state()


# ---------------- Email ----------------
def send_email(user, subject, text, links=None):
    users[user]["inbox"].insert(0, {"time": now(), "subject": subject, "text": text, "links": links or []})
    say(f"Email to {users[user]['full_name']} ({user}): {subject}")
    host = os.environ.get("SMTP_HOST")
    if not host:
        return
    try:
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = subject, os.environ["SMTP_USER"], users[user]["email"]
        msg.set_content(text + "\n\n" + "\n".join(f"{label}: {url}" for label, url in (links or [])))
        with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", 587))) as s:
            s.starttls()
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
            s.send_message(msg)
    except Exception as e:
        say(f"Real email failed ({e}), shown in inbox only")


# ---------------- Booking helpers ----------------
def make_booking(user, room, start, end):
    global next_id
    b = {
        "id": next_id,
        "user": user,
        "room": room,
        "start": start,
        "end": end,
        "status": "booked",
        "asked": False,
        "checked_in_at": None,
    }
    next_id += 1
    bookings.append(b)
    save_state()
    return b


def active(b):
    return b["status"] in ("booked", "confirmed", "checked_in")


def hours_used_today(user):
    today = now().date()
    total = timedelta()
    for b in bookings:
        if b["user"] == user and b["start"].date() == today and b["status"] != "cancelled":
            end = b["end"] if b["status"] != "released" else b["start"] + CHECKIN_WINDOW
            total += end - b["start"]
    return total.total_seconds() / 3600


def room_is_free(room, start, end):
    return not any(b["room"] == room and active(b) and start < b["end"] and b["start"] < end for b in bookings)


def current_booking(room):
    t = now()
    for b in sorted(bookings, key=lambda x: x["start"]):
        if b["room"] == room and active(b) and b["start"] - EARLY_CHECKIN <= t < b["end"]:
            return b
    return None


def next_booking(room):
    later = [b for b in bookings if b["room"] == room and b["start"] > now() and active(b)]
    return min(later, key=lambda b: b["start"]) if later else None


def try_book(user, room, start, end):
    u = users[user]
    hours = (end - start).total_seconds() / 3600
    if u["banned_until"] and now() < u["banned_until"]:
        return f"{u['full_name']} can't book: banned until {u['banned_until']:%d %b}"
    if hours_used_today(user) + hours > MAX_HOURS_PER_DAY + 1e-9:
        return f"{u['full_name']} can't book: only {MAX_HOURS_PER_DAY - hours_used_today(user):.1f} h left today"
    closes = start.replace(hour=BUILDING_CLOSES[0], minute=BUILDING_CLOSES[1], second=0, microsecond=0)
    if end > closes:
        return f"Can't book past {closes:%H:%M}, the building closes then"
    if not room_is_free(room, start, end):
        return f"{room} is already booked then"
    b = make_booking(user, room, start, end)
    say(f"{u['full_name']} ({user}) booked {room} {start:%H:%M}–{end:%H:%M}")
    return b


def give_strike(user, reason="noshow", room=None):
    u = users[user]
    u["strikes"] += 1
    why = "left the room messy" if reason == "messy" else "no-show"
    say(f"{u['full_name']} ({user}) got a strike for {why} ({u['strikes']}/{STRIKES_FOR_BAN})")
    if u["strikes"] < STRIKES_FOR_BAN:
        if reason == "messy":
            subject = f"🧹 You got a strike for leaving {room or 'the room'} messy ({u['strikes']}/{STRIKES_FOR_BAN})"
            text = (f"Hi {u['full_name']}, the room camera found trash left behind after your booking"
                    f"{' in ' + room if room else ''}. Please leave rooms clean for the next students. "
                    f"At {STRIKES_FOR_BAN} strikes you can't book until the end of the semester.")
        else:
            subject = f"💥 You got a strike ({u['strikes']}/{STRIKES_FOR_BAN})"
            text = (f"Hi {u['full_name']}, you booked a room and didn't show up, so it was freed for others. "
                    f"At {STRIKES_FOR_BAN} strikes you can't book until the end of the semester. "
                    f"Tip: if you can't come, cancel or answer No. That never gives a strike.")
        send_email(user, subject, text)
    if u["strikes"] >= STRIKES_FOR_BAN:
        u["banned_until"] = SEMESTER_END
        u["strikes"] = 0
        u["bans_count"] = u.get("bans_count", 0) + 1
        say(f"⛔ {u['full_name']} ({user}) is BANNED until {SEMESTER_END:%d %b %Y} (Total bans: {u['bans_count']})")
        send_email(
            user,
            "You can't book rooms for the rest of the semester",
            f"Hi {u['full_name']}, you missed {STRIKES_FOR_BAN} bookings without cancelling. "
            f"You can book again after {SEMESTER_END:%d %b %Y}. (Total semester bans: {u['bans_count']})",
        )
    save_state()


def apply_rules():
    t = now()
    changed = False
    for b in bookings:
        if b["status"] == "booked" and not b["asked"] and t >= b["start"] - CONFIRM_BEFORE:
            b["asked"] = True
            changed = True
            send_email(
                b["user"],
                f"Are you coming to {b['room']} at {b['start']:%H:%M}?",
                f"You booked {b['room']} {b['start']:%H:%M}–{b['end']:%H:%M}. "
                f"Can't come? Say No: the room is freed and you get no strike. "
                f"If you don't show up, the bomb goes off 💣",
                [
                    ("Yes, I'm coming", f"{BASE_URL}/answer/{b['id']}/yes"),
                    ("No, free the room", f"{BASE_URL}/answer/{b['id']}/no"),
                ],
            )
        if b["status"] == "checked_in" and t >= b["end"]:
            b["status"] = "done"
            changed = True
        if b["status"] in ("booked", "confirmed") and t >= b["start"] + CHECKIN_WINDOW:
            b["status"] = "released"
            booms[b["room"]] = (t, b["user"])
            changed = True
            say(f"💥 BOOM in {b['room']}: {users[b['user']]['full_name']} ({b['user']}) did not show up, room is free")
            give_strike(b["user"])
    if changed:
        save_state()


@app.before_request
def before():
    apply_rules()


# ---------------- What the door screen shows ----------------
def screen_state(room):
    t = now()
    b = current_booking(room)
    base = {"room": room, "window": CHECKIN_WINDOW.total_seconds()}

    if b and b["status"] == "checked_in":
        full_name = users[b["user"]]["full_name"]
        times = f"{b['start']:%H:%M}–{b['end']:%H:%M}"
        if t - b["checked_in_at"] < CELEBRATE:
            left_then = (b["start"] + CHECKIN_WINDOW - b["checked_in_at"]).total_seconds()
            if b["checked_in_at"] <= b["start"] + CHECKIN_WINDOW / 3:
                return base | dict(state="defused", color="red", user=full_name,
                                   title="Defused! 🎉", line1=f"Welcome {full_name}, right on time!", line2=times)
            if left_then <= FINAL_AT.total_seconds():
                return base | dict(state="close", color="red", user=full_name,
                                   title="Phew! 😅", line1=f"That was close, {full_name}!", line2=times)
            return base | dict(state="late", color="red", user=full_name,
                               title="You're late! 😤", line1=f"Next time be on time, {full_name}", line2=times)
        return base | dict(state="in_use", color="red", user=full_name,
                           title="In use", line1=f"Booked by {full_name}", line2=times)

    if b:
        full_name = users[b["user"]]["full_name"]
        times = f"{b['start']:%H:%M}–{b['end']:%H:%M}"
        if t < b["start"]:
            return base | dict(state="waiting", color="yellow", user=full_name, title="Starting soon",
                               line1=f"{full_name} · {times}", line2="Tap \"I'm here\" when you arrive",
                               seconds_left=CHECKIN_WINDOW.total_seconds())
        left = (b["start"] + CHECKIN_WINDOW - t).total_seconds()
        if left <= FINAL_AT.total_seconds():
            state, title = "final", f"LAST CHANCE, {full_name.upper()}!"
        elif left <= HURRY_AT.total_seconds():
            state, title = "hurry", f"Hurry up, {full_name}!"
        else:
            state, title = "fuse", f"{full_name}, defuse me!"
        return base | dict(state=state, color="yellow", user=full_name, title=title,
                           line1=f"Booked {times}", line2="Tap \"I'm here\" to cut the fuse", seconds_left=left)

    n = next_booking(room)
    if n and n["start"].date() == t.date():
        free_line = f"Free now until {n['start']:%H:%M} (next: {users[n['user']]['full_name']})"
    else:
        free_line = f"Free now until {BUILDING_CLOSES[0]:02d}:{BUILDING_CLOSES[1]:02d} (building closes)"
    if room in booms and t - booms[room][0] < BOOM_SHOW:
        who = users[booms[room][1]]["full_name"]
        return base | dict(state="boom", color="green", user=who, title="BOOM! 💥",
                           line1=f"Ghost booking! {who} didn't show up and got a strike", line2=free_line)
    return base | dict(state="sleepy", color="green", user=None, title="Free",
                       line1="Zzz… tap to book", line2=free_line)


# ---------------- API for the Infineon / XIAO board ----------------
@app.get("/api/rooms/<room>/screen")
def api_screen(room):
    if room not in ROOMS:
        return jsonify(error="unknown room"), 404
    return jsonify(screen_state(room))


@app.post("/api/rooms/<room>/checkin")
def checkin(room):
    b = current_booking(room)
    if not b or b["status"] == "checked_in":
        return jsonify(ok=False, message="Nothing to check in right now"), 400
    b["status"], b["checked_in_at"] = "checked_in", max(now(), b["start"])
    say(f"✂️ {users[b['user']]['full_name']} cut the fuse in {room} (checked in)")
    return jsonify(ok=True)


@app.post("/api/rooms/<room>/checkout")
def checkout(room):
    """The board calls this when someone taps "I'm leaving": the booking ends now."""
    b = current_booking(room)
    if not b or b["status"] != "checked_in":
        return jsonify(ok=False, message="Nobody is checked in right now"), 400
    b["end"], b["status"] = now(), "done"
    say(f"👋 {users[b['user']]['full_name']} left {room} (checked out)")
    return jsonify(ok=True, user=b["user"])


@app.get("/api/rooms/<room>/camera")
def api_camera(room):
    """For the camera board: the booking that is about to start / running now.
    starts_in / ends_in are seconds from now (negative = already passed)."""
    if room not in ROOMS:
        return jsonify(error="unknown room"), 404
    b = current_booking(room)
    if not b:
        return jsonify(booking_id=0)
    return jsonify(booking_id=b["id"], user=users[b["user"]]["full_name"], status=b["status"],
                   starts_in=(b["start"] - now()).total_seconds(),
                   ends_in=(b["end"] - now()).total_seconds())


@app.post("/api/rooms/<room>/inspection")
def inspection(room):
    """The camera board compared the 'before' photo (start of the booking) with the
    'after' photo (end of the booking).
    Body: {"booking_id": 7, "messy": true/false, "trash_items": 3}
    Messy -> strike for the person who booked. No-shows are not inspected."""
    if room not in ROOMS:
        return jsonify(ok=False, message="unknown room"), 404
    data = request.get_json(silent=True) or {}
    messy = bool(data.get("messy"))
    items = int(data.get("trash_items", 0))
    bid = int(data.get("booking_id", 0))
    if bid:
        b = next((x for x in bookings if x["id"] == bid and x["room"] == room), None)
    else:   # no id: the last finished booking of this room
        done = [x for x in bookings if x["room"] == room and x["status"] == "done"
                and not x.get("inspected") and now() - x["end"] < timedelta(minutes=30)]
        b = max(done, key=lambda x: x["end"]) if done else None
    if not b:
        say(f"🧹 Inspection of {room}: {'messy' if messy else 'clean'}, but no booking to blame")
        return jsonify(ok=True, used=False, user=None, strike=False)
    used = b["status"] in ("done", "checked_in") or b.get("checked_in_at") is not None
    if not used or b.get("inspected"):
        return jsonify(ok=True, used=used, user=users[b["user"]]["full_name"], strike=False)
    b["inspected"], b["messy"], b["trash_items"] = True, messy, items
    name = users[b["user"]]["full_name"]
    if messy:
        say(f"🧹 {room} was left MESSY by {name} ({items} items found)")
        give_strike(b["user"], reason="messy", room=room)
    else:
        say(f"✨ {room} was left clean by {name}")
        save_state()
    return jsonify(ok=True, used=True, user=name, strike=messy,
                   strikes=users[b["user"]]["strikes"], max_strikes=STRIKES_FOR_BAN)


@app.post("/api/rooms/<room>/book_now")
def api_book_now(room):
    data = request.get_json(silent=True) or {}
    user = data.get("user") or request.form.get("user", "Anna")
    passcode = str(data.get("passcode", "")).strip()
    if user not in users:
        return jsonify(ok=False, message="Unknown student"), 400
    if passcode and passcode != users[user]["passcode"]:
        return jsonify(ok=False, message="Wrong passcode"), 403
    n = next_booking(room)
    closes = now().replace(hour=BUILDING_CLOSES[0], minute=BUILDING_CLOSES[1], second=0, microsecond=0)
    end = min(now() + timedelta(hours=1), n["start"] if n else closes, closes)
    result = try_book(user, room, now(), end)
    if isinstance(result, str):
        say(result)
        return jsonify(ok=False, message=result), 400
    result["status"], result["checked_in_at"] = "checked_in", now() - CELEBRATE
    save_state()
    return jsonify(ok=True)


# ---------------- Actions from email links and the booking page ----------------
@app.get("/answer/<int:bid>/<answer>")
def answer(bid, answer):
    b = next((x for x in bookings if x["id"] == bid), None)
    if b and b["status"] in ("booked", "confirmed"):
        if answer == "yes":
            b["status"] = "confirmed"
            say(f"{users[b['user']]['full_name']} answered Yes: coming to {b['room']}")
        else:
            b["status"] = "cancelled"
            say(f"{users[b['user']]['full_name']} answered No: {b['room']} is free again (no strike)")
    return redirect("/")


# ---------------- Log in with the uni account + passcode ----------------
LOGIN = """
<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<title>Log in · Room Bomb</title>
<style>
 body{font-family:system-ui;margin:0;min-height:100vh;display:grid;place-items:center;background:#1f9d55}
 .box{background:#fff;border-radius:16px;padding:24px;width:min(92vw,400px);box-shadow:0 10px 30px #0003}
 h1{margin:0 0 4px}label{display:block;margin-top:12px;font-weight:600}
 .row{display:flex;align-items:center;gap:6px}.row span{color:#555;white-space:nowrap}
 input{width:100%;font-size:16px;padding:10px;border:1px solid #ccc;border-radius:8px;box-sizing:border-box}
 button{width:100%;margin-top:16px;font-size:17px;padding:12px;border:0;border-radius:10px;background:#111;color:#fff;cursor:pointer}
 .err{color:#c00;margin-top:10px;font-weight:600}.small{font-size:13px;color:#555;margin-top:14px;line-height:1.4}
</style>
<div class=box>
 <h1>💣 Room Bomb</h1>
 <p>Log in with your university username and 4-digit passcode.</p>
 <form method=post action=/login>
  <label>Uni username <div class=row><input name=username placeholder="e.g. anna" required autofocus><span>@{{domain}}</span></div></label>
  <label>Passcode <input name=password type=password inputmode=numeric placeholder="4-digit passcode" required></label>
  <button>Log in</button>
 </form>
 <p class=small>
  Sample accounts: <b>anna</b> (1001), <b>ben</b> (1002), <b>chiara</b> (1003), <b>david</b> (1004) … up to 50 students.<br>
  <a href=/admin>View all 50 students &amp; passcodes →</a>
 </p>
 {% if error %}<p class=err>{{error}}</p>{% endif %}
</div>
"""


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"].strip().lower().split("@")[0]
        passcode = request.form["password"].strip()
        if not re.fullmatch(r"[a-z0-9._-]{2,40}", username):
            return render_template_string(LOGIN, domain=UNI_DOMAIN, error="Please enter a valid uni username.")
        name = user_by_username(username)
        if not name:
            return render_template_string(LOGIN, domain=UNI_DOMAIN, error=f"Student '{username}' is not in the 50-student registry.")
        if users[name]["passcode"] != passcode:
            say(f"Failed login attempt for {users[name]['full_name']} ({username})")
            return render_template_string(LOGIN, domain=UNI_DOMAIN, error="Wrong passcode. Check /admin for the student passcode list.")
        session.permanent = True
        session["user"] = name
        say(f"{users[name]['full_name']} ({username}) logged in")
        return redirect("/")
    return render_template_string(LOGIN, domain=UNI_DOMAIN, error=None)


@app.get("/logout")
def logout():
    session.pop("user", None)
    return redirect("/login")


def logged_in():
    name = session.get("user")
    return name if name in users else None


@app.post("/book")
def book():
    user, room = logged_in(), request.form["room"]
    if not user:
        return redirect("/login")
    start = now() + timedelta(minutes=float(request.form["in_minutes"]))
    end = start + timedelta(hours=float(request.form["hours"]))
    result = try_book(user, room, start, end)
    if isinstance(result, str):
        say(result)
    return redirect("/")


@app.post("/cancel/<int:bid>")
def cancel(bid):
    b = next((x for x in bookings if x["id"] == bid), None)
    if b and b["user"] == logged_in() and b["status"] in ("booked", "confirmed"):
        b["status"] = "cancelled"
        say(f"{users[b['user']]['full_name']} cancelled {b['room']} (no strike)")
    return redirect("/")


# ---------------- Admin / 50-Student Tracker Page ----------------
ADMIN_PAGE = """
<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<title>Admin Tracker · Room Bomb</title>
<style>
 body{font-family:system-ui;margin:16px;max-width:1050px}
 table{width:100%;border-collapse:collapse;margin-top:12px;font-size:14px}
 th,td{border:1px solid #ddd;padding:8px 10px;text-align:left}
 th{background:#111;color:#fff;position:sticky;top:0}
 tr:nth-child(even){background:#f9f9f9}
 .banned{background:#ffe5e5!important;color:#a00;font-weight:700}
 .warn{background:#fff7db!important}
 .pill{display:inline-block;padding:2px 8px;border-radius:99px;font-size:12px;font-weight:700}
 .p-ok{background:#d4f7e2;color:#116b38}.p-ban{background:#ffd6d6;color:#a00}
 pre{background:#111;color:#b9f5d8;padding:12px;border-radius:8px;max-height:300px;overflow:auto;white-space:pre-wrap}
</style>
<h1>📋 Room Bomb — 50-Student Registry &amp; Ban Tracker</h1>
<p><a href=/>← Back to Booking Page</a> · Data persisted automatically to <code>roombomb_data.json</code></p>

<table>
 <thead>
  <tr>
   <th>#</th>
   <th>Full Name</th>
   <th>Username</th>
   <th>Email</th>
   <th>Passcode</th>
   <th>Current Strikes</th>
   <th>Total Bans</th>
   <th>Status</th>
  </tr>
 </thead>
 <tbody>
 {% for key, u in students %}
  {% set is_banned = u.banned_until and now < u.banned_until %}
  <tr class="{{ 'banned' if is_banned else ('warn' if u.strikes > 0 else '') }}">
   <td>{{ loop.index }}</td>
   <td>{{ u.full_name }}</td>
   <td><b>{{ u.username }}</b></td>
   <td>{{ u.email }}</td>
   <td><code>{{ u.passcode }}</code></td>
   <td>{{ u.strikes }} / {{ max_strikes }}</td>
   <td><b>{{ u.bans_count }}</b></td>
   <td>
    {% if is_banned %}
     <span class="pill p-ban">BANNED until {{ u.banned_until.strftime('%d %b %Y') }}</span>
    {% else %}
     <span class="pill p-ok">Active</span>
    {% endif %}
   </td>
  </tr>
 {% endfor %}
 </tbody>
</table>

<h2>Full System Audit Log</h2>
<pre>{{ log|join('\\n') }}</pre>
"""


@app.get("/admin")
def admin_tracker():
    ordered = sorted(users.items(), key=lambda kv: kv[1]["passcode"])
    return render_template_string(ADMIN_PAGE, students=ordered, now=now(), max_strikes=STRIKES_FOR_BAN, log=log)


# ---------------- Booking page ----------------
PAGE = """
<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<script>
 let busy = false, changed = false;
 document.addEventListener('focusin', e => { if (e.target.matches('input,select')) busy = true; });
 document.addEventListener('focusout', () => { busy = false; });
 document.addEventListener('input', () => { changed = true; });
 setInterval(() => { if (!busy && !changed) location.reload(); }, 3000);
</script>
<title>Room Assistant</title>
<style>
 body{font-family:system-ui;margin:16px;max-width:960px}
 .rooms{display:flex;gap:12px;flex-wrap:wrap}
 .room{flex:1;min-width:220px;padding:14px;border-radius:14px;color:#fff;text-decoration:none}
 .green{background:#1f9d55}.yellow{background:#e8a317;color:#111}.red{background:#d64545}
 .card{border:1px solid #ddd;border-radius:10px;padding:12px;margin:12px 0}
 .mail{border-left:4px solid #6d5bd0;padding:6px 10px;margin:8px 0;background:#f5f3ff}
 .notify{background:#fff3c4;border:2px solid #e8a317;border-radius:12px;padding:12px 14px;margin:12px 0;font-size:18px}
 button{padding:8px 12px;margin:2px}
 pre{background:#111;color:#b9f5d8;padding:10px;border-radius:8px;white-space:pre-wrap}
</style>
<h1>💣 The Room Bomb {{ '(demo timings)' if demo else '' }}</h1>
<p>Click a room to open its door screen · <a href=/admin>📋 View 50-Student Registry &amp; Bans</a></p>
<div class=rooms>
{% for s in screens %}
 <a class="room {{s.color}}" href="/screen/{{s.room}}" target=_blank>
  <b>{{s.room}}</b> · {{s.title}}<br>{{s.line1}}<br>{{s.line2}}</a>
{% endfor %}
</div>

{% for b in ask %}
<div class=notify>🔔 <b>{{users[me].full_name}}, are you coming to {{b.room}} at {{b.start.strftime('%H:%M')}}?</b><br>
 If you can't come, say No: the room is freed and you get no strike.<br>
 <a href="/answer/{{b.id}}/yes"><button>✅ Yes, I'm coming</button></a>
 <a href="/answer/{{b.id}}/no"><button>❌ No, free the room</button></a></div>
{% endfor %}
{% if users[me].banned_until %}
<div class=notify style="background:#ffd6d6;border-color:#d62828">⛔ <b>{{users[me].full_name}}, you are banned from booking until
 {{users[me].banned_until.strftime('%d %b %Y')}}</b> (Total semester bans: {{users[me].bans_count}}).</div>
{% endif %}

<h2>Hi {{users[me].full_name}} 👋 <small style="font-weight:400;font-size:15px">(<a href=/logout>Log out</a>)</small></h2>
<p>{{users[me].email}} · {{left}} h left today · Strikes: <b>{{users[me].strikes}}/{{max_strikes}}</b> · Total Bans: <b>{{users[me].bans_count}}</b></p>

<div class=card><b>Book a room</b>
<form method=post action=/book>
 <select name=room>{% for r in rooms %}<option>{{r}}</option>{% endfor %}</select>
 starts in <input name=in_minutes value=0 size=3> min, for
 <input name=hours value=1 size=3> h <button>Book</button></form></div>

<div class=card><b>My bookings</b>
{% for b in my %}
 <div>{{b.room}} {{b.start.strftime('%H:%M')}}–{{b.end.strftime('%H:%M')}} · {{b.status}}
 {% if b.inspected %}{{ ' · 🧹 left messy (strike)' if b.messy else ' · ✨ left clean' }}{% endif %}
 {% if b.status in ('booked','confirmed') %}
  <form method=post action="/cancel/{{b.id}}" style=display:inline><button>Cancel</button></form>
 {% endif %}</div>
{% else %}<div>No bookings yet</div>{% endfor %}
</div>

<div class=card><b>📧 Emails sent to {{users[me].email}}</b>
<small>(a copy is shown here too)</small>
{% for m in users[me].inbox %}
 <div class=mail><small>{{m.time.strftime('%H:%M:%S')}}</small><br><b>{{m.subject}}</b><br>{{m.text}}<br>
 {% for label, url in m.links %}<a href="{{url}}"><button>{{label}}</button></a>{% endfor %}</div>
{% else %}<div>No emails yet</div>{% endfor %}
</div>

<h2>Log</h2><pre>{{ log[:40]|join('\\n') }}</pre>
"""


@app.get("/")
def home():
    me = logged_in()
    if not me:
        return redirect("/login")
    return render_template_string(
        PAGE,
        demo=DEMO,
        screens=[screen_state(r) for r in ROOMS],
        users=users,
        me=me,
        left=round(MAX_HOURS_PER_DAY - hours_used_today(me), 1),
        max_strikes=STRIKES_FOR_BAN,
        rooms=ROOMS,
        my=[b for b in bookings if b["user"] == me],
        log=log,
        ask=[b for b in bookings if b["user"] == me and b["asked"] and b["status"] == "booked"],
    )


# ---------------- The door screen (what the board shows) ----------------
SCREEN = r"""
<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<title>{{room}} · door screen</title>
<style>
 *{box-sizing:border-box}
 html,body{margin:0;height:100%;font-family:system-ui,sans-serif;overflow:hidden}
 body{display:grid;place-items:center;background:#111;transition:background .5s}
 #panel{width:min(100vw,1000px);aspect-ratio:5/3;max-height:100vh;position:relative;overflow:hidden;
        display:grid;grid-template-columns:1fr 1.1fr;align-items:center;padding:4%;color:#fff;transition:background .4s}
 .s-sleepy,.s-boom{background:#1f9d55}
 .s-waiting,.s-fuse{background:#e8a317;color:#1a1200}
 .s-hurry{background:#f06d1a}
 .s-final{background:#d62828;animation:flash .5s infinite alternate}
 .s-defused,.s-close,.s-late,.s-in_use{background:#c43b3b}
 @keyframes flash{to{background:#7a0000}}
 #room{position:absolute;top:3%;left:4%;font-weight:700;opacity:.85;font-size:clamp(14px,2.4vw,24px)}
 #clock{position:absolute;top:3%;right:4%;opacity:.85;font-size:clamp(14px,2.4vw,24px)}
 #art{display:grid;place-items:center;height:100%}
 #face{font-size:clamp(80px,18vw,190px);line-height:1}
 svg{width:100%;height:auto;max-height:85%}
 .shake svg{animation:shake .25s infinite}
 .shake2 svg{animation:shake .1s infinite}
 @keyframes shake{25%{transform:translate(3px,-2px) rotate(2deg)}75%{transform:translate(-3px,2px) rotate(-2deg)}}
 h1{font-size:clamp(26px,5vw,56px);margin:0 0 .2em;line-height:1.05}
 #timer{font:800 clamp(48px,11vw,120px)/1 ui-monospace,monospace;margin:.1em 0}
 p{font-size:clamp(15px,2.4vw,26px);margin:.2em 0}
 button{margin-top:.6em;font:700 clamp(16px,2.6vw,28px) system-ui;padding:.5em 1em;border:0;border-radius:14px;
        background:#fff;color:#111;cursor:pointer;box-shadow:0 6px 0 #0003}
 button:active{transform:translateY(3px);box-shadow:0 3px 0 #0003}
 #picker{max-height:55vh;overflow-y:auto;padding-right:4px}
 #picker button{font-size:clamp(13px,1.8vw,18px);padding:.35em .65em;margin:.2em .15em 0 0}
 #picker p{margin:.4em 0 0}
 #sound{position:absolute;bottom:3%;right:4%;font-size:14px;padding:.4em .8em;box-shadow:none;opacity:.8}
 #boom{position:absolute;inset:0;display:none;place-items:center;pointer-events:none}
 #boom.go{display:grid}
 #boom .ball{position:absolute;width:40%;aspect-ratio:1;border-radius:50%;
   background:radial-gradient(circle,#fff 0,#ffe066 25%,#ff8c00 50%,#d00000 70%,transparent 72%);
   animation:blast 1.2s ease-out forwards}
 #boom .word{position:relative;font:900 clamp(60px,16vw,180px)/1 system-ui;color:#fff;
   text-shadow:0 0 20px #ff4d00,6px 6px 0 #000;animation:pop 1.2s ease-out forwards}
 @keyframes blast{0%{transform:scale(0)}60%{transform:scale(3.2);opacity:1}100%{transform:scale(4);opacity:0}}
 @keyframes pop{0%{transform:scale(0) rotate(-20deg)}40%{transform:scale(1.2) rotate(5deg)}100%{transform:scale(1);opacity:0}}
 .quake{animation:quake .08s 10}
 @keyframes quake{50%{transform:translate(10px,-8px)}}
 .ghost{display:inline-block;animation:float 3s ease-in-out infinite}
 @keyframes float{50%{transform:translateY(-18px) rotate(-6deg)}}
 .conf{position:absolute;top:-5%;width:12px;height:18px;animation:fall linear forwards}
 @keyframes fall{to{transform:translateY(110vh) rotate(720deg)}}
 .sweat{display:inline-block;animation:drip 1s ease-in infinite}
 @keyframes drip{to{transform:translateY(25px);opacity:0}}
 @media (prefers-reduced-motion:reduce){*{animation:none!important}}
</style>
<div id=panel class=s-sleepy>
 <div id=room>{{room}}</div><div id=clock></div>
 <div id=art></div>
 <div id=text><h1 id=title>…</h1><div id=timer></div><p id=line1></p><p id=line2></p>
  <button id=btn hidden></button>
  <div id=picker hidden></div></div>
 <button id=sound>🔇 Tap for sound</button>
 <div id=boom><div class=ball></div><div class=word>BOOM!</div></div>
</div>
<script>
{
const ROOM = {{ room|tojson }};
const USERS = {{ users|tojson }};
const api = p => '/api/rooms/' + encodeURIComponent(ROOM) + p;
const $ = id => document.getElementById(id);
let last = null, data = null, deadline = 0, audio = null, beepTimer = null;

$('sound').onclick = () => {
  try { audio = audio || new (window.AudioContext || window.webkitAudioContext)(); audio.resume(); $('sound').textContent = '🔊 Sound on'; } catch (e) {}
};
function tone(freq, ms, type = 'square', vol = 0.15) {
  if (!audio) return;
  const o = audio.createOscillator(), g = audio.createGain();
  o.type = type; o.frequency.value = freq; g.gain.value = vol;
  o.connect(g); g.connect(audio.destination); o.start();
  g.gain.exponentialRampToValueAtTime(0.0001, audio.currentTime + ms / 1000); o.stop(audio.currentTime + ms / 1000);
}
function explosionSound() {
  if (!audio) return;
  const len = audio.sampleRate * 1.2, buf = audio.createBuffer(1, len, audio.sampleRate), d = buf.getChannelData(0);
  for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 2);
  const src = audio.createBufferSource(), g = audio.createGain(); g.gain.value = 0.6;
  src.buffer = buf; src.connect(g); g.connect(audio.destination); src.start();
}
function happySound() { [523, 659, 784, 1047].forEach((f, i) => setTimeout(() => tone(f, 160, 'triangle', 0.2), i * 120)); }
function setBeeps(every, freq) {
  clearInterval(beepTimer); beepTimer = null;
  if (every) beepTimer = setInterval(() => tone(freq, 90), every);
}

function bombSVG(frac) {
  return `<svg viewBox="0 0 400 400" aria-label="bomb">
    <ellipse cx="200" cy="370" rx="120" ry="14" fill="#0003"/>
    <circle cx="190" cy="245" r="120" fill="#1d1d24"/>
    <circle cx="150" cy="200" r="30" fill="#ffffff22"/>
    <rect x="232" y="105" width="56" height="44" rx="8" transform="rotate(35 260 127)" fill="#3a3a46"/>
    <path id="fuse" d="M275 110 C300 60 340 70 345 40 S330 10 360 5" fill="none" stroke="#c8a36a" stroke-width="9" stroke-linecap="round"
      pathLength="100" stroke-dasharray="${Math.max(frac, 0) * 100} 100"/>
    <g id="spark"><circle r="14" fill="#ffd60a"/><circle r="7" fill="#fff"/></g>
  </svg>`;
}
function placeSpark(frac) {
  const p = document.getElementById('fuse'), s = document.getElementById('spark');
  if (!p || !s) return;
  const pt = p.getPointAtLength(p.getTotalLength() * Math.max(frac, 0));
  s.setAttribute('transform', `translate(${pt.x} ${pt.y}) scale(${0.8 + Math.random() * 0.5})`);
}
function confetti() {
  const colors = ['#ffd60a', '#06d6a0', '#118ab2', '#ef476f', '#fff', '#8338ec'];
  for (let i = 0; i < 80; i++) {
    const c = document.createElement('div'); c.className = 'conf';
    c.style.left = Math.random() * 100 + '%'; c.style.background = colors[i % colors.length];
    c.style.animationDuration = (1.8 + Math.random() * 2) + 's'; c.style.animationDelay = Math.random() * .6 + 's';
    $('panel').appendChild(c); setTimeout(() => c.remove(), 4500);
  }
}
function boom() {
  explosionSound();
  $('boom').classList.add('go'); $('panel').classList.add('quake');
  setTimeout(() => { $('boom').classList.remove('go'); $('panel').classList.remove('quake'); }, 1300);
}

function showPicker() {
  const box = $('picker');
  box.innerHTML = '<p><b>Who are you?</b></p>' + USERS.map(u => `<button data-u="${u.key}">${u.name}</button>`).join(' ') +
    ' <button data-u="">✖ Cancel</button><p id=pickmsg></p>';
  box.hidden = false;
  box.querySelectorAll('button').forEach(b => b.onclick = () => {
    if (!b.dataset.u) { box.hidden = true; return; }
    const code = prompt(`Enter 4-digit passcode for ${b.textContent}:`);
    if (code === null) return;
    fetch(api('/book_now'), { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user: b.dataset.u, passcode: code }) })
      .then(r => r.json()).then(res => {
        if (res.ok) { box.hidden = true; poll(); }
        else $('pickmsg').textContent = res.message;
      });
  });
}

function draw(d, changed) {
  $('panel').className = 's-' + d.state;
  $('title').textContent = d.title; $('line1').textContent = d.line1; $('line2').textContent = d.line2;
  const btn = $('btn'); btn.hidden = true;
  const art = $('art'); art.className = '';
  const bomb = ['waiting', 'fuse', 'hurry', 'final'].includes(d.state);
  if (bomb) {
    if (changed || !document.getElementById('fuse')) art.innerHTML = bombSVG(1);
    if (d.state === 'hurry') art.className = 'shake';
    if (d.state === 'final') art.className = 'shake2';
    btn.hidden = false; btn.textContent = "✂️ I'm here";
    btn.onclick = () => fetch(api('/checkin'), { method: 'POST' }).then(poll);
  } else {
    $('timer').textContent = '';
    const faces = { sleepy: '😴', boom: '<span class=ghost>👻</span>', defused: '😄', close: '😅<span class=sweat>💧</span>', late: '😤', in_use: '🙂' };
    if (changed) art.innerHTML = `<div id=face>${faces[d.state] || '🙂'}</div>`;
    if (d.state === 'sleepy') {
      btn.hidden = false; btn.textContent = '📅 Book now (up to 1 h)';
      btn.onclick = () => showPicker();
    }
  }
  if (changed) {
    if (d.state === 'fuse') setBeeps(2000, 660);
    else if (d.state === 'hurry') setBeeps(1000, 880);
    else if (d.state === 'final') setBeeps(500, 1200);
    else setBeeps(0);
    if (d.state === 'boom' && last && last !== 'sleepy') boom();
    if (d.state === 'defused') { confetti(); happySound(); }
    if (d.state === 'close') happySound();
    if (d.state === 'late') tone(220, 400, 'sawtooth', 0.2);
  }
}

function tick() {
  $('clock').textContent = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  if (data && ['fuse', 'hurry', 'final'].includes(data.state)) {
    const left = Math.max(0, (deadline - Date.now()) / 1000);
    const m = Math.floor(left / 60), s = Math.floor(left % 60);
    $('timer').textContent = String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0');
    placeSpark(left / data.window);
    const fuse = document.getElementById('fuse');
    if (fuse) fuse.setAttribute('stroke-dasharray', `${(left / data.window) * 100} 100`);
  } else if (data && data.state === 'waiting') {
    $('timer').textContent = ''; placeSpark(1);
  }
  requestAnimationFrame(tick);
}

function poll() {
  return fetch(api('/screen')).then(r => r.json()).then(d => {
    data = d;
    if (d.seconds_left !== undefined) deadline = Date.now() + d.seconds_left * 1000;
    draw(d, d.state !== last);
    last = d.state;
  }).catch(() => {});
}
poll(); setInterval(poll, 1000); requestAnimationFrame(tick);
}
</script>
"""


@app.get("/screen/<room>")
def door_screen(room):
    if room not in ROOMS:
        return "Unknown room", 404
    student_list = [{"key": k, "name": u["full_name"]} for k, u in sorted(users.items(), key=lambda kv: kv[1]["passcode"])]
    return render_template_string(SCREEN, room=room, users=student_list)


load_state()
if os.environ.get("PORT"):          # running on a host like Render
    say("Brain started" + (" in DEMO mode" if DEMO else ""))

if __name__ == "__main__":
    say("Brain started" + (" in DEMO mode" if DEMO else ""))
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=not os.environ.get("PORT"))