#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""网页版入口：FastAPI 提供 API 与静态页面，复用 CLI 的采集核心。"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from monitor import run_once, setup_logging
from notifier import Notifier
from storage import Storage

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
CONFIG_PATH = ROOT / "config.yaml"
LOG_DIR = ROOT / "logs"
SCREENSHOT_DIR = ROOT / "screenshots"

setup_logging()
log = logging.getLogger("douyin-web")


class ConfigStore:
    def load(self) -> dict[str, Any]:
        with CONFIG_PATH.open("r", encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}

    def save(self, cfg: dict[str, Any]) -> None:
        tmp = CONFIG_PATH.with_name("config.yaml.tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            yaml.safe_dump(cfg, fh, allow_unicode=True, sort_keys=False)
        tmp.replace(CONFIG_PATH)


config_store = ConfigStore()
scheduler = BackgroundScheduler(timezone="Asia/Shanghai")


class CheckState:
    def __init__(self) -> None:
        self.running = False
        self.message = ""
        self.error: str | None = None
        self.last_finished: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "message": self.message,
            "error": self.error,
            "last_finished": self.last_finished,
        }


check_state = CheckState()
login_session: dict[str, Any] | None = None
login_task: asyncio.Task | None = None
login_error: str | None = None


def state_path(cfg: dict[str, Any]) -> Path:
    return ROOT / cfg.get("browser_state", "state/browser_state.json")


def storage_for(cfg: dict[str, Any]) -> Storage:
    return Storage(ROOT / cfg.get("db_path", "data/records.db"))


def notifier_for(cfg: dict[str, Any]) -> Notifier:
    return Notifier(cfg.get("notify", {}))


def scheduled_check() -> None:
    cfg = config_store.load()
    try:
        asyncio.run(
            run_once(
                cfg,
                storage_for(cfg),
                notifier_for(cfg),
                state_path(cfg),
                progress=lambda msg: log.info("定时任务: %s", msg),
            )
        )
    except Exception:
        log.exception("定时检查失败")


def reschedule(minutes: int) -> None:
    scheduler.remove_all_jobs()
    scheduler.add_job(
        scheduled_check,
        "interval",
        minutes=max(1, int(minutes)),
        id="douyin_check",
        next_run_time=datetime.now(),
        misfire_grace_time=max(1, int(minutes)) * 60,  # 沙箱短暂休眠恢复后补跑错过的任务
        coalesce=True,                                  # 多个错过的任务合并为一次
        max_instances=1,                                # 避免并发重复检查
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    cfg = config_store.load()
    reschedule(int(cfg.get("check_interval_minutes", 60)))
    scheduler.start()
    yield
    scheduler.shutdown(wait=False)


app = FastAPI(title="抖音 IP 属地监控", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


# ---------- 配置 ----------

@app.get("/api/config")
async def get_config() -> dict[str, Any]:
    return config_store.load()


@app.put("/api/config")
async def update_config(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    cfg = config_store.load()
    keys = (
        "check_interval_minutes", "headless", "page_timeout_ms",
        "delay_between_users_seconds", "browser_state", "db_path", "notify",
    )
    for key in keys:
        if key in payload:
            cfg[key] = payload[key]
    config_store.save(cfg)
    reschedule(int(cfg.get("check_interval_minutes", 60)))
    return cfg


# ---------- 账号 ----------

def account_key(user: dict[str, Any]) -> str:
    return str(user.get("sec_uid") or user.get("url") or "")


@app.get("/api/users")
async def list_users() -> list[dict[str, Any]]:
    cfg = config_store.load()
    storage = storage_for(cfg)
    result: list[dict[str, Any]] = []
    for index, user in enumerate(cfg.get("users", [])):
        last = storage.get_last(account_key(user)) if account_key(user) else None
        result.append({
            "index": index,
            "name": user.get("name") or "未命名用户",
            "sec_uid": user.get("sec_uid", ""),
            "url": user.get("url", ""),
            "location": last["location"] if last else None,
            "followers": last["followers"] if last else None,
            "followings": last["followings"] if last else None,
            "likes": last["likes"] if last else None,
            "last_check": last["checked_at"] if last else None,
            "last_error": last["error"] if last else None,
        })
    return result


@app.post("/api/users")
async def add_user(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    sec_uid = str(payload.get("sec_uid") or "").strip()
    url = str(payload.get("url") or "").strip()
    if not name or (not sec_uid and not url):
        raise HTTPException(400, "请填写备注名，以及 sec_uid 或主页 URL")
    cfg = config_store.load()
    cfg.setdefault("users", []).append({"name": name, "sec_uid": sec_uid, "url": url})
    config_store.save(cfg)
    return {"ok": True}


@app.put("/api/users/{index}")
async def update_user(index: int, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    cfg = config_store.load()
    users = cfg.get("users", [])
    if index < 0 or index >= len(users):
        raise HTTPException(404, "账号不存在")
    users[index].update({
        "name": str(payload.get("name") or users[index].get("name") or ""),
        "sec_uid": str(payload.get("sec_uid") or ""),
        "url": str(payload.get("url") or ""),
    })
    config_store.save(cfg)
    return {"ok": True}


@app.delete("/api/users/{index}")
async def delete_user(index: int) -> dict[str, Any]:
    cfg = config_store.load()
    users = cfg.get("users", [])
    if index < 0 or index >= len(users):
        raise HTTPException(404, "账号不存在")
    users.pop(index)
    config_store.save(cfg)
    return {"ok": True}


# ---------- 历史 ----------

@app.get("/api/history")
async def history(sec_uid: str, limit: int = 50) -> list[dict[str, Any]]:
    return storage_for(config_store.load()).recent(sec_uid, limit)


@app.get("/api/changes")
async def changes(sec_uid: str, limit: int = 30) -> list[dict[str, Any]]:
    return storage_for(config_store.load()).changes(sec_uid, limit)


@app.get("/api/stats")
async def stats() -> dict[str, Any]:
    cfg = config_store.load()
    storage = storage_for(cfg)
    db_path = ROOT / cfg.get("db_path", "data/records.db")
    checks = 0
    if db_path.exists():
        with sqlite3.connect(db_path) as conn:
            checks = int(conn.execute("SELECT COUNT(*) FROM records").fetchone()[0])
    users = cfg.get("users", [])
    change_count = sum(
        len(storage.changes(account_key(user), limit=1000)) for user in users
    )
    return {
        "users": len(users),
        "checks": checks,
        "changes": change_count,
        "login": state_path(cfg).exists(),
        "scheduler": scheduler.state,
        "interval": int(cfg.get("check_interval_minutes", 60)),
    }


@app.get("/api/screenshot/{filename}")
async def get_screenshot(filename: str) -> FileResponse:
    """返回非正常时保存的主页截图。"""
    name = Path(filename).name
    if name != filename or not name.endswith(".png"):
        raise HTTPException(400, "无效的截图文件名")
    path = SCREENSHOT_DIR / name
    if not path.exists():
        raise HTTPException(404, "截图不存在")
    return FileResponse(path, media_type="image/png")


@app.post("/api/backfill-status")
async def backfill_status() -> dict[str, Any]:
    """手动触发历史状态回填：按新规则重算旧记录的正常/非正常。"""
    count = storage_for(config_store.load()).backfill_status()
    return {"ok": True, "updated": count}


@app.get("/api/logs")
async def logs(limit: int = 120) -> list[str]:
    path = LOG_DIR / "monitor.log"
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return lines[-limit:]


# ---------- 登录态 ----------

LOGIN_COOKIE_NAMES = {"sessionid", "sessionid_ss", "sid_tt", "uid_tt"}


async def login_worker() -> None:
    """云端无图形界面：用无头浏览器打开登录页，把二维码截图发给前端，轮询 Cookie 自动保存。"""
    global login_session, login_error
    playwright = None
    browser = None
    try:
        from playwright.async_api import async_playwright

        playwright = await async_playwright().start()
        browser = await playwright.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage"],
        )
        context = await browser.new_context(
            locale="zh-CN",
            viewport={"width": 1200, "height": 900},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        )
        page = await context.new_page()
        await page.goto("https://www.douyin.com/", wait_until="domcontentloaded")
        await page.wait_for_timeout(1500)

        # 尝试打开登录弹窗，让二维码出现
        for selector in ("text=登录", "button:has-text('登录')", "[class*='login-btn']"):
            try:
                await page.locator(selector).first.click(timeout=3000)
                break
            except Exception:
                continue
        await page.wait_for_timeout(2000)

        qr_bytes = await page.screenshot()
        qr_data = "data:image/png;base64," + base64.b64encode(qr_bytes).decode()
        login_session = {
            "playwright": playwright,
            "browser": browser,
            "context": context,
            "page": page,
            "status": "waiting",
            "qr": qr_data,
        }

        # 最多等待 6 分钟，用户在手机端扫码登录
        for _ in range(180):
            await asyncio.sleep(2)
            if not login_session or login_session.get("status") in ("cancelled", "confirmed"):
                break
            cookies = await context.cookies()
            if any(c.get("name") in LOGIN_COOKIE_NAMES for c in cookies):
                target = state_path(config_store.load())
                target.parent.mkdir(parents=True, exist_ok=True)
                await context.storage_state(path=str(target))
                if login_session:
                    login_session["status"] = "saved"
                log.info("扫码登录态已保存: %s", target)
                await asyncio.sleep(1)
                break

        # 兼容前端手动点击「保存登录态」
        if login_session and login_session.get("status") == "confirmed":
            target = state_path(config_store.load())
            target.parent.mkdir(parents=True, exist_ok=True)
            await context.storage_state(path=str(target))
            login_session["status"] = "saved"
    except Exception as exc:
        login_error = str(exc)
        log.exception("登录流程失败")
    finally:
        if browser:
            await browser.close()
        if playwright:
            await playwright.stop()
        login_session = None


@app.post("/api/login/start")
async def login_start() -> dict[str, Any]:
    global login_task, login_error
    if login_task and not login_task.done():
        return {"ok": True, "message": "登录窗口已打开"}
    login_error = None
    login_task = asyncio.create_task(login_worker())
    return {"ok": True, "message": "正在打开登录窗口"}


@app.post("/api/login/confirm")
async def login_confirm() -> dict[str, Any]:
    if not login_session:
        raise HTTPException(400, "没有进行中的登录会话")
    login_session["status"] = "confirmed"
    return {"ok": True}


@app.get("/api/login/status")
async def login_status() -> dict[str, Any]:
    return {
        "saved": state_path(config_store.load()).exists(),
        "active": bool(login_session),
        "status": login_session.get("status") if login_session else None,
        "qr": login_session.get("qr") if login_session else None,
        "error": login_error,
    }


@app.post("/api/login/paste-cookie")
async def paste_cookie(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """直接粘贴浏览器里的 Cookie 字符串，无需本地安装任何环境。"""
    raw = str(payload.get("cookie") or "").strip()
    if not raw:
        raise HTTPException(400, "Cookie 不能为空")
    cookies: list[dict[str, Any]] = []
    for part in raw.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, _, value = part.partition("=")
        name = name.strip()
        if name:
            cookies.append({
                "name": name,
                "value": value.strip(),
                "domain": ".douyin.com",
                "path": "/",
            })
    if not cookies:
        raise HTTPException(400, "未能从输入中解析出 Cookie，请确认复制了完整的一行")
    state = {"cookies": cookies, "origins": []}
    target = state_path(config_store.load())
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False)
    log.info("已通过粘贴 Cookie 保存登录态，共 %d 项", len(cookies))
    return {"ok": True, "count": len(cookies)}


@app.post("/api/login/upload-state")
async def upload_state(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """上传本地导出的 Playwright storage_state，适配云端触发滑块验证的场景。"""
    state = payload.get("state")
    if not isinstance(state, dict) or not isinstance(state.get("cookies"), list):
        raise HTTPException(400, "登录态文件格式不正确，应包含 cookies 数组")
    target = state_path(config_store.load())
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False)
    tmp.replace(target)
    log.info("已通过上传方式保存登录态: %s", target)
    return {"ok": True}


# ---------- 手动检查 ----------

async def check_worker(sec_uids: set[str] | None) -> None:
    check_state.running = True
    check_state.error = None
    check_state.message = "准备中…"
    try:
        cfg = config_store.load()
        await run_once(
            cfg,
            storage_for(cfg),
            notifier_for(cfg),
            state_path(cfg),
            only_sec_uids=sec_uids,
            progress=lambda msg: setattr(check_state, "message", msg),
        )
        check_state.message = "检查完成"
        check_state.last_finished = datetime.now().isoformat(timespec="seconds")
    except Exception as exc:
        check_state.error = str(exc)
        check_state.message = "检查失败"
        log.exception("手动检查失败")
    finally:
        check_state.running = False


@app.post("/api/check")
async def check_now(payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
    if check_state.running:
        return {"ok": False, "message": "已有检查任务正在运行"}
    sec_uids: set[str] | None = None
    if payload and payload.get("sec_uid"):
        sec_uids = {str(payload["sec_uid"])}
    asyncio.create_task(check_worker(sec_uids))
    return {"ok": True, "message": "检查已开始"}


@app.get("/api/check/status")
async def check_status() -> dict[str, Any]:
    return check_state.as_dict()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
