"""Local peakzig server entry point."""

from __future__ import annotations

import argparse
import os

import uvicorn


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run peakzig locally")
    parser.add_argument("--host", default=os.getenv("PEAKZIG_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PEAKZIG_PORT", "8001")))
    parser.add_argument("--reload", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    uvicorn.run("peakzig.app:app", host=args.host, port=args.port, reload=args.reload)
