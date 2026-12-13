import os, secrets, time
from fastapi import FastAPI, Request, HTTPException

app = FastAPI()
SECRET = os.environ.get("KOLLAB_SECRET", "")
codes = {}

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
        return {"result": "ok"}
    return {"result": "bad"}
