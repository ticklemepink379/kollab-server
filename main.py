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

def get_avatar(request, body):
    if not SECRET or body.get("secret") != SECRET:
        raise HTTPException(403, "Forbidden")
    avatar = request.headers.get("x-secondlife-owner-key")
    if not avatar:
        raise HTTPException(400, "Missing avatar")
    return avatar

@app.get("/")
def home():
    return {"status": "Kollab is alive"}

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
