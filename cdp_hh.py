#!/usr/bin/env python3
"""Minimal CDP driver over the 9222 debug port. Read-first actions."""
import asyncio, json, sys
import urllib.request

import websockets

HTTP = "http://localhost:9222"


def http_json(path):
    with urllib.request.urlopen(HTTP + path, timeout=10) as r:
        return json.load(r)


async def get_page_ws(target_id=None):
    targets = http_json("/json")
    page = None
    for t in targets:
        if t.get("type") == "page" and (target_id is None or t.get("id") == target_id):
            page = t
            break
    if not page:
        raise RuntimeError("no page target")
    return page


async def new_tab(url="about:blank"):
    req = urllib.request.Request(f"{HTTP}/json/new?{urllib.parse.urlencode({'url':url})}", method="PUT")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


import urllib.parse as _u  # noqa (kept simple)


class CDP:
    def __init__(self, ws_url):
        self.ws_url = ws_url
        self.seq = 0

    async def __aenter__(self):
        self.ws = await websockets.connect(self.ws_url, max_size=64 * 1024 * 1024, ping_interval=None)
        return self

    async def __aexit__(self, *a):
        await self.ws.close()

    async def send(self, method, params=None):
        self.seq += 1
        mid = self.seq
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(await self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result", {})

    async def eval(self, expr):
        r = await self.send("Runtime.evaluate", {
            "expression": expr, "returnByValue": True, "awaitPromise": True
        })
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"])
        return r.get("result", {}).get("value")

    async def nav(self, url):
        await self.send("Page.enable")
        await self.send("Page.navigate", {"url": url})
        await asyncio.sleep(4)

    async def wait_ready(self, timeout=30):
        for _ in range(timeout):
            try:
                s = await self.eval("document.readyState")
                if s == "complete":
                    return True
            except Exception:
                pass
            await asyncio.sleep(1)
        return False


async def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "list":
        print(json.dumps(http_json("/json"), ensure_ascii=False, indent=2))
        return
    page = await get_page_ws()
    if cmd == "newtab":
        url = sys.argv[2]
        t = await new_tab(url)
        print(json.dumps(t, ensure_ascii=False))
        return
    async with CDP(page["webSocketDebuggerUrl"]) as cdp:
        if cmd == "nav":
            await cdp.nav(sys.argv[2])
            print("nav-ok")
            await cdp.wait_ready()
            print("ready")
        elif cmd == "eval":
            val = await cdp.eval(sys.argv[2])
            print(json.dumps(val, ensure_ascii=False))
        else:
            print("commands: list|newtab <url>|nav <url>|eval <expr>")


if __name__ == "__main__":
    asyncio.run(main())
