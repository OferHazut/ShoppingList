# Setup
pip install -r requirements.txt
uvicorn main:app --reload --port 8000

# Share on local network
uvicorn main:app --host 0.0.0.0 --port 8000
# → both phones connect to http://<your-ip>:8000

# Deploy (Fly.io / Railway / Render)
# Add a Dockerfile or use Railway's Python template
# Set DB_PATH to a persistent volume path