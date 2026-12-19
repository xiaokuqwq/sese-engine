#!/usr/bin/env python3
"""High-concurrency local HTTP/1.1 test server serving deterministic HTML pages & robots.txt."""
import argparse
import sys
from pathlib import Path

from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench import generate_corpus


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--pages", type=int, default=200)
    args = parser.parse_args()

    pages = generate_corpus(args.pages, seed=42)
    page_map = {f"/article/{i}/index.html": pages[i][3] for i in range(len(pages))}
    robots_txt = "User-agent: *\nDisallow: /private/\nAllow: /\n"

    async def handle(request: web.Request) -> web.Response:
        if request.path == "/robots.txt":
            return web.Response(text=robots_txt, content_type="text/plain")
        body = page_map.get(request.path, pages[0][3])
        return web.Response(text=body, content_type="text/html", headers={"Server": "BenchAIO/1.0"})

    app = web.Application()
    app.router.add_get("/{tail:.*}", handle)
    web.run_app(app, host="127.0.0.1", port=args.port, print=None, access_log=None)


if __name__ == "__main__":
    main()
