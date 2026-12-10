#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GitHub Actions 单次运行入口。

从 GitHub Secrets 读取精简登录态和 Bark 设备 Key，写入运行时文件，然后执行一轮检查。
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from monitor import ROOT, load_config, run_once, setup_logging
from notifier import Notifier
from storage import Storage


def deep_update(base: dict[str, Any], updates: dict[str, Any]) -> dict[str, Any]:
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_update(base[key], value)
        else:
            base[key] = value
    return base


def apply_env(cfg: dict[str, Any]) -> tuple[dict[str, Any], Path]:
    raw_config = os.environ.get("DOUYIN_CONFIG_JSON", "").strip()
    if raw_config:
        override = json.loads(raw_config)
        if not isinstance(override, dict):
            raise ValueError("DOUYIN_CONFIG_JSON 必须是 JSON 对象")
        cfg = deep_update(cfg, override)

    raw_users = os.environ.get("DOUYIN_USERS_JSON", "").strip()
    if raw_users:
        users = json.loads(raw_users)
        if not isinstance(users, list) or not users:
            raise ValueError("DOUYIN_USERS_JSON 必须是非空 JSON 数组")
        cfg["users"] = users

    state_raw = os.environ.get("DOUYIN_STORAGE_STATE", "").strip()
    if not state_raw:
        raise RuntimeError("缺少 GitHub Secret: DOUYIN_STORAGE_STATE")
    state = json.loads(state_raw)
    if not isinstance(state, dict) or not state.get("cookies"):
        raise ValueError("DOUYIN_STORAGE_STATE 不是有效的 Playwright storage_state JSON")

    state_path = ROOT / cfg.get("browser_state", "state/browser_state.json")
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(state, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    bark_key = os.environ.get("BARK_DEVICE_KEY", "").strip()
    if bark_key and bark_key != "REPLACE_ME":
        notify = cfg.setdefault("notify", {})
        bark = notify.setdefault("bark", {})
        bark["enabled"] = True
        bark["device_key"] = bark_key
        bark["server"] = os.environ.get("BARK_SERVER", bark.get("server") or "https://api.day.app")
        if os.environ.get("BARK_GROUP"):
            bark["group"] = os.environ["BARK_GROUP"]
        if os.environ.get("BARK_SOUND"):
            bark["sound"] = os.environ["BARK_SOUND"]

    if os.environ.get("DOUYIN_SCREENSHOT_ON_CHANGE"):
        cfg["screenshot_on_change"] = os.environ["DOUYIN_SCREENSHOT_ON_CHANGE"].lower() in {
            "1", "true", "yes", "on"
        }

    return cfg, state_path


def main() -> None:
    setup_logging()
    cfg, state_path = apply_env(load_config(ROOT / "config.yaml"))
    storage = Storage(ROOT / cfg.get("db_path", "data/records.db"))
    notifier = Notifier(cfg.get("notify", {}))
    asyncio.run(run_once(cfg, storage, notifier, state_path))


if __name__ == "__main__":
    main()
