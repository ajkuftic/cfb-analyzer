"""`python -m cfb_mcp` — the container entrypoint."""

from cfb_mcp.server import main

if __name__ == "__main__":
    raise SystemExit(main())
