"""
Library Study Rooms - booking service ("The Room Bomb")

Features:
- 50-student dataset with full names, 4-digit passcodes, strikes, and total ban tracking
- Automatic JSON disk persistence (roombomb_data.json) across server restarts
- Live /admin dashboard to view all 50 students' passcodes, strikes, bans, and logs
- Max 4 hours of bookings per person per day; pick the day in a 2-week calendar, start time and minutes
- Room schedule: all rooms side by side for one day, switch days with < Today >
- Stop a running booking early ("Stop now" on the booking page or "I'm leaving" on the door screen)
- "Are you coming?" email 30 min before start (Yes / No links)
- Check-in within 15 min of start: tap "I'm here" (= cut the fuse)
- No check-in -> BOOM 💥, room is freed, strike; 3 strikes = banned for the semester
- Room left messy -> the door board compares a "before" and "after" photo and
  reports it (POST /api/rooms/<room>/inspection) -> strike for the last booker

Pages:
  http://localhost:5000              log in with username + passcode, then booking page
                                     (e.g., anna / 1001, ben / 1002, chiara / 1003, david / 1004)
  http://localhost:5000/screen/Study Room 1  the door screen of a room
  http://localhost:5000/admin        full 50-student tracker (strikes, bans, passcodes, log)
  http://localhost:5000/board/Study Room 3  virtual door board: bomb, noise check (Uncle Ben), camera room check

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

_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2300-\u23FF\u2B00-\u2BFF\uFE0F\u200D]")


def clean(text):
    """Text without emoji, for the booking website."""
    return re.sub(r"\s{2,}", " ", _EMOJI.sub("", str(text or ""))).strip(" ·-")


app.jinja_env.filters["clean"] = clean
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
CELEBRATE = timedelta(seconds=5)   # how long "Defused!" / "Phew!" / "You're late!" stays on the door screen
STRIKES_FOR_BAN = 3
SEMESTER_END = datetime(2027, 2, 28, 23, 59)
# Open 24/7 (no building closing time restriction)
BASE_URL = os.environ.get("BASE_URL", "http://localhost:5000")

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "roombomb_data.json")
ROOMS = ["Study Room 1", "Study Room 2", "Study Room 3"]
OLD_ROOM_NAMES = {"HS 1": "Study Room 1", "HS 2": "Study Room 2"}   # rooms were renamed

# ---------------- 50-Student Seed Dataset ----------------
INITIAL_STUDENTS = [
    ("Mohamed", "Mohamed Salem", "0001"),
    ("Nathanya", "Nathanya Queby Satriani", "0002"),
    ("Frank", "Frank Ebong", "0003"),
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
    for b in loaded_bookings:
        b["room"] = OLD_ROOM_NAMES.get(b["room"], b["room"])
    bookings = loaded_bookings

    booms = {
        OLD_ROOM_NAMES.get(r, r): (datetime.fromisoformat(ts), who)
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


def hours_used_today(user, day=None):
    today = day or now().date()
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
    if hours <= 0:
        return "Booking end time must be after start time"
    used = hours_used_today(user, start.date())
    if used + hours > MAX_HOURS_PER_DAY + 1e-9:
        return f"{u['full_name']} can't book: only {MAX_HOURS_PER_DAY - used:.1f} h left on {start:%d %b}"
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
                f"Can't come? Answer No: the room is released and you get no strike. "
                f"If you don't check in at the door, the booking is released and you get a strike.",
                [
                    ("Yes, I'm coming", f"{BASE_URL}/answer/{b['id']}/yes"),
                    ("No, release the room", f"{BASE_URL}/answer/{b['id']}/no"),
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
    elif n:
        free_line = f"Free now until {n['start']:%d %b %H:%M} (next: {users[n['user']]['full_name']})"
    else:
        free_line = "Free now (open 24/7)"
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
    stop_booking(b)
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
    t = now()
    n = next_booking(room)
    target_end = t + timedelta(hours=1)
    end = min(target_end, n["start"]) if n else target_end
    if end <= t:
        return jsonify(ok=False, message=f"{room} is already booked right now"), 400
    result = try_book(user, room, t, end)
    if isinstance(result, str):
        say(result)
        return jsonify(ok=False, message=result), 400
    result["status"], result["checked_in_at"] = "checked_in", t - CELEBRATE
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
LOGIN = r"""
<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<style>
 :root{--ink:#1d2330;--muted:#5f6b7a;--line:#e3e7ec;--bg:#f4f6f8;--brand:#1f3a5f;--brand2:#2c5282;
       --ok:#1e7d4f;--ok-bg:#e6f4ec;--warn:#9a6200;--warn-bg:#fdf3dc;--bad:#b42318;--bad-bg:#fdecea}
 *{box-sizing:border-box}
 body{margin:0;font:15px/1.5 "Segoe UI",system-ui,-apple-system,Roboto,Arial,sans-serif;color:var(--ink);background:var(--bg)}
 a{color:var(--brand2)}
 .top{background:var(--brand);color:#fff}
 .top .in{max-width:1040px;margin:auto;padding:14px 20px;display:flex;align-items:center;gap:16px}
 .logo{width:34px;height:34px;border-radius:8px;background:#fff;color:var(--brand);display:grid;place-items:center;font-weight:800;font-size:15px;letter-spacing:.5px}
 .brand b{display:block;font-size:17px;letter-spacing:.2px}.brand span{font-size:12.5px;opacity:.8}
 .top nav{margin-left:auto;display:flex;gap:18px;align-items:center;font-size:14px}
 .top nav a{color:#fff;text-decoration:none;opacity:.9}.top nav a:hover{opacity:1;text-decoration:underline}
 main{max-width:1040px;margin:auto;padding:24px 20px 48px}
 h2{font-size:15px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin:28px 0 10px;font-weight:600}
 .card{background:#fff;border:1px solid var(--line);border-radius:10px;padding:18px 20px}
 .muted{color:var(--muted)}.small{font-size:13px}
 .rooms{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px}
 .room{display:block;background:#fff;border:1px solid var(--line);border-left:5px solid var(--ok);border-radius:10px;padding:14px 16px;color:var(--ink);text-decoration:none}
 .room:hover{box-shadow:0 2px 8px #0000000f}
 .room.yellow{border-left-color:#d99a00}.room.red{border-left-color:var(--bad)}
 .room .name{font-weight:700;font-size:16px}
 .pill{display:inline-block;padding:2px 9px;border-radius:99px;font-size:12px;font-weight:600;white-space:nowrap}
 .p-ok{background:var(--ok-bg);color:var(--ok)}.p-warn{background:var(--warn-bg);color:var(--warn)}
 .p-bad{background:var(--bad-bg);color:var(--bad)}.p-off{background:#eef0f3;color:var(--muted)}
 label{display:block;font-size:13px;font-weight:600;color:var(--muted);margin-bottom:4px}
 input,select{font:inherit;padding:9px 11px;border:1px solid #cfd6de;border-radius:7px;background:#fff;width:100%}
 input:focus,select:focus{outline:2px solid #2c528233;border-color:var(--brand2)}
 .form{display:grid;grid-template-columns:2fr 1fr 1fr auto;gap:12px;align-items:end}
 @media(max-width:640px){.form{grid-template-columns:1fr 1fr}.form .wide{grid-column:1/-1}}
 .btn{font:inherit;font-weight:600;padding:9px 16px;border-radius:7px;border:1px solid var(--brand);background:var(--brand);color:#fff;cursor:pointer;text-decoration:none;display:inline-block}
 .btn:hover{background:var(--brand2)}
 .btn.sec{background:#fff;color:var(--ink);border-color:#cfd6de}.btn.sec:hover{background:#f1f3f6}
 .btn.danger{background:#fff;color:var(--bad);border-color:#f0b8b2}.btn.danger:hover{background:var(--bad-bg)}
 .btn.sm{padding:5px 11px;font-size:13px}
 table{width:100%;border-collapse:collapse;background:#fff}
 th,td{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);font-size:14px;vertical-align:middle}
 th{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);font-weight:600;background:#fafbfc}
 tr:last-child td{border-bottom:0}
 .tablewrap{border:1px solid var(--line);border-radius:10px;overflow:hidden}
 .alert{border-radius:10px;padding:14px 18px;margin:16px 0;border:1px solid}
 .alert.warn{background:var(--warn-bg);border-color:#f0d48a}.alert.bad{background:var(--bad-bg);border-color:#f0b8b2}
 .alert .btn{margin:8px 8px 0 0}
 .msg{border-top:1px solid var(--line);padding:12px 0}.msg:first-child{border-top:0;padding-top:0}
 .msg b{display:block}
 details summary{cursor:pointer;color:var(--muted);font-size:14px}
 pre{background:#fafbfc;border:1px solid var(--line);border-radius:8px;padding:12px;font-size:12.5px;max-height:320px;overflow:auto;white-space:pre-wrap}
 .bookform{display:grid;grid-template-columns:minmax(280px,360px) 1fr;gap:28px;align-items:start}
 @media(max-width:700px){.bookform{grid-template-columns:1fr}}
 .fields{display:grid;gap:14px}.fields .btn{justify-self:start;padding:10px 28px}
 .calhead{font-weight:700;margin-bottom:8px}
 .calgrid{display:grid;grid-template-columns:repeat(7,1fr);gap:4px;text-align:center}
 .wd{font-size:11.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em;padding:2px 0 4px}
 .calgrid input{position:absolute;opacity:0;pointer-events:none}
 .day{display:grid;place-items:center;height:38px;border-radius:7px;border:1px solid var(--line);background:#fff;
      font-weight:600;font-size:14px;color:var(--ink);cursor:pointer;margin:0;position:relative}
 .day:hover{border-color:var(--brand2)}
 .day.off{color:#c3c9d1;background:#f7f8fa;cursor:default;font-weight:400}
 .day.today{border-color:var(--brand2)}
 .day.mine::after,.dot{content:"";display:inline-block;width:6px;height:6px;border-radius:50%;background:#d99a00}
 .day.mine::after{position:absolute;bottom:4px}
 .calgrid input:checked + .day{background:var(--brand);border-color:var(--brand);color:#fff}
 .calgrid input:focus-visible + .day{outline:2px solid #2c528266}
 .alert.ok{background:var(--ok-bg);border-color:#a7d8bd}
 .schedbar{display:flex;align-items:center;gap:16px;flex-wrap:wrap;margin-bottom:12px}
 .daynav{display:flex;gap:4px}.daynav .btn{min-width:38px;text-align:center}.daynav .on{border-color:var(--brand2);color:var(--brand2)}
 .daytitle{font-size:16px}
 .sched{border:1px solid var(--line);border-radius:8px;overflow:auto;max-height:560px}
 .sched-head{display:flex;position:sticky;top:0;z-index:3;background:#fafbfc;border-bottom:1px solid var(--line)}
 .timecol-h,.timecol{width:62px;flex:none}
 .timecol-h{font-size:12px;color:var(--muted);padding:8px;font-weight:600}
 .roomcol-h{flex:1;min-width:150px;padding:8px;font-size:13px;font-weight:600;text-align:center;border-left:1px solid var(--line)}
 .sched-body{display:flex;position:relative}
 .slot-t{height:30px;font-size:12px;color:var(--muted);padding:2px 8px;border-top:1px solid #f0f2f5}
 .roomcol{flex:1;min-width:150px;position:relative;border-left:1px solid var(--line);cursor:pointer}
 .slot{height:30px;border-top:1px solid #f0f2f5}.slot:nth-child(odd){background:#fbfcfd}
 .roomcol:hover .slot{background:#f3f7fb}
 .bk{position:absolute;left:3px;right:3px;border-radius:6px;padding:3px 8px;font-size:12.5px;line-height:1.35;overflow:hidden;
     cursor:default;border-left:4px solid #2c8c84;background:#d9f1ee;color:#123b37}
 .bk b{font-weight:600}.bk span{color:#3b5c58}.bk em{display:block;font-style:normal;font-size:11.5px;opacity:.8}
 .bk.s-checked_in{background:#dbe7f6;border-left-color:var(--brand2);color:#142c4d}
 .bk.s-done{background:#eef0f3;border-left-color:#9aa4b0;color:#4a5563}
 .bk.s-released{background:repeating-linear-gradient(135deg,#fdf4f3 0 8px,#fbeceb 8px 16px);border:1px dashed #e7b4ae;
     border-left:4px solid #e7b4ae;color:#a86a63;opacity:.75;pointer-events:none}   /* faded: the room is free again */
 .nowline{position:absolute;left:0;right:0;height:2px;background:var(--bad);z-index:2;pointer-events:none}
 .rules{background:#fff;border:1px solid #f0b8b2;border-left:6px solid var(--bad);border-radius:10px;margin-bottom:18px;overflow:hidden}
 .rules-head{display:flex;align-items:center;gap:12px;padding:14px 20px;background:var(--bad-bg);color:var(--bad)}
 .rules-head b{display:block;font-size:16px}.rules-head span{font-size:13px;color:#8a3b33}
 .rules-grid{display:grid;grid-template-columns:1fr 1fr;gap:0}
 @media(max-width:760px){.rules-grid{grid-template-columns:1fr}}
 .rule{display:flex;gap:14px;padding:16px 20px}
 .rule+.rule{border-left:1px solid #f6d3cf}
 @media(max-width:760px){.rule+.rule{border-left:0;border-top:1px solid #f6d3cf}}
 .rule svg{color:var(--bad);flex:none;margin-top:2px}
 .rule b{display:block;color:var(--ink);margin-bottom:4px}
 .rule p{margin:0 0 6px;font-size:14px;color:#3a4250}
 .rule small{display:block;font-size:12.5px;color:var(--muted)}
 .rules-foot{padding:12px 20px;background:#fff7f6;border-top:1px solid #f6d3cf;font-size:14px;color:#7a1a12}
 .rules-foot b{color:var(--bad)}
 .stats{display:flex;gap:28px;flex-wrap:wrap}.stats div b{display:block;font-size:20px}
 .stats div span{font-size:13px;color:var(--muted)}
</style>

<title>Sign in · Library Study Rooms</title>
<style>
 body{display:grid;place-items:center;min-height:100vh;padding:20px}
 .box{width:min(100%,400px)}
 .head{display:flex;align-items:center;gap:12px;margin-bottom:18px}
 .head .logo{background:var(--brand);color:#fff}
 .head b{display:block;font-size:18px}.head span{color:var(--muted);font-size:13px}
 .row{display:flex;align-items:center;gap:8px}.row span{color:var(--muted);white-space:nowrap;font-size:14px}
 .field{margin-top:14px}
 .err{color:var(--bad);background:var(--bad-bg);border-radius:7px;padding:8px 12px;margin-top:14px;font-size:14px}
</style>
<div class=box>
 <div class=head><div class=logo>LS</div><div><b>Library Study Rooms</b><span>Booking service</span></div></div>
 <div class=card>
  <form method=post action=/login>
   <div class=field><label>University username</label>
    <div class=row><input name=username placeholder="e.g. anna" required autofocus><span>@{{domain}}</span></div></div>
   <div class=field><label>Passcode</label><input name=password type=password inputmode=numeric placeholder="4 digits" required></div>
   <button class=btn style="width:100%;margin-top:18px">Sign in</button>
  </form>
  {% if error %}<div class=err>{{error}}</div>{% endif %}
 </div>
 <a class=btn href=/board style="display:block;text-align:center;margin-top:14px;background:#fff;color:var(--brand)">Try the door board demo (no login) &rarr;</a>
 <p class="small muted" style="margin-top:14px">Demo accounts: mohamed (0001), nathanya (0002), frank (0003), anna (1001).
  <a href=/admin>All accounts</a></p>
</div>
"""


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"].strip().lower().split("@")[0]
        passcode = request.form["password"].strip()
        if not re.fullmatch(r"[a-z0-9._-]{2,40}", username):
            return render_template_string(LOGIN, domain=UNI_DOMAIN, error="Please enter a valid university username.")
        name = user_by_username(username)
        if not name:
            return render_template_string(LOGIN, domain=UNI_DOMAIN, error=f"No account found for '{username}'.")
        if users[name]["passcode"] != passcode:
            say(f"Failed login attempt for {users[name]['full_name']} ({username})")
            return render_template_string(LOGIN, domain=UNI_DOMAIN, error="Wrong passcode.")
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


BOOK_DAYS_AHEAD = 14   # how far ahead the calendar goes


def calendar_days(user):
    """Days for the booking calendar: whole weeks (Mon-Sun) covering the next 14 days."""
    today = now().date()
    first = today - timedelta(days=today.weekday())
    last = today + timedelta(days=BOOK_DAYS_AHEAD - 1)
    last = last + timedelta(days=6 - last.weekday())
    mine = {b["start"].date() for b in bookings if b["user"] == user and active(b)}
    days, d = [], first
    while d <= last:
        days.append(dict(iso=d.isoformat(), num=d.day, today=d == today, mine=d in mine,
                         disabled=d < today or d > today + timedelta(days=BOOK_DAYS_AHEAD - 1)))
        d += timedelta(days=1)
    months = sorted({datetime.fromisoformat(x["iso"]).strftime("%B %Y") for x in days if not x["disabled"]},
                    key=lambda m: datetime.strptime(m, "%B %Y"))
    return days, " – ".join(months)


SCHEDULE_FROM, SCHEDULE_TO = 0, 24     # 24/7 hours shown in the room schedule
PX_PER_MIN = 1                          # 30 minutes = 30 px


def day_schedule(day):
    """Bookings of every room on one day, with their position in the schedule."""
    day_start = datetime.combine(day, datetime.min.time())
    t0 = day_start + timedelta(hours=SCHEDULE_FROM)
    t1 = day_start + timedelta(hours=SCHEDULE_TO)
    labels = {"booked": "Booked", "confirmed": "Confirmed", "checked_in": "In use",
              "done": "", "released": "No-show · now free to book"}
    cols = []
    for room in ROOMS:
        blocks = []
        for b in bookings:
            if b["room"] != room or b["status"] == "cancelled":
                continue
            start, end = max(b["start"], t0), min(b["end"], t1)
            if end <= start:
                continue
            top = (start - t0).total_seconds() / 60 * PX_PER_MIN
            height = max((end - start).total_seconds() / 60 * PX_PER_MIN, 18)
            blocks.append(dict(top=top, height=height, status=b["status"], label=labels.get(b["status"], b["status"]),
                               name=users[b["user"]]["full_name"],
                               times=f"{b['start']:%H:%M}–{b['end']:%H:%M}"))
        cols.append(dict(room=room, blocks=blocks))
    hours = [f"{h:02d}:{m:02d}" for h in range(SCHEDULE_FROM, SCHEDULE_TO) for m in (0, 30)]
    now_line = None
    if day == now().date() and t0 <= now() <= t1:
        now_line = (now() - t0).total_seconds() / 60 * PX_PER_MIN
    return dict(cols=cols, hours=hours, height=(SCHEDULE_TO - SCHEDULE_FROM) * 60 * PX_PER_MIN,
                now_line=now_line, day=day, prev=(day - timedelta(days=1)).isoformat(),
                next=(day + timedelta(days=1)).isoformat(), is_today=day == now().date())


def fail(msg):
    """Show a message on the booking page (and keep it in the log)."""
    session["msg"] = msg
    say(msg)
    return redirect("/")


@app.post("/book")
def book():
    user, room = logged_in(), request.form["room"]
    if not user:
        return redirect("/login")
    try:
        day = datetime.strptime(request.form.get("date", ""), "%Y-%m-%d").date()
        at = datetime.strptime(request.form.get("time", ""), "%H:%M").time()
        duration = float(request.form.get("duration") or 0)
    except ValueError:
        return fail("Please pick a day in the calendar, a start time and a duration.")
    if duration <= 0:
        return fail("The duration must be at least 1 minute.")
    start = datetime.combine(day, at)
    if start < now() - timedelta(minutes=1):
        return fail(f"{start:%d %b, %H:%M} has already passed. Please pick a later time.")
    if day > now().date() + timedelta(days=BOOK_DAYS_AHEAD - 1):
        return fail(f"You can book at most {BOOK_DAYS_AHEAD} days ahead.")
    start = max(start, now())
    end = start + timedelta(minutes=duration)
    result = try_book(user, room, start, end)
    if isinstance(result, str):
        return fail(result)
    session["msg_ok"] = f"Booked {room} on {start:%a %d %b}, {start:%H:%M}–{end:%H:%M}."
    return redirect("/")


@app.post("/cancel/<int:bid>")
def cancel(bid):
    b = next((x for x in bookings if x["id"] == bid), None)
    if b and b["user"] == logged_in() and b["status"] in ("booked", "confirmed"):
        b["status"] = "cancelled"
        say(f"{users[b['user']]['full_name']} cancelled {b['room']} (no strike)")
    return redirect("/")


def stop_booking(b):
    """End a running booking now: the room is free again (the camera checks it)."""
    b["end"], b["status"] = now(), "done"
    say(f"⏹ {users[b['user']]['full_name']} stopped the booking of {b['room']} early (room is free)")


@app.post("/stop/<int:bid>")
def stop(bid):
    b = next((x for x in bookings if x["id"] == bid), None)
    if b and b["user"] == logged_in() and b["status"] == "checked_in":
        stop_booking(b)
    return redirect("/")


# ---------------- Admin / 50-Student Tracker Page ----------------
ADMIN_PAGE = r"""
<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<style>
 :root{--ink:#1d2330;--muted:#5f6b7a;--line:#e3e7ec;--bg:#f4f6f8;--brand:#1f3a5f;--brand2:#2c5282;
       --ok:#1e7d4f;--ok-bg:#e6f4ec;--warn:#9a6200;--warn-bg:#fdf3dc;--bad:#b42318;--bad-bg:#fdecea}
 *{box-sizing:border-box}
 body{margin:0;font:15px/1.5 "Segoe UI",system-ui,-apple-system,Roboto,Arial,sans-serif;color:var(--ink);background:var(--bg)}
 a{color:var(--brand2)}
 .top{background:var(--brand);color:#fff}
 .top .in{max-width:1040px;margin:auto;padding:14px 20px;display:flex;align-items:center;gap:16px}
 .logo{width:34px;height:34px;border-radius:8px;background:#fff;color:var(--brand);display:grid;place-items:center;font-weight:800;font-size:15px;letter-spacing:.5px}
 .brand b{display:block;font-size:17px;letter-spacing:.2px}.brand span{font-size:12.5px;opacity:.8}
 .top nav{margin-left:auto;display:flex;gap:18px;align-items:center;font-size:14px}
 .top nav a{color:#fff;text-decoration:none;opacity:.9}.top nav a:hover{opacity:1;text-decoration:underline}
 main{max-width:1040px;margin:auto;padding:24px 20px 48px}
 h2{font-size:15px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin:28px 0 10px;font-weight:600}
 .card{background:#fff;border:1px solid var(--line);border-radius:10px;padding:18px 20px}
 .muted{color:var(--muted)}.small{font-size:13px}
 .rooms{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px}
 .room{display:block;background:#fff;border:1px solid var(--line);border-left:5px solid var(--ok);border-radius:10px;padding:14px 16px;color:var(--ink);text-decoration:none}
 .room:hover{box-shadow:0 2px 8px #0000000f}
 .room.yellow{border-left-color:#d99a00}.room.red{border-left-color:var(--bad)}
 .room .name{font-weight:700;font-size:16px}
 .pill{display:inline-block;padding:2px 9px;border-radius:99px;font-size:12px;font-weight:600;white-space:nowrap}
 .p-ok{background:var(--ok-bg);color:var(--ok)}.p-warn{background:var(--warn-bg);color:var(--warn)}
 .p-bad{background:var(--bad-bg);color:var(--bad)}.p-off{background:#eef0f3;color:var(--muted)}
 label{display:block;font-size:13px;font-weight:600;color:var(--muted);margin-bottom:4px}
 input,select{font:inherit;padding:9px 11px;border:1px solid #cfd6de;border-radius:7px;background:#fff;width:100%}
 input:focus,select:focus{outline:2px solid #2c528233;border-color:var(--brand2)}
 .form{display:grid;grid-template-columns:2fr 1fr 1fr auto;gap:12px;align-items:end}
 @media(max-width:640px){.form{grid-template-columns:1fr 1fr}.form .wide{grid-column:1/-1}}
 .btn{font:inherit;font-weight:600;padding:9px 16px;border-radius:7px;border:1px solid var(--brand);background:var(--brand);color:#fff;cursor:pointer;text-decoration:none;display:inline-block}
 .btn:hover{background:var(--brand2)}
 .btn.sec{background:#fff;color:var(--ink);border-color:#cfd6de}.btn.sec:hover{background:#f1f3f6}
 .btn.danger{background:#fff;color:var(--bad);border-color:#f0b8b2}.btn.danger:hover{background:var(--bad-bg)}
 .btn.sm{padding:5px 11px;font-size:13px}
 table{width:100%;border-collapse:collapse;background:#fff}
 th,td{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);font-size:14px;vertical-align:middle}
 th{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);font-weight:600;background:#fafbfc}
 tr:last-child td{border-bottom:0}
 .tablewrap{border:1px solid var(--line);border-radius:10px;overflow:hidden}
 .alert{border-radius:10px;padding:14px 18px;margin:16px 0;border:1px solid}
 .alert.warn{background:var(--warn-bg);border-color:#f0d48a}.alert.bad{background:var(--bad-bg);border-color:#f0b8b2}
 .alert .btn{margin:8px 8px 0 0}
 .msg{border-top:1px solid var(--line);padding:12px 0}.msg:first-child{border-top:0;padding-top:0}
 .msg b{display:block}
 details summary{cursor:pointer;color:var(--muted);font-size:14px}
 pre{background:#fafbfc;border:1px solid var(--line);border-radius:8px;padding:12px;font-size:12.5px;max-height:320px;overflow:auto;white-space:pre-wrap}
 .bookform{display:grid;grid-template-columns:minmax(280px,360px) 1fr;gap:28px;align-items:start}
 @media(max-width:700px){.bookform{grid-template-columns:1fr}}
 .fields{display:grid;gap:14px}.fields .btn{justify-self:start;padding:10px 28px}
 .calhead{font-weight:700;margin-bottom:8px}
 .calgrid{display:grid;grid-template-columns:repeat(7,1fr);gap:4px;text-align:center}
 .wd{font-size:11.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em;padding:2px 0 4px}
 .calgrid input{position:absolute;opacity:0;pointer-events:none}
 .day{display:grid;place-items:center;height:38px;border-radius:7px;border:1px solid var(--line);background:#fff;
      font-weight:600;font-size:14px;color:var(--ink);cursor:pointer;margin:0;position:relative}
 .day:hover{border-color:var(--brand2)}
 .day.off{color:#c3c9d1;background:#f7f8fa;cursor:default;font-weight:400}
 .day.today{border-color:var(--brand2)}
 .day.mine::after,.dot{content:"";display:inline-block;width:6px;height:6px;border-radius:50%;background:#d99a00}
 .day.mine::after{position:absolute;bottom:4px}
 .calgrid input:checked + .day{background:var(--brand);border-color:var(--brand);color:#fff}
 .calgrid input:focus-visible + .day{outline:2px solid #2c528266}
 .alert.ok{background:var(--ok-bg);border-color:#a7d8bd}
 .schedbar{display:flex;align-items:center;gap:16px;flex-wrap:wrap;margin-bottom:12px}
 .daynav{display:flex;gap:4px}.daynav .btn{min-width:38px;text-align:center}.daynav .on{border-color:var(--brand2);color:var(--brand2)}
 .daytitle{font-size:16px}
 .sched{border:1px solid var(--line);border-radius:8px;overflow:auto;max-height:560px}
 .sched-head{display:flex;position:sticky;top:0;z-index:3;background:#fafbfc;border-bottom:1px solid var(--line)}
 .timecol-h,.timecol{width:62px;flex:none}
 .timecol-h{font-size:12px;color:var(--muted);padding:8px;font-weight:600}
 .roomcol-h{flex:1;min-width:150px;padding:8px;font-size:13px;font-weight:600;text-align:center;border-left:1px solid var(--line)}
 .sched-body{display:flex;position:relative}
 .slot-t{height:30px;font-size:12px;color:var(--muted);padding:2px 8px;border-top:1px solid #f0f2f5}
 .roomcol{flex:1;min-width:150px;position:relative;border-left:1px solid var(--line);cursor:pointer}
 .slot{height:30px;border-top:1px solid #f0f2f5}.slot:nth-child(odd){background:#fbfcfd}
 .roomcol:hover .slot{background:#f3f7fb}
 .bk{position:absolute;left:3px;right:3px;border-radius:6px;padding:3px 8px;font-size:12.5px;line-height:1.35;overflow:hidden;
     cursor:default;border-left:4px solid #2c8c84;background:#d9f1ee;color:#123b37}
 .bk b{font-weight:600}.bk span{color:#3b5c58}.bk em{display:block;font-style:normal;font-size:11.5px;opacity:.8}
 .bk.s-checked_in{background:#dbe7f6;border-left-color:var(--brand2);color:#142c4d}
 .bk.s-done{background:#eef0f3;border-left-color:#9aa4b0;color:#4a5563}
 .bk.s-released{background:repeating-linear-gradient(135deg,#fdf4f3 0 8px,#fbeceb 8px 16px);border:1px dashed #e7b4ae;
     border-left:4px solid #e7b4ae;color:#a86a63;opacity:.75;pointer-events:none}   /* faded: the room is free again */
 .nowline{position:absolute;left:0;right:0;height:2px;background:var(--bad);z-index:2;pointer-events:none}
 .rules{background:#fff;border:1px solid #f0b8b2;border-left:6px solid var(--bad);border-radius:10px;margin-bottom:18px;overflow:hidden}
 .rules-head{display:flex;align-items:center;gap:12px;padding:14px 20px;background:var(--bad-bg);color:var(--bad)}
 .rules-head b{display:block;font-size:16px}.rules-head span{font-size:13px;color:#8a3b33}
 .rules-grid{display:grid;grid-template-columns:1fr 1fr;gap:0}
 @media(max-width:760px){.rules-grid{grid-template-columns:1fr}}
 .rule{display:flex;gap:14px;padding:16px 20px}
 .rule+.rule{border-left:1px solid #f6d3cf}
 @media(max-width:760px){.rule+.rule{border-left:0;border-top:1px solid #f6d3cf}}
 .rule svg{color:var(--bad);flex:none;margin-top:2px}
 .rule b{display:block;color:var(--ink);margin-bottom:4px}
 .rule p{margin:0 0 6px;font-size:14px;color:#3a4250}
 .rule small{display:block;font-size:12.5px;color:var(--muted)}
 .rules-foot{padding:12px 20px;background:#fff7f6;border-top:1px solid #f6d3cf;font-size:14px;color:#7a1a12}
 .rules-foot b{color:var(--bad)}
 .stats{display:flex;gap:28px;flex-wrap:wrap}.stats div b{display:block;font-size:20px}
 .stats div span{font-size:13px;color:var(--muted)}
</style>

<title>Admin · Library Study Rooms</title>

<div class=top><div class=in>
 <div class=logo>LS</div>
 <div class=brand><b>Library Study Rooms</b><span>Booking service{{ ' · demo timings' if demo else '' }}</span></div>
 <nav>{% if me %}<span>{{ users[me].full_name }}</span><a href=/>Bookings</a>{% endif %}<a href=/board>Door boards</a><a href=/admin>Admin</a>{% if me %}<a href=/logout>Sign out</a>{% endif %}</nav>
</div></div>

<main>
 <h2 style="margin-top:0">Users</h2>
 <div class=tablewrap><table>
  <thead><tr><th>#</th><th>Name</th><th>Username</th><th>Email</th><th>Passcode</th><th>Strikes</th><th>Bans</th><th>Status</th></tr></thead>
  <tbody>
  {% for key, u in students %}
   {% set is_banned = u.banned_until and now < u.banned_until %}
   <tr>
    <td class=muted>{{ loop.index }}</td>
    <td>{{ u.full_name }}</td>
    <td><b>{{ u.username }}</b></td>
    <td class=muted>{{ u.email }}</td>
    <td><code>{{ u.passcode }}</code></td>
    <td>{% if u.strikes %}<span class="pill p-warn">{{ u.strikes }} / {{ max_strikes }}</span>{% else %}<span class=muted>0 / {{ max_strikes }}</span>{% endif %}</td>
    <td>{{ u.bans_count }}</td>
    <td>{% if is_banned %}<span class="pill p-bad">Banned until {{ u.banned_until.strftime('%d %b %Y') }}</span>
        {% else %}<span class="pill p-ok">Active</span>{% endif %}</td>
   </tr>
  {% endfor %}
  </tbody>
 </table></div>
 <h2>Activity log</h2>
 <pre>{% for line in log %}{{ line|clean }}
{% endfor %}</pre>
</main>
"""


@app.get("/admin")
def admin_tracker():
    ordered = sorted(users.items(), key=lambda kv: kv[1]["passcode"])
    return render_template_string(ADMIN_PAGE, students=ordered, now=now(), max_strikes=STRIKES_FOR_BAN, log=log,
                                  demo=DEMO, me=logged_in(), users=users)


# ---------------- Booking page ----------------
PAGE = r"""
<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<style>
 :root{--ink:#1d2330;--muted:#5f6b7a;--line:#e3e7ec;--bg:#f4f6f8;--brand:#1f3a5f;--brand2:#2c5282;
       --ok:#1e7d4f;--ok-bg:#e6f4ec;--warn:#9a6200;--warn-bg:#fdf3dc;--bad:#b42318;--bad-bg:#fdecea}
 *{box-sizing:border-box}
 body{margin:0;font:15px/1.5 "Segoe UI",system-ui,-apple-system,Roboto,Arial,sans-serif;color:var(--ink);background:var(--bg)}
 a{color:var(--brand2)}
 .top{background:var(--brand);color:#fff}
 .top .in{max-width:1040px;margin:auto;padding:14px 20px;display:flex;align-items:center;gap:16px}
 .logo{width:34px;height:34px;border-radius:8px;background:#fff;color:var(--brand);display:grid;place-items:center;font-weight:800;font-size:15px;letter-spacing:.5px}
 .brand b{display:block;font-size:17px;letter-spacing:.2px}.brand span{font-size:12.5px;opacity:.8}
 .top nav{margin-left:auto;display:flex;gap:18px;align-items:center;font-size:14px}
 .top nav a{color:#fff;text-decoration:none;opacity:.9}.top nav a:hover{opacity:1;text-decoration:underline}
 main{max-width:1040px;margin:auto;padding:24px 20px 48px}
 h2{font-size:15px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin:28px 0 10px;font-weight:600}
 .card{background:#fff;border:1px solid var(--line);border-radius:10px;padding:18px 20px}
 .muted{color:var(--muted)}.small{font-size:13px}
 .rooms{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px}
 .room{display:block;background:#fff;border:1px solid var(--line);border-left:5px solid var(--ok);border-radius:10px;padding:14px 16px;color:var(--ink);text-decoration:none}
 .room:hover{box-shadow:0 2px 8px #0000000f}
 .room.yellow{border-left-color:#d99a00}.room.red{border-left-color:var(--bad)}
 .room .name{font-weight:700;font-size:16px}
 .pill{display:inline-block;padding:2px 9px;border-radius:99px;font-size:12px;font-weight:600;white-space:nowrap}
 .p-ok{background:var(--ok-bg);color:var(--ok)}.p-warn{background:var(--warn-bg);color:var(--warn)}
 .p-bad{background:var(--bad-bg);color:var(--bad)}.p-off{background:#eef0f3;color:var(--muted)}
 label{display:block;font-size:13px;font-weight:600;color:var(--muted);margin-bottom:4px}
 input,select{font:inherit;padding:9px 11px;border:1px solid #cfd6de;border-radius:7px;background:#fff;width:100%}
 input:focus,select:focus{outline:2px solid #2c528233;border-color:var(--brand2)}
 .form{display:grid;grid-template-columns:2fr 1fr 1fr auto;gap:12px;align-items:end}
 @media(max-width:640px){.form{grid-template-columns:1fr 1fr}.form .wide{grid-column:1/-1}}
 .btn{font:inherit;font-weight:600;padding:9px 16px;border-radius:7px;border:1px solid var(--brand);background:var(--brand);color:#fff;cursor:pointer;text-decoration:none;display:inline-block}
 .btn:hover{background:var(--brand2)}
 .btn.sec{background:#fff;color:var(--ink);border-color:#cfd6de}.btn.sec:hover{background:#f1f3f6}
 .btn.danger{background:#fff;color:var(--bad);border-color:#f0b8b2}.btn.danger:hover{background:var(--bad-bg)}
 .btn.sm{padding:5px 11px;font-size:13px}
 table{width:100%;border-collapse:collapse;background:#fff}
 th,td{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);font-size:14px;vertical-align:middle}
 th{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);font-weight:600;background:#fafbfc}
 tr:last-child td{border-bottom:0}
 .tablewrap{border:1px solid var(--line);border-radius:10px;overflow:hidden}
 .alert{border-radius:10px;padding:14px 18px;margin:16px 0;border:1px solid}
 .alert.warn{background:var(--warn-bg);border-color:#f0d48a}.alert.bad{background:var(--bad-bg);border-color:#f0b8b2}
 .alert .btn{margin:8px 8px 0 0}
 .msg{border-top:1px solid var(--line);padding:12px 0}.msg:first-child{border-top:0;padding-top:0}
 .msg b{display:block}
 details summary{cursor:pointer;color:var(--muted);font-size:14px}
 pre{background:#fafbfc;border:1px solid var(--line);border-radius:8px;padding:12px;font-size:12.5px;max-height:320px;overflow:auto;white-space:pre-wrap}
 .bookform{display:grid;grid-template-columns:minmax(280px,360px) 1fr;gap:28px;align-items:start}
 @media(max-width:700px){.bookform{grid-template-columns:1fr}}
 .fields{display:grid;gap:14px}.fields .btn{justify-self:start;padding:10px 28px}
 .calhead{font-weight:700;margin-bottom:8px}
 .calgrid{display:grid;grid-template-columns:repeat(7,1fr);gap:4px;text-align:center}
 .wd{font-size:11.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em;padding:2px 0 4px}
 .calgrid input{position:absolute;opacity:0;pointer-events:none}
 .day{display:grid;place-items:center;height:38px;border-radius:7px;border:1px solid var(--line);background:#fff;
      font-weight:600;font-size:14px;color:var(--ink);cursor:pointer;margin:0;position:relative}
 .day:hover{border-color:var(--brand2)}
 .day.off{color:#c3c9d1;background:#f7f8fa;cursor:default;font-weight:400}
 .day.today{border-color:var(--brand2)}
 .day.mine::after,.dot{content:"";display:inline-block;width:6px;height:6px;border-radius:50%;background:#d99a00}
 .day.mine::after{position:absolute;bottom:4px}
 .calgrid input:checked + .day{background:var(--brand);border-color:var(--brand);color:#fff}
 .calgrid input:focus-visible + .day{outline:2px solid #2c528266}
 .alert.ok{background:var(--ok-bg);border-color:#a7d8bd}
 .schedbar{display:flex;align-items:center;gap:16px;flex-wrap:wrap;margin-bottom:12px}
 .daynav{display:flex;gap:4px}.daynav .btn{min-width:38px;text-align:center}.daynav .on{border-color:var(--brand2);color:var(--brand2)}
 .daytitle{font-size:16px}
 .sched{border:1px solid var(--line);border-radius:8px;overflow:auto;max-height:560px}
 .sched-head{display:flex;position:sticky;top:0;z-index:3;background:#fafbfc;border-bottom:1px solid var(--line)}
 .timecol-h,.timecol{width:62px;flex:none}
 .timecol-h{font-size:12px;color:var(--muted);padding:8px;font-weight:600}
 .roomcol-h{flex:1;min-width:150px;padding:8px;font-size:13px;font-weight:600;text-align:center;border-left:1px solid var(--line)}
 .sched-body{display:flex;position:relative}
 .slot-t{height:30px;font-size:12px;color:var(--muted);padding:2px 8px;border-top:1px solid #f0f2f5}
 .roomcol{flex:1;min-width:150px;position:relative;border-left:1px solid var(--line);cursor:pointer}
 .slot{height:30px;border-top:1px solid #f0f2f5}.slot:nth-child(odd){background:#fbfcfd}
 .roomcol:hover .slot{background:#f3f7fb}
 .bk{position:absolute;left:3px;right:3px;border-radius:6px;padding:3px 8px;font-size:12.5px;line-height:1.35;overflow:hidden;
     cursor:default;border-left:4px solid #2c8c84;background:#d9f1ee;color:#123b37}
 .bk b{font-weight:600}.bk span{color:#3b5c58}.bk em{display:block;font-style:normal;font-size:11.5px;opacity:.8}
 .bk.s-checked_in{background:#dbe7f6;border-left-color:var(--brand2);color:#142c4d}
 .bk.s-done{background:#eef0f3;border-left-color:#9aa4b0;color:#4a5563}
 .bk.s-released{background:repeating-linear-gradient(135deg,#fdf4f3 0 8px,#fbeceb 8px 16px);border:1px dashed #e7b4ae;
     border-left:4px solid #e7b4ae;color:#a86a63;opacity:.75;pointer-events:none}   /* faded: the room is free again */
 .nowline{position:absolute;left:0;right:0;height:2px;background:var(--bad);z-index:2;pointer-events:none}
 .rules{background:#fff;border:1px solid #f0b8b2;border-left:6px solid var(--bad);border-radius:10px;margin-bottom:18px;overflow:hidden}
 .rules-head{display:flex;align-items:center;gap:12px;padding:14px 20px;background:var(--bad-bg);color:var(--bad)}
 .rules-head b{display:block;font-size:16px}.rules-head span{font-size:13px;color:#8a3b33}
 .rules-grid{display:grid;grid-template-columns:1fr 1fr;gap:0}
 @media(max-width:760px){.rules-grid{grid-template-columns:1fr}}
 .rule{display:flex;gap:14px;padding:16px 20px}
 .rule+.rule{border-left:1px solid #f6d3cf}
 @media(max-width:760px){.rule+.rule{border-left:0;border-top:1px solid #f6d3cf}}
 .rule svg{color:var(--bad);flex:none;margin-top:2px}
 .rule b{display:block;color:var(--ink);margin-bottom:4px}
 .rule p{margin:0 0 6px;font-size:14px;color:#3a4250}
 .rule small{display:block;font-size:12.5px;color:var(--muted)}
 .rules-foot{padding:12px 20px;background:#fff7f6;border-top:1px solid #f6d3cf;font-size:14px;color:#7a1a12}
 .rules-foot b{color:var(--bad)}
 .stats{display:flex;gap:28px;flex-wrap:wrap}.stats div b{display:block;font-size:20px}
 .stats div span{font-size:13px;color:var(--muted)}
</style>

<title>Library Study Rooms</title>
<script>
 window.addEventListener('DOMContentLoaded', () => {
   const sc = document.querySelector('.sched');
   if (sc) {
     const line = document.querySelector('.nowline');
     sc.scrollTop = line ? Math.max(0, line.offsetTop - 150) : 480;
   }
 });
 // Live-update only dynamic sections via fetch() without ever reloading the page
 let liveInFlight = false;
 async function refreshLiveSections() {
   if (liveInFlight || document.hidden) return;
   liveInFlight = true;
   try {
     const url = new URL(window.location.href);
     url.searchParams.set('live', '1');
     const res = await fetch(url.toString(), { headers: { 'X-Requested-With': 'fetch' } });
     if (!res.ok || (res.redirected && res.url.includes('/login'))) return;
     const html = await res.text();
     const doc = new DOMParser().parseFromString(html, 'text/html');
     for (const id of ['live-alerts', 'live-stats', 'live-schedule', 'live-bookings', 'live-inbox', 'live-activity']) {
       const cur = document.getElementById(id);
       const fresh = doc.getElementById(id);
       if (cur && fresh && cur.innerHTML !== fresh.innerHTML) {
         cur.innerHTML = fresh.innerHTML;
       }
     }
     // Sync calendar booking indicator dots without disturbing the selected date
     doc.querySelectorAll('.calgrid label.day[for]').forEach(freshLbl => {
       const curLbl = document.querySelector(`.calgrid label.day[for="${freshLbl.getAttribute('for')}"]`);
       if (curLbl) curLbl.classList.toggle('mine', freshLbl.classList.contains('mine'));
     });
   } catch (e) {} finally {
     liveInFlight = false;
   }
 }
 setInterval(refreshLiveSections, 5000);
</script>

<div class=top><div class=in>
 <div class=logo>LS</div>
 <div class=brand><b>Library Study Rooms</b><span>Booking service{{ ' · demo timings' if demo else '' }}</span></div>
 <nav>{% if me %}<span>{{ users[me].full_name }}</span><a href=/>Bookings</a>{% endif %}<a href=/board>Door boards</a><a href=/admin>Admin</a>{% if me %}<a href=/logout>Sign out</a>{% endif %}</nav>
</div></div>

<main>
<section class=rules>
 <div class=rules-head>
  <svg viewBox="0 0 24 24" width=22 height=22 aria-hidden=true><path fill="currentColor" d="M12 2 1 21h22L12 2zm0 4.2L19.5 19h-15L12 6.2zM11 10v4h2v-4h-2zm0 6v2h2v-2h-2z"/></svg>
  <div><b>Study room rules</b><span>Please read before you book</span></div>
 </div>
 <div class=rules-grid>
  <div class=rule>
   <svg viewBox="0 0 24 24" width=26 height=26 aria-hidden=true><path fill="currentColor" d="M3 9v6h4l5 5V4L7 9H3zm13.5 3A4.5 4.5 0 0 0 14 8v8a4.5 4.5 0 0 0 2.5-4zM14 3.2v2.1a7 7 0 0 1 0 13.4v2.1a9 9 0 0 0 0-17.6z"/></svg>
   <div><b>Keep your voice down</b>
    <p>The study rooms are next to each other, so please be considerate of the people studying around you.
     A sound sensor in each room checks the noise level and the door screen will ask you to lower your voice if it gets too loud.</p>
    <small>Privacy: only the loudness is measured. Nothing is recorded, stored or sent.</small></div>
  </div>
  <div class=rule>
   <svg viewBox="0 0 24 24" width=26 height=26 aria-hidden=true><path fill="currentColor" d="M9 3 7.2 5H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-3.2L15 3H9zm3 5a5 5 0 1 1 0 10 5 5 0 0 1 0-10zm0 2a3 3 0 1 0 0 6 3 3 0 0 0 0-6z"/></svg>
   <div><b>Leave the room as you found it</b>
    <p>Be respectful of the people who use the room after you: take your trash with you and leave nothing behind.
     A camera takes a picture of the room at the start and at the end of your booking. If the room is left messy, you get a strike.</p>
    <small>Privacy: the pictures are taken only at the exact start and the exact end of the booking, when no one should be in the room. They are compared on the device to find leftover objects and are never stored.</small></div>
  </div>
 </div>
 <div class=rules-foot><b>{{max_strikes}} strikes</b> (messy room or missed booking) = you can't book a study room until the end of the semester.</div>
</section>
<div class=card style="margin-bottom:18px;display:flex;align-items:center;gap:14px;flex-wrap:wrap">
 <div style="flex:1;min-width:220px"><b>Door boards</b><br><span class="small muted">See the screen next to each door: the check-in bomb, the noise check and the camera room check.</span></div>
 {% for r in rooms %}<a class="btn sec sm" href="/board/{{r}}" target=_blank>{{r}}</a>{% endfor %}
</div>

<div id=live-alerts>
{% for b in ask %}
 <div class="alert warn"><b>Are you coming to {{b.room}} at {{b.start.strftime('%H:%M')}}?</b><br>
  If you can't make it, release the room. Releasing never gives a strike.<br>
  <a class=btn href="/answer/{{b.id}}/yes">Yes, I'm coming</a><a class="btn sec" href="/answer/{{b.id}}/no">No, release the room</a></div>
{% endfor %}
{% if users[me].banned_until and users[me].banned_until > now %}
 <div class="alert bad"><b>Your booking rights are suspended until {{users[me].banned_until.strftime('%d %b %Y')}}.</b>
  You reached {{max_strikes}} strikes. Total suspensions: {{users[me].bans_count}}.</div>
{% endif %}
</div>

<div class=card><div class=stats id=live-stats>
 <div><b>{{left}} h</b><span>left today (max {{max_hours}} h)</span></div>
 <div><b>{{users[me].strikes}} / {{max_strikes}}</b><span>strikes</span></div>
 <div><b>{{users[me].email}}</b><span>notifications go to</span></div>
</div></div>

<h2>Room schedule</h2>
<div class=card style="padding:14px 16px">
 <div class=schedbar>
  <div class=daynav>
   <a class="btn sec sm" href="/?day={{sched.prev}}" title="Previous day">&lsaquo;</a>
   <a class="btn sec sm{{' on' if sched.is_today}}" href="/">Today</a>
   <a class="btn sec sm" href="/?day={{sched.next}}" title="Next day">&rsaquo;</a>
  </div>
  <b class=daytitle>{{sched.day.strftime('%A %d %B %Y')}}</b>
  <span class="small muted">Click a free slot to fill in the booking form.</span>
 </div>
 <div class=sched>
  <div class=sched-head>
   <div class=timecol-h>Time</div>
   {% for c in sched.cols %}<div class=roomcol-h>{{c.room}}</div>{% endfor %}
  </div>
  <div class=sched-body id=live-schedule style="height:{{sched.height}}px">
   <div class=timecol>{% for h in sched.hours %}<div class=slot-t>{{h}}</div>{% endfor %}</div>
   {% for c in sched.cols %}
    <div class=roomcol data-room="{{c.room}}" data-day="{{sched.day.isoformat()}}">
     {% for h in sched.hours %}<div class=slot></div>{% endfor %}
     {% for b in c.blocks %}
      <div class="bk s-{{b.status}}" style="top:{{b.top}}px;height:{{b.height}}px" title="{{b.name}} · {{b.times}}{{' · ' + b.label if b.label}}">
       <b>{{b.name}}</b> <span>{{b.times}}</span>{% if b.label and b.height >= 44 %}<em>{{b.label}}</em>{% endif %}
      </div>
     {% endfor %}
     {% if sched.now_line is not none %}<div class=nowline style="top:{{sched.now_line}}px"></div>{% endif %}
    </div>
   {% endfor %}
  </div>
 </div>
</div>
<script>
 // Click on a free slot -> put room, day and time into the booking form (delegated so live updates keep working)
 document.querySelector('.sched').addEventListener('click', e => {
   const col = e.target.closest('.roomcol');
   if (!col || e.target.closest('.bk')) return;
   const y = e.clientY - col.getBoundingClientRect().top;
   const rawMins = {{sched_from}} * 60 + Math.floor(y / {{px_per_min}} / 30) * 30;
   const mins = Math.max(0, Math.min(23 * 60 + 30, rawMins));
   const time = String(Math.floor(mins / 60)).padStart(2, '0') + ':' + String(mins % 60).padStart(2, '0');
   const form = document.querySelector('.bookform');
   form.room.value = col.dataset.room;
   form.time.value = time;
   const day = document.getElementById('d' + col.dataset.day);
   if (day && !day.disabled) day.checked = true;
   form.scrollIntoView({ behavior: 'smooth', block: 'center' });
 });
</script>

<h2>Book a room</h2>
{% if msg %}<div class="alert bad" style="margin-top:0">{{msg|clean}}</div>{% endif %}
{% if msg_ok %}<div class="alert ok" style="margin-top:0">{{msg_ok}}</div>{% endif %}
<div class=card>
 <form method=post action=/book class=bookform>
  <div class=cal>
   <div class=calhead>{{cal_title}}</div>
   <div class=calgrid>
    {% for w in ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'] %}<div class=wd>{{w}}</div>{% endfor %}
    {% for d in days %}
     {% if d.disabled %}<span class="day off">{{d.num}}</span>
     {% else %}<input type=radio name=date id="d{{d.iso}}" value="{{d.iso}}" {{'checked' if d.iso == default_date}}>
      <label for="d{{d.iso}}" class="day{{' today' if d.today}}{{' mine' if d.mine}}" title="{{d.iso}}">{{d.num}}</label>{% endif %}
    {% endfor %}
   </div>
   <div class="small muted" style="margin-top:8px"><span class=dot></span> you already have a booking that day</div>
  </div>
  <div class=fields>
   <div><label>Room</label><select name=room>{% for r in rooms %}<option>{{r}}</option>{% endfor %}</select></div>
   <div><label>Start time</label><input name=time type=time value="{{default_time}}" required></div>
   <div><label>Duration (min)</label><input name=duration type=number min=1 max=240 value=60 required></div>
   <button class=btn>Book</button>
  </div>
 </form>
 <p class="small muted" style="margin:12px 0 0">Check in at the door within the check-in window, or the booking is released and you get a strike.</p>
</div>

<h2>My bookings</h2>
<div class=tablewrap><table>
 <thead><tr><th>Room</th><th>Time</th><th>Status</th><th>Room check</th><th></th></tr></thead>
 <tbody id=live-bookings>
 {% for b in my|reverse %}
  <tr>
   <td><b>{{b.room}}</b></td>
   <td>{{b.start.strftime('%d %b, %H:%M')}} – {{b.end.strftime('%H:%M')}}</td>
   <td>{% set st = {'booked':('Booked','p-off'),'confirmed':('Confirmed','p-ok'),'checked_in':('In progress','p-ok'),
                    'done':('Completed','p-off'),'released':('No-show','p-bad'),'cancelled':('Cancelled','p-off')}[b.status] %}
       <span class="pill {{st[1]}}">{{st[0]}}</span></td>
   <td>{% if b.inspected %}{% if b.messy %}<span class="pill p-bad">Left messy · strike</span>{% else %}<span class="pill p-ok">Left clean</span>{% endif %}
       {% else %}<span class=muted>–</span>{% endif %}</td>
   <td style="text-align:right">
    {% if b.status in ('booked','confirmed') %}
     <form method=post action="/cancel/{{b.id}}" style=display:inline><button class="btn sec sm">Cancel</button></form>{% endif %}
    {% if b.status == 'checked_in' %}
     <form method=post action="/stop/{{b.id}}" style=display:inline><button class="btn danger sm">End now</button></form>{% endif %}
   </td>
  </tr>
 {% else %}
  <tr><td colspan=5 class=muted>No bookings yet.</td></tr>
 {% endfor %}
 </tbody>
</table></div>

<h2>Notifications</h2>
<div class=card id=live-inbox>
{% for m in users[me].inbox %}
 <div class=msg><span class="small muted">{{m.time.strftime('%d %b, %H:%M')}}</span><b>{{m.subject|clean}}</b>
  <span>{{m.text|clean}}</span><br>
  {% for label, url in m.links %}<a class="btn sec sm" style="margin-top:6px" href="{{url}}">{{label}}</a> {% endfor %}</div>
{% else %}<span class=muted>No notifications.</span>{% endfor %}
</div>

<h2>Activity</h2>
<details class=card><summary>Show the latest activity</summary>
<pre id=live-activity>{% for line in log[:40] %}{{ line|clean }}
{% endfor %}</pre></details>
</main>
"""


@app.get("/")
def home():
    me = logged_in()
    if not me:
        return redirect("/login")
    days, cal_title = calendar_days(me)
    try:
        day = datetime.strptime(request.args.get("day", ""), "%Y-%m-%d").date()
    except ValueError:
        day = now().date()
    is_live = request.args.get("live") == "1"
    default_dt = now() + timedelta(minutes=1)
    return render_template_string(
        PAGE,
        demo=DEMO,
        screens=[screen_state(r) for r in ROOMS],
        users=users,
        me=me,
        left=round(max(0.0, MAX_HOURS_PER_DAY - hours_used_today(me)), 1),
        max_strikes=STRIKES_FOR_BAN,
        rooms=ROOMS,
        my=[b for b in bookings if b["user"] == me],
        log=log,
        ask=[b for b in bookings if b["user"] == me and b["asked"] and b["status"] == "booked"],
        now=now(),
        max_hours=MAX_HOURS_PER_DAY,
        days=days,
        cal_title=cal_title,
        default_date=default_dt.date().isoformat(),
        default_time=default_dt.strftime("%H:%M"),
        msg=None if is_live else session.pop("msg", None),
        msg_ok=None if is_live else session.pop("msg_ok", None),
        sched=day_schedule(day),
        semester_end=SEMESTER_END,
        sched_from=SCHEDULE_FROM,
        px_per_min=PX_PER_MIN,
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
    if (['in_use', 'defused', 'close', 'late'].includes(d.state)) {
      btn.hidden = false; btn.textContent = "⏹ I'm leaving (stop now)";
      btn.onclick = () => { if (confirm('End your booking now and free the room?')) fetch(api('/checkout'), { method: 'POST' }).then(poll); };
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



# ---------------- Virtual door board (the XIAO board, in the browser) ----------------
# Lets website visitors try what the real board does without the hardware:
# noise check with their microphone (Uncle Ben) and the before/after room photo check.

DEMO_BOOKING = timedelta(minutes=2) if DEMO else timedelta(minutes=30)


@app.post("/api/rooms/<room>/noise")
def api_noise(room):
    """The board reports a 'too loud' moment (only the loudness, never any sound)."""
    if room not in ROOMS:
        return jsonify(ok=False, message="unknown room"), 404
    data = request.get_json(silent=True) or {}
    try:
        dbfs = float(data.get("dbfs", 0))
    except (TypeError, ValueError):
        dbfs = 0.0
    b = current_booking(room)
    who = f" ({users[b['user']]['full_name']})" if b and b["status"] == "checked_in" else ""
    say(f"🔊 Too loud in {room}{who}: {dbfs:.1f} dBFS, door screen asked to lower the voice")
    return jsonify(ok=True)


@app.post("/api/rooms/<room>/demo")
def api_demo(room):
    """One-click demo booking for website visitors.
    mode=bomb   -> a booking starts now, nobody checked in: the fuse burns
    mode=in_use -> a booking starts now and is already checked in: noise + camera check"""
    if room not in ROOMS:
        return jsonify(ok=False, message="unknown room"), 404
    data = request.get_json(silent=True) or {}
    mode = data.get("mode", "bomb")
    t = now()
    end = t + DEMO_BOOKING
    if not room_is_free(room, t, end):
        return jsonify(ok=False, message=f"{room} is busy right now. Wait a moment or pick another room."), 400
    for key, u in sorted(users.items(), key=lambda kv: kv[1]["passcode"]):
        if u["passcode"] < "1001":
            continue
        if u["banned_until"] and t < u["banned_until"]:
            continue
        if hours_used_today(key) + DEMO_BOOKING.total_seconds() / 3600 > MAX_HOURS_PER_DAY:
            continue
        result = try_book(key, room, t, end)
        if isinstance(result, str):
            continue
        if mode == "in_use":
            result["status"], result["checked_in_at"] = "checked_in", t
            say(f"✂️ {u['full_name']} checked in to {room} (demo)")
        else:
            result["asked"] = True   # no "are you coming?" email for a demo
        save_state()
        return jsonify(ok=True, user=u["full_name"])
    return jsonify(ok=False, message="No demo student available right now."), 400


@app.get("/board")
def board_index():
    return redirect("/board/" + ROOMS[-1])


@app.get("/board/<room>")
def board(room):
    room = OLD_ROOM_NAMES.get(room, room)
    if room not in ROOMS:
        return "Unknown room", 404
    return render_template_string(BOARD, room=room, rooms=ROOMS, demo=DEMO, me=logged_in(), users=users,
                                  happy=HAPPY_FACE_PNG, sad=SAD_FACE_PNG,
                                  window=CHECKIN_WINDOW.total_seconds(), demo_minutes=DEMO_BOOKING.total_seconds() / 60)


HAPPY_FACE_PNG = "iVBORw0KGgoAAAANSUhEUgAAAF4AAABkCAIAAACAURDyAAAoGElEQVR4XuV8b4gc13bnyaME50IP3As9UAUjmAIJVMIC92CDe7DgaRJB3Bt/8Ah/eKN9C7bYQFbOwmIlS9Z6gUfs/ZC1EkjeJB9epMfmIfnDW48XvGkHFFoBmR6BzJRAQiWYgRqYgVswDffCNNwDqg/LuVXd0zMayfZzLBlyGOSR3H/uPfec3znnd86t30n+9xn4IQn6xVAJGAAEgsC1xdziPxp7ZxWboX17buVVo02BR8A+dgCApX9Z6eo3/tvtJfi3+6jvKug1QgErBYWQgQRHQNj5Z2f/742kEeZFSkX+/p9clK3z2TDvun5eWgBCgSBk4TSryev030RBv/NDsJpKKQ5ITakoCJ2xURAu0lxERI/W8s9XJCCWCAGJJkADDAGUWIDqlYDHklYrEUl0fWdFTUsNlhxb0HfXzotXDQIYsvF0HEFotW1Tor/K05u9VlmcPxvKUKhAmnWAIQgJMlHQYD8CVJZg+df9q48KkggltE+0Ft5YyGY1KVjbzUSJ39F8XqRDjdHhZJQkW5F8JFdu3uo2+3ab2gCX/2RRSqQAwJIKAEMJDQAQUAIgwjTEYXSRZP73XfnWPJRm5bM0/fusNdOae2MeXgI9Ze2ORsTf2nxepGqINwmLRzv6s6z3eTfdyBbfbrdeOZN/ll6IoyhJTG4xiSECDNi22JGGBAHCFAIqU1B8Klk4lvVz3XlnQTXjtTQHgP6tXryZzL/VyiJ8qHP122rnR98VPH9bQRAQwMWj5/O/Sld+eYPALf2k0/n9hfyBjUtovZSAQ5Qh7DhRghgaGLL5CPSmlhViywA4CMWZ0y1ZQHpHt1+OO2eThdPJ+3+6SK7Qv8naZSueZrz67db4YlTjYdK9G59f+8tevt3/4GcXW6/OJbNhGEVxA1txBDPSTQEoALL69prZKWjXUkD8jwHZTW02csht/sVaNCvmZpSzaIe0cPpkPBNhAB/8aSd5WerPs9jFqBRHrm8vL8ChKojpHJ1Pf9kjkb//Py4WW3b+tTg5FYahLIBUE6G09qYmsvKVmEpLJeIjAw2wD3KXEwinJNJ27gqLSLECHYBsSGsNEWRZoVqydSrK7qXyS4xel3lgEL416LwA1UAgAMB9YbTOP/zz83meywbK6RCIbn2R5qtZ+2yS/2vKcGt8UjeLtLGp7xqVKJwBiB1KZb7KaBfwuCKr5S5R7tJQYGksQdiELNVmCNFMuLaadY51ZCJTnWLw7bTzvFWDIKg0F8X5Xto992YHyEQKshzSe2k8g2v3LBYGNrUIGaH1ui3u5SiBLOAQ9IZm1QSCipwKCw0MSwIEe0cDKhrk8QmEbUuEeujzxqCABq1+wWk0TinYdd9qu89VNV4vrhN31n691no1AYDeqo5DePgoFwGYAeS5nicqvsjkSwqsow1GUCrABWAAYQg0oCqbQ/9X86VGAEEopct3tJFoBwQNNNZiSSClUti71Xv/1Yu2ZfPg26WCz1U1LAHIDPXQRiHqgc4eWb0J8QzYgevetlCQLAGGlN/RlsM1FED8Z8m/s5oCwCpIcU1ASBAB/xjC7JFINxECSI6TaiAAmiHk64WUcuWzbutY20xZ+20M5/mpBkGY0pyLF1b/5lao0BSbRBA1XW/Vrt4HIDIEqjRZSTnQZgB5AC5AaISiKaSUSaySE6FoKNmUlqD/ZWYNuSFlVvetIWup0GxNAeTbGIWcClsLrgTRENlmtrS9lB8rIPCZ9DeT56WaupIGuS7dwNnS2QZhgLm2RAZK4chYIkukA8AZKZpR2IwiJaWUgEIhtE+HXEMhObI4lPFsZNCJAFw5S0R2aMkYPbBmoO2QskeWzbOBnCuSkA1c+WxF/XHM0fEbB/LnpBoMhCWzEM+v/uoWb4NAF4Tg8oK42qYCSpQNVLOxDGWk1DjBt9bS46IoSTZNFBIo5MJyx+nNzTx3An3dUG0iEFEoZFPSkKy1bmjskKgkQoNSpo/Sf5h6/yrcsCUXp99EnotqSi56TEDzZev6et8MjUDhhs5aCyUn/rIRqqaSDRSoAEDvGCh9Djs+4RKyBy5qKCo1BEpvU55ra4ECRuV9r/Rwhg1EVKIBjvy3DIGI+jd7xWsGWZvfyK2ei2oCIHJKRd1b3XxbA4IZGCLi+NqQosE2AgCWT5uLoEr2nW0J2X1QaNuvxUVBQE6UlNuR1ewT3na1dQEgAgApGbAb2L3Z7bx5/pbpf0PK4nmoxgOwPh920uyWJeuDCwcaRCahWAtDzu04EZyQ8fYAhCtdpx11XlfdL7Ncu4V23AdHRB5rRsb1xFb2bCPAMAyLoohSbJ+eS7fWvol2vv8aqnKKAKOBcIWxQ4vASX1lKY7Y5qvtuf0/tQRchc6dEK0T2P/K6B3XTtTavaIYQNRUyAgtmOSrqg8f0Q8BWv/5YTO88r8+UquAUwp9Rv5seR5UFltNYE4+iNb+vk9gpQyfsSZ2AY+pVfoCgEQUNvmYs0cmPqYwcByAgFOYkfo4VLN1+T/ZWCpTmrQj/1cqCUs49/ML14NuFEQ0YVhPyvfuUKwX0hdOLWX/nFqy4Uz4jPApUDA1583HDBxjBJBgNoIL7rlZxEADUOdl1hSHtiGYIVlCIiZzLO+fzbF2VSZVx+rzaka01q79snf5Ly8u51cxUM/QzveuGigZgPXdIlvNUMpDTsefJ9t3wGFLe4+LJMSzlMQymZVRE0Ip1BQgOramar/eLlg7u5wrWov5APJtm+Y2LyAfQFGiZK9FMbYj/y7ZkOlGlnyRwcv47FD1/aqGTQbMuca8vpVlRRaG+02mJBGg4yWQGTI1E0nqvIYLLUxOqPioYwThrfmaaS+W78GE/01EHs7mPdAYi3oHsw3q3adbD6wegEWUiMwNjlIBDHD1Zu+DN9+/vL4cMcd8eNn5ParG9wlcNB3pVKdfZZzXHoCAADmGE0mkuWO49IbstITinoHjky4VY2odw8lrx+NLjesV7vr/zR2r6q+oGqBm4WSCndNY7IreV2blNq1tWAJOKVlBXs+mMP1bKcx6EvYpOvgeVcNBF8xiowUF3RhkycwsRyLvO46hgmhoIwmds3Lx96L0kcsLsP5saYA05B2ETSkadDDoTC7Z44oZgLVVlsQ7z9Zp5V/M4us433YXIlg8K9OUrt+i7j2mxDg4Bkhks3Rt4fR8b73/NPL4W6imjhgj+Sbptggw39KUbXreWwAYAehKIEuqQYtvyKU/wJMxm0mkxPk/zz/6VRGH/gVD/vg4xIs/jRffkIKz3kl78RE6QG1x+dfFyi1tLCGCaiDjTmEv/EHYagnw6ZJq2IUzuNCWvRSWP7P9BwWg5I8rqNNod6HnedZD8uNvpJpKKcZDQ62Zb9IkLB3zTNuF2eamB38VxxGrEDqvw8W35MlT3oCInMX4GPzT3yTLvzHpuo0jjGciB1Bsm+6tvJUkJ4+hLynG51L5BfZu51lWLJ4Jo1B4CkJbgs5Pk6U3UQQGSh/OS/9eoIU2LrTk9Vt09RNKC66zsvWcgdo3CJ/UxDfLa0omkxamExpaeEwoZFHSw91cPZNSxBIIQW4I+6vclIZdnOz8Cbj4plxoczB27DVsWTBKagUIjyoOpOIE3zehOFFmR/NtlvEeGHHIEYiGR6GhRyVWgWPk5vDvPEjX1Be/nrxyG5jfx8u/tP1tufBHndVjGZaHh/CvsZrKSHBKdUB+jBH/RQoo5Rrge49Jk36GdniPQvg+tKMhxdJe/AkunUYBTFk5iaLBSMGONgQYsO6MlNBQdqBBm5AdDUWA/uTZfWrE3RNkvQCYzcKuGwgUNgCPsCViA0TTa6YC/hJgQM4Qsxslxcfhw5/ipb+lfLPAU4qMO7TP+XWqCYQmc1kmS7qn12/IU20RzpkyTzbsx1H7sk0Lo5/RP0XgjZkhtZr04Ts4fwaYX9pijlIEaIaYrYOxzhYWCOWxSMkknonj1xDKArYzN6xKqzEQjMN2FW4rs3BKSvVGAo0Yhpzd6O2c1lO5A1GEUYN75Kx6sD4V8Comio/j0mlY4fcm2U5a632/PEs1CEIPzYWj84u6B7AanWpDGEOAambB0EprI+vIZNnk+BQY84dMrkQV0IU3YL4NzvNW7PwDDk/dO9hfhyhGlBGUYL/S7ksLkEahnD8dLbwSCizATpSZe5Hb0zRsFA4a7Gj9B5TeX8sLT+uVvoJlRwTZcK1jMD9jgbkb9scoqmCF5l8BOxD9IHKQHogwlTxVNR6cmHy6YLWCVVDoyApbQMBLQZQisGz5Y2A+TJjcLqE9Swsv82poCJYkTkfMp5TQfp1aLxsMKIqY2aNS0hByDekje/0fi+7n8O6b4clXvLt5tx6tdyI2SvHwnr3xmda7kMSqfQIjyR7vVyWtgfRfjd0gG0YySjzeage2sr1omjoNR6B63HsQ9ETi9xTVMGkgTEnnmy3c+hSmGM4EGig9NJYabO6Ia+KnSVX1E0AicfFVjCILJWIYhy8noiF5nyWpgGBoXaHBclBn6JEQHcP5tsoH2L2Zf/R32cKZaOnNuK4566McgXGAn36er3yet1rxhXfiOOTGS537e+7dkE7eVHgsERWiDwsYsvl4N+QXRy7DrT4gUnlIQvx1WDO0vqitaBULxNQ0kCRbqEZbNmIwKav8cA0RAs7Hcr5RgyjvkDT/VFmsT2cZAppM7tXWMORFxyFcfCduvxpd/eRhGOJ/OBv7QYCR+fg0xxGT5RfeaS2c9nnz0AHz5OSDHOe7FKjo5RY0EAaF2XhIzENXmSEoxbHfQdE5Anrm3NX7VxVGBxT0Narx3GJ1/P6syPqAkuPQ/RPQrTIXvnv9NNuJg2ixieAsBJIXzXoxbujzCB+MuSvCihsFoFpfFXDS3AmM/9scn3AVufeEfxcBLb2dCPTjE6PqQYwyU9VU0JBQWnMvt5l2Qx4LiI95OtGSLiiOpZgi4TI1iMjTGryqCfk6q+GkYy/N86mBgUEuXLx5hCd8oqenNtwqGWocWo4kVSU5hGLLuiE30qKQp6xsQPGpiEP4XtI1QcSQ7yhVxdd4pbwB76+BLz39hBbbUeljWV1M+RkcNnML5PAoxmGUpwYCUkdRMeNRJ41g0uRIaz6az3T/QOf367JhlHWMZIghXsSQHDGH4r/8qUIlqCmVBAhmTXA+hGYL9DZFs4hMj0P8qs+Sqj2P05axBMw/+Hpyv9Z81Nv/rZVeRv+2L2nmNauw6jo4OQ1Wg4r47VzE+u24gNoB9QO5xl82mSjsV83eVr3GBEC/LCKQ8Rj/KnTg/xjk89r3WWPxZ0qtRnypGeuda1UuSwBxgmIG87skj46+6kntovA695UUuzAbkTfe6ntZy57H84Vo1cMMOHWsIIY9cQxkI/fkiD62geokRjwp/7vLvN3hgUpqjGx7OFgJj5sGuHz/+sLR+ZAydukajBkOnStaUzgvW+lW7/AJhACZDC+dHG0+iiu0qnxggl7gZXn45DJa5YXr33XpI8stu8fA/RfJqklmcfGthHcSQPag6N7MmdmzYHf5E+UUxKFceBmTU0JITwvWdsTHVOnU7hD7QF2m+uMryde8uToSC6Fg10ymr3X44dIRVWtqlnaLSgV4BLmYpQJnOvSgKxq61rc/UhB2DmxcRr2S4sNoRKYddgtwRkz51fjasvpFTku9RSr0uFDWGYBA6Ugs/1pf+ywHoDOvxguvhfFRIZucT/Oxe76ukjiUi2c5ontyA3Jtsnv21q18+Vd27pXwgz+M515ixx8dA0BDmA3jiM12z+NGfL4rbbsR9gPR39Vq0nOqBGRhupWQvSRjVxaVZiBQthFmFMHGdau1asqRk/vaqIlO92Mh4+mEnqgV2NMCkYgQzBr3GythjPDpTCitofy+9QDsN9eQeQHv/c+1/p3iwtvJxf8cx8dGVKm3qdq4K+WWoJqomDCs/k5zL0fwZgyD5PpN/dHfrv7uf9r8xc9a59+UPmjw28220Vs2Pu63cLCxiwQ0BxCD7POn7UFEYEq6EM1fBnBmxeze4PahfzPnRDvYBglTYBveKn0t5zepQCZE2YVAZSV+CvmksqsaP1bhxXCB9DURcIdsZJ21s8ZJlKc6T3V4XIpQ5QWe/9M0fWT/4aP2+Z/EnAcOrH+pry19r8YryMcBNkBiVqxSVY0aVgRw/idqob1w/r/2/+N/T4mSC29LN7A2N2bAehFNrp5GexjvxbuByUhU+cEE0X7p+OK7RWp2bqiIrZq/2FNnFY/tsZ19lxOnKhbweKIEjNQJZe71YmhFUzHteneb/L5qtqOKY0/gIqCLW5HOTbFu0YrL17LVB/b/XGmfezuCQnsWQtTqqKnPUWJVkVijvsq+HieB2zRRU3z6d/Pn/nDt0l9noWzNSWcsxadirtE55R0tZmJJgg3Fcktsv/zo3ZJo54Y6Kpl3Aj4NvUWu8CjANRDnFIJndj2G1z/E+UIjhCYuNaPYk2YHOUAmqLKq0vUBZcSbVOJjdpSo8FS8ctvd+Odi6cdyISG3wY3dmoLZ94l7pPfeJ4wJh0p4Gl+AdQrM5Z9ENIQrv8xJqJPtSDScLyA87j4pY4fdL0GRXY2nR+DE5AiSYDC3hmAKpVSsl8nOfG3DDghwJhabudwlFxxUDT4GGHJ7m4MxjfoB+yIow7At5dWbdjbE99+OaUvrIQjU2ACpEKTwMauiEjxaH9xX1XXxGyZwQ0OWrAFXYhJHF99Orvwm669D/BLCYOQm49p94oSqVflcZJ8EVd7mbbh+kQoRmoJvTpRotbGWomPMRXiVT2ScZIWMXKDVEWR2bv/4gQ8P6F1PCtD70lnPCfizUt1bNn1kP3hndu60dBYkMWFudynfMrCuOVUJSPIAEuCRUY453h5xdCfiH8cYJIWM8KiUDVCheDfA6zfz5d/knXasGCtH1nqI1Ug4AvD44P+oz7HKbve6pYhCcu4FM7HeyM22USfiOlOqLah2EIHcxOCmyWHFKx7hSFfn9WOpYgSyd1/9LA8lLr0VQck4CiFrWTEcJo4QLM8U2aFxu5aJm8l+NmOihEAJFSEPKElsCM8HF8zUDM3JWTz/Rnjl15u9u3TuLGcv+xZQDxH48+M5SnyKang0rGZlJ1SHTLUjRscS/SivQ4PPuP3njkPywQmHyRX4KD5RE01KgKsprD6gpd8PmRW3tuLfquIIAuE5CikwqStbnx/vg89qCRy2HGNfuQlDHsypinIhZefH6sonm93bunM64iSorm8ODqgAqqexfArKwjMaI5dmL1D8ZwW6suJBRsUxw/PIOP2aXHlYe//IqDjisx1jTYXXPgaX0LvDJ9k5owBsnctXFXYVYplbMhAUtY15HNyrHpmFGKE7q6weg6yW5stO24qxfUL27tliIOOwUuR+QKk25Td+oOz2yenRjtGZaigI/A7rqDnSVBV6x0lE9dFV4lRxFENuAfGNrv0XtJjfQ1VFb9/o8TusPscXRG6IvdSGEluJ18VkYV2BUenPGcfpxoj0PCgTlEhdgtcEsGrC/Cm88gk8XOch07rIqsJ/NbbCRq1GLn9QftSTMVHsnc6/iJXCPsw/yPnLOMGvZVyeMUeXAQj9mNyTI2AoRTOpr07UpctIPNbkWmSbEM9i3OSW9751VU4BRAPtNnO3nXMGaA2/rPRhmK3VMfVjtRsUrsjdsEoRR9qvJIDWMSbJ0o06GzowpyQee6CpSIUnJLiSXe/ES/r+lehswqlK5S+V1aCCBuo7WVU51JSSL1z85ziznWPQhikQ5sDeOELpupisWvr7e2w8ueqspWRWMmQMq15aFdTqHJfbLDORGxAMDQ1zLjWPAHnfrH2jbnhXLMc4saxtnPtQJRsLIuR6lEaPTaZS4hEEqXyu56eX9lNygeQIQjSw5u6aOjUHzXhkNfxl5l6Psh5zhQVyQsVd+sogfQN1y0rcBCHdRMpXqS3fLZZ3ex+AZEa2IV2Agsm68bQm8JQiQDzN/+K7alVfZSJ59EP2YkYCSX7vkHfLM+S1eI00agbjkGP3LiOnQUosCt/MC0CMp9tKjtZuCkUjpEGmGvMSEHZz71y1hryL7/TjY6iHhV7tQhRLGQOGfJ+kyGknj2Nwxto0Ezw6X6+M5zdzpo1VkKvHPFK/T7hWdjk7jnLWiNk5/sqqBzISrxlQ/m4gr5gX4rUzHn4AZgUJfH2KyK2r8onxHF9PjWq0ytwmF+JEwLNMxlOudatvz+8AGGH5VudDgHzkCuP38ywfHRFwhKJEyqMSyNit3K6vUp4hmDiJIIwF/7t1Aw+l1VJKwmmMYslk7BHkkmdCqtY/qlAcbVOR83TEPrhh86kiAvrp1j0IYO1UZAUry1pY+cKniwcn9Mh5m+rftf1Vsw/C645lPZ6EAY9dj/Q10l1lMlyRhBybBjbLdUFVI3hPuBySYdvlXR4lbSoxE3oMHo1IVkQsN54y2jGCD9lwGc6d04hXzAXDYYVJSRbxYRBFWz7vaCj2mkm08/bqFVSB14F+NqtDSplt0sOCTs4cRMpqG/2vXHLM1xB7utsPGJNGNOlNJfAtxQaDdL6e56so3/S9B56Mq7XzIwLoAlJlq1VHnQG4ilMSMGb+U/q868hoBXU/QPp4z62CAxHKqwqzYbGykyFxr4Op74obH0nF/lUTAf6LJ450NJImJA84pukosRqLNxm9zWZ18niVKB3oatSmbXjClLgXPirZx2vgdhhKGOR6AMv/sooDkUzHnIWMvoUd6lqR4nSH21d1LYeefItZLxj7XjKPXCDX9VW6SVymy4jHWaci8vh8QJBJUqOPIOBJt5lxgdNQ8HjEJBFJz/4Ultfqx2dGPzUrXkVoE4eQbjiffPsXeF/mkwhgLbNcYcmxXqpZrlrRvv4C2mUuNJKjmYLKcB5z9l9R3rCdZzltlhCj9BFprx74EZROP6Zeo2U0cluSwSmCZgIyYqU0Qxhk+i5PaFttPdAwmooGq8xaK2QLmRs8xKdESbah8unEbuX+spdvWro6uYj85HC+Vbvj3qFPUg0lJMdFrklXKXGV7kANCukjJ5vIID1+y8Qv1QfyLJ/1cbDye68XIBJTPJIBQ5tnOt1kmGc2rgTDjxsYOZR3eHNtmNnkQ51xSAbKK0DhDvGdG/nNq4gUtUIeHNqqsmEJzRafPMnlIlu1mXjiZmNVt6UmW9nVEmLYzljjR0bxiCBqUNzEfNsPOFaUQEUv1MxO7V9xyAbIBlJxUeA1i+yJmYY4FHVNV8nEeytDzrb5c+IZ78uVXnhWiNMZxpTtbO1R0R+gRPnx3y7Db8zi0U5N4IHHGgTITP6hzXH6wsO7mb7dNZ8v68+X8y+u2XwtjBN1iq/LyGnk5iUDlfBEdA8wyRux2dWHD28HfJWHokREHZOl7IbcTqzPLZqi1jHIB5TvVNWWn2wY77CCMy4UXBzB6r0qcxqlVAjZJudiSehTzUoj+3Va8TvpOlcwSehf4/UyAuAQBlqv616G1tdi1tobv76x+VdpVPLAKMLEID6VTjV5SFcq5oNxWoZJErXnxYxvSI8IHT60oXZfXgctl0vomtRPHx3S2yVwCnBFry6XRpWzsP1QNBQ7eaWdAFrHeVnZIy55OD7ug6s99ElmVZb5YnKCCUvvcy8omh4V62MWccw28I1FnpJNZjFpVrVo/QUMwCXBdp5v42rB8YfnIwMIZ8PenV6naMkjCkCM7ijUZQurS4SkZpWaVdzQKa3j40RAHq7jY3TchyS3cFXNLe+kWD7BqU5KIMxQm2bsmvNmfZPPUVRxij1o4RjDPt8rrCiOvSJ2QgiSGb48lW/7EpSJBUaN7BFFEbeoDsmDR4lMmlO2SQsnUE2NmCrvjNAQsJ3rnKI3L1/4+YfxiZhhzw9fJieS/mrq70Q7jzW8EsyouDEoVDnLpRozu8aDLvAdpUYCzRY5pEa7D/NZ8uFHUXJlq6e4A/UsIXARyqtbvWucESVuK69JFgLYhWSG2iew98ijbJXX1vN4+3QTTRtAepg7rld8c8JZxu849BxABa574D0api2xe4+H9c+c8p9WvSxgVhcGxm0VJlz4GMyHw+Wlv7zQaS/wnbSStL+lWDlBbTVMKTjTJaNVBzQ40v4m0Sw02/5nznFin6y1L54rzfn16928F+HXXH8YiyBakyqPF2EwmjWsGsRH6FxbFgNauc3JFG+73uEEcPgwH0lMHzEZWmU0uQZtYTacjPcjCC/B+XETrbG3Su1ZnD/GfOKoLvI2u1MQJKtH2931btSI8oFmhgB5Rr/YLqik9vQcBiOHqsB4zeXvkS2mloRGpgKGltO5oYXtHDZxZWruvbtX4kBFgfLszCH48qQQXwtQ3fXuDURqLIDeqw/hMZ55CcIGfnrbOj9PUVcM1QmPzEEEEDZlmltv3rztbJvNIfItfX7LQcPh9L13j9IN6rRRTbFl7QHZrjUD7MWdK/pWFChDRiDYxyT50hrff135l5X5PImm5N59KC7kANZ288slfDq1WMCCKKR4pMUm9TbctSD+cKcfYWQP7dk8QwKeb40xur7VXZ6e1ZDU1aCfVo1D6LyGq49o9b5n29zINcba8b9E08BOx9wFH3uxzXGHEWRSKR6tuMLmthKu3GZzW3gJ6jxz1BQwBdDxi8tg+IIrYz9mkCdnk7jJ5HcURqEML/3FpTa19l0VY+0EKjXZz3Y3rzZbyxB9PMRlkFcQPtzpPS0Sfb0EPC6lAry6m/VPLemBDxA+VRNH6MIZxuDrN7mY412NtbOHIBQ1wQ75vgrLEPItUIiyQuXxy/zMsPCxr3cful/Zpddka3bkwp76MwOCmXevSlns5PUTtgJ4uJVnke680+GgZrlYxQbqm/nBW3QEDgOFpbt+/8bHeXd5N/sw7+Y6jTiJ/q6iCJaHObU+0IVPUhBgl+ZnYfE1ufKV7d8HX6b5aPLY570j6Akb7BRa19mKHpBs8PN+uOIZq2aUtrhdvHbTIsKFM9wD4z6Mb6IaftbC4hWlruZdifycAq4kAKKG6unV+I2kdaxVFAXxvJPK1rNDLhhyRcYsSaQCpUB4ZOHM5dnB6GuF3x5AsZN9WOZw+mO9PYripb14GqnEq7cJHiNbQeUmMNIRgfJDEWbgXcagHaIvwTzcjX/qGATpI+h9RYuvyLlZJsAYZSq9yDNXVHhd9w9c9CFykQzXbqXZRiabXL/oQs+15p5695J1Ufqf76yUsTDYB9jT6aXhQzrzCz3wM2XM4ELnFVy5Y9c2fB46GYy9m7DvgE9bgXt4FWU3yu4mfvE3EljFAZw/7ZsSpb/6UlhsLn6k4uu7mQqUnWiZ+eEFakVJsaHN0PA1cX+h/szZM8+8lvqUZvB3kRrOdHZpsGZOf6yHs25AYgqW2mgJVtLRVNLkhuuZMM/BVzfnvC/uRbGxBPCwwJU7NH8CF475BDMAvW3x+H/5mQo/3c0V8IP+9q9fOIAY4xDkJCFnd+z3f2P3CfFwBtlO9l7Ru37qvA3OmK1i4QS1ZjlJ03ZiYGssdY4/rh5Gsm8UkeAIdh+QJVhqc63jhqQHgO1f/AzVpzvpYXrhclUAZEO+jMXZz+iWtS70C1BNPbEWgN3Vyzv9y9MxxB9QKTsnIN2k/oYPv/vHLyu2lMs+/0ANRM5rDkoAZhdXVmk2xIWXwG1ZG5zptd4/Z/td3X96eBUugBbE0uLm9ibTUohhM4xmohejmjGvpwBWXf67u1k3udB6tYPAcRceH+wF8xNbSuC7GMR0m0L/1MIDLwsw2+Y0bz4ECqLi+F9cP75waatnHd9zPTSGVLeJzx9fpM/ttU+uVUAD3KKJU3VYhHqeUvdWSrq8vpKebnV+f7H7lc23ucHC3GhVMRyBzQFTVvGMz1wEP/KpsL4FPhoi4SKDoPeAP3DhrYtrr16c190buheh8pHkKcJXQ+N8NVv5YkU2Q755wZcE4Nw753omfWFWMxm2gBNCaRoER5kS7TfP9eMLRWPBlQlA6Ayurdu4SRFaztmcnYtAD2y2XcWmkF9WtjV2ejnOzszi2fZ7d5cTf3vrGdWMf5wDJTJuQWJKwyOdQyqK4tIfX7o+1XvWzZbnKdWp3truM7kOcmVg8uli8XinFfCz5xKC1c0rf/HOEocXaUCIzo/l1du9tIghibJSymbiJ32woDXRFHmQq0B+7cNYCEw0reYaiSuNv6ha991n4zAKZO7yr5s2f17Cd0Aeu3gmzjBtlbFsqOX7V/lJK1NqSXfOnF2CtzvX+WEBXhq48J/jbJNWSvPwcQ55xve8p1p608avRyubt56x6vHARCtowTqZ+3rl85UKfdmbSri1m2phqTwQCV6U1OP4JCU/74n4IpmLJXvE+81309ur4q3ovdWPqtUxgV9Sp9WJLHR25mCaBwMIoCVPrgxtfDTKHht/2eapxIAB6pTz9hPdvdO9wVd3+G5q1IzSjeyDn77fDzLruJL6oVhNJYIfKiH0QHNex+k4rA5Sdwa7O924EY0DdhRgX/dPvhxLkIaf8jhuePKAlr8kcPglXDaZQJyfWsj+Ju3e6YbNEBvsSlRS+iDtvHJGvhFBmcEuL+aHoRq/Cq6SjDHWJDNJhgXt5ghwfbfLExuBnHy8AT8oKMCHlOfIQ7mVj1hvJvl2AS8zz33oztiaStem1kf/+rPZ2Vn/2CUuFOJm2Hn7HP5YXjOf1k3KSdr8BUvpIhXlG5t2YDOZFaVvdQNEgaxp1v1zyb7gmHgmbAl9k4YzYZHpd4+fM4xKB/uG7Inkkmiue7vLVz1t7UpLby12fn5ev+F6gh8h6W/rs7z44M2jHoEwQC1M4D60XmrZJuXcwBnXBYejBlcNVePc74TAXvqjS/mDjDJHgb/uMiFV1pdEMX5hul90Z2dnWQsNjGdjmEV93PR3UtpliBknQS9eNYh8L3g+nhd3KftyLflpy0w/JXt9ulTFVS9eW3h9YeWvb1xOLubDXHL7oradqlOWrMfdT7qCyRqeNRANoQIFIaZ5xsnh/s9/warxT+8281GrdTf89Jefdv5ssThFxc6z7o4/VUqXuQx+KqNm1P3zlQvTizxc7xue1TNRIID01irxg1yqB6AQP1T0FFoeAjgkOXyhqikhEtEvpj6gTwo7sOc+Or86k+odnsX/LWizqpX8EHL8w3Dp7cX0k/Td7U5Hzdeq9MjFcwTcEyUaEiJe+LOL8q14TWeH3uJ/oaoBMo+5Hdh+Z+H6iV6vTJmp+g5hs8Lm3OWXg6vwEzl3dq4aFKo/k++/80Orqxry5JmT3eP9dGvtac9+eKHBO0BbmvP3Lwm/pae7yreQql5VgcpNfsFc5oH5+pOZkk9O8MwdDUGiDMMwf5zzYyafEulfrNWwKOaeGQK/YWPra6X+KJ4z5H4Zi3+kjCtJNaPR1Sr2vniK73bXr3lCXrxqPPf8jbp931b2WG2+QuPmo1bv/3UB+AF9BLT6m9VOuaDBchR7khj7QeQ137/IQLiSFhudtbtrXKOV3KvMNrNP//H6YtzRxLdRf4hW873L2CJ84yUK/f3yKqQXMFfG9dXAJwznxTvU9y7+iQjMjTcKxw9qZe3wpHoARVH0s7W9p1z9oFK+5yNVS/bG1qeX/+Ryvpk5ctWT8OpH7la3UZ/wqX8HVlMLN1J60drHP/+Y7yHyQCuy7Tw9ufz3opoq3+nvpL3jaxeuXJw/0bKFVQ2FPL9cXZw8KP9eVFMVHyrAzOQ9sQrvRJ3f49GI+da8G/dC98sLzYafu1S2Y52z6JK3oyW71Ie1+hE8T2ji/wN32iVLQeZjDgAAAABJRU5ErkJggg=="
SAD_FACE_PNG = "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"

BOARD = r"""
<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{{room}} · Door board · Library Study Rooms</title>
<style>
 :root{--ink:#1d2330;--muted:#5f6b7a;--line:#e3e7ec;--bg:#f4f6f8;--brand:#1f3a5f;--brand2:#2c5282;
       --ok:#1e7d4f;--ok-bg:#e6f4ec;--warn:#9a6200;--warn-bg:#fdf3dc;--bad:#b42318;--bad-bg:#fdecea}
 *{box-sizing:border-box}
 body{margin:0;font:15px/1.5 "Segoe UI",system-ui,-apple-system,Roboto,Arial,sans-serif;color:var(--ink);background:var(--bg)}
 a{color:var(--brand2)}
 .top{background:var(--brand);color:#fff}
 .top .in{max-width:1180px;margin:auto;padding:14px 20px;display:flex;align-items:center;gap:16px;flex-wrap:wrap}
 .logo{width:34px;height:34px;border-radius:8px;background:#fff;color:var(--brand);display:grid;place-items:center;font-weight:800;font-size:15px}
 .brand b{display:block;font-size:17px}.brand span{font-size:12.5px;opacity:.8}
 .top nav{margin-left:auto;display:flex;gap:18px;font-size:14px}
 .top nav a{color:#fff;text-decoration:none;opacity:.9}.top nav a:hover{opacity:1;text-decoration:underline}
 main{max-width:1180px;margin:auto;padding:22px 20px 48px}
 h1{font-size:24px;margin:0 0 4px}
 .lead{color:var(--muted);margin:0 0 16px;max-width:760px}
 .tabs{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:18px}
 .tabs a{padding:7px 14px;border-radius:99px;border:1px solid #cfd6de;background:#fff;color:var(--ink);text-decoration:none;font-weight:600;font-size:14px}
 .tabs a.on{background:var(--brand);border-color:var(--brand);color:#fff}
 .grid{display:grid;grid-template-columns:minmax(320px,440px) 1fr;gap:24px;align-items:start}
 @media(max-width:900px){.grid{grid-template-columns:1fr}}
 .device{background:#1c2026;border-radius:22px;padding:22px 22px 16px;color:#cfd6de;position:sticky;top:12px}
 @media(max-width:900px){.device{position:static}}
 .ring{width:100%;aspect-ratio:1;border-radius:50%;background:#0b0d10;padding:4.5%;box-shadow:0 0 0 6px #2b3038,0 12px 30px #0008;margin:auto;max-width:380px}
 #lcd{width:100%;height:100%;border-radius:50%;display:block;cursor:pointer;background:#000;touch-action:manipulation}
 .devcap{text-align:center;font-size:12.5px;margin-top:14px;opacity:.75}
 .serial{margin-top:12px;background:#0b0d10;border-radius:10px;padding:8px 10px;font:12px/1.45 ui-monospace,Consolas,monospace;color:#9be3b8;height:150px;overflow:auto;white-space:pre-wrap}
 .serial b{color:#cfd6de;font-weight:600}
 .card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin-bottom:16px}
 .card h2{font-size:16px;margin:0 0 4px;display:flex;align-items:center;gap:8px}
 .card p{margin:0 0 10px;color:#3a4250;font-size:14px}
 .small{font-size:13px}.muted{color:var(--muted)}
 .btn{font:inherit;font-weight:600;font-size:14px;padding:8px 14px;border-radius:8px;border:1px solid var(--brand);background:var(--brand);color:#fff;cursor:pointer;margin:2px 6px 2px 0}
 .btn:hover{background:var(--brand2)}
 .btn.sec{background:#fff;color:var(--ink);border-color:#cfd6de}.btn.sec:hover{background:#f1f3f6}
 .btn.on{background:var(--ok);border-color:var(--ok);color:#fff}
 .btn:disabled{opacity:.45;cursor:default}
 .status{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
 .pill{display:inline-block;padding:3px 10px;border-radius:99px;font-size:12.5px;font-weight:700}
 .p-ok{background:var(--ok-bg);color:var(--ok)}.p-warn{background:var(--warn-bg);color:var(--warn)}.p-bad{background:var(--bad-bg);color:var(--bad)}.p-off{background:#eef0f3;color:var(--muted)}
 .meter{position:relative;height:16px;border-radius:8px;background:#eef0f3;overflow:hidden;margin:10px 0 4px}
 .meter i{position:absolute;left:0;top:0;bottom:0;width:0;background:linear-gradient(90deg,#2ea043,#d99a00 70%,#d22d2d);transition:width .08s}
 .meter u{position:absolute;top:-2px;bottom:-2px;width:2px;background:var(--ink)}
 .row{display:flex;justify-content:space-between;font-size:12.5px;color:var(--muted)}
 .cam{display:grid;grid-template-columns:auto 1fr;gap:16px;align-items:start}
 @media(max-width:560px){.cam{grid-template-columns:1fr}}
 #preview{width:320px;max-width:100%;aspect-ratio:4/3;border-radius:8px;background:#222;display:block;image-rendering:pixelated}
 .note{font-size:12.5px;color:var(--muted);margin-top:8px}
 .steps{margin:6px 0 0;padding-left:20px;font-size:14px;color:#3a4250}.steps li{margin:3px 0}
 .msg{min-height:20px;font-size:13.5px;font-weight:600;color:var(--bad);margin-top:6px}
 label.sl{display:flex;align-items:center;gap:10px;font-size:13px;color:var(--muted);margin-top:6px}
 label.sl input{flex:1}
</style>

<div class=top><div class=in>
 <div class=logo>LS</div>
 <div class=brand><b>Library Study Rooms</b><span>Door board{{ ' · demo timings' if demo else '' }}</span></div>
 <nav><a href=/>Bookings</a><a href=/board>Door boards</a><a href=/admin>Admin</a></nav>
</div></div>

<main>
 <h1>Door board · {{room}}</h1>
 <p class=lead>This is the round screen next to the door (XIAO ESP32-S3 Sense + 1.28" round display), running in your browser.
  It shows the same screens and uses the same rules as the real board: the check-in bomb, the noise check and the camera room check.
  Tap the screen to check in.</p>
 <div class=tabs>{% for r in rooms %}<a href="/board/{{r}}" class="{{'on' if r == room}}">{{r}}</a>{% endfor %}</div>

 <div class=grid>
  <div class=device>
   <div class=ring><canvas id=lcd width=480 height=480 aria-label="Round door screen"></canvas></div>
   <div class=devcap>{{room}} · tap the screen = touch the real display</div>
   <div class=serial id=serial aria-live=polite><b>Serial monitor</b>
</div>
  </div>

  <div>
   <div class=card>
    <h2>1 · Try it in one click</h2>
    <p>Start a short demo booking ({{ '%g' % demo_minutes }} min) for a test student. Nobody has to log in.</p>
    <button class=btn id=demoBomb>💣 Start a bomb demo</button>
    <button class="btn sec" id=demoUse>🙂 Start an "in use" demo</button>
    <button class="btn sec" id=leave>⏹ I'm leaving (end booking)</button>
    <div class=msg id=demoMsg></div>
    <div class=status><span class="pill p-off" id=statePill>…</span><span class="small muted" id=stateText></span></div>
    <ul class=steps>
     <li><b>Bomb demo:</b> the fuse burns for {{ '%g' % window }} s. Tap the screen to defuse it, or wait for the 💥.</li>
     <li><b>In use demo:</b> the room is in use, so the noise check and the camera check below are active.</li>
    </ul>
   </div>

   <div class=card>
    <h2>2 · Noise check (Uncle Ben)</h2>
    <p>While the room is in use, the board listens to the loudness. If it stays too loud for 1.5 s, Uncle Ben asks people to lower their voice.
     Only the loudness is measured; nothing is recorded or sent.</p>
    <button class=btn id=micBtn>🎤 Use my microphone</button>
    <button class="btn sec" id=shoutBtn>📢 Simulate shouting (3 s)</button>
    <div class=meter><i id=lvl></i><u id=thr></u></div>
    <div class=row><span id=lvlText>-90 dBFS</span><span id=noiseState>Noise check is off: start the "in use" demo first</span></div>
    <label class=sl>Too loud at <input type=range id=thrIn min=-45 max=-5 value=-20> <b id=thrText>-20 dBFS</b></label>
   </div>

   <div class=card>
    <h2>3 · Camera room check</h2>
    <p>The board takes a <b>before</b> photo when a booking starts and an <b>after</b> photo when it ends.
     It compares them on the device to find items left behind. Messy room = strike.</p>
    <div class=cam>
     <div>
      <canvas id=preview width=160 height=120></canvas>
      <video id=video playsinline muted hidden></video>
     </div>
     <div>
      <button class="btn sec on" id=srcSample>🖼 Sample room</button>
      <button class="btn sec" id=srcCam>📷 My webcam</button><br>
      <span id=sampleTools>
       <button class="btn sec" id=trash>🗑 Leave trash</button>
       <button class="btn sec" id=clean>🧹 Clean up</button>
       <button class="btn sec" id=dim>💡 Dim the lights</button>
      </span>
      <p class=note>During a demo booking the photos are taken by themselves: <b>before</b> at the start and <b>after</b> when you press "I'm leaving".
       Try: start the "in use" demo → leave some trash → I'm leaving.</p>
      <button class="btn sec" id=manBefore>📸 Test: take "before" photo</button>
      <button class="btn sec" id=manCheck>🔍 Test: compare now</button>
      <p class=note>Test buttons don't give strikes. Webcam pictures never leave your browser.</p>
     </div>
    </div>
   </div>
  </div>
 </div>
</main>

<script>
{
const ROOM = {{ room|tojson }};
const WINDOW = {{ window|tojson }};
const api = p => '/api/rooms/' + encodeURIComponent(ROOM) + p;
const $ = id => document.getElementById(id);

/* ---------- serial monitor ---------- */
function serial(s) {
  const el = $('serial'), t = new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'});
  el.append(t + '  ' + s + '\n'); el.scrollTop = el.scrollHeight;
}

/* ---------- display (240x240 like the GC9A01) ---------- */
const lcd = $('lcd'), g = lcd.getContext('2d');
g.scale(2, 2);
const CX = 120, CY = 120;
const rgb = (r, gg, b) => `rgb(${r},${gg},${b})`;
const COL = { OK: rgb(46,160,67), FREE: rgb(22,130,95), BOMB: rgb(217,119,6), HURRY: rgb(220,60,20), BOOM: rgb(185,28,28),
              GREEN: rgb(46,160,67), RED: rgb(210,45,45), BLUE: rgb(30,60,110), SAD: rgb(194,73,65) };
const F = { s9: '13px Arial, Helvetica, sans-serif', b9: 'bold 13px Arial, Helvetica, sans-serif',
            b12: 'bold 17px Arial, Helvetica, sans-serif', b18: 'bold 25px Arial, Helvetica, sans-serif' };
const happy = new Image(); happy.src = 'data:image/png;base64,{{happy}}';
const sad = new Image(); sad.src = 'data:image/png;base64,{{sad}}';
happy.onload = sad.onload = () => { lastKey = ''; };

function fill(c) { g.fillStyle = c; g.fillRect(0, 0, 240, 240); }
function text(s, y, font, c = '#fff') { g.font = font; g.fillStyle = c; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(s, CX, y); }
function circle(x, y, r, c) { g.beginPath(); g.arc(x, y, r, 0, 7); g.fillStyle = c; g.fill(); }

function drawFree() {
  fill(COL.FREE);
  g.beginPath(); g.arc(CX, CY, 112, 0, 7); g.strokeStyle = '#fff'; g.lineWidth = 1; g.stroke();
  text(ROOM, 55, F.b9);
  text('ROOM FREE', 108, F.b18);
  text(online ? 'Available now' : 'Server offline', 148, F.s9);
  text((st.line2 || '').slice(0, 24), 180, F.s9);
}
function drawBombGraphic(cx, cy, bright) {
  circle(cx, cy + 8, 30, '#000');
  circle(cx - 9, cy - 1, 6, rgb(90,90,90));
  g.fillStyle = rgb(60,60,60); g.fillRect(cx - 7, cy - 27, 14, 8);
  g.strokeStyle = '#fff'; g.lineWidth = 2; g.beginPath(); g.moveTo(cx, cy - 27); g.lineTo(cx + 14, cy - 41); g.stroke();
  circle(cx + 16, cy - 43, bright ? 6 : 4, bright ? '#ff0' : '#f00');
}
function drawBomb(secs) {
  const urgent = st.state === 'hurry' || st.state === 'final';
  fill(urgent ? COL.HURRY : COL.BOMB);
  text(st.state === 'waiting' ? 'BOOKING ARMED' : 'DEFUSE BOMB!', 36, F.b9);
  drawBombGraphic(CX, 96, secs % 2 === 0);
  if (st.state !== 'waiting') text(secs + 's left', 152, F.b12);
  text('User: ' + (st.user || ''), 180, F.s9);
  text('TAP SCREEN', 206, F.b9);
}
function drawBoom() {
  fill(COL.BOOM);
  text('BOOM!', 75, F.b18);
  text('Ghost booking cleared', 120, F.b9);
  text((st.user || '') + ' no-show', 150, F.s9);
  text('Room is now FREE', 180, F.s9);
}
function drawNormal() {
  fill(COL.OK);
  if (happy.complete) g.drawImage(happy, CX - 47, CY - 4 - 50, 94, 100);
  text('IN USE - QUIET', 182, F.b9);
  text(st.user || 'Thank you!', 204, F.s9);
}
function drawWarning() {
  fill(COL.SAD);
  text('Please lower', 40, F.b12);
  text('your voice', 64, F.b12);
  if (sad.complete) g.drawImage(sad, CX - 47, 128 - 43, 95, 86);
  text('People are studying', 192, F.s9);
}
function drawPhoto(img, x0, y0, r) {
  const id = g.createImageData(160, 120);
  for (let i = 0; i < 160 * 120; i++) { const v = img[i]; id.data.set([v, v, v, 255], i * 4); }
  photoCanvas.getContext('2d').putImageData(id, 0, 0);
  g.drawImage(photoCanvas, x0, y0);
  if (!r) return;
  for (const b of r.blobs) {
    if (b.kind !== 1) continue;
    g.strokeStyle = '#f00'; g.lineWidth = 2;
    g.strokeRect(x0 + b.x0 * 2 - 1, y0 + b.y0 * 2 - 1, (b.x1 - b.x0 + 1) * 2 + 2, (b.y1 - b.y0 + 1) * 2 + 2);
  }
}
const photoCanvas = document.createElement('canvas'); photoCanvas.width = 160; photoCanvas.height = 120;

/* overlay screens (photo results) stay for a while, like idle_at on the board */
let overlay = null, overlayUntil = 0, warningUntil = 0, lastKey = '';
function showOverlay(fn, ms) {
  fill('#fff'); overlay = null;                      // camera flash
  setTimeout(() => { overlay = fn; overlayUntil = Date.now() + ms; lastKey = ''; }, 120);
  overlayUntil = Date.now() + ms + 120;
}

/* ---------- room state from the server ---------- */
let st = { state: 'sleepy', line2: 'Connecting...' }, online = false, deadline = 0;
const inUse = () => ['in_use', 'defused', 'close', 'late'].includes(st.state);
const bombOn = () => ['waiting', 'fuse', 'hurry', 'final'].includes(st.state);

function render() {
  const now = Date.now();
  if (overlay || now < overlayUntil) {
    if (overlay && lastKey !== 'overlay') { overlay(); lastKey = 'overlay'; }
    if (now >= overlayUntil) { overlay = null; lastKey = ''; }
    else return;
  }
  if (inUse()) {
    if (now < warningUntil) { if (lastKey !== 'warn') { drawWarning(); lastKey = 'warn'; } return; }
    const k = 'use:' + st.user; if (lastKey !== k) { drawNormal(); lastKey = k; } return;
  }
  if (st.state === 'boom') { if (lastKey !== 'boom') { drawBoom(); lastKey = 'boom'; } return; }
  if (bombOn()) {
    const secs = Math.max(0, Math.ceil((deadline - now) / 1000));
    const k = st.state + secs; if (lastKey !== k) { drawBomb(secs); lastKey = k; } return;
  }
  const k = 'free:' + online + st.line2; if (lastKey !== k) { drawFree(); lastKey = k; }
}

const LABELS = { sleepy: ['Free', 'p-ok'], waiting: ['Starting soon', 'p-warn'], fuse: ['Bomb: check in!', 'p-warn'],
  hurry: ['Bomb: hurry!', 'p-bad'], final: ['Bomb: last chance', 'p-bad'], defused: ['Defused, in use', 'p-ok'],
  close: ['Defused, in use', 'p-ok'], late: ['Checked in late, in use', 'p-ok'], in_use: ['In use', 'p-ok'], boom: ['BOOM: no-show', 'p-bad'] };
let lastState = '';
async function pollScreen() {
  try {
    const d = await (await fetch(api('/screen'), { cache: 'no-store' })).json();
    online = true; st = d;
    if (d.seconds_left !== undefined) deadline = Date.now() + d.seconds_left * 1000;
    if (d.state !== lastState) { serial(`[screen] state -> ${d.state}${d.user ? ' (' + d.user + ')' : ''}`); lastState = d.state; }
  } catch (e) { online = false; st = { state: 'sleepy', line2: 'Server unreachable' }; }
  const [l, c] = LABELS[st.state] || ['…', 'p-off'];
  $('statePill').textContent = l; $('statePill').className = 'pill ' + c;
  $('stateText').textContent = st.line1 || '';
  $('noiseState').textContent = inUse() ? (inCooldown ? 'Warned, quiet period…' : 'Listening') : 'Noise check is off: start the "in use" demo first';
}

/* tap on the screen = check in (like the touch display / BOOT button) */
lcd.addEventListener('click', async () => {
  if (!bombOn()) { serial('[touch] tap (nothing to defuse)'); return; }
  serial('>>> Sending DEFUSE check-in to server...');
  const r = await fetch(api('/checkin'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"source":"door_display"}' });
  serial(`>>> Check-in response (${r.status})`);
  pollScreen();
});

/* ---------- demo buttons ---------- */
async function demo(mode) {
  $('demoMsg').textContent = '';
  const r = await fetch(api('/demo'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mode }) });
  const j = await r.json();
  if (!j.ok) $('demoMsg').textContent = j.message; else serial(`[demo] ${mode === 'bomb' ? 'bomb' : 'in use'} booking for ${j.user}`);
  pollScreen(); pollCamera();
}
$('demoBomb').onclick = () => demo('bomb');
$('demoUse').onclick = () => demo('in_use');
$('leave').onclick = async () => {
  const r = await fetch(api('/checkout'), { method: 'POST' });
  const j = await r.json();
  $('demoMsg').textContent = j.ok ? '' : 'Nobody is checked in right now.';
  if (j.ok) serial('[touch] I\'m leaving -> booking ended');
  pollScreen(); pollCamera();
};

/* ---------- noise check: same numbers as the board ---------- */
let THR = -20;
const LOUD_MIN = 1500, COOLDOWN = 15000, QUIET_GAP = 600, WARN_MS = 5000;
let level = -90, isLoud = false, loudSince = 0, lastLoud = 0, inCooldown = false, cooldownAt = 0, shoutUntil = 0;
let analyser = null, abuf = new Float32Array(256);
function noiseProcess(x, now) {
  if (x > level) level = 0.5 * level + 0.5 * x; else level = 0.95 * level + 0.05 * x;
  if (inCooldown) { if (now - cooldownAt < COOLDOWN) return false; inCooldown = false; isLoud = false; }
  if (level > THR) { lastLoud = now; if (!isLoud) { isLoud = true; loudSince = now; } }
  else if (isLoud && now - lastLoud > QUIET_GAP) isLoud = false;
  if (isLoud && now - loudSince >= LOUD_MIN) { inCooldown = true; cooldownAt = now; isLoud = false; return true; }
  return false;
}
function blockDbfs() {
  let sum = 0;
  if (Date.now() < shoutUntil) {            // like the board's 's' command: a loud 300 Hz tone
    for (let i = 0; i < 256; i++) { const v = 0.61 * Math.sin(i / 2); sum += v * v; }
  } else if (analyser) {
    analyser.getFloatTimeDomainData(abuf);
    for (let i = 0; i < 256; i++) sum += abuf[i] * abuf[i];
  } else {
    for (let i = 0; i < 256; i++) { const v = (Math.random() * 300 - 150) / 32768; sum += v * v; }
  }
  const rms = Math.sqrt(sum / 256);
  return rms < 1 / 32768 ? -90 : 20 * Math.log10(rms);
}
const pct = db => Math.max(0, Math.min(100, (db + 70) / 70 * 100));
function setThr(v) { THR = +v; $('thrText').textContent = v + ' dBFS'; $('thr').style.left = pct(THR) + '%'; }
$('thrIn').oninput = e => setThr(e.target.value); setThr(-20);
setInterval(() => {
  const now = performance.now(), x = blockDbfs();
  if (inUse()) {
    if (noiseProcess(x, now)) {
      serial('>>> TOO LOUD - Please lower your voice, people are studying');
      warningUntil = Date.now() + WARN_MS; lastKey = '';
      fetch(api('/noise'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ dbfs: +level.toFixed(1) }) });
    }
  } else { if (x > level) level = 0.5 * level + 0.5 * x; else level = 0.95 * level + 0.05 * x; }
  $('lvl').style.width = pct(level) + '%';
  $('lvlText').textContent = level.toFixed(0) + ' dBFS';
}, 16);
$('micBtn').onclick = async () => {
  try {
    const s = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
    const ac = new (window.AudioContext || window.webkitAudioContext)();
    analyser = ac.createAnalyser(); analyser.fftSize = 256;
    ac.createMediaStreamSource(s).connect(analyser);
    $('micBtn').textContent = '🎤 Microphone on'; $('micBtn').classList.add('on');
    serial('[audio] microphone ready');
  } catch (e) { $('micBtn').textContent = '🎤 No microphone allowed'; serial('[audio] microphone init FAILED'); }
};
$('shoutBtn').onclick = () => { shoutUntil = Date.now() + 3000; serial('>>> simulated shouting (3 s)'); };

/* ---------- camera: sample room or webcam, 160x120 grayscale ---------- */
const prev = $('preview'), pg = prev.getContext('2d', { willReadFrequently: true });
let source = 'sample', trash = [], dim = false;
function drawSample(c) {
  c.fillStyle = '#9aa0a6'; c.fillRect(0, 0, 160, 120);                 // wall
  c.fillStyle = '#c9c4b8'; c.fillRect(0, 78, 160, 42);                 // floor
  c.fillStyle = '#e8eef3'; c.fillRect(104, 12, 44, 34); c.strokeStyle = '#555'; c.lineWidth = 2; c.strokeRect(104, 12, 44, 34);
  c.beginPath(); c.moveTo(126, 12); c.lineTo(126, 46); c.stroke();     // window
  c.fillStyle = '#5b4636'; c.fillRect(8, 18, 30, 60);                  // shelf
  c.fillStyle = '#7d6550'; for (let y = 28; y < 76; y += 16) c.fillRect(10, y, 26, 3);
  c.fillStyle = '#6b4f3a'; c.fillRect(46, 60, 66, 7); c.fillRect(50, 67, 5, 24); c.fillRect(103, 67, 5, 24);   // desk
  c.fillStyle = '#2f3a4a'; c.fillRect(68, 48, 22, 12);                 // laptop
  c.fillStyle = '#3d3d3d'; c.fillRect(116, 66, 18, 4); c.fillRect(132, 52, 3, 18); c.fillRect(118, 70, 3, 18); c.fillRect(130, 70, 3, 18);   // chair
  for (const t of trash) {
    c.fillStyle = t.c;
    if (t.k === 0) { c.beginPath(); c.ellipse(t.x, t.y, 6, 5, 0, 0, 7); c.fill(); }       // paper ball
    else if (t.k === 1) { c.fillRect(t.x - 3, t.y - 8, 6, 14); c.fillRect(t.x - 1, t.y - 11, 2, 3); }   // bottle
    else { c.fillRect(t.x - 5, t.y - 5, 10, 9); }                                          // cup / box
  }
}
function frameGray() {
  const sample = !(source === 'cam' && $('video').readyState >= 2);
  if (sample) drawSample(pg); else pg.drawImage($('video'), 0, 0, 160, 120);
  const d = pg.getImageData(0, 0, 160, 120).data, out = new Uint8Array(160 * 120);
  const light = sample && dim ? -32 : 0;    // dimmer lights: the whole picture gets darker
  for (let i = 0; i < out.length; i++) {
    const v = 0.299 * d[i * 4] + 0.587 * d[i * 4 + 1] + 0.114 * d[i * 4 + 2] + light + (Math.random() * 6 - 3);   // a little sensor noise
    out[i] = Math.max(0, Math.min(255, Math.round(v)));
  }
  return out;
}
setInterval(() => {
  if (source === 'cam' && $('video').readyState >= 2) { pg.drawImage($('video'), 0, 0, 160, 120); return; }
  drawSample(pg);
  if (dim) { pg.fillStyle = 'rgba(0,0,0,.2)'; pg.fillRect(0, 0, 160, 120); }
}, 100);
$('trash').onclick = () => {
  const spots = [[60, 96], [90, 104], [130, 100], [30, 100], [76, 56], [100, 92], [20, 110], [146, 108]];
  const free = spots.filter(([x, y]) => !trash.some(t => t.x === x && t.y === y));
  if (!free.length) return;
  const [x, y] = free[Math.floor(Math.random() * free.length)];
  trash.push({ x, y, k: Math.floor(Math.random() * 3), c: ['#fff', '#1d6b3a', '#c0392b', '#1a1a1a'][Math.floor(Math.random() * 4)] });
};
$('clean').onclick = () => { trash = []; };
$('dim').onclick = () => { dim = !dim; $('dim').classList.toggle('on', dim); };
$('srcSample').onclick = () => { source = 'sample'; $('srcSample').classList.add('on'); $('srcCam').classList.remove('on'); $('sampleTools').hidden = false; };
$('srcCam').onclick = async () => {
  try {
    const s = await navigator.mediaDevices.getUserMedia({ video: { width: 320, height: 240 } });
    $('video').srcObject = s; await $('video').play();
    source = 'cam'; $('srcCam').classList.add('on'); $('srcSample').classList.remove('on'); $('sampleTools').hidden = true;
    serial('[camera] ready (webcam)');
  } catch (e) { serial('[camera] not available'); $('srcCam').textContent = '📷 No webcam allowed'; }
};

/* ---------- the comparison: same steps as inspect_room() on the board ---------- */
const SW = 80, SH = 60, DIFF = 22, TRASH_MIN = 10, BIG = 2400, MESSY_MIN = 1;
function shrink(a) { const o = new Uint8Array(SW * SH);
  for (let y = 0; y < SH; y++) for (let x = 0; x < SW; x++) { const p = 2 * y * 160 + 2 * x; o[y * SW + x] = (a[p] + a[p + 1] + a[p + 160] + a[p + 161] + 2) >> 2; } return o; }
function blur(a) { const o = new Uint8Array(SW * SH);
  for (let y = 0; y < SH; y++) for (let x = 0; x < SW; x++) { let s = 0, n = 0;
    for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) { const xx = x + dx, yy = y + dy;
      if (xx < 0 || yy < 0 || xx >= SW || yy >= SH) continue; s += a[yy * SW + xx]; n++; }
    o[y * SW + x] = Math.floor(s / n); } return o; }
function inspect(before160, after160) {
  const b = blur(shrink(before160)), a = blur(shrink(after160));
  const hist = new Uint32Array(511); for (let i = 0; i < SW * SH; i++) hist[b[i] - a[i] + 255]++;
  let shift = 0, acc = 0; for (let d = 0; d < 511; d++) { acc += hist[d]; if (acc >= SW * SH / 2) { shift = d - 255; break; } }
  for (let i = 0; i < SW * SH; i++) a[i] = Math.max(0, Math.min(255, a[i] + shift));
  const mask = new Uint8Array(SW * SH); let changed = 0;
  for (let i = 0; i < SW * SH; i++) { mask[i] = Math.abs(a[i] - b[i]) > DIFF ? 1 : 0; changed += mask[i]; }
  const grow = new Uint8Array(SW * SH);
  for (let y = 0; y < SH; y++) for (let x = 0; x < SW; x++) { let gg = 0;
    for (let dy = -1; dy <= 1 && !gg; dy++) for (let dx = -1; dx <= 1 && !gg; dx++) { const xx = x + dx, yy = y + dy;
      if (xx >= 0 && yy >= 0 && xx < SW && yy < SH && mask[yy * SW + xx]) gg = 1; }
    grow[y * SW + x] = gg; }
  const r = { trash: 0, furniture: 0, blobs: [], messy: false };
  for (let s = 0; s < SW * SH; s++) {
    if (grow[s] !== 1) continue;
    const bl = { x0: SW, y0: SH, x1: 0, y1: 0, area: 0, kind: 0 }, stack = [s]; grow[s] = 2;
    while (stack.length) { const i = stack.pop(), x = i % SW, y = (i / SW) | 0;
      bl.area += mask[i]; bl.x0 = Math.min(bl.x0, x); bl.x1 = Math.max(bl.x1, x); bl.y0 = Math.min(bl.y0, y); bl.y1 = Math.max(bl.y1, y);
      for (const [n, ok] of [[i - 1, x > 0], [i + 1, x < SW - 1], [i - SW, y > 0], [i + SW, y < SH - 1]])
        if (ok && grow[n] === 1) { grow[n] = 2; stack.push(n); } }
    if (bl.area >= BIG) { bl.kind = 2; r.furniture++; } else if (bl.area >= TRASH_MIN) { bl.kind = 1; r.trash++; } else continue;
    if (r.blobs.length < 40) r.blobs.push(bl);
  }
  r.messy = r.trash >= MESSY_MIN;
  serial(`[check] light shift ${shift}, changed pixels ${changed} of ${SW * SH}, items ${r.trash}`);
  return r;
}

let refImg = null, haveRef = false;
function beforeScreen(img, label) { showOverlay(() => { fill(COL.BLUE); drawPhoto(img, CX - 80, 40); text(label, 190, F.b12); }, 4000); }
function resultScreen(img, r, line2) {
  showOverlay(() => { const bg = r.messy ? COL.RED : COL.GREEN; fill(bg);
    drawPhoto(img, CX - 80, 40, r.messy ? r : null);
    text(r.messy ? 'Left messy!' : 'Clean - thank you!', 182, F.b9);
    text(line2, 204, F.s9); }, 15000);
}
$('manBefore').onclick = () => { refImg = frameGray(); haveRef = true; beforeScreen(refImg, 'Before (test)'); serial('[check] test "before" photo taken'); };
$('manCheck').onclick = () => {
  if (!haveRef) { serial("[check] take a 'before' photo first"); return; }
  const after = frameGray(), r = inspect(refImg, after);
  serial(`[check] test - trash: ${r.trash}, moved furniture: ${r.furniture} -> ${r.messy ? 'MESSY' : 'clean'}`);
  resultScreen(after, r, r.trash + ' item(s)');
};

/* automatic photos, driven by the bookings (poll_camera_server on the board) */
let curId = 0, curUser = '', beforeTaken = false, camBusy = false;
async function pollCamera() {
  if (camBusy) return;
  camBusy = true;
  try { await cameraStep(); } finally { camBusy = false; }
}
async function cameraStep() {
  let j; try { j = await (await fetch(api('/camera'), { cache: 'no-store' })).json(); } catch (e) { return; }
  const id = j.booking_id || 0;
  if (curId && id !== curId) { await bookingEnded(curId, curUser); curId = 0; beforeTaken = false; }
  if (id && id !== curId) { curId = id; curUser = j.user; beforeTaken = false; serial(`[check] next booking: ${id} (${j.user})`); }
  if (curId && !beforeTaken && j.starts_in <= 0) {
    refImg = frameGray(); haveRef = true; beforeTaken = true;
    serial(`[check] booking ${curId} of ${curUser} started - 'before' photo taken`);
    beforeScreen(refImg, 'Before');
  }
}
async function bookingEnded(id, user) {
  if (!beforeTaken) return;
  const after = frameGray(), r = inspect(refImg, after);
  serial(`[check] booking ${id} of ${user} ended - trash: ${r.trash}, moved furniture: ${r.furniture} -> ${r.messy ? 'MESSY' : 'clean'}`);
  const res = await fetch(api('/inspection'), { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ booking_id: id, messy: r.messy, trash_items: r.trash }) });
  const rep = await res.json();
  serial(`[server] POST /inspection -> ${res.status} ${JSON.stringify(rep)}`);
  if (rep.used === false) { lastKey = ''; return; }   // no-show: nothing to check
  resultScreen(after, r, r.messy ? (rep.user ? `Strike for ${rep.user} (${rep.strikes}/${rep.max_strikes})` : r.trash + ' item(s)') : 'Bye bye!');
}

serial('[camera] ready (sample room)');
pollScreen(); pollCamera();
setInterval(pollScreen, 1000);
setInterval(pollCamera, 1000);
(function loop() { render(); requestAnimationFrame(loop); })();
}
</script>
"""


load_state()

if __name__ == "__main__":
    say("Brain started" + (" in DEMO mode" if DEMO else ""))
    app.run(host="0.0.0.0", port=5000, debug=True)
