import os
import json
import uuid
import asyncio
import sqlite3
import time
from pathlib import Path
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI, Request, HTTPException, UploadFile, File, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from pydantic import BaseModel, Field
from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
OUTPUTS = BASE / "outputs"
STATIC = BASE / "static"
load_dotenv(BASE / ".env")
DB_PATH = DATA / "flow_motion.db"
WORKFLOW_PATH = DATA / "workflow_api.json"
for folder in (DATA, OUTPUTS, STATIC):
    folder.mkdir(parents=True, exist_ok=True)

APP_PASSWORD = os.getenv("FLOW_PASSWORD", "change-this-password")
SESSION_SECRET = os.getenv("SESSION_SECRET", "change-this-session-secret")
COMFY_URL = os.getenv("COMFY_URL", "http://127.0.0.1:8188").rstrip("/")
MAX_WAIT_SECONDS = int(os.getenv("MAX_WAIT_SECONDS", "7200"))

app = FastAPI(title="FLOW MOTION AI", version="1.0.0")
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET, max_age=60*60*24*14, same_site="lax", https_only=os.getenv("COOKIE_HTTPS_ONLY", "0") == "1")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
          id TEXT PRIMARY KEY, prompt TEXT NOT NULL, negative_prompt TEXT,
          duration INTEGER, width INTEGER, height INTEGER, status TEXT,
          message TEXT, filename TEXT, created_at TEXT, updated_at TEXT
        )""")
        conn.commit()


init_db()


def require_auth(request: Request):
    if not request.session.get("authenticated"):
        raise HTTPException(status_code=401, detail="Please sign in.")


class LoginBody(BaseModel):
    password: str


class GenerateBody(BaseModel):
    prompt: str = Field(min_length=3, max_length=5000)
    negative_prompt: str = Field(default="", max_length=3000)
    duration: int = Field(default=5, ge=2, le=15)
    width: int = Field(default=1280, ge=256, le=1920)
    height: int = Field(default=720, ge=256, le=1920)
    fps: int = Field(default=16, ge=8, le=30)


def set_job(job_id, **values):
    values["updated_at"] = datetime.now(timezone.utc).isoformat()
    cols = ", ".join(f"{k}=?" for k in values)
    with db() as conn:
        conn.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*values.values(), job_id))
        conn.commit()


def get_job(job_id):
    with db() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return dict(row) if row else None


def list_jobs():
    with db() as conn:
        rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT 100").fetchall()
        return [dict(r) for r in rows]


def replace_tokens(value, values):
    if isinstance(value, dict):
        return {k: replace_tokens(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [replace_tokens(v, values) for v in value]
    if isinstance(value, str):
        for token, replacement in values.items():
            if value == "{{" + token + "}}":
                return replacement
            value = value.replace("{{" + token + "}}", str(replacement))
        return value
    return value


def extract_video_outputs(history_item):
    found = []
    outputs = history_item.get("outputs", {}) if isinstance(history_item, dict) else {}
    for node_id, node in outputs.items():
        if not isinstance(node, dict):
            continue
        for key in ("videos", "gifs", "files"):
            for item in node.get(key, []) or []:
                if isinstance(item, dict):
                    name = item.get("filename")
                    if name and Path(name).suffix.lower() in (".mp4", ".webm", ".mov", ".mkv", ".gif"):
                        found.append(item)
        # Some video nodes expose files under images.
        for item in node.get("images", []) or []:
            if isinstance(item, dict):
                name = item.get("filename", "")
                if Path(name).suffix.lower() in (".mp4", ".webm", ".mov", ".mkv", ".gif"):
                    found.append(item)
    return found


async def run_generation(job_id, body):
    set_job(job_id, status="running", message="Sending workflow to your local AI engine…")
    try:
        if not WORKFLOW_PATH.exists():
            raise RuntimeError("No ComfyUI API workflow has been uploaded yet.")
        workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
        token_values = {
            "PROMPT": body["prompt"],
            "NEGATIVE_PROMPT": body.get("negative_prompt", ""),
            "WIDTH": body["width"],
            "HEIGHT": body["height"],
            "FRAMES": body["duration"] * body["fps"],
            "FPS": body["fps"],
            "DURATION": body["duration"],
        }
        workflow = replace_tokens(workflow, token_values)
        client_id = str(uuid.uuid4())
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=15.0)) as client:
            response = await client.post(f"{COMFY_URL}/prompt", json={"prompt": workflow, "client_id": client_id})
            response.raise_for_status()
            result = response.json()
            prompt_id = result.get("prompt_id")
            if not prompt_id:
                raise RuntimeError(f"ComfyUI did not return a prompt_id: {result}")
            set_job(job_id, message="AI model is generating your video…")
            start = time.monotonic()
            history_item = None
            while time.monotonic() - start < MAX_WAIT_SECONDS:
                await asyncio.sleep(3)
                hist = await client.get(f"{COMFY_URL}/history/{prompt_id}")
                hist.raise_for_status()
                data = hist.json()
                history_item = data.get(prompt_id)
                if history_item and history_item.get("outputs"):
                    break
                # Check execution errors from queue status.
                queue = await client.get(f"{COMFY_URL}/queue")
                if queue.status_code == 200:
                    q = queue.json()
                    running = q.get("queue_running", []) or []
                    pending = q.get("queue_pending", []) or []
                    if not any(prompt_id in str(x) for x in running + pending) and history_item:
                        break
            if not history_item:
                raise RuntimeError("Generation timed out or no result was returned by ComfyUI.")
            candidates = extract_video_outputs(history_item)
            if not candidates:
                raise RuntimeError("Workflow finished but no video file was found. Make sure your workflow ends with a video output node.")
            item = candidates[0]
            params = {
                "filename": item["filename"],
                "subfolder": item.get("subfolder", ""),
                "type": item.get("type", "output"),
            }
            view = await client.get(f"{COMFY_URL}/view", params=params)
            view.raise_for_status()
            suffix = Path(item["filename"]).suffix or ".mp4"
            safe_name = f"{job_id}{suffix}"
            destination = OUTPUTS / safe_name
            destination.write_bytes(view.content)
            set_job(job_id, status="completed", message="Your video is ready to download.", filename=safe_name)
    except Exception as exc:
        set_job(job_id, status="failed", message=str(exc)[:1000])


@app.get("/", response_class=HTMLResponse)
async def home():
    return (STATIC / "index.html").read_text(encoding="utf-8")


@app.get("/api/me")
async def me(request: Request):
    return {"authenticated": bool(request.session.get("authenticated"))}


@app.post("/api/login")
async def login(body: LoginBody, request: Request):
    if body.password != APP_PASSWORD:
        raise HTTPException(status_code=401, detail="Incorrect password.")
    request.session["authenticated"] = True
    return {"ok": True}


@app.post("/api/logout")
async def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@app.get("/api/config")
async def config(request: Request):
    require_auth(request)
    return {
        "comfy_connected": await check_comfy(),
        "workflow_ready": WORKFLOW_PATH.exists(),
        "target_quality": "720p",
        "engine": "Self-hosted ComfyUI",
    }


async def check_comfy():
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            r = await client.get(f"{COMFY_URL}/system_stats")
            return r.status_code == 200
    except Exception:
        return False


@app.post("/api/workflow")
async def upload_workflow(request: Request, file: UploadFile = File(...)):
    require_auth(request)
    if not file.filename.lower().endswith(".json"):
        raise HTTPException(status_code=400, detail="Upload a ComfyUI API-format JSON workflow.")
    raw = await file.read()
    if len(raw) > 5_000_000:
        raise HTTPException(status_code=413, detail="Workflow file is too large.")
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict) or not parsed:
            raise ValueError()
    except Exception:
        raise HTTPException(status_code=400, detail="The workflow file is not valid JSON.")
    WORKFLOW_PATH.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
    return {"ok": True, "message": "Workflow saved."}


@app.post("/api/generate")
async def generate(body: GenerateBody, request: Request):
    require_auth(request)
    if not WORKFLOW_PATH.exists():
        raise HTTPException(status_code=400, detail="Upload your ComfyUI API workflow in Settings before generating.")
    job_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        conn.execute(
            "INSERT INTO jobs (id,prompt,negative_prompt,duration,width,height,status,message,filename,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (job_id, body.prompt, body.negative_prompt, body.duration, body.width, body.height, "queued", "Waiting for your local AI engine…", None, now, now)
        )
        conn.commit()
    asyncio.create_task(run_generation(job_id, body.model_dump()))
    return {"id": job_id, "status": "queued"}


@app.get("/api/jobs")
async def jobs(request: Request):
    require_auth(request)
    return list_jobs()


@app.get("/api/jobs/{job_id}")
async def job_detail(job_id: str, request: Request):
    require_auth(request)
    item = get_job(job_id)
    if not item:
        raise HTTPException(status_code=404, detail="Job not found.")
    return item


@app.get("/api/download/{job_id}")
async def download(job_id: str, request: Request):
    require_auth(request)
    item = get_job(job_id)
    if not item or item["status"] != "completed" or not item["filename"]:
        raise HTTPException(status_code=404, detail="Video is not ready.")
    path = OUTPUTS / item["filename"]
    if not path.exists():
        raise HTTPException(status_code=404, detail="Video file is missing.")
    return FileResponse(path, media_type="application/octet-stream", filename=f"FLOW_MOTION_{job_id[:8]}{path.suffix}")


@app.delete("/api/jobs/{job_id}")
async def delete_job(job_id: str, request: Request):
    require_auth(request)
    item = get_job(job_id)
    if not item:
        raise HTTPException(status_code=404, detail="Job not found.")
    if item.get("filename"):
        try:
            (OUTPUTS / item["filename"]).unlink(missing_ok=True)
        except Exception:
            pass
    with db() as conn:
        conn.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        conn.commit()
    return {"ok": True}
