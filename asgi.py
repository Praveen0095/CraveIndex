"""ASGI entry point. Run with: uvicorn asgi:app"""

from app.main import create_app

app = create_app()
