#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抖音用户 IP 属地定时监控程序

合规边界：
  仅读取抖音网页端公开展示的「IP 属地」（境内到省级、境外到国家/地区），
  不获取精确 IP、不破解接口签名、不绕过隐私设置或风控策略。
  请遵守平台用户协议与所在地法律，仅用于你有权关注的账号，并控制访问频率。
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

import yaml
from apscheduler.schedulers.background import BackgroundScheduler
from playwright.async_api import Page, async_playwright

from notifier import Notifier
from storage import Storage

ROOT = Path(__file__).resolve().parent
DEFAULT_CONFIG = ROOT / "config.yaml"
LOG_DIR = ROOT / "logs"
SCREENSHOT_DIR = ROOT / "screenshots"

log = logging.getLogger("douyin-monitor")

IP_TEXT_RE = re.compile(r"IP属地\s*[:：]?\s*([^\n，,。；;|｜\s]{1,12})", re.I)
ALT_TEXT_RE = re.compile(r"属地\s*[:：]\s*([^\n，,。；;|｜\s]{1,12})")
IP_KEY_HINTS = ("ip_location", "ip_location_name", "ip_loc", "ipregion", "ip_region", "ip_area")

# 主页公开展示的计数：粉丝 / 关注 / 获赞
COUNT_FIELD_MAP = {
    "followers": ("粉丝", "fans", "follower_count", "followers_count"),
    "followings": ("关注", "following_count", "followings_count", "follow_count"),
    "likes": ("获赞", "点赞", "total_favorited", "favorited_count", "like_count"),
}
# JSON 字段名 -> 目标字段（数值型）
JSON_COUNT_KEYS = {
    "follower_count": "followers",
    "followers_count": "followers",
    "fans_count": "followers",
    "following_count": "followings",
    "followings_count": "followings",
    "follow_count": "followings",
    "total_favorited": "likes",
    "favorited_count": "likes",
    "like_count": "likes",
}


def parse_count(text: str) -> int | None:
    """把 '12.3万' / '1,234' / '2.1亿' 这类公开计数转成整数。"""
    if text is None:
        return None
    s = str(text).strip().replace(",", "").replace(" ", "")
    if not s:
        return None
    match = re.search(r"(\d+(?:\.\d+)?)\s*([万亿wWkK]?)", s)
    if not match:
        return None
    try:
        value = float(match.group(1))
    except ValueError:
        return None
    unit = match.group(2).lower()
    if unit in ("万", "w"):
        value *= 10000
    elif unit == "亿":
        value *= 100000000
    elif unit == "k":
        value *= 1000
    return int(value)


NUM_PATTERN = r"(\d+(?:\.\d+)?\s*[万亿wWkK]?)"


def extract_counts_from_text(text: str) -> dict[str, int]:
    """从主页公开文本提取三个计数。

    页面上推荐用户也带「关注/粉丝」数字，直接取第一个匹配会抓错。
    主页资料区的三个数字通常连续出现（关注 N 粉丝 N 获赞 N，顺序可能不同），
    因此优先整体匹配这个三元组，锁定同一区域的三个数；匹配不到再退回逐个提取。
    """
    labels = {"关注": "followings", "粉丝": "followers", "获赞": "likes", "点赞": "likes"}
    pat = r"(关注|粉丝|获赞|点赞)\s*[:：]?\s*" + NUM_PATTERN

    # 1) 优先找连续三元组：三个标签在一段短文本内依次出现，属于同一资料区
    matches = list(re.finditer(pat, text))
    for i in range(len(matches) - 2):
        trio = matches[i:i + 3]
        # 三个标签必须互不相同（关注/粉丝/获赞各一），且彼此紧邻
        keys = [labels.get(m.group(1)) for m in trio]
        if None in keys or len(set(keys)) < 3:
            continue
        span = trio[2].end() - trio[0].start()
        if span > 80:  # 间隔太大说明不是同一资料区
            continue
        result: dict[str, int] = {}
        for m in trio:
            value = parse_count(m.group(2))
            if value is None:
                result = {}
                break
            result[labels[m.group(1)]] = value
        if result:
            return result

    # 2) 兜底：逐个取，但排除明显属于推荐区的情况（取最后一个匹配，资料区通常在后面）
    result = {}
    for label in ("获赞", "点赞", "粉丝", "关注"):
        found = list(re.finditer(re.escape(label) + r"\s*[:：]?\s*" + NUM_PATTERN, text))
        if found:
            value = parse_count(found[-1].group(1))
            if value is not None:
                result[labels[label]] = value
    return result


def setup_logging() -> None:
    LOG_DIR.mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(LOG_DIR / "monitor.log", encoding="utf-8"),
        ],
    )


def load_config(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh) or {}
    if not cfg.get("users"):
        raise ValueError("config.yaml 中未配置 users")
    return cfg


def clean_location(text: str) -> str | None:
    s = re.sub(r"\s+", "", text or "")
    s = re.sub(r"^(IP属地|属地)[:：]?", "", s, flags=re.I)
    s = s.strip("·:：-—")
    return s or None


def extract_scalar(value: Any) -> str | None:
    if isinstance(value, str):
        s = value.strip()
        if 0 < len(s) <= 24 and not s.isdigit():
            return s
    elif isinstance(value, dict):
        for key in ("name", "province", "region", "city", "value", "desc"):
            if key in value:
                return extract_scalar(value[key])
    return None


def walk_ip_values(obj: Any, path: str = "") -> Iterable[tuple[str, str]]:
    """在浏览器已收到的公开响应中递归查找 ip_location 类字段。"""
    if isinstance(obj, dict):
        for key, value in obj.items():
            norm = str(key).lower().replace("-", "_")
            child = f"{path}.{key}" if path else str(key)
            if any(hint in norm for hint in IP_KEY_HINTS) or (norm.startswith("ip") and "loc" in norm):
                val = extract_scalar(value)
                if val:
                    yield child, val
            else:
                yield from walk_ip_values(value, child)
    elif isinstance(obj, list):
        for idx, value in enumerate(obj[:100]):
            yield from walk_ip_values(value, f"{path}[{idx}]")


def walk_count_values(obj: Any) -> dict[str, int]:
    """在公开 JSON 响应里递归查找粉丝/关注/获赞计数（只取数值）。"""
    found: dict[str, int] = {}

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            if isinstance(node, list):
                for item in node[:100]:
                    walk(item)
            return
        for key, value in node.items():
            norm = str(key).lower().replace("-", "_")
            target = JSON_COUNT_KEYS.get(norm)
            if target and target not in found:
                if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
                    found[target] = int(value)
                elif isinstance(value, str):
                    parsed = parse_count(value)
                    if parsed is not None:
                        found[target] = parsed
            else:
                walk(value)

    walk(obj)
    return found


def install_response_hook(
    page: Page,
    candidates: list[tuple[str, str]],
    count_candidates: dict[str, int],
) -> None:
    """只监听页面正常发出的响应，不做任何请求伪造或签名计算。"""

    def handle(resp: Any) -> None:
        try:
            ctype = (resp.headers or {}).get("content-type", "")
            if "json" not in ctype.lower():
                return
            data = resp.json()
        except Exception:
            return
        for path, val in walk_ip_values(data):
            if (path, val) not in candidates:
                candidates.append((path, val))
        for field, value in walk_count_values(data).items():
            count_candidates.setdefault(field, value)

    page.on("response", handle)


async def extract_from_dom(page: Page) -> tuple[str | None, dict[str, int]]:
    """返回 (属地, 公开计数)。"""
    try:
        text = await page.locator("body").inner_text(timeout=15000)
    except Exception:
        return None, {}
    location = None
    for regex in (IP_TEXT_RE, ALT_TEXT_RE):
        match = regex.search(text)
        if match:
            loc = clean_location(match.group(1))
            if loc:
                location = loc
                break
    return location, extract_counts_from_text(text)


def validate_url(url: str) -> None:
    host = (urlparse(url).hostname or "").lower()
    if host != "douyin.com" and not host.endswith(".douyin.com"):
        raise ValueError(f"出于安全考虑只允许 douyin.com 域名，收到: {host or url}")


async def dismiss_save_login_dialog(page: Page) -> None:
    """关闭抖音的「是否保存登录信息？」弹窗。

    只点「取消」，不点「保存」，避免改变登录态；弹窗不存在时静默跳过。
    """
    try:
        body_text = await page.locator("body").inner_text(timeout=3000)
    except Exception:
        return
    if "是否保存登录信息" not in body_text:
        return
    clicked = False
    for selector in ('button:has-text("取消")', 'text=取消'):
        try:
            locator = page.locator(selector).first
            await locator.wait_for(state="visible", timeout=1500)
            await locator.click(timeout=2000)
            clicked = True
            break
        except Exception:
            continue
    if not clicked:
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass
    try:
        await page.wait_for_function(
            "() => !(document.body && document.body.innerText.includes('是否保存登录信息'))",
            timeout=4000,
        )
    except Exception:
        pass
    await page.wait_for_timeout(500)


async def wait_for_profile_ready(page: Page, timeout_ms: int = 20000) -> bool:
    """等主页资料区真正出现，避免把空白首页或加载中的页面截下来。"""
    try:
        await page.wait_for_function(
            "() => { const t = document.body ? document.body.innerText : ''; "
            "return t.includes('粉丝') && t.includes('获赞'); }",
            timeout=timeout_ms,
        )
        return True
    except Exception:
        return False


async def check_one(
    context: Any,
    user: dict[str, Any],
    cfg: dict[str, Any],
    last: dict[str, Any] | None = None,
) -> dict[str, Any]:
    name = user.get("name") or user.get("sec_uid") or "未命名用户"
    sec_uid = str(user.get("sec_uid") or "")
    url = str(user.get("url") or "")
    if not url and sec_uid:
        url = f"https://www.douyin.com/user/{sec_uid}"
    if not url:
        raise ValueError(f"用户 {name} 缺少 url 或 sec_uid")
    validate_url(url)

    result: dict[str, Any] = {
        "name": name,
        "sec_uid": sec_uid or url,
        "url": url,
        "location": None,
        "followers": None,
        "followings": None,
        "likes": None,
        "api_candidates": [],
        "error": None,
        "screenshot": None,
    }
    page = await context.new_page()
    candidates: list[tuple[str, str]] = []
    count_candidates: dict[str, int] = {}
    install_response_hook(page, candidates, count_candidates)
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=int(cfg.get("page_timeout_ms", 60000)))
        await page.wait_for_timeout(random.randint(1800, 3000))
        await dismiss_save_login_dialog(page)

        profile_timeout = int(cfg.get("profile_wait_timeout_ms", 20000))
        ready = await wait_for_profile_ready(page, profile_timeout)
        if not ready:
            log.warning("用户 %s 主页资料区未就绪，尝试刷新一次", name)
            try:
                await page.reload(
                    wait_until="domcontentloaded",
                    timeout=int(cfg.get("page_timeout_ms", 60000)),
                )
                await page.wait_for_timeout(random.randint(2000, 3500))
                await dismiss_save_login_dialog(page)
                ready = await wait_for_profile_ready(page, profile_timeout)
            except Exception:
                log.exception("用户 %s 刷新等待主页失败", name)

        # 轻度滚动，触发页面懒加载；不模拟高频点击等行为
        for _ in range(2):
            await page.mouse.wheel(0, random.randint(600, 1200))
            await page.wait_for_timeout(random.randint(800, 1600))
        await page.evaluate("window.scrollTo(0, 0)")
        await page.wait_for_timeout(800)
        await dismiss_save_login_dialog(page)

        dom_location, dom_counts = await extract_from_dom(page)
        result["api_candidates"] = [f"{p}={v}" for p, v in candidates[:10]]
        result["location"] = dom_location or (candidates[0][1] if candidates else None)
        for field in ("followers", "followings", "likes"):
            # DOM 三元组锁定同一资料区，最准确；JSON 接口字段兜底
            result[field] = dom_counts.get(field, count_candidates.get(field))
        if not result["location"]:
            log.warning("用户 %s 未获取到公开展示的属地（可能未显示或页面结构变化）", name)

        # 非正常时截图留证（先关弹窗、回到页首，确认资料区可见再截）
        if cfg.get("screenshot_on_change", True):
            status, _ = evaluate_status(last, result)
            if status == "abnormal":
                SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                safe = re.sub(r"[^A-Za-z0-9_-]", "", str(result["sec_uid"]))[-24:] or "user"
                filename = f"{safe}_{stamp}.png"
                try:
                    await page.evaluate("window.scrollTo(0, 0)")
                    await page.wait_for_timeout(500)
                    await dismiss_save_login_dialog(page)
                    if not await wait_for_profile_ready(page, 5000):
                        log.warning("用户 %s 截图前页面未就绪，跳过空白截图", name)
                    else:
                        await page.screenshot(path=str(SCREENSHOT_DIR / filename), full_page=True)
                        result["screenshot"] = filename
                        log.info("用户 %s 非正常，已截图: %s", name, filename)
                except Exception:
                    log.exception("用户 %s 截图失败", name)
    except Exception as exc:
        result["error"] = str(exc)
        log.exception("检查用户 %s 失败", name)
    finally:
        await page.close()
    return result


def evaluate_status(last: dict[str, Any] | None, res: dict[str, Any]) -> tuple[str, str | None]:
    """与上一条记录对比，返回 (状态, 变更摘要)。

    只看属地、粉丝、关注三项；获赞照常记录但不触发状态变化。
    有变化 -> 非正常(abnormal)并记录 from→to；无变化 -> 正常(normal)。
    """
    if not last:
        return "normal", None
    changes: list[str] = []
    before_loc = last.get("location")
    current_loc = res.get("location")
    if before_loc and current_loc and before_loc != current_loc:
        changes.append(f"属地 {before_loc}→{current_loc}")
    for field, label in (("followers", "粉丝"), ("followings", "关注")):
        before = last.get(field)
        current = res.get(field)
        if before is not None and current is not None and before != current:
            changes.append(f"{label} {before}→{current}")
    if changes:
        return "abnormal", "；".join(changes)
    return "normal", None


async def run_once(
    cfg: dict[str, Any],
    storage: Storage,
    notifier: Notifier,
    state_path: Path,
    *,
    only_sec_uids: set[str] | None = None,
    progress: Any = None,
) -> None:
    """执行一轮检查。only_sec_uids 为 None 时检查全部账号；progress 用于上报进度。"""
    if not state_path.exists():
        raise FileNotFoundError(f"未找到登录态文件 {state_path}，请先执行: python monitor.py --login")

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=bool(cfg.get("headless", True)))
        context = await browser.new_context(
            storage_state=str(state_path),
            user_agent=cfg.get("user_agent")
            or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            locale="zh-CN",
            viewport={"width": 1440, "height": 900},
        )
        users = list(cfg["users"])
        if only_sec_uids is not None:
            users = [
                u for u in users
                if str(u.get("sec_uid") or u.get("url") or "") in only_sec_uids
            ]
        total = len(users)

        try:
            for index, user in enumerate(users, start=1):
                if progress:
                    progress(f"正在检查 {index}/{total}：{user.get('name') or '未命名用户'}")
                delay = cfg.get("delay_between_users_seconds", [5, 12])
                if isinstance(delay, (int, float)):
                    delay = [float(delay), float(delay)]
                await asyncio.sleep(random.uniform(float(delay[0]), float(delay[1])))

                last = storage.get_last(str(user.get("sec_uid") or user.get("url") or ""))
                res = await check_one(context, user, cfg, last)
                sec_uid = str(res["sec_uid"])
                location = res["location"]
                checked_at = datetime.now().isoformat(timespec="seconds")

                # 每次抓取都写一条记录，并标记正常/非正常
                if res["error"]:
                    status, summary = "error", None
                else:
                    status, summary = evaluate_status(last, res)

                storage.insert(
                    name=res["name"],
                    sec_uid=sec_uid,
                    url=res["url"],
                    location=location,
                    followers=res["followers"],
                    followings=res["followings"],
                    likes=res["likes"],
                    status=status,
                    change_summary=summary,
                    screenshot=res.get("screenshot"),
                    api_candidates="; ".join(res["api_candidates"]),
                    error=res["error"],
                    checked_at=checked_at,
                )

                if res["error"]:
                    log.warning("用户 %s 本轮异常: %s", res["name"], res["error"])
                elif status == "abnormal":
                    log.info("用户 %s 非正常（变更）: %s", res["name"], summary)
                    notifier.send_alert(
                        name=res["name"],
                        change_summary=summary or "",
                        sec_uid=sec_uid,
                        checked_at=checked_at,
                    )
                else:
                    log.info("用户 %s 本轮正常 (%s)", res["name"], location or "无属地")
            if progress:
                progress("本轮检查完成")
        finally:
            await browser.close()


async def login_flow(state_path: Path) -> None:
    """交互式保存登录态；仅需执行一次，之后定时程序无需人工介入。"""
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=False)
        context = await browser.new_context(locale="zh-CN", viewport={"width": 1440, "height": 900})
        page = await context.new_page()
        await page.goto("https://www.douyin.com/", wait_until="domcontentloaded")
        print("请在打开的浏览器中完成抖音登录，然后回到终端按 Enter 保存登录态...")
        await asyncio.get_event_loop().run_in_executor(None, input)
        state_path.parent.mkdir(parents=True, exist_ok=True)
        await context.storage_state(path=str(state_path))
        print(f"登录态已保存至: {state_path}")
        await browser.close()


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="抖音用户 IP 属地定时监控（仅采集公开展示信息）")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="配置文件路径")
    parser.add_argument("--login", action="store_true", help="交互式登录并保存浏览器登录态")
    parser.add_argument("--once", action="store_true", help="只检查一次后退出（便于测试或配合外部定时任务）")
    args = parser.parse_args()

    if args.login:
        asyncio.run(login_flow(ROOT / "state" / "browser_state.json"))
        return

    cfg = load_config(Path(args.config))
    state_path = ROOT / cfg.get("browser_state", "state/browser_state.json")
    storage = Storage(ROOT / cfg.get("db_path", "data/records.db"))
    notifier = Notifier(cfg.get("notify", {}))

    if args.once:
        asyncio.run(run_once(cfg, storage, notifier, state_path))
        return

    interval = max(1, int(cfg.get("check_interval_minutes", 60)))
    scheduler = BackgroundScheduler(timezone="Asia/Shanghai")

    def job() -> None:
        try:
            asyncio.run(run_once(cfg, storage, notifier, state_path))
        except Exception:
            log.exception("本轮监控执行失败")

    scheduler.add_job(job, "interval", minutes=interval, id="douyin_check", next_run_time=datetime.now())
    scheduler.start()
    log.info("监控已启动：每 %d 分钟检查一次，按 Ctrl+C 停止", interval)
    try:
        while True:
            time.sleep(60)
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown(wait=False)
        log.info("监控已停止")


if __name__ == "__main__":
    main()
