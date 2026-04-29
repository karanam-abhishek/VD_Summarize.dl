from google import genai
from google.genai import types
from pydantic import BaseModel, Field
import tempfile
import time
import os
import json
import ffmpeg
from typing import Optional

# Load env variables
from dotenv import load_dotenv
load_dotenv()

# Try to initialize the client if the key is available
client = None
if os.getenv("GEMINI_API_KEY"):
    client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

class Clip(BaseModel):
    start_time: str = Field(description="Start time in MM:SS format")
    end_time: str = Field(description="End time in MM:SS format")
    description: str = Field(description="Brief description of the clip")

class VideoSummary(BaseModel):
    clips: list[Clip]

def parse_time_to_seconds(time_str: str) -> float:
    # Handle MM:SS or HH:MM:SS or SS
    parts = time_str.split(':')
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    elif len(parts) == 2:
        return int(parts[0]) * 60 + float(parts[1])
    else:
        return float(parts[0])

def format_seconds_to_time(seconds: float) -> str:
    m = int(seconds // 60)
    s = int(seconds % 60)
    return f"{m:02d}:{s:02d}"

def get_video_duration(video_path: str) -> float:
    try:
        probe = ffmpeg.probe(video_path)
        return float(probe['format']['duration'])
    except Exception as e:
        print("FFprobe error:", e)
        return 0.0

def extract_clips(video_path: str, output_path: str, clips: list[Clip]):
    if not clips:
        # If no clips found, just copy the whole video or perhaps copy first 5 seconds
        (
            ffmpeg
            .input(video_path, t=5)
            .output(output_path, c="copy")
            .overwrite_output()
            .run(quiet=True)
        )
        return
        
    temp_files = []
    # Cut individual clips
    for i, clip in enumerate(clips):
        start_sec = parse_time_to_seconds(clip.start_time)
        end_sec = parse_time_to_seconds(clip.end_time)
        duration = end_sec - start_sec
        
        # Handle case where duration is too short or negative
        if duration <= 0:
            duration = 2
            
        clip_path = f"results/temp_clip_{i}.mp4"
        temp_files.append(clip_path)
        
        # ffmpeg command to cut
        try:
            (
                ffmpeg
                .input(video_path, ss=start_sec, t=duration)
                .output(clip_path, c="copy") # copy codec for fast cutting
                .overwrite_output()
                .run(quiet=True)
            )
        except ffmpeg.Error as e:
            print("FFmpeg Error during cut", e.stderr)
    
    # If more than one clip, concat them
    if len(temp_files) > 1:
        # Create a concat list file
        concat_file = "results/concat_list.txt"
        with open(concat_file, "w", encoding="utf-8") as f:
            for tf in temp_files:
                # ffmpeg requires paths relative to the concat file or absolute
                abs_path = os.path.abspath(tf).replace('\\', '/')
                f.write(f"file '{abs_path}'\n")
        
        # Run concat
        try:
            (
                ffmpeg
                .input(concat_file, format='concat', safe=0)
                .output(output_path, c='copy')
                .overwrite_output()
                .run(quiet=True)
            )
        except ffmpeg.Error as e:
            print("FFmpeg Error during concat", e.stderr)
        if os.path.exists(concat_file):
            os.remove(concat_file)
    elif len(temp_files) == 1:
        if os.path.exists(output_path):
            os.remove(output_path)
        os.rename(temp_files[0], output_path)
        temp_files.clear()
        
    # Clean up temp files
    for tf in temp_files:
        if os.path.exists(tf):
            os.remove(tf)

job_store = {}

def update_job(job_id: str, message: str, progress: int, status: str = "processing"):
    if job_id not in job_store:
        job_store[job_id] = {}
    job_store[job_id].update({
        "message": message,
        "progress": progress,
        "status": status
    })

def process_video_task(job_id: str, video_path: Optional[str], youtube_url: Optional[str], original_filename: str, mode: str, prompt: Optional[str] = None, category: Optional[str] = None, start_time: Optional[str] = None, end_time: Optional[str] = None):
    try:
        if youtube_url:
            update_job(job_id, "Checking YouTube cache...", 2)
            import yt_dlp
            import re
            
            # Extract video ID from YouTube URL
            match = re.search(r'(?:youtube\.com\/(?:[^\/]+\/.+\/|(?:v|e(?:mbed)?)\/|.*[?&]v=)|youtu\.be\/)([^"&?\/\s]{11})', youtube_url)
            video_id = match.group(1) if match else job_id # fallback to job_id if parse fails
            
            video_path = f"uploads/youtube_{video_id}.mp4"
            
            if os.path.exists(video_path):
                update_job(job_id, "Found video in cache! Skipping download...", 5)
            else:
                update_job(job_id, "Downloading YouTube video...", 2)
                ydl_opts = {
                    'format': 'bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/best[height<=480][ext=mp4]/best',
                    'outtmpl': video_path,
                    'quiet': True,
                    'merge_output_format': 'mp4'
                }
                try:
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        ydl.download([youtube_url])
                except Exception as yt_e:
                    raise Exception(f"Failed to download YouTube video: {str(yt_e)}")
            original_filename = "youtube_video.mp4"
            
        if video_path and not os.path.exists(video_path):
            raise Exception("The original video file no longer exists on the server. Please submit the video again.")
            
        update_job(job_id, "Initializing processing job...", 5)
        # Returns the relative URL path to the processed video
        base_name = os.path.splitext(original_filename)[0]
        # In case there are spaces or special characters, let's just make it simple
        base_name = "".join([c for c in base_name if c.isalpha() or c.isdigit() or c=='_']).rstrip()
        if not base_name:
            base_name = "video"
            
        output_filename = f"{base_name}_summary_{int(time.time())}.mp4"
        output_path = f"results/{output_filename}"
        
        if mode == "timestamp":
            update_job(job_id, "Performing manual clip generation...", 50)
            if not start_time: start_time = "00:00"
            if not end_time: end_time = "00:10"
            clips = [Clip(start_time=start_time, end_time=end_time, description="Manual cut")]
            extract_clips(video_path, output_path, clips)
            
            update_job(job_id, "Video successfully summarized.", 100, "completed")
            job_store[job_id]["video_url"] = f"http://localhost:8000/results/{output_filename}"
            return
            
        if not client:
            raise Exception("GEMINI_API_KEY is not set. Please set it in the .env file in the backend folder.")
            
        MAX_CHUNK_DURATION = 1800.0 # 30 minutes
        duration = float(get_video_duration(video_path))
        if duration <= 0:
            duration = MAX_CHUNK_DURATION
            
        num_chunks = int(duration // MAX_CHUNK_DURATION) + (1 if duration % MAX_CHUNK_DURATION > 0 else 0)
        all_clips = []
        
        for chunk_idx in range(num_chunks):
            chunk_start = float(chunk_idx * MAX_CHUNK_DURATION)
            chunk_duration = min(MAX_CHUNK_DURATION, float(duration - chunk_start))
            
            # 1. Extract Chunk locally
            if num_chunks > 1:
                update_job(job_id, f"Video is long. Extracting chunk {chunk_idx + 1} of {num_chunks}...", 10)
                current_process_path = f"results/temp_chunk_{job_id}_{chunk_idx}.mp4"
                try:
                    (
                        ffmpeg
                        .input(video_path, ss=chunk_start, t=chunk_duration)
                        .output(current_process_path, c="copy")
                        .overwrite_output()
                        .run(quiet=True)
                    )
                except ffmpeg.Error as e:
                    print("Chunk split error", e)
                    current_process_path = video_path # fallback
            else:
                current_process_path = video_path
                update_job(job_id, "Preparing to process video...", 10)
                
            # NEW: 1.5 Extract Audio
            audio_path = f"results/temp_audio_{job_id}_{chunk_idx}.mp3"
            update_job(job_id, f"Extracting audio track for faster processing (Chunk {chunk_idx + 1})...", 12)
            try:
                (
                    ffmpeg
                    .input(current_process_path)
                    .output(audio_path, q=5)
                    .overwrite_output()
                    .run(quiet=True)
                )
                upload_path = audio_path
            except ffmpeg.Error as e:
                print("Audio extraction error", e.stderr)
                upload_path = current_process_path # fallback to video
                
            # 2. Upload Chunk to Gemini
            print(f"Uploading {upload_path} to Gemini...")
            if num_chunks > 1:
                update_job(job_id, f"Uploading chunk {chunk_idx + 1}/{num_chunks} to Gemini AI...", 15 + int((chunk_idx/num_chunks)*50))
            else:
                update_job(job_id, "Uploading audio to Google Gemini AI...", 15)
                
            video_file = client.files.upload(path=upload_path)
            
            # 3. Wait for Google Processing
            if num_chunks > 1:
                update_job(job_id, f"AI is listening to chunk {chunk_idx + 1}/{num_chunks}...", 30 + int((chunk_idx/num_chunks)*50))
            else:
                update_job(job_id, "AI is listening to the audio...", 30)
                
            while video_file.state.name == "PROCESSING":
                time.sleep(2)
                video_file = client.files.get(name=video_file.name)
                
            if video_file.state.name == "FAILED":
                client.files.delete(name=video_file.name)
                raise Exception(f"Video processing in Gemini failed for chunk {chunk_idx + 1}.")
                
            # 4. Generate Content
            if num_chunks > 1:
                update_job(job_id, f"Analyzing audio in chunk {chunk_idx + 1}/{num_chunks}...", 50 + int((chunk_idx/num_chunks)*30))
            else:
                update_job(job_id, "Analyzing audio using Gemini 2.5 Flash...", 50)
                
            # Formulate prompt
            if mode == "prompt":
                user_prompt = f"Listen to this audio. Based on the spoken content, extract the most relevant segments based on this request: {prompt}. Return precisely the start and end times for these segments in MM:SS format."
            elif mode == "category":
                user_prompt = f"Listen to this audio. Find all segments that match the category: {category}. Return precisely the start and end times for these segments in MM:SS format."
            else:
                user_prompt = "Listen to this audio. Summarize the key moments by selecting highlights from the speech to create a short summary clip. Return the start and end times in MM:SS format."
                
            try:
                response = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=[video_file, user_prompt],
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=types.Schema(
                            type=types.Type.OBJECT,
                            properties={
                                "clips": types.Schema(
                                    type=types.Type.ARRAY,
                                    items=types.Schema(
                                        type=types.Type.OBJECT,
                                        properties={
                                            "start_time": types.Schema(type=types.Type.STRING, description="Start time in MM:SS format"),
                                            "end_time": types.Schema(type=types.Type.STRING, description="End time in MM:SS format"),
                                            "description": types.Schema(type=types.Type.STRING, description="Brief description of the clip"),
                                        },
                                        required=["start_time", "end_time", "description"],
                                    )
                                )
                            },
                            required=["clips"]
                        ),
                        temperature=0.2,
                    ),
                )
                
                print("Received generation response:", response.text)
                
                try:
                    summary_data = json.loads(response.text)
                    chunk_clips = [Clip(**c) for c in summary_data.get("clips", [])]
                    for c in chunk_clips:
                        # Shift the timestamps from the chunk's relative time back to global absolute time
                        c_start_sec = parse_time_to_seconds(c.start_time) + chunk_start
                        c_end_sec = parse_time_to_seconds(c.end_time) + chunk_start
                        
                        # ensure they aren't out of bounds or negative
                        c_start_sec = max(0.0, float(c_start_sec))
                        c_end_sec = min(float(duration), float(c_end_sec))
                        
                        if c_end_sec > c_start_sec:
                            c.start_time = format_seconds_to_time(c_start_sec)
                            c.end_time = format_seconds_to_time(c_end_sec)
                            all_clips.append(c)
                except Exception as e:
                    print("Failed to parse JSON schema from model:", e)
            finally:
                print(f"Deleting file {video_file.name} from Gemini...")
                client.files.delete(name=video_file.name)
                
                # Cleanup local chunk if not the original
                if current_process_path != video_path and os.path.exists(current_process_path):
                    os.remove(current_process_path)
                    
                # Cleanup local audio file
                if os.path.exists(audio_path):
                    os.remove(audio_path)
            
        print("All Parsed Global Clips:", all_clips)
        
        print("Extracting global clips using FFmpeg...")
        update_job(job_id, "Stitching all clips together with FFmpeg...", 90)
        extract_clips(video_path, output_path, all_clips)
        
        if not os.path.exists(output_path):
            raise Exception("Failed to generate final video output using FFmpeg.")
            
        # Success
        update_job(job_id, "Video successfully summarized.", 100, "completed")
        job_store[job_id]["video_url"] = f"http://localhost:8000/results/{output_filename}"
        
    except Exception as e:
        print(f"Job {job_id} failed: {e}")
        update_job(job_id, f"Error: {str(e)}", 0, "error")
