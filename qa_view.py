#!/usr/bin/env python3
"""Viewport screenshots at section anchors. Usage: qa_view.py URL PREFIX"""
import sys
from playwright.sync_api import sync_playwright
url, pre = sys.argv[1], sys.argv[2]
ids = ["top","summary","objectives","method","market","sites","ranking","drivers","research","risks","next","appendix","traffic-app","checklist","sources"]
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome")
    for w,h in ((390,844),(1366,900)):
        pg = b.new_page(viewport={"width":w,"height":h})
        pg.goto(url, wait_until="networkidle")
        pg.add_style_tag(content=".reveal{opacity:1!important;transform:none!important}")
        for i in ids:
            if not pg.query_selector("#"+i): continue
            pg.evaluate("id=>{const el=document.getElementById(id);window.scrollTo(0, el.getBoundingClientRect().top+scrollY-(id==='top'?0:64))}", i)
            pg.wait_for_timeout(700)
            pg.screenshot(path=f"qa/{pre}-{w}-v-{i}.png")
        pg.close()
    b.close()
