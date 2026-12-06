# 💣 Room Bomb – Smart Study Room Assistant

🏆 **1st place – Infineon Challenge, Hackathon 2026**  ·  Team *Hope & Pray*

> Study rooms get booked and then nobody shows up. Room Bomb fixes that:
> every booking is a bomb with a lit fuse, and only the student who booked it can "cut the fuse" by checking in at the door.

| | Link |
|---|---|
| 🎬 **Presentation** (3D walkthrough + demo video) | https://room-bomb-hackathon.vercel.app |
| 🌐 **Live system** (booking website, admin, door boards) | https://room-bomb.onrender.com |
| 📟 **Door board demo** (no login needed) | https://room-bomb.onrender.com/board |
| 🔧 **Board firmware in the simulator** (Velxio) | https://velxio.dev/mahael60/room-bomb-door-board/ |
| 💻 **Server + firmware code** | https://github.com/mahael60/room-bomb-server |

> The live system runs on a free server that sleeps when nobody uses it: the first visit can take up to a minute to load.

---

## How it works

1. **Book** a room online with your university username and passcode (max. 4 hours per day).
2. **30 minutes before** the booking you get an email: *"Are you coming?"*
   - **No** → the room is freed for others, no penalty.
3. At the start time, the **door screen** shows a bomb with a burning fuse.
   Tap **"I'm here"** within 15 minutes to cut the fuse. 🎉
4. **Nobody shows up?** 💥 **BOOM** – the room is released for other students and the booker gets a strike.
5. **Room left messy?** A camera board compares a *before* and *after* photo and reports it → strike.
6. **3 strikes** = no bookings for the rest of the semester.

## Features

- Login with uni username + 4-digit passcode
- Live door screen per room with animations and sound (countdown, explosion, confetti)
- Automatic reminder emails with Yes / No links
- No-show detection and automatic room release
- Mess detection via camera board (before / after photo comparison)
- Strike and ban system
- Admin dashboard with all students, strikes, bans and a full activity log
- "Book now" directly at the door for free rooms

## Tech

- **Backend:** Python, Flask
- **Hardware:** Seeed XIAO ESP32-S3 Sense (camera + PDM microphone) with the Seeed 1.28" round display (GC9A01, touch)
- **Firmware:** Arduino C++: LovyanGFX/M5GFX display, noise level in dBFS, before/after image comparison on the device
- **Frontend:** HTML, CSS, JavaScript (SVG animations, Web Audio API)
- **Data:** JSON file storage

## Try it yourself

- **Door board** (no login): open https://room-bomb.onrender.com/board and click *Start a bomb demo* or *Start an "in use" demo*.
  Shout into your microphone (or click *Simulate shouting*) to meet Uncle Ben, leave some trash in the room, and press *I'm leaving* to see the camera check.
- **Booking website:** log in with `anna` / `1001` (all 50 test students are listed on the `/admin` page), book a room, and watch the door board react.
- **Velxio simulator:** open the project, press ▶, tap the round screen, and type `s` (shout), `p` (before photo), `c` (compare) or `b` (boom) in the serial monitor.

The live demo runs with **shortened timings** (seconds instead of minutes), so you can watch a booking go *BOOM* right away.

> All students in the demo are fictional.

## Team

- Maha Elkhalfaoui Elhassani
- Giuliana Maria Rinella
- Gellért Gedeon Szalay
- Tamás Konyecsni
