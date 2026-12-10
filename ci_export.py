#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 GitHub Actions 产生的 SQLite 记录导出为静态网页，放到 docs/ 供 GitHub Pages 展示。"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

COLUMNS = (
    "id, checked_at, name, sec_uid, url, location, followers, followings, likes, "
    "status, change_summary, screenshot, api_candidates, error"
)

HTML_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>抖音公开信息监控 · GitHub Actions 报告</title>
<style>
  :root { color-scheme: dark; --bg:#0f1116; --panel:#171a21; --panel2:#1e222b; --line:#2a2f3a; --text:#e8ebf2; --muted:#9aa4b7; --ok:#3ddc97; --bad:#ff5c5c; --warn:#ffb454; --blue:#6aa9ff; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; }
  .wrap { max-width:1180px; margin:0 auto; padding:28px 18px 60px; }
  h1 { margin:0 0 6px; font-size:24px; letter-spacing:.3px; }
  .sub { color:var(--muted); font-size:13px; line-height:1.7; }
  .cards { display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin:22px 0; }
  .card { background:var(--panel); border:1px solid var(--line); border-radius:14px; padding:16px; }
  .card .label { color:var(--muted); font-size:12px; }
  .card .value { margin-top:8px; font-size:22px; font-weight:700; }
  .toolbar { display:flex; gap:10px; align-items:center; margin:18px 0 12px; flex-wrap:wrap; }
  button { background:var(--panel2); color:var(--text); border:1px solid var(--line); border-radius:10px; padding:8px 14px; cursor:pointer; font-size:13px; }
  button.active { border-color:var(--blue); color:var(--blue); }
  input { background:var(--panel2); color:var(--text); border:1px solid var(--line); border-radius:10px; padding:8px 12px; min-width:220px; outline:none; }
  table { width:100%; border-collapse:collapse; background:var(--panel); border:1px solid var(--line); border-radius:14px; overflow:hidden; }
  th,td { padding:12px 10px; text-align:left; font-size:13px; border-bottom:1px solid var(--line); vertical-align:top; }
  th { color:var(--muted); font-weight:600; background:var(--panel2); }
  tr:last-child td { border-bottom:0; }
  .badge { display:inline-block; padding:3px 8px; border-radius:999px; font-size:12px; font-weight:600; }
  .badge.ok { color:var(--ok); background:rgba(61,220,151,.12); }
  .badge.bad { color:var(--bad); background:rgba(255,92,92,.12); }
  .badge.warn { color:var(--warn); background:rgba(255,180,84,.12); }
  .muted { color:var(--muted); }
  .change { color:var(--warn); max-width:250px; word-break:break-all; }
  a { color:var(--blue); text-decoration:none; }
  .empty { padding:28px; text-align:center; color:var(--muted); }
  @media (max-width:760px) {
    .wrap { padding:18px 12px 48px; }
    .cards { grid-template-columns:repeat(2,1fr); }
    table, thead, tbody, tr, th, td { display:block; width:100%; }
    thead { display:none; }
    tr { border-bottom:1px solid var(--line); padding:10px 6px; }
    td { border:0; padding:5px 8px; display:flex; justify-content:space-between; gap:12px; }
    td::before { content:attr(data-label); color:var(--muted); flex:0 0 70px; }
  }
</style>
</head>
<body>
<div class="wrap">
  <h1>抖音公开信息监控</h1>
  <div class="sub">数据来源：GitHub Actions 每约 5 分钟运行一次并自动提交。GitHub 定时触发可能延迟，不等于严格实时。<br>生成时间：__GENERATED_AT__</div>
  <div class="cards" id="cards"></div>
  <div class="toolbar">
    <button id="all" class="active">全部记录</button>
    <button id="abnormal">只看非正常</button>
    <input id="search" placeholder="搜索账号 / 属地 / 变更内容">
  </div>
  <table>
    <thead><tr><th>时间</th><th>账号</th><th>状态</th><th>属地</th><th>粉丝</th><th>关注</th><th>获赞</th><th>变更</th><th>截图</th></tr></thead>
    <tbody id="rows"></tbody>
  </table>
</div>
<script>
const RECORDS = __RECORDS_JSON__;
const fmt = (n) => {
  if (n === null || n === undefined || n === '') return '—';
  const v = Number(n);
  if (!Number.isFinite(v)) return String(n);
  if (v >= 100000000) return (v / 100000000).toFixed(1).replace(/\.0$/, '') + '亿';
  if (v >= 10000) return (v / 10000).toFixed(1).replace(/\.0$/, '') + '万';
  return String(v);
};
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const badge = (r) => {
  if (r.status === 'abnormal') return '<span class="badge bad">非正常</span>';
  if (r.status === 'error' || r.error) return '<span class="badge warn">异常</span>';
  return '<span class="badge ok">正常</span>';
};
const shot = (name) => name ? `<a href="screenshots/${encodeURIComponent(name)}" target="_blank" rel="noopener">查看</a>` : '<span class="muted">—</span>';
let mode = 'all';
function render() {
  const q = document.getElementById('search').value.trim().toLowerCase();
  const list = RECORDS.filter(r => {
    if (mode === 'abnormal' && r.status !== 'abnormal') return false;
    if (!q) return true;
    return [r.name, r.location, r.change_summary].join(' ').toLowerCase().includes(q);
  });
  const abnormal = RECORDS.filter(r => r.status === 'abnormal').length;
  const errors = RECORDS.filter(r => r.status === 'error' || r.error).length;
  const last = RECORDS[0] || {};
  document.getElementById('cards').innerHTML = `
    <div class="card"><div class="label">记录数</div><div class="value">${RECORDS.length}</div></div>
    <div class="card"><div class="label">非正常变更</div><div class="value" style="color:var(--bad)">${abnormal}</div></div>
    <div class="card"><div class="label">抓取异常</div><div class="value" style="color:var(--warn)">${errors}</div></div>
    <div class="card"><div class="label">最近一次</div><div class="value" style="font-size:15px">${esc(last.checked_at || '—')}</div></div>`;
  document.getElementById('rows').innerHTML = list.length ? list.map(r => `
    <tr>
      <td data-label="时间">${esc(r.checked_at)}</td>
      <td data-label="账号">${esc(r.name || '—')}</td>
      <td data-label="状态">${badge(r)}</td>
      <td data-label="属地">${esc(r.location || '—')}</td>
      <td data-label="粉丝">${fmt(r.followers)}</td>
      <td data-label="关注">${fmt(r.followings)}</td>
      <td data-label="获赞">${fmt(r.likes)}</td>
      <td data-label="变更"><div class="change">${esc(r.change_summary || '—')}</div></td>
      <td data-label="截图">${shot(r.screenshot)}</td>
    </tr>`).join('') : '<tr><td colspan="9" class="empty">暂无匹配记录</td></tr>';
}
document.getElementById('all').onclick = () => { mode='all'; document.getElementById('all').classList.add('active'); document.getElementById('abnormal').classList.remove('active'); render(); };
document.getElementById('abnormal').onclick = () => { mode='abnormal'; document.getElementById('abnormal').classList.add('active'); document.getElementById('all').classList.remove('active'); render(); };
document.getElementById('search').oninput = render;
render();
</script>
</body>
</html>
"""


def load_records(db_path: Path, limit: int = 2000) -> list[dict[str, Any]]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            f"SELECT {COLUMNS} FROM records ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="导出 GitHub Pages 静态报告")
    parser.add_argument("--db", default="data/records.db", help="SQLite 数据库路径")
    parser.add_argument("--out-dir", default="docs", help="静态站点输出目录")
    parser.add_argument("--limit", type=int, default=2000, help="最多导出多少条记录")
    args = parser.parse_args()

    db_path = Path(args.db)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    records = load_records(db_path, args.limit)
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payload = {"generated_at": generated_at, "count": len(records), "records": records}
    records_json = json.dumps(records, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    (out_dir / "data.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    html = HTML_TEMPLATE.replace("__GENERATED_AT__", generated_at).replace(
        "__RECORDS_JSON__", records_json
    )
    (out_dir / "index.html").write_text(html, encoding="utf-8")
    print(f"已导出 {len(records)} 条记录到 {out_dir}")


if __name__ == "__main__":
    main()
