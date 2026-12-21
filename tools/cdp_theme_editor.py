"""Real-input check of the custom theme editor (mock UI, headless Edge over CDP).

Run: python tools/cdp_theme_editor.py   -> screenshots in shots/ted-cdp-*.png
Closes Edge only via CDP Browser.close (never taskkill: that would kill the user's browser).
"""
import asyncio, base64, json, os, pathlib, subprocess, sys, tempfile, time, urllib.request

import websockets

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "shots"; OUT.mkdir(exist_ok=True)
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PORT = 9334
URL = (ROOT / "web" / "index.html").as_uri()


class Page:
    def __init__(self, ws):
        self.ws, self.n, self.errors, self.pending = ws, 0, [], {}

    async def pump(self):
        async for raw in self.ws:
            m = json.loads(raw)
            if "id" in m and m["id"] in self.pending:
                self.pending.pop(m["id"]).set_result(m)
            elif m.get("method") == "Runtime.exceptionThrown":
                self.errors.append(m["params"]["exceptionDetails"].get("exception", {}).get("description") or m["params"]["exceptionDetails"]["text"])
            elif m.get("method") == "Runtime.consoleAPICalled" and m["params"]["type"] in ("error", "assert"):
                self.errors.append(" ".join(str(a.get("value", a.get("description"))) for a in m["params"]["args"]))
            elif m.get("method") == "Log.entryAdded" and m["params"]["entry"]["level"] == "error":
                self.errors.append(m["params"]["entry"]["text"])

    async def send(self, method, **params):
        self.n += 1; f = asyncio.get_event_loop().create_future(); self.pending[self.n] = f
        await self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        r = await asyncio.wait_for(f, 20)
        if "error" in r:
            raise RuntimeError(f"{method}: {r['error']}")
        return r.get("result", {})

    async def js(self, expr):
        r = await self.send("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(f"JS failed: {expr}\n{r['exceptionDetails']}")
        return r["result"].get("value")

    async def center(self, sel):
        box = await self.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); if (!e) return null; e.scrollIntoView({{block:'nearest'}}); const r = e.getBoundingClientRect(); return [r.x + r.width/2, r.y + r.height/2]; }})()")
        assert box, f"not found: {sel}"
        return box

    async def move(self, sel):
        x, y = await self.center(sel)
        await self.send("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        return x, y

    async def click(self, sel):
        x, y = await self.move(sel)
        await asyncio.sleep(.05)
        for t in ("mousePressed", "mouseReleased"):
            await self.send("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)
        await asyncio.sleep(.35)

    async def type(self, text):
        await self.send("Input.insertText", text=text)

    async def key(self, key, code, vk):
        for t in ("rawKeyDown", "keyUp"):
            await self.send("Input.dispatchKeyEvent", type=t, key=key, code=code, windowsVirtualKeyCode=vk)

    async def shot(self, name):
        await asyncio.sleep(.6)
        d = await self.send("Page.captureScreenshot", format="png")
        (OUT / f"ted-cdp-{name}.png").write_bytes(base64.b64decode(d["data"]))
        print("shot", name)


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
    ok = False
    async with websockets.connect(tab["webSocketDebuggerUrl"], max_size=None) as ws:
        p = Page(ws); pump = asyncio.create_task(p.pump())
        try:
            for d in ("Runtime", "Log", "Page"):
                await p.send(f"{d}.enable")
            await p.send("Emulation.setDeviceMetricsOverride", width=1200, height=760, deviceScaleFactor=1, mobile=False)
            # functional check: headless paints only on demand, so cross-fades (view transitions) stall; the app skips them under reduced motion
            await p.send("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
            await p.send("Page.navigate", url=URL + "#settings")
            await asyncio.sleep(2.5)
            await p.js("document.querySelector('#themes').scrollIntoView({block:'center'})")
            await p.shot("1-grid-empty")

            # --- create ---
            await p.click(".theme-add")
            assert await p.js("document.querySelector('#themeEd').open"), "editor did not open"
            await p.click("#tedSave")       # empty name -> inline error, stays open
            assert await p.js("!document.querySelector('#tedNameErr').hidden && document.querySelector('#themeEd').open")
            await p.click("#tedName"); await p.type("Lagoon Night")
            await p.click('.tcol[data-k=accent] .chips button[data-c="#7c9cff"]')
            await p.click('.tcol[data-k=accent2] .chips button[data-c="#6ee7b7"]')
            await p.click("#tedGlow")
            assert await p.js("document.documentElement.dataset.theme") == "custom-preview"
            acc = await p.js("getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()")
            assert acc == "#7c9cff", acc
            await p.shot("2-editor-live")
            # a bad text colour, then Fix contrast
            await p.click('.tcol[data-k=text] .hex')
            await p.js("const h=document.querySelector('.tcol[data-k=text] .hex'); h.select()")
            await p.type("#3a3f4a"); await asyncio.sleep(.3)
            await p.js("new Promise(r => { requestAnimationFrame(() => requestAnimationFrame(r)); setTimeout(r, 300); })")
            fails = await p.js("document.querySelectorAll('#tedChecks li.no').length")
            assert fails > 0, "low-contrast text not flagged"
            await p.shot("3-contrast-warn")
            await p.click("#tedFix")
            await p.js("new Promise(r => { requestAnimationFrame(() => requestAnimationFrame(r)); setTimeout(r, 300); })")   # preview() renders on the next frame
            fails = await p.js("document.querySelectorAll('#tedChecks li.no').length")
            assert fails == 0, f"Fix contrast left {fails} failing: " + str(await p.js("[...document.querySelectorAll('#tedChecks li.no')].map(l=>l.textContent)")) + str(await p.js("JSON.stringify(window.veilTheme && 0)"))
            await p.shot("4-contrast-fixed")
            await p.click("#tedSave"); await asyncio.sleep(.6)
            st = await p.js("({open: document.querySelector('#themeEd').open, theme: document.documentElement.dataset.theme, n: document.querySelectorAll('.tcard').length})")
            assert st == {"open": False, "theme": "custom-lagoon-night", "n": 1}, st
            await p.js("document.querySelector('#themes').scrollIntoView({block:'center'})")
            await p.move(".tcard .theme")
            await p.shot("5-saved-grid")

            # --- cancel reverts ---
            await p.move(".tcard .theme"); await p.click('.tcard [data-tact=edit]')
            await p.click('.tcol[data-k=bg] .chips button[data-c="#f4f1ea"]')
            await p.click("[data-ted=cancel]"); await asyncio.sleep(.6)
            assert await p.js("document.documentElement.dataset.theme") == "custom-lagoon-night"
            assert await p.js("!document.querySelector('style#custom-themes').textContent.includes('custom-preview')")

            # --- edit: switch to light mode ---
            await p.move(".tcard .theme"); await p.click('.tcard [data-tact=edit]')
            assert await p.js("document.querySelector('#tedTitle').textContent") == "Edit theme"
            await p.click('#tedMode [data-mode=light]')
            await p.js("const f=document.querySelector('#tedFont'); f.value='serif'; f.dispatchEvent(new Event('change'))")
            await p.shot("6-editor-light")
            await p.click("#tedSave"); await asyncio.sleep(.6)
            mode = await p.js("getComputedStyle(document.documentElement).colorScheme")
            assert mode == "light", mode
        finally:
            pass
        # mock state lives in the page, so the rest runs on a fresh page with the same steps
        try:
            await p.send("Page.navigate", url=URL + "?r=2#connected-customs-theme-custom-sunset"); await asyncio.sleep(3.5)
            await p.shot("7-connected-sunset")
            await p.click('.rail-btn[data-go=settings]'); await asyncio.sleep(.6)
            await p.js("document.querySelector('#themes').scrollIntoView({block:'center'})")
            # duplicate
            await p.move('.tcard[data-cid=custom-sunset] .theme'); await p.click('.tcard[data-cid=custom-sunset] [data-tact=dup]')
            assert await p.js("document.querySelector('#tedName').value") == "Sunset copy"
            await p.click("#tedSave"); await asyncio.sleep(.6)
            assert await p.js("document.documentElement.dataset.theme") == "custom-sunset-copy"
            # delete the active one -> in-app confirm -> Tide
            await p.js("document.querySelector('#themes').scrollIntoView({block:'center'})")
            await p.move('.tcard[data-cid=custom-sunset-copy] .theme'); await p.click('.tcard[data-cid=custom-sunset-copy] [data-tact=del]')
            assert await p.js("document.querySelector('#askDlg').open"), "confirm dialog missing"
            await p.shot("8-delete-confirm")
            await p.click("#askNo"); await asyncio.sleep(.3)
            assert await p.js("document.querySelectorAll('.tcard').length") == 3
            await p.move('.tcard[data-cid=custom-sunset-copy] .theme'); await p.click('.tcard[data-cid=custom-sunset-copy] [data-tact=del]')
            await asyncio.sleep(.4)   # confirm box animates in
            await p.click("#askYes")
            for _ in range(30):       # re-render runs inside a view transition; headless only paints on demand, so ask for frames
                if await p.js("new Promise(r => { const n = () => r(document.querySelectorAll('.tcard').length); requestAnimationFrame(n); setTimeout(n, 150); })") == 2: break
                await asyncio.sleep(.1)
            st = await p.js("({n: document.querySelectorAll('.tcard').length, theme: document.documentElement.dataset.theme})")
            assert st == {"n": 2, "theme": "tide"}, st
            await p.shot("9-after-delete")

            # narrow
            await p.send("Emulation.setDeviceMetricsOverride", width=390, height=800, deviceScaleFactor=1, mobile=False)
            await p.send("Page.navigate", url=URL + "?r=3#settings-customs-theme-custom-paper"); await asyncio.sleep(2.5)
            await p.js("document.querySelector('#themes').scrollIntoView({block:'center'})")
            await p.shot("10-narrow-grid")
            await p.click(".theme-add")
            await p.shot("11-narrow-editor")
            await p.js("document.querySelector('.ted-body').scrollTop = 1e4")
            await p.shot("12-narrow-editor-bottom")
            await p.click("[data-ted=cancel]")
            ok = True
        finally:
            print("console errors:", p.errors or "none")
            try:
                bws = await websockets.connect(ver["webSocketDebuggerUrl"])
                await bws.send(json.dumps({"id": 1, "method": "Browser.close"})); await bws.close()
            except Exception as e:
                print("Browser.close failed:", e)
            pump.cancel()
    sys.exit(0 if ok and not p.errors else 1)

if __name__ == "__main__":
    asyncio.run(main())
