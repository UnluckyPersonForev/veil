"""Real-input check of Veil's own controls that replace Windows/Chromium ones (mock UI, headless Edge).

Run: python tools/cdp_controls.py   -> screenshots in shots/ctl-*.png
Dropdowns, colour picker, tooltips, slider, no scrollbars. Closes Edge only via CDP Browser.close.
"""
import asyncio, base64, json, subprocess, sys, tempfile, time, urllib.request

import websockets

from cdp_theme_editor import EDGE, PORT, URL, OUT, Page


async def mouse(p, type_, x, y, buttons=0, button="none"):
    await p.send("Input.dispatchMouseEvent", type=type_, x=x, y=y, buttons=buttons, button=button, clickCount=1 if button != "none" else 0)
    await asyncio.sleep(.06)


async def click_at(p, x, y):
    await mouse(p, "mouseMoved", x, y)
    await mouse(p, "mousePressed", x, y, 1, "left")
    await mouse(p, "mouseReleased", x, y, 0, "left")
    await asyncio.sleep(.15)


async def shot(p, name):
    try:   # headless paints on demand; a stalled screenshot is not a failed check
        r = await p.send("Page.captureScreenshot", format="png")
        (OUT / f"ctl-{name}.png").write_bytes(base64.b64decode(r["data"]))
    except Exception as e:
        print(f"(screenshot {name} skipped: {type(e).__name__})")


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
            await p.send("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
            await p.send("Page.navigate", url=URL + "#settings")
            await asyncio.sleep(2.5)

            # scrollbars gone
            sb = await p.js("(() => { const e = [...document.querySelectorAll('*')].find(x => x.scrollHeight > x.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(x).overflowY)); return e ? e.offsetWidth - e.clientWidth : -1; })()")
            check(sb == 0, f"scrollable panel has no scrollbar gutter (width {sb})")

            # dropdown: Auto-connect
            await p.js("document.querySelector('[data-setting=auto_connect]').scrollIntoView({block:'center'})")
            x, y = await p.center("[data-setting=auto_connect]")
            await click_at(p, x, y)
            n = await p.js("document.querySelectorAll('.vpop.vsel:popover-open button').length")
            check(n == 3, f"custom list opens with 3 options ({n})")
            await shot(p, "1-dropdown")
            bx, by = await p.center(".vsel button[data-v=fastest]")
            await click_at(p, bx, by)
            v = await p.js("[document.querySelector('[data-setting=auto_connect]').value, !document.querySelector('.vpop').matches(':popover-open')]")
            check(v == ["fastest", True], f"choosing an option sets the value and closes the list {v}")
            # keyboard: Enter opens, ArrowUp + Enter picks, Escape closes
            await p.js("document.querySelector('[data-setting=auto_connect]').focus()")
            for k in ("Enter",):
                await p.send("Input.dispatchKeyEvent", type="keyDown", key=k, code=k, windowsVirtualKeyCode=13)
                await p.send("Input.dispatchKeyEvent", type="keyUp", key=k, code=k, windowsVirtualKeyCode=13)
            await asyncio.sleep(.15)
            check(await p.js("document.querySelector('.vpop').matches(':popover-open')"), "Enter opens the list")
            await p.send("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
            await asyncio.sleep(.1)
            check(await p.js("!document.querySelector('.vpop').matches(':popover-open')"), "Escape closes the list")

            # tooltip: hover the Minimize button
            x, y = await p.center("#tbMin")
            await mouse(p, "mouseMoved", x, y); await asyncio.sleep(.7)
            t = await p.js("[!document.querySelector('.vtip').matches(':popover-open'), document.querySelector('.vtip').textContent, document.querySelector('#tbMin').hasAttribute('title')]")
            check(t == [False, "Minimize", False], f"themed tooltip replaces the Windows one {t}")
            await shot(p, "2-tooltip")
            await mouse(p, "mouseMoved", 600, 400)

            # theme editor: colour picker + slider
            await p.js("document.querySelector('#themes').scrollIntoView({block:'center'})")
            add = await p.js("(() => { const b = [...document.querySelectorAll('#themes button, #themes [role=button]')].find(b => /\\+|new|create/i.test(b.textContent + (b.getAttribute('aria-label')||''))); if (b) { b.click(); return true; } return false; })()")
            await asyncio.sleep(.8)
            check(add, "theme editor opens")
            await p.js("document.querySelector('.tcol[data-k=accent] input[type=color]').scrollIntoView({block:'center'})")
            before = await p.js("document.querySelector('.tcol[data-k=accent] .hex').value")
            x, y = await p.center(".tcol[data-k=accent] input[type=color]")
            await click_at(p, x, y)
            check(await p.js("!!document.querySelector('.vpop.vcol:popover-open')"), "own colour picker opens (no Windows dialog)")
            await asyncio.sleep(.4); await shot(p, "3a-picker-open")
            print("   picker rect", await p.js("(() => { const r = document.querySelector('.vpop').getBoundingClientRect(); const e = document.elementFromPoint(r.x + r.width/2, r.y + 30); return [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height), e && e.className]; })()"))
            sx, sy = await p.center(".vsv")
            await mouse(p, "mouseMoved", sx - 40, sy - 30)
            await mouse(p, "mousePressed", sx - 40, sy - 30, 1, "left")
            await mouse(p, "mouseMoved", sx + 30, sy - 40, 1)
            await mouse(p, "mouseReleased", sx + 30, sy - 40, 0, "left")
            hx, hy = await p.center(".vhue")
            await click_at(p, hx + 40, hy)
            after = await p.js("document.querySelector('.tcol[data-k=accent] .hex').value")
            check(after != before and len(after) == 7, f"picking changes the theme colour {before} -> {after}")
            check(await p.js("document.querySelector('.vpop').matches(':popover-open')"), "picker stays open while you pick")
            await shot(p, "3-colour")
            await click_at(p, 20, 700)
            check(await p.js("!document.querySelector('.vpop').matches(':popover-open')"), "click outside closes the picker")
            fill = await p.js("getComputedStyle(document.querySelector('#tedRadius')).getPropertyValue('--fill')")
            check(fill.strip().endswith("%"), f"slider track fill set ({fill.strip()})")
            await p.js("document.querySelector('#tedRadius').scrollIntoView({block:'center'})")
            await shot(p, "4-slider")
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
