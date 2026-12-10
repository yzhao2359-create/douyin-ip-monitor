#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""属地变化通知：邮件 / 企业微信机器人 / Telegram（可任选或同时启用）。"""
from __future__ import annotations

import logging
import smtplib
from email.mime.text import MIMEText
from typing import Any

import requests

log = logging.getLogger("douyin-monitor")


class Notifier:
    def __init__(self, cfg: dict[str, Any] | None) -> None:
        self.cfg = cfg or {}

    def send_change(
        self,
        *,
        name: str,
        old_location: str | None,
        new_location: str | None,
        sec_uid: str,
        checked_at: str,
    ) -> None:
        subject = f"【抖音IP属地变化】{name}"
        text = (
            f"{subject}\n"
            f"账号: {name}\n"
            f"原属地: {old_location or '未知'}\n"
            f"新属地: {new_location or '未知'}\n"
            f"检测时间: {checked_at}\n"
            f"主页: https://www.douyin.com/user/{sec_uid}"
        )
        self._dispatch(subject, text)

    def send_alert(
        self,
        *,
        name: str,
        change_summary: str,
        sec_uid: str,
        checked_at: str,
    ) -> None:
        """非正常状态（属地/粉丝/关注变更）通知。"""
        subject = f"【非正常·变更】{name}"
        text = (
            f"{subject}\n"
            f"账号: {name}\n"
            f"变更内容: {change_summary}\n"
            f"检测时间: {checked_at}\n"
            f"主页: https://www.douyin.com/user/{sec_uid}"
        )
        self._dispatch(subject, text)

    def _dispatch(self, subject: str, text: str) -> None:
        channels = (
            ("bark", self._send_bark),
            ("email", self._send_email),
            ("wework", self._send_wework),
            ("telegram", self._send_telegram),
        )
        for channel, sender in channels:
            cfg = self.cfg.get(channel) or {}
            if not cfg.get("enabled"):
                continue
            try:
                sender(cfg, subject, text)
                log.info("通知已发送: %s", channel)
            except Exception:
                log.exception("通知发送失败: %s", channel)

    @staticmethod
    def _send_bark(cfg: dict[str, Any], subject: str, text: str) -> None:
        """Bark（iOS 推送）：https://api.day.app/<device_key>/<标题>/<内容>"""
        device_key = str(cfg.get("device_key") or "").strip().strip("/")
        if not device_key:
            raise ValueError("未配置 Bark device_key")
        server = str(cfg.get("server") or "https://api.day.app").strip().rstrip("/")
        from urllib.parse import quote

        url = f"{server}/{quote(device_key)}/{quote(subject)}/{quote(text)}"
        params: dict[str, Any] = {}
        if cfg.get("group"):
            params["group"] = cfg["group"]
        if cfg.get("sound"):
            params["sound"] = cfg["sound"]
        resp = requests.get(url, params=params, timeout=15)
        resp.raise_for_status()

    @staticmethod
    def _send_email(cfg: dict[str, Any], subject: str, text: str) -> None:
        msg = MIMEText(text, "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"] = cfg["username"]
        msg["To"] = cfg["to"]
        port = int(cfg.get("port", 465))
        with smtplib.SMTP_SSL(cfg["host"], port, timeout=15) as server:
            server.login(cfg["username"], cfg["password"])
            server.sendmail(cfg["username"], [cfg["to"]], msg.as_string())

    @staticmethod
    def _send_wework(cfg: dict[str, Any], subject: str, text: str) -> None:
        resp = requests.post(
            cfg["webhook_url"],
            json={"msgtype": "text", "text": {"content": text}},
            timeout=15,
        )
        resp.raise_for_status()

    @staticmethod
    def _send_telegram(cfg: dict[str, Any], subject: str, text: str) -> None:
        token = cfg["bot_token"]
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": cfg["chat_id"], "text": text},
            timeout=15,
        )
        resp.raise_for_status()
