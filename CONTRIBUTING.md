# Contributing to MCP Filter

## Development Setup

```bash
git clone https://github.com/anomalyco/mcp-filter.git
cd mcp-filter
pip install -e ".[dev]"
```

## Running Tests

```bash
pytest tests/ -v
```

## Code Style

```bash
ruff check src/ --fix
ruff format src/
```

## Pull Requests

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/my-feature`)
3. Commit your changes
4. Push and open a Pull Request
