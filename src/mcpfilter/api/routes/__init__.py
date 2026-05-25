from .analytics import router as analytics_router
from .servers import router as servers_router
from .sessions import router as sessions_router
from .system import router as system_router
from .tools import router as tools_router

servers = servers_router
tools = tools_router
sessions = sessions_router
analytics = analytics_router
system = system_router

__all__ = ["servers", "tools", "sessions", "analytics", "system"]
