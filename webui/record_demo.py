"""录制 WebUI 用“俞凯”做调研的全流程视频（Playwright + Edge）。

操作间隔 >= 1.2 秒；页面注入可见鼠标指针与点击波纹，便于观看。
输出：webui_录制/webui_俞凯_全流程.webm（随后转 mp4）
"""
import os
import shutil
import time

from playwright.sync_api import sync_playwright

BASE = r"C:\Users\24179\Desktop\自然语言处理\大作业\02_著名学者引用智能体\webui"
OUTDIR = os.path.join(BASE, "_video")
os.makedirs(OUTDIR, exist_ok=True)
for f in os.listdir(OUTDIR):
    p = os.path.join(OUTDIR, f)
    if os.path.isdir(p):
        shutil.rmtree(p, ignore_errors=True)
    else:
        os.remove(p)

URL = "http://127.0.0.1:8765/"

GEO = """() => {
  const r = document.querySelector('#runPanel').getBoundingClientRect();
  const l = document.querySelector('#log').getBoundingClientRect();
  return {sy: Math.round(window.scrollY), rtop: Math.round(r.top), rbot: Math.round(r.bottom),
          ltop: Math.round(l.top), lbot: Math.round(l.bottom), vh: window.innerHeight};
}"""

CURSOR_JS = r"""
(() => {
  const box = document.createElement('div');
  box.id = '__demo_cursor__';
  box.style.cssText = 'position:fixed;z-index:2147483647;pointer-events:none;width:18px;height:22px;left:0;top:0;';
  box.innerHTML = '<svg width="18" height="22" viewBox="0 0 18 22"><path d="M1 1 L1 17 L5.2 13.2 L8.2 19.8 L10.8 18.7 L7.8 12.2 L13.5 12.2 Z" fill="#ffffff" stroke="#000000" stroke-width="1.4"/></svg>';
  document.documentElement.appendChild(box);
  document.addEventListener('mousemove', e => {
    box.style.left = (e.clientX + 2) + 'px';
    box.style.top = (e.clientY + 2) + 'px';
  }, true);
  document.addEventListener('mousedown', e => {
    const r = document.createElement('div');
    r.style.cssText = `position:fixed;left:${e.clientX - 8}px;top:${e.clientY - 8}px;width:16px;height:16px;border:2px solid #b3261e;border-radius:50%;z-index:2147483646;pointer-events:none;opacity:.8;transition:all .45s ease-out;`;
    document.documentElement.appendChild(r);
    requestAnimationFrame(() => { r.style.width = '60px'; r.style.height = '60px'; r.style.left = (e.clientX - 30) + 'px'; r.style.top = (e.clientY - 30) + 'px'; r.style.opacity = '0'; });
    setTimeout(() => r.remove(), 600);
  }, true);
})();
"""


def step(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True, args=["--force-device-scale-factor=1"])
    ctx = browser.new_context(
        viewport={"width": 1440, "height": 900},
        record_video_dir=OUTDIR,
        record_video_size={"width": 1440, "height": 900},
    )
    ctx.add_init_script(CURSOR_JS)
    page = ctx.new_page()
    page.goto(URL, wait_until="networkidle")
    page.wait_for_timeout(2000)
    step("页面已打开")

    # 操作 1：点击输入框并输入“俞凯”
    page.wait_for_timeout(1200)
    page.click("#q")
    page.keyboard.type("俞凯", delay=220)
    step("已输入 俞凯")
    page.wait_for_timeout(1500)

    # 操作 2：点击解析
    page.click("#go")
    page.wait_for_timeout(2500)
    n = page.locator("#cands .card").count()
    step(f"解析完成，候选卡片 {n} 个")

    # 操作 3：选择目标并查看参数
    page.locator('#cands button[data-act="choose"]').first.click()
    page.wait_for_timeout(1800)
    page.mouse.wheel(0, 400)
    page.wait_for_timeout(1500)
    page.mouse.wheel(0, 400)
    step("已展开参数配置")

    # 操作 4：增量重建（真实跑 step7–step11，约 5 分钟）
    page.locator("#confirm button", has_text="增量重建").click()
    step("点击增量重建，等待运行完成 ...")
    # 点击开始后 2 秒，模拟滚轮上滑，把右侧黑色输出框完整展示出来
    page.wait_for_timeout(2000)
    g = page.evaluate(GEO)
    if abs(g["rtop"] - 16) > 12:
        page.mouse.wheel(0, g["rtop"] - 16)
        page.wait_for_timeout(1500)
    step("已滚轮上滑展示黑色输出框: " + str(page.evaluate(GEO)))
    page.wait_for_function(
        "document.querySelector('#runState').textContent.includes('已完成')",
        timeout=900000,
    )
    page.wait_for_timeout(500)
    step("运行完成：" + page.locator("#runState").inner_text())
    page.wait_for_timeout(2500)

    # 操作 5：滚动到结果区
    page.locator("#resultPanel").scroll_into_view_if_needed()
    page.wait_for_timeout(1500)

    # 操作 6：查看证据表
    page.locator('button[data-tab="evidence"]').click()
    page.wait_for_timeout(2500)
    page.mouse.wheel(0, 500)
    page.wait_for_timeout(1800)

    # 操作 7：查看覆盖统计
    page.locator('button[data-tab="coverage"]').click()
    page.wait_for_timeout(2500)
    page.mouse.wheel(0, 400)
    page.wait_for_timeout(1500)

    # 操作 8：回到调研报告
    page.locator('button[data-tab="report"]').click()
    page.wait_for_timeout(3000)
    page.mouse.wheel(0, 900)
    page.wait_for_timeout(2500)
    step("已查看报告/证据表/覆盖统计")

    page.wait_for_timeout(1500)
    video = page.video
    ctx.close()
    browser.close()
    path = video.path()
    step(f"视频（webm）: {path}")
    # 复制到固定路径
    import shutil

    dst = os.path.join(OUTDIR, "webm", "webui_俞凯_全流程.webm")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(path, dst)
    print("FINAL_WEBM=" + dst, flush=True)
