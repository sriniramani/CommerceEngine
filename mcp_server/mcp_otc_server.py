"""Entry point for the read-only MCP server. The five tools live in ``src/catalog/mcp_server.py``.

python -m mcp_server.mcp_otc_server            # http://127.0.0.1:8080/mcp
python -m mcp_server.mcp_otc_server --stdio    # for desktop clients
"""

from src.catalog.mcp_server import main, mcp

__all__ = ["mcp"]

if __name__ == "__main__":
    main()
