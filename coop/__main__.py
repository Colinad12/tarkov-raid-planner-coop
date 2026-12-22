"""Starts the co-op server: python -m coop [--host 0.0.0.0] [--port 8780] [--trust-proxy]"""
import argparse

from aiohttp import web

from .hub import make_app


def main():
    parser = argparse.ArgumentParser(description="Co-op server of the raid planner")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8780)
    parser.add_argument("--trust-proxy", action="store_true",
                        help="read the client address from X-Forwarded-For (only behind your own reverse proxy)")
    args = parser.parse_args()
    web.run_app(make_app(trust_proxy=args.trust_proxy), host=args.host, port=args.port, access_log=None)


if __name__ == "__main__":
    main()
