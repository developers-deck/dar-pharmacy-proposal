#!/usr/bin/env python3
"""Usage: qa_shot.py URL PREFIX -> full-page screenshots at 390 and 1366 px plus section slices in qa/."""
import sys, os
from PIL import Image
from playwright.sync_api import sync_playwright
url, pre = sys.argv[1], sys.argv[2]
os.makedirs("qa", exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome")
    for w in (390, 1366):
        pg = b.new_page(viewport={"width": w, "height": 844 if w == 390 else 900})
        pg.goto(url, wait_until="networkidle"); pg.wait_for_timeout(1500)
        # trigger scroll reveals and lazy images
        pg.evaluate("""async()=>{for(let y=0;y<document.body.scrollHeight;y+=500){window.scrollTo(0,y);await new Promise(r=>setTimeout(r,60));}window.scrollTo(0,0)}""")
        pg.wait_for_timeout(1000)
        info = pg.evaluate("""()=>({sw:document.documentElement.scrollWidth,cw:document.documentElement.clientWidth,
            secs:[...document.querySelectorAll('section,header.hero,footer')].map(s=>[s.id||s.className,Math.round(s.getBoundingClientRect().top+scrollY)])})""")
        out = f"qa/{pre}-{w}-full.png"
        pg.screenshot(path=out, full_page=True)
        im = Image.open(out); W, H = im.size
        step = 844 if w == 390 else 900
        n = 0
        for y in range(0, H, step):
            im.crop((0, y, W, min(H, y + step))).save(f"qa/{pre}-{w}-{n:02d}.png"); n += 1
        print(w, W, H, n, "scrollWidth", info["sw"], info["cw"])
        print(info["secs"])
        pg.close()
    b.close()
