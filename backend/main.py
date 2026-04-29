import os
import sqlite3
import hashlib
import asyncio
import time
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from video_processor import process_video_task

app = FastAPI(title="Video Summarizer API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "http://localhost:5175",
        "http://127.0.0.1:5175",
        "http://localhost:3000"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

os.makedirs("uploads", exist_ok=True)
os.makedirs("results", exist_ok=True)

def init_db():
    conn = sqlite3.connect("users.db")
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  full_name TEXT NOT NULL,
                  email TEXT UNIQUE NOT NULL,
                  username TEXT UNIQUE NOT NULL,
                  password_hash TEXT NOT NULL,
                  salt TEXT NOT NULL)''')
    conn.commit()
    conn.close()

init_db()

async def cleanup_old_files():
    while True:
        try:
            current_time = time.time()
            two_hours_in_seconds = 2 * 60 * 60
            
            for folder in ["uploads", "results"]:
                if os.path.exists(folder):
                    for filename in os.listdir(folder):
                        file_path = os.path.join(folder, filename)
                        if os.path.isfile(file_path):
                            file_mod_time = os.path.getmtime(file_path)
                            if current_time - file_mod_time > two_hours_in_seconds:
                                try:
                                    os.remove(file_path)
                                    print(f"Cleaned up old file: {file_path}")
                                except Exception as e:
                                    print(f"Failed to delete {file_path}: {e}")
        except Exception as e:
            print(f"Cleanup task error: {e}")
            
        # Wait 30 minutes before checking again
        await asyncio.sleep(30 * 60)

@app.on_event("startup")
async def startup_event():
    asyncio.create_task(cleanup_old_files())

def hash_password(password: str, salt: bytes):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, 1000).hex()

# Mount results directory to serve videos statically
app.mount("/results", StaticFiles(directory="results"), name="results")

from typing import Optional

from fastapi import Request

@app.post("/api/summarize")
async def summarize_video(request: Request, background_tasks: BackgroundTasks):
    """
    Endpoint to receive video or youtube url and summarization configuration.
    """
    form_data = await request.form()
    
    video = form_data.get("video")
    youtube_url = form_data.get("youtube_url")
    existing_video = form_data.get("existing_video")
    mode = form_data.get("mode")
    prompt = form_data.get("prompt")
    category = form_data.get("category")
    start_time = form_data.get("start_time")
    end_time = form_data.get("end_time")
    
    # If the frontend sent an empty string instead of a file or didn't send the file properly
    if isinstance(video, str) and not video:
        video = None
        
    if not video and not youtube_url and not existing_video:
        raise HTTPException(status_code=400, detail="Must provide either a video file, youtube_url, or existing_video")

    try:
        import uuid
        job_id = str(uuid.uuid4())
        
        # Initialize the job explicitly so the frontend can start tracking immediately
        from video_processor import job_store, update_job
        
        file_location = None
        original_filename = "youtube_video.mp4"
        
        if existing_video:
            update_job(job_id, "Using existing previously uploaded video...", 0)
            file_location = existing_video
            original_filename = os.path.basename(existing_video)
        elif video:
            update_job(job_id, "Saving video locally...", 0)
            file_location = f"uploads/{job_id}_{video.filename}"
            with open(file_location, "wb+") as file_object:
                file_object.write(video.file.read())
            original_filename = video.filename
        else:
            update_job(job_id, "Queued YouTube download...", 0)
            file_location = f"uploads/{job_id}_youtube.mp4" # Expected path for youtube downloads
        
        # Add the processor to the background tasks instead of awaiting locally
        background_tasks.add_task(
            process_video_task,
            job_id=job_id,
            video_path=file_location,
            youtube_url=youtube_url,
            original_filename=original_filename,
            mode=mode,
            prompt=prompt,
            category=category,
            start_time=start_time,
            end_time=end_time
        )
    except Exception as e:
        print("Error queuing video:", e)
        raise HTTPException(status_code=500, detail=str(e))

    return {
        "status": "queued",
        "job_id": job_id,
        "message": "Video uploaded successfully and queued for processing.",
        "file_location": file_location,
        "original_filename": original_filename
    }

@app.get("/api/status/{job_id}")
def get_job_status(job_id: str):
    from video_processor import job_store
    if job_id not in job_store:
        raise HTTPException(status_code=404, detail="Job not found")
    return job_store[job_id]

@app.get("/api/health")
def health_check():
    return {"status": "ok"}

@app.post("/api/signup")
async def signup(full_name: str = Form(...), email: str = Form(...), username: str = Form(...), password: str = Form(...)):
    if not full_name or not email or not username or not password:
        raise HTTPException(status_code=400, detail="All fields are required")
    
    salt = os.urandom(16)
    pwd_hash = hash_password(password, salt)
    
    conn = sqlite3.connect("users.db")
    c = conn.cursor()
    try:
        c.execute("INSERT INTO users (full_name, email, username, password_hash, salt) VALUES (?, ?, ?, ?, ?)", 
                  (full_name, email, username, pwd_hash, salt.hex()))
        conn.commit()
        user_id = c.lastrowid
    except sqlite3.IntegrityError as e:
        conn.close()
        # Basic check to see if it was username or email that caused duplicate
        error_msg = str(e).lower()
        if "email" in error_msg:
            raise HTTPException(status_code=400, detail="Email already exists")
        raise HTTPException(status_code=400, detail="Username already exists")
    
    conn.close()
    return {"message": "User created", "user_id": user_id, "username": username}

@app.post("/api/login")
async def login(identifier: str = Form(...), password: str = Form(...)):
    conn = sqlite3.connect("users.db")
    c = conn.cursor()
    # Check against both username and email
    c.execute("SELECT id, username, password_hash, salt FROM users WHERE username = ? OR email = ?", (identifier, identifier))
    user = c.fetchone()
    conn.close()
    
    if not user:
        raise HTTPException(status_code=401, detail="Invalid username/email or password")
        
    user_id, db_username, stored_hash, salt_hex = user
    salt = bytes.fromhex(salt_hex)
    pwd_hash = hash_password(password, salt)
    
    if pwd_hash != stored_hash:
        raise HTTPException(status_code=401, detail="Invalid username/email or password")
        
    return {"message": "Login successful", "user_id": user_id, "username": db_username}
