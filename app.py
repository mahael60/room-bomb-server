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
 <nav>{% if me %}<span>{{ users[me].full_name }}</span><a href=/>Bookings</a>{% endif %}<a href=/admin>Admin</a>{% if me %}<a href=/logout>Sign out</a>{% endif %}</nav>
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
 <nav>{% if me %}<span>{{ users[me].full_name }}</span><a href=/>Bookings</a>{% endif %}<a href=/admin>Admin</a>{% if me %}<a href=/logout>Sign out</a>{% endif %}</nav>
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


load_state()

if __name__ == "__main__":
    say("Brain started" + (" in DEMO mode" if DEMO else ""))
    app.run(host="0.0.0.0", port=5000, debug=True)
