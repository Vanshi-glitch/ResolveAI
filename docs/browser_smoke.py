"""Optional local UI check: install Playwright and pass Chromium executable if needed."""
import os
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen
from urllib.error import URLError
import time

from playwright.sync_api import sync_playwright, expect

root=Path(__file__).resolve().parents[1]
server=subprocess.Popen([sys.executable,"-m","resolveai.app","--port","8164"],cwd=root)
url="http://127.0.0.1:8164"
try:
    for _ in range(60):
        try:
            with urlopen(url+"/healthz",timeout=.3) as resp:
                if resp.status==200:break
        except (URLError,TimeoutError):
            time.sleep(.25)
    else:raise RuntimeError("Dashboard server did not start")
    with sync_playwright() as p:
        cfg={"headless":True,"args":["--no-sandbox"]}
        if os.environ.get("CHROMIUM"):cfg["executable_path"]=os.environ["CHROMIUM"]
        browser=p.chromium.launch(**cfg)
        page=browser.new_page(viewport={"width":1440,"height":1080},accept_downloads=True)
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(url,wait_until="networkidle")
        expect(page.locator("#total")).to_have_text("900")
        page.screenshot(path=str(root/"docs"/"dashboard.png"))
        page.locator('#week').select_option("2025-11-03")
        expect(page.locator("#brief")).to_contain_text("2025-11-03")
        page.locator('#week').select_option("2025-11-17")
        expect(page.locator("#brief")).to_contain_text("2025-11-17")
        page.locator('#filter').select_option("Watch")
        assert page.locator('#rows .badge').count()>0
        assert set(page.locator('#rows .badge').all_text_contents())=={"Watch"}
        page.locator('#rows button').first.click()
        expect(page.locator('dialog')).to_be_visible()
        assert page.locator('#factors li').count()==6
        page.locator('#close-detail').click()
        with page.expect_download() as d: page.locator('#download').click()
        assert d.value.suggested_filename=="resolveai-priority-queue.csv"
        assert ",Watch," in Path(d.value.path()).read_text()
        page.locator('#predict button').click()
        expect(page.locator("#details")).to_be_visible()
        assert "Estimated late risk" in page.locator('#detail-score').inner_text()
        page.locator('#close-detail').click()
        assert not errors, errors
        mobile=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
        mobile.goto(url,wait_until="networkidle")
        assert mobile.locator('#total').inner_text()=="900"
        assert mobile.evaluate("document.documentElement.scrollWidth === document.documentElement.clientWidth")
        mobile.screenshot(path=str(root/"docs"/"dashboard-mobile.png"))
        browser.close()
        print("Browser verified: desktop + mobile, week switching, Watch filter, explanations, CSV download, manual prediction, no JS errors")
finally:
    server.terminate()
    server.wait(timeout=10)
