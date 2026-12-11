import sys
from playwright.sync_api import sync_playwright
url, pre = sys.argv[1], sys.argv[2]
targets = {"rank":"#ranking .tbl-wrap", "rankbar":"#ranking .colbar", "prof":"#sites .profile .tbl-wrap", "res":"#research .tbl-wrap", "app":"#appendix details"}
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome")
    for w,h in ((390,844),(1366,900)):
        pg = b.new_page(viewport={"width":w,"height":h})
        pg.goto(url, wait_until="networkidle")
        pg.add_style_tag(content=".reveal{opacity:1!important;transform:none!important}html{scroll-behavior:auto!important}nav.top{position:static!important}")
        pg.wait_for_timeout(500)
        for k,sel in targets.items():
            el = pg.query_selector(sel)
            if not el: continue
            if k=="app": pg.evaluate("e=>e.open=true", el)
            try: el.screenshot(path=f"qa/{pre}-{w}-el-{k}.png")
            except Exception as ex: print(k, ex)
        if w==390:
            btns = pg.query_selector_all('.coltoggle')
            print(w, 'toggles', len(btns))
        pg.close()
    b.close()
