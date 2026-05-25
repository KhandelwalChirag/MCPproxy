from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

TOOLS_LIST_REQUESTS = Counter(
    "mcp_tools_list_requests_total",
    "Total tools/list calls",
    ["cache_hit"],
)

TOOLS_CALL_REQUESTS = Counter(
    "mcp_tools_call_requests_total",
    "Total tools/call invocations",
    ["tool_name", "success"],
)

REFRESH_TOOL_CALLS = Counter(
    "mcp_refresh_tool_calls_total",
    "Total __mcp_refresh_tools invocations",
)

FILTERED_OUT_TOOL_CALLS = Counter(
    "mcp_filtered_out_tool_calls_total",
    "Tools called outside filtered set",
)

TOOLS_LIST_DURATION = Histogram(
    "mcp_tools_list_duration_seconds",
    "End-to-end tools/list latency",
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5],
)

SEMANTIC_RETRIEVAL_DURATION = Histogram(
    "mcp_semantic_retrieval_duration_seconds",
    "Filtering pipeline latency",
    buckets=[0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25],
)

UPSTREAM_CALL_DURATION = Histogram(
    "mcp_upstream_call_duration_seconds",
    "Upstream MCP server call latency",
    ["server_name"],
    buckets=[0.01, 0.05, 0.1, 0.5, 1.0, 5.0],
)

ACTIVE_SESSIONS = Gauge(
    "mcp_active_sessions",
    "Current active sessions per tenant",
    ["tenant_id"],
)

REGISTERED_TOOLS = Gauge(
    "mcp_registered_tools_total",
    "Total registered tools per tenant",
    ["tenant_id"],
)


def get_metrics() -> bytes:
    return generate_latest()


def get_content_type() -> str:
    return CONTENT_TYPE_LATEST
