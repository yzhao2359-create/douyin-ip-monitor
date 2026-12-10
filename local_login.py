#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地登录助手：打开浏览器让你登录抖音，登录后自动把登录态上传到线上。"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
STATE_PATH = ROOT / "state" / "browser_state.json"
COOKIE_STATE_PATH = ROOT / "state" / "browser_state_cookie_only.json"
ONLINE_BASE = "https://douyin-ip-monitor.app.workbuddy.host"
SHARECODE = "CR7NN24PIB"


async def do_login() -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        # 优先使用系统已装的 Edge / Chrome，无需下载 Playwright 浏览器内核
        browser = None
        for channel in ("msedge", "chrome"):
            try:
                browser = await playwright.chromium.launch(channel=channel, headless=False)
                print(f"使用系统浏览器: {channel}")
                break
            except Exception:
                continue
        if browser is None:
            print("未找到系统浏览器，使用 Playwright 内置 Chromium")
            browser = await playwright.chromium.launch(headless=False)
        context = await browser.new_context(locale="zh-CN", viewport={"width": 1440, "height": 900})
        page = await context.new_page()
        await page.goto("https://www.douyin.com/", wait_until="domcontentloaded")
        print("\n请在浏览器中登录抖音（扫码或滑块都可以自己完成）。")
        print("登录成功后，回到这个黑窗口按 Enter 继续...\n")
        await asyncio.get_event_loop().run_in_executor(None, input)
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        await context.storage_state(path=str(STATE_PATH))
        await browser.close()
    print(f"登录态已保存到本地: {STATE_PATH}")
    export_cookie_state()


def export_cookie_state() -> None:
    """导出精简登录态给 GitHub Actions 使用。

    GitHub Secret 单条上限约 64KB，完整 storage_state 的 localStorage 很容易超限；
    GitHub Actions 只需要 cookies 即可恢复登录态，因此这里只保留 cookies。
    """
    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    slim = {"cookies": state.get("cookies", []), "origins": []}
    text = json.dumps(slim, ensure_ascii=False, separators=(",", ":"))
    COOKIE_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    COOKIE_STATE_PATH.write_text(text, encoding="utf-8")
    size = len(text.encode("utf-8"))
    print(f"GitHub Actions 精简登录态已生成: {COOKIE_STATE_PATH} ({size} bytes)")
    if size > 60000:
        print("警告：文件接近 GitHub Secret 64KB 上限；建议重新登录以生成更精简的 Cookie。")
    print("部署到 GitHub Actions 时，把上面这个文件的全部内容复制为 Secret: DOUYIN_STORAGE_STATE")


def upload() -> None:
    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    url = f"{ONLINE_BASE}/api/login/upload-state?sharecode={SHARECODE}"
    resp = requests.post(url, json={"state": state}, timeout=30)
    resp.raise_for_status()
    print("登录态已自动上传到线上！现在用手机打开同一个链接就能查看了。")


if __name__ == "__main__":
    asyncio.run(do_login())
    upload()
    input("\n按 Enter 关闭窗口...")
