#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抖音公开信息监控 · 国内镜像服务

做两件事：
1. 把 GitHub runtime 分支上的 data.json / screenshots 代理到本域名下，浏览器只需要访问
   这一个域名，不用直连 GitHub（国内直连会卡住或被拦）。
2. 在本地磁盘做缓存：上游拉取失败时继续用上一次成功的数据，页面不会白屏。

只依赖标准库，部署时无需安装任何依赖。
"""
from __future__ import annotations

import gzip
import json
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / "cache"
SHOT_DIR = CACHE_DIR / "screenshots"
DATA_FILE = CACHE_DIR / "data.json"
META_FILE = CACHE_DIR / "meta.json"

REPO = "yzhao2359-create/douyin-ip-monitor"
BRANCH = "runtime"

# 上游按顺序尝试，第一个成功的就停。raw 最实时；两个 gh 反代做备份；
# jsdelivr 对分支引用有边缘缓存，放最后，且有新鲜度守卫防止用它覆盖更新的数据。
_DATA_BASES = [
    f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/",
    f"https://ghproxy.net/https://raw.githubusercontent.com/{REPO}/{BRANCH}/",
    f"https://gh-proxy.com/https://raw.githubusercontent.com/{REPO}/{BRANCH}/",
    f"https://yzhao2359-create.github.io/douyin-ip-monitor/",
    f"https://cdn.jsdelivr.net/gh/{REPO}@{BRANCH}/",
]

STALE_SECONDS = 60      # 比这旧就先返回旧数据，同时后台异步刷新
HARD_STALE_SECONDS = 120  # 比这旧就本次请求同步拉取，别让用户看到过期数据
FETCH_TIMEOUT = 12
SHOT_TIMEOUT = 7        # 截图给每个上游的时间更短，避免手机上等太久
SHOT_BASES = _DATA_BASES[:3] + [_DATA_BASES[-1]]  # raw / 两个反代 / jsdelivr
PREFETCH_LIMIT = 4      # 每轮刷新后台预热几张缺失的截图

_lock = threading.Lock()
_refreshing = False
_prefetching = False


# ---------------------------------------------------------------- 上游拉取

def _http_get(url: str, timeout: int = FETCH_TIMEOUT) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; douyin-mirror/1.0)",
            "Accept": "*/*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _fetch_upstream(
    relative_path: str,
    timeout: int = FETCH_TIMEOUT,
    bases: list[str] | None = None,
) -> tuple[bytes, str] | tuple[None, str]:
    """依次尝试各上游，返回 (bytes, 命中的 url) 或 (None, 错误摘要)。"""
    errors = []
    for base in (bases or _DATA_BASES):
        url = base + relative_path
        try:
            body = _http_get(url, timeout=timeout)
            if body:
                return body, url
        except Exception as exc:  # noqa: BLE001 - 上游失败原因都要汇总
            errors.append(f"{url.split('/')[2]}: {type(exc).__name__}")
    return None, "; ".join(errors) or "no source"


def _read_meta() -> dict:
    try:
        return json.loads(META_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def _cache_age() -> float:
    try:
        return time.time() - DATA_FILE.stat().st_mtime
    except Exception:
        return float("inf")


def _cached_generated_at() -> str:
    """当前缓存里数据的生成时间（上游写入的字符串），失败返回空串。"""
    try:
        payload = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        return str(payload.get("generated_at") or "")
    except Exception:
        return ""


def refresh_data(force: bool = False) -> bool:
    """拉一次 data.json 写进缓存。返回是否拿到了有效数据。"""
    global _refreshing
    with _lock:
        if _refreshing and not force:
            return DATA_FILE.exists()
        _refreshing = True
    try:
        body, source = _fetch_upstream("data.json")
        if body is None:
            return False
        payload = json.loads(body.decode("utf-8"))
        if not isinstance(payload, dict) or "records" not in payload:
            return False

        # 新鲜度守卫：CDN 可能返回旧缓存，别让它覆盖已经有更新数据的结果
        incoming = str(payload.get("generated_at") or "")
        current = _cached_generated_at()
        if current and incoming and incoming < current:
            meta = _read_meta()
            meta["last_skipped_source"] = str(source)
            meta["last_skipped_generated_at"] = incoming
            _write_atomic(META_FILE, json.dumps(meta, ensure_ascii=False).encode("utf-8"))
            return True

        _write_atomic(DATA_FILE, body)
        meta = {
            "fetched_at": int(time.time()),
            "fetched_at_text": time.strftime("%Y-%m-%d %H:%M:%S"),
            "source": str(source),
            "upstream_generated_at": payload.get("generated_at"),
            "count": len(payload.get("records") or []),
        }
        _write_atomic(META_FILE, json.dumps(meta, ensure_ascii=False).encode("utf-8"))
        prefetch_screenshots(payload)
        return True
    except Exception:
        return False
    finally:
        with _lock:
            _refreshing = False


def refresh_in_background() -> None:
    if _refreshing:
        return
    threading.Thread(target=refresh_data, kwargs={"force": True}, daemon=True).start()


def _prefetch_worker(names: list[str]) -> None:
    for name in names:
        target = SHOT_DIR / name
        if target.exists():
            continue
        try:
            body, _source = _fetch_upstream(
                f"screenshots/{name}", timeout=SHOT_TIMEOUT, bases=SHOT_BASES
            )
            if body:
                _write_atomic(target, body)
        except Exception:
            continue


def prefetch_screenshots(payload: dict) -> None:
    """把还没缓存的截图在后台抓下来，用户点「查看」时就是本地秒开。"""
    global _prefetching
    with _lock:
        if _prefetching:
            return
        _prefetching = True
    try:
        pending = []
        for record in payload.get("records") or []:
            name = str(record.get("screenshot") or "").strip()
            if not name or "/" in name or ".." in name:
                continue
            if not (SHOT_DIR / name).exists():
                pending.append(name)
            if len(pending) >= PREFETCH_LIMIT:
                break
    except Exception:
        pending = []
    finally:
        with _lock:
            _prefetching = False
    if pending:
        threading.Thread(target=_prefetch_worker, args=(pending,), daemon=True).start()


# ---------------------------------------------------------------- HTTP 处理

class Handler(BaseHTTPRequestHandler):
    server_version = "douyin-mirror"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 生产环境别刷屏
        pass

    # -- 工具方法 -------------------------------------------------

    def _send(self, status: int, body: bytes, ctype: str, cache_control: str = "no-store") -> None:
        headers = [
            ("Content-Type", ctype),
            ("Cache-Control", cache_control),
            ("Access-Control-Allow-Origin", "*"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        payload = body
        if "gzip" in (self.headers.get("Accept-Encoding") or "") and len(body) > 1024:
            payload = gzip.compress(body, 6)
            headers.append(("Content-Encoding", "gzip"))
        try:
            self.send_response(status)
            for key, value in headers:
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(payload)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            # 手机网络切换 / 用户中途关页面，正常现象，不当作错误
            self.close_connection = True

    def _send_json(self, status: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    # -- 路由 -----------------------------------------------------

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urlparse(self.path).path

        if path in ("/", "/index.html"):
            return self._serve_index()
        if path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon", "public, max-age=86400")
        if path == "/api/data":
            return self._serve_data()
        if path.startswith("/api/shot/"):
            return self._serve_shot(unquote(path[len("/api/shot/"):]))
        if path == "/api/health":
            meta = _read_meta()
            return self._send_json(200, {
                "ok": DATA_FILE.exists(),
                "cache_age_seconds": int(_cache_age()) if DATA_FILE.exists() else None,
                **meta,
            })
        return self._send(404, b"not found", "text/plain; charset=utf-8")

    # -- 具体响应 -------------------------------------------------

    def _serve_index(self):
        try:
            html = (ROOT / "index.html").read_bytes()
        except Exception:
            return self._send(500, b"index.html missing", "text/plain; charset=utf-8")
        self._send(200, html, "text/html; charset=utf-8", "no-cache")

    def _serve_data(self):
        age = _cache_age()
        if not DATA_FILE.exists():
            refresh_data(force=True)
        elif age > HARD_STALE_SECONDS:
            # 已经旧到不能糊弄用户了，这次请求就等它拉完（通常 1~3 秒）
            refresh_data(force=True)
        elif age > STALE_SECONDS:
            # 略旧：先把旧数据发出去，后台悄悄刷新，下次轮询就是新的
            refresh_in_background()

        try:
            raw = DATA_FILE.read_bytes()
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            return self._send_json(503, {
                "error": "数据暂不可用",
                "detail": "上游 GitHub 尚未拉取成功，请稍后刷新",
            })

        meta = _read_meta()
        payload["mirror"] = {
            "fetched_at": meta.get("fetched_at_text"),
            "cache_age_seconds": int(_cache_age()),
            "source_host": urlparse(meta.get("source") or "").netloc,
        }
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send(200, body, "application/json; charset=utf-8", "no-store")

    def _serve_shot(self, name: str):
        name = name.strip().replace("\\", "/")
        if not name or "/" in name or ".." in name:
            return self._send(400, b"bad name", "text/plain; charset=utf-8")

        local = SHOT_DIR / name
        if not local.exists():
            body, _source = _fetch_upstream(
                f"screenshots/{name}", timeout=SHOT_TIMEOUT, bases=SHOT_BASES
            )
            if body is None:
                return self._send(404, b"screenshot unavailable", "text/plain; charset=utf-8")
            _write_atomic(local, body)

        suffix = local.suffix.lower()
        ctype = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }.get(suffix, "application/octet-stream")
        self._send(200, local.read_bytes(), ctype, "public, max-age=604800")


def main() -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    refresh_data(force=True)
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"mirror listening on 0.0.0.0:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
