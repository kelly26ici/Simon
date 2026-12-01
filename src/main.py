# src/main.py
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

# Side-effect imports for tool registration
import src.tools  # noqa: F401

from src.configs.settings import settings
from src.routes.webhook import router as webhook_router
from src.routes.telegram import router as telegram_router
from src.routes.properties import router as properties_router
from src.routes.chat import router as chat_router
from src.tools.mpesa import mpesa_router
from src.uptime import lifespan

_STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(
    title="Realtors Round Tables API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(webhook_router)
app.include_router(telegram_router)
app.include_router(properties_router)
app.include_router(chat_router)
app.include_router(mpesa_router)

app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


@app.get("/")
async def get_root_health():
    return {"status": "ok", "service": "Simon"}


@app.get("/uptime")
async def get_uptime():
    return {"uptime": "Simon (Realtors Round Tables) is up and running!"}
