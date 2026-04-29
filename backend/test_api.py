import requests

url = "http://localhost:8000/api/summarize"

data = {
    "youtube_url": "https://www.youtube.com/watch?v=123",
    "mode": "prompt",
    "prompt": "hello"
}
# Using empty files dictionary still makes requests send multipart/form-data
response = requests.post(url, data=data, files={})
print(response.status_code)
print(response.json())
