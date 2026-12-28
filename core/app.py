from fastapi import FastAPI

from pathlib import Path

from fastapi.staticfiles import StaticFiles

from core import admin_api, auth, capi, gateway, llm, recovery, sheets, web_chat
from core.version import Version
from core.sender import WhatsAppSender
from core.config import Settings
from core.db import connect_for, migrate
from core.seed import seed_from_env


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    conn = connect_for(settings)
    migrate(conn)
    seed_from_env(conn)
    conn.close()
    app = FastAPI(title="Vyapo", lifespan=recovery.lifespan)
    app.state.settings = settings
    app.state.sender = WhatsAppSender()
    app.state.capi = capi.CapiSender()
    app.state.sheets = sheets.SheetsSender()
    app.state.llm = llm.from_settings(settings)   # None = the agent is off
    app.state.limiter = auth.LoginLimiter()
    app.include_router(gateway.router)
    app.state.web_limits = {
        "send": auth.LoginLimiter(max_fails=15, window=60),          # 15 messages a minute per visitor
        "new_visitor": auth.LoginLimiter(max_fails=20, window=3600),  # 20 new chats an hour per address
    }
    app.include_router(admin_api.router)
    app.include_router(web_chat.router)
    web_dir = Path(__file__).resolve().parent.parent / "web"
    app.mount("/chat-assets", StaticFiles(directory=web_dir), name="chat-assets")

    @app.get("/health")
    def health():
        return {"ok": True}     # the host and uptime checks call this often: no database here

    running = Version(settings)

    @app.get("/version")
    def version():
        return running.report()

    dist = Path(__file__).resolve().parent.parent / "admin" / "dist"
    if dist.is_dir():  # the built panel, served after the API routes
        app.mount("/admin", StaticFiles(directory=dist, html=True), name="admin-ui")
    return app
