import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .analytics import router as analytics_router
from .servers import router as servers_router
from .sessions import router as sessions_router
from .system import router as system_router
from .tools import router as tools_router


def create_app() -> FastAPI:
    app = FastAPI(
        title="MCP Filter Management API",
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    allowed_origins = os.environ.get("MCPFILTER_ALLOWED_ORIGINS", "*")
    if allowed_origins == "*":
        origin_list = ["*"]
    else:
        origin_list = [o.strip() for o in allowed_origins.split(",")]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(servers_router, prefix="/v1/servers", tags=["servers"])
    app.include_router(tools_router, prefix="/v1/tools", tags=["tools"])
    app.include_router(sessions_router, prefix="/v1/sessions", tags=["sessions"])
    app.include_router(analytics_router, prefix="/v1/analytics", tags=["analytics"])
    app.include_router(system_router, tags=["system"])

    @app.get("/")
    async def root():
        return {"service": "mcp-filter", "version": "0.1.0", "status": "running"}

    return app
