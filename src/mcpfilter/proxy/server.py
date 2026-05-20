from typing import Optional
import asyncio
import json
from mcp.server import Server
from mcp.types import Tool, TextContent
from mcp.server.stdio import stdio_server
from mcp.server.sse import sse_server
from mcp.server.highlevel import create_server

from ..core.config import Config
from ..core.logging import get_logger
from .session import SessionManager
from .handlers import ToolListHandler, ToolCallHandler

logger = get_logger(__name__)


class MCPProxyServer:
    def __init__(self, config: Config):
        self.config = config
        self.server: Optional[Server] = None
        self.session_manager: Optional[SessionManager] = None
        self.tool_list_handler: Optional[ToolListHandler] = None
        self.tool_call_handler: Optional[ToolCallHandler] = None
        self._running = False
        self._db = None
        self._semantic_engine = None

    def setup(
        self,
        session_manager: SessionManager,
        tool_list_handler: ToolListHandler,
        tool_call_handler: ToolCallHandler,
        db=None,
        semantic_engine=None,
    ) -> None:
        self.session_manager = session_manager
        self.tool_list_handler = tool_list_handler
        self.tool_call_handler = tool_call_handler
        self._db = db
        self._semantic_engine = semantic_engine

        self.server = create_server(
            "mcp-filter",
            "1.0.0",
        )

    async def handle_initialize(self, session_id: str, agent_id: Optional[str] = None, message: Optional[str] = None) -> dict:
        if self.session_manager:
            db = getattr(self, '_db', None)
            semantic_engine = getattr(self, '_semantic_engine', None)
            session = await self.session_manager.create_session(
                tenant_id="default",
                agent_id=agent_id,
                message=message,
                db=db,
                semantic_engine=semantic_engine,
            )
            return {
                "session_id": session["id"],
                "protocol_version": "2024-11-05",
                "capabilities": {
                    "tools": {"list_changed": True},
                },
                "server_info": {
                    "name": "mcp-filter",
                    "version": "0.1.0",
                },
            }
        return {"error": "Server not initialized"}

    async def handle_tools_list(self, session_id: str) -> list[Tool]:
        if self.tool_list_handler:
            tools_data = await self.tool_list_handler.handle(session_id)
            return [
                Tool(
                    name=t["name"],
                    description=t.get("description", ""),
                    inputSchema=t.get("input_schema", {"type": "object"}),
                )
                for t in tools_data
            ]
        return []

    async def handle_tools_call(self, session_id: str, tool_name: str, arguments: dict) -> list[TextContent]:
        if self.tool_call_handler:
            result = await self.tool_call_handler.handle(session_id, tool_name, arguments)
            return [TextContent(type="text", text=str(result))]
        return [TextContent(type="text", text='{"error": "Server not initialized"}')]

    async def start_stdio(self) -> None:
        if not self.server:
            raise RuntimeError("Server not initialized")

        self._running = True
        logger.info("starting_mcp_server", transport="stdio")

        async with stdio_server() as (read_stream, write_stream):
            await self.server.run(
                read_stream,
                write_stream,
                self.server.create_initialization_options(),
            )

    async def start_sse(self, host: str, port: int) -> None:
        if not self.server:
            raise RuntimeError("Server not initialized")

        self._running = True
        logger.info("starting_mcp_server", transport="sse", host=host, port=port)

        import uvicorn
        from fastapi import FastAPI, WebSocket, WebSocketDisconnect
        from fastapi.responses import StreamingResponse
        from starlette.responses import JSONResponse

        app = FastAPI(title="MCP Filter SSE")

        active_connections: dict[str, asyncio.Queue] = {}

        @app.websocket("/mcp/sse/{session_id}")
        async def websocket_endpoint(websocket: WebSocket, session_id: str):
            await websocket.accept()
            queue: asyncio.Queue = active_connections.get(session_id, asyncio.Queue())
            active_connections[session_id] = queue

            try:
                await websocket.send_text("event: connected\ndata: {}\n\n")

                while self._running:
                    try:
                        data = await asyncio.wait_for(websocket.receive_text(), timeout=30)
                        msg = json.loads(data)

                        if msg.get("type") == "initialize":
                            agent_id = msg.get("agent_id")
                            message = msg.get("message")
                            init_result = await self.handle_initialize(session_id, agent_id, message)

                            response = {
                                "type": "initialize_response",
                                "session_id": init_result["session_id"],
                                "protocol_version": init_result["protocol_version"],
                                "capabilities": init_result["capabilities"],
                                "server_info": init_result["server_info"],
                            }
                            await websocket.send_text(f"event: message\ndata: {json.dumps(response)}\n\n")

                        elif msg.get("type") == "tools/list":
                            tools = await self.handle_tools_list(session_id)
                            response = {
                                "type": "tools/list_response",
                                "tools": [
                                    {
                                        "name": t.name,
                                        "description": t.description,
                                        "inputSchema": t.inputSchema,
                                    }
                                    for t in tools
                                ],
                            }
                            await websocket.send_text(f"event: message\ndata: {json.dumps(response)}\n\n")

                        elif msg.get("type") == "tools/call":
                            tool_name = msg.get("tool_name", "")
                            arguments = msg.get("arguments", {})
                            result = await self.handle_tools_call(session_id, tool_name, arguments)
                            response = {
                                "type": "tools/call_response",
                                "tool_name": tool_name,
                                "result": result[0].text if result else "{}",
                            }
                            await websocket.send_text(f"event: message\ndata: {json.dumps(response)}\n\n")

                    except asyncio.TimeoutError:
                        await websocket.send_text("event: ping\ndata: {}\n\n")

            except WebSocketDisconnect:
                logger.info("websocket_disconnected", session_id=session_id)
            except Exception as e:
                logger.error("websocket_error", session_id=session_id, error=str(e))
            finally:
                if session_id in active_connections:
                    del active_connections[session_id]

        @app.get("/mcp/sse")
        async def sse_endpoint():
            async def event_stream():
                yield "data: connected\n\n"
                while self._running:
                    await asyncio.sleep(30)
                    yield "data: ping\n\n"

            return StreamingResponse(event_stream(), media_type="text/event-stream")

        @app.post("/mcp/call")
        async def call_endpoint(data: dict):
            session_id = data.get("session_id", "")
            tool_name = data.get("tool_name", "")
            arguments = data.get("arguments", {})
            result = await self.handle_tools_call(session_id, tool_name, arguments)
            return JSONResponse(content={"result": result[0].text if result else "{}"})

        @app.get("/mcp/tools/{session_id}")
        async def list_tools_endpoint(session_id: str):
            tools = await self.handle_tools_list(session_id)
            return {
                "tools": [
                    {
                        "name": t.name,
                        "description": t.description,
                        "inputSchema": t.inputSchema,
                    }
                    for t in tools
                ]
            }

        config = uvicorn.Config(app, host=host, port=port, log_level="info")
        server = uvicorn.Server(config)
        await server.serve()

    async def stop(self) -> None:
        self._running = False
        logger.info("mcp_server_stopped")