"""Real-input check of the frameless window move/resize gestures (mock UI, headless Edge over CDP).

Run: python tools/cdp_window_gestures.py
Checks that a resize/drag follows the mouse, and that a gesture whose release was never delivered
ends on the next button-less move instead of gluing the window to the cursor.
Closes Edge only via CDP Browser.close (never taskkill: that would kill the user's browser).
"""
import asyncio, json, subprocess, sys, tempfile, time, urllib.request

import websockets

from cdp_theme_editor import EDGE, PORT, URL, Page


async def mouse(p, type_, x, y, buttons=0, button="none"):
    await p.send("Input.dispatchMouseEvent", type=type_, x=x, y=y, buttons=buttons, button=button, clickCount=1 if button != "none" else 0)
    await asyncio.sleep(.08)


async def rects(p):
    return await p.js("(window.__winRects || []).splice(0)")


async def main():
    prof = tempfile.mkdtemp(prefix="edgecdp-")
    subprocess.Popen([EDGE, "--headless=new", "--disable-renderer-backgrounding", "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows", f"--remote-debugging-port={PORT}", f"--user-data-dir={prof}",
                      "--allow-file-access-from-files", "--hide-scrollbars", "--window-size=1200,760", "about:blank"])
    for _ in range(60):
        try:
            tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json")); break
        except OSError:
            time.sleep(.25)
    ver = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version"))
    tab = next(t for t in tabs if t["type"] == "page")
    fails = []
    def check(cond, msg):
        print(("PASS " if cond else "FAIL ") + msg)
        if not cond: fails.append(msg)
    async with websockets.connect(tab["webSocketDebuggerUrl"], max_size=None) as ws:
        p = Page(ws); pump = asyncio.create_task(p.pump())
        try:
            for d in ("Runtime", "Log", "Page"):
                await p.send(f"{d}.enable")
            await p.send("Emulation.setDeviceMetricsOverride", width=1200, height=760, deviceScaleFactor=1, mobile=False)
            await p.send("Page.navigate", url=URL + "#x")
            await asyncio.sleep(2.5)

            # 1. top-edge resize, normal release
            await mouse(p, "mouseMoved", 600, 2)
            await mouse(p, "mousePressed", 600, 2, 1, "left")
            await mouse(p, "mouseMoved", 600, 30, 1)
            await mouse(p, "mouseMoved", 600, 60, 1)
            await mouse(p, "mouseReleased", 600, 60, 0, "left")
            r = await rects(p)
            check(bool(r) and r[-1] == [100, 158, 1280, 722], f"top resize follows the mouse: {r[-1:] }")
            await mouse(p, "mouseMoved", 700, 300)
            check(not await rects(p), "no window change after release")

            # 2. left-edge resize whose release never arrives (the reported bug)
            await mouse(p, "mouseMoved", 2, 400)
            await mouse(p, "mousePressed", 2, 400, 1, "left")
            await mouse(p, "mouseMoved", 40, 400, 1)
            await rects(p)
            await mouse(p, "mouseMoved", 300, 300, 0)   # button already up, pointerup lost
            await mouse(p, "mouseMoved", 500, 200, 0)
            check(not await rects(p), "lost release: gesture ends, window not glued to the cursor")

            # 3. title-bar drag after that still works
            await mouse(p, "mouseMoved", 300, 15)
            await mouse(p, "mousePressed", 300, 15, 1, "left")
            await mouse(p, "mouseMoved", 350, 40, 1)
            await mouse(p, "mouseMoved", 400, 65, 1)
            await mouse(p, "mouseReleased", 400, 65, 0, "left")
            r = await rects(p)
            check(bool(r) and r[-1] == [200, 150, 1280, 780], f"title-bar drag moves the window: {r[-1:]}")
            await mouse(p, "mouseMoved", 800, 400)
            check(not await rects(p), "no window change after drag release")

            # 4. title-bar buttons still click (drag must not swallow them)
            hit = await p.js("(() => { const r = document.querySelector('#tbMin').getBoundingClientRect(); return document.elementFromPoint(r.x + r.width/2, r.y + r.height/2).closest('#tbMin') != null; })()")
            check(hit, "minimize button is still the hit target")
        finally:
            check(not p.errors, f"console errors: {p.errors or 'none'}")
            try:
                bws = await websockets.connect(ver["webSocketDebuggerUrl"])
                await bws.send(json.dumps({"id": 1, "method": "Browser.close"})); await bws.close()
            except Exception as e:
                print("Browser.close failed:", e)
            pump.cancel()
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    asyncio.run(main())
