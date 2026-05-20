class MCPFilterError(Exception):
    """Base exception for MCP Filter SDK."""
    pass


class ConnectionError(MCPFilterError):
    """Failed to connect to MCP Filter server."""
    pass


class AuthenticationError(MCPFilterError):
    """Authentication failed."""
    pass


class NotFoundError(MCPFilterError):
    """Requested resource not found."""
    pass


class ServerError(MCPFilterError):
    """Server returned an error response."""
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"Server error {status_code}: {detail}")
