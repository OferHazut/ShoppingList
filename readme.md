# Shopping List

A simple, collaborative shopping list app with smart suggestions based on purchase history.

## Features

- 📝 Add items to your shopping list
- 💡 Get smart suggestions based on purchase frequency and history
- 🏷️ Create item variants and aliases (e.g., "apple" → "Red Apple")
- 📊 Track purchase history with quantities and dates
- 👁️ Hide suggestions you don't want to see
- 📱 Works great on mobile (RTL-friendly for Hebrew/Arabic)

## Example

![Shopping List App](example.jpeg)

## Setup

```bash
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

## Share on local network

```bash
uvicorn main:app --host 0.0.0.0 --port 8000
# → both phones connect to http://<your-ip>:8000
```

## Deploy (Fly.io / Railway / Render)

Add a Dockerfile or use Railway's Python template. Set `DB_PATH` to a persistent volume path