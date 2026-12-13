import os, secrets, time
import psycopg
from fastapi import FastAPI, Request, HTTPException

app = FastAPI()
SECRET = os.environ.get("KOLLAB_SECRET", "")
DB_URL = os.environ.get("DATABASE_URL", "")
TYPES = ["G", "M", "Adult", "Adult+"]
codes = {}

def db():
    return psycopg.connect(DB_URL)

with db() as conn:
    conn.execute("""CREATE TABLE IF NOT EXISTS profiles (
        avatar TEXT PRIMARY KEY,
        verified BOOLEAN DEFAULT FALSE,
        name TEXT, photo TEXT, collab_type TEXT,
        primfeed TEXT, other_link TEXT, bio TEXT,
        updated TIMESTAMP DEFAULT now())""")
    conn.execute("ALTER TABLE profiles ADD COLUMN IF NOT EXISTS current_target TEXT")
    conn.execute("""CREATE TABLE IF NOT EXISTS swipes (
        swiper TEXT, target TEXT, liked BOOLEAN,
        created TIMESTAMP DEFAULT now(),
        PRIMARY KEY (swiper, target))""")

def get_avatar(request, body):
    if not SECRET or body.get("secret") != SECRET:
        raise HTTPException(403, "Forbidden")
    avatar = request.headers.get("x-secondlife-owner-key")
    if not avatar:
        raise HTTPException(400, "Missing avatar")
    return avatar

def link(avatar):
    return f"secondlife:///app/agent/{avatar}/about"

@app.get("/")
def home():
    return {"status": "Kollab is alive"}

@app.post("/me")
async def me(request: Request):
    body = await request.json()
    avatar = get_avatar(request, body)
    with db() as conn:
        row = conn.execute(
            "SELECT verified, name FROM profiles WHERE avatar = %s", (avatar,)).fetchone()
    if not row or not row[0]:
        return {"state": "new"}
    return {"state": "ready" if row[1] else "profile"}

@app.post("/request-code")
async def request_code(request: Request):
    body = await request.json()
    avatar = get_avatar(request, body)
    code = f"{secrets.randbelow(1000000):06d}"
    codes[avatar] = (code, time.time() + 600)
    return {"code": code}

@app.post("/verify-code")
async def verify_code(request: Request):
    body = await request.json()
    avatar = get_avatar(request, body)
    saved = codes.get(avatar)
    if saved and saved[0] == body.get("code") and time.time() < saved[1]:
        del codes[avatar]
        with db() as conn:
            conn.execute(
                "INSERT INTO profiles (avatar, verified) VALUES (%s, TRUE) "
                "ON CONFLICT (avatar) DO UPDATE SET verified = TRUE", (avatar,))
        return {"result": "ok"}
    return {"result": "bad"}

@app.post("/save-profile")
async def save_profile(request: Request):
    body = await request.json()
    avatar = get_avatar(request, body)
    name = str(body.get("name", "")).strip()[:60]
    ctype = body.get("collab_type")
    bio = str(body.get("bio", "")).strip()
    photo = str(body.get("photo", "")).strip()[:36]
    primfeed = str(body.get("primfeed", "")).strip()[:200]
    other = str(body.get("other", "")).strip()[:200]
    if not name or ctype not in TYPES or len(bio) > 250:
        raise HTTPException(400, "Invalid profile")
    with db() as conn:
        row = conn.execute(
            "SELECT verified FROM profiles WHERE avatar = %s", (avatar,)).fetchone()
        if not row or not row[0]:
            raise HTTPException(403, "Not logged in")
        conn.execute(
            "UPDATE profiles SET name=%s, photo=%s, collab_type=%s, primfeed=%s, "
            "other_link=%s, bio=%s, updated=now() WHERE avatar=%s",
            (name, photo, ctype, primfeed, other, bio, avatar))
    return {"result": "saved"}

@app.post("/next-profile")
async def next_profile(request: Request):
    body = await request.json()
    avatar = get_avatar(request, body)
    f = body.get("filter", "All")
    if f != "All" and f not in TYPES:
        f = "All"
    cond = "" if f == "All" else "AND collab_type = %s "
    params = [avatar] + ([] if f == "All" else [f]) + [avatar]
    with db() as conn:
        mine = conn.execute(
            "SELECT name FROM profiles WHERE avatar = %s AND verified", (avatar,)).fetchone()
        if not mine or not mine[0]:
            raise HTTPException(403, "Finish your profile first")
        row = conn.execute(
            "SELECT avatar, name, photo, collab_type, primfeed, other_link, bio "
            "FROM profiles WHERE verified AND name IS NOT NULL AND avatar <> %s " + cond +
            "AND avatar NOT IN (SELECT target FROM swipes WHERE swiper = %s) "
            "ORDER BY random() LIMIT 1", params).fetchone()
        conn.execute(
            "UPDATE profiles SET current_target = %s WHERE avatar = %s",
            (row[0] if row else None, avatar))
    if not row:
        return {"result": "none"}
    _, name, photo, ctype, pf, ot, bio = row
    text = f"{name} ({ctype})\n{bio or ''}\nPrimfeed: {(pf or '-')[:70]}\nOther: {(ot or '-')[:70]}"
    return {"result": "ok", "photo": photo or "", "text": text[:500]}

@app.post("/swipe")
async def swipe(request: Request):
    body = await request.json()
    avatar = get_avatar(request, body)
    liked = body.get("action") == "like"
    with db() as conn:
        row = conn.execute(
            "SELECT current_target FROM profiles WHERE avatar = %s", (avatar,)).fetchone()
        target = row[0] if row else None
        if not target:
            return {"result": "none"}
        conn.execute(
            "INSERT INTO swipes (swiper, target, liked) VALUES (%s, %s, %s) "
            "ON CONFLICT (swiper, target) DO UPDATE SET liked = EXCLUDED.liked",
            (avatar, target, liked))
        conn.execute(
            "UPDATE profiles SET current_target = NULL WHERE avatar = %s", (avatar,))
        if liked:
            back = conn.execute(
                "SELECT 1 FROM swipes WHERE swiper = %s AND target = %s AND liked",
                (target, avatar)).fetchone()
            if back:
                p = conn.execute(
                    "SELECT name, primfeed FROM profiles WHERE avatar = %s", (target,)).fetchone()
                return {"result": "match",
                        "text": f"{p[0]}: {link(target)} | Primfeed: {p[1] or '-'}"}
    return {"result": "ok"}

@app.post("/matches")
async def matches(request: Request):
    body = await request.json()
    avatar = get_avatar(request, body)
    with db() as conn:
        rows = conn.execute(
            "SELECT p.avatar, p.name, p.primfeed FROM swipes a "
            "JOIN swipes b ON a.swiper = b.target AND a.target = b.swiper "
            "JOIN profiles p ON p.avatar = a.target "
            "WHERE a.swiper = %s AND a.liked AND b.liked", (avatar,)).fetchall()
    if not rows:
        return {"text": "No matches yet."}
    lines = [f"{n}: {link(a)} | Primfeed: {pf or '-'}" for a, n, pf in rows]
    return {"text": ("Your matches:\n" + "\n".join(lines))[:900]}
