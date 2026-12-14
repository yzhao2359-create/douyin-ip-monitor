# 抖音用户 IP 属地定时监控

定时检查指定抖音账号**公开展示的 IP 属地**，记录历史，发现变化时通过 Bark / 邮件 / 企业微信 / Telegram 通知。

## 重要说明（使用前请先读）

- 本程序只读取抖音平台**公开展示**的信息：属地标注（境内到省/区/市，境外到国家/地区），以及主页上的粉丝数、关注数、获赞数。
- 不抓取粉丝列表、关注列表、点赞视频列表等逐条用户关系数据，不获取精确 IP，不破解接口签名，不绕过隐私设置或风控。
- **不获取精确 IP 地址、不破解接口签名、不绕过隐私设置或风控策略、不批量遍历用户**。
- 请遵守平台用户协议及所在地法律法规，仅用于你有权关注的账号，且用途合法；建议检查间隔不低于 30 分钟，避免高频访问。
- `state/browser_state.json` 含你的登录 Cookie，等同于账号凭据，请勿分享或提交到代码仓库。

## 工作原理

1. 使用 Playwright 打开目标用户主页（复用首次手动登录保存的浏览器状态）。
2. 从页面文本中提取 `IP属地：XX`；若页面未展示，则从浏览器**已正常收到**的公开 JSON 响应中兜底查找 `ip_location` 类字段，并记录原始值便于诊断。
3. 每次结果写入 SQLite，与上一条记录对比；属地变化则发送通知。
4. APScheduler 负责常驻定时；也可用 `--once` 配合系统任务计划。

## 网页版（推荐）

网页版在命令行核心之上提供了可视化管理界面：

```bash
python web_app.py
```

然后浏览器打开 **http://127.0.0.1:8000** 。界面包含：

- **总览**：账号数、累计检查数、属地变更数、登录状态、最近检查结果、运行日志
- **公开数据**：每轮同时抓取主页公开展示的粉丝数、关注数、获赞数，在「账号管理」和「历史记录」里查看并对比变化；这些数字变化也会推送通知
- **账号管理**：添加 / 编辑 / 删除监控账号，对单个账号立即检查
- **历史记录**：每次抓取都记录一条。对比上一条的属地、粉丝、关注：有变化标记为「非正常」并写明从多少变到多少，无变化标记为「正常」。例如粉丝 544→545 记一条非正常，下一条仍是 545 则记正常，再变回 544 又记一条非正常。可切换「非正常记录」/「只看非正常」视图。非正常时会自动保存一张主页截图，在历史里点「查看」可打开
- **系统设置**：调整检查间隔（默认 5 分钟）、无界面模式、通知渠道（保存后定时任务自动重新调度）。Bark 推送：iOS 安装 Bark App 后，把推送 URL 里的设备 Key 填进「Bark 推送」并启用即可
- **登录管理**：最省事的方式是双击项目目录下的 `login.bat`，它会自动打开浏览器，你登录抖音后回车，脚本自动把登录态上传到线上，不用找 Cookie；网页里也保留粘贴 Cookie、扫码、上传文件作为备选

服务默认只监听 `127.0.0.1`。如需局域网访问，修改 `web_app.py` 最后一行的 `host` 参数。

网页版与命令行版共用 `config.yaml`、SQLite 数据库和登录态文件，两种方式可随时切换。

**手机查看**：界面已适配手机浏览器，底部有「总览 / 账号 / 历史 / 设置 / 登录」导航，表格会自动变成卡片式。登录在电脑上完成一次后，手机直接打开同一个链接即可随时查看监控结果。

## 安装

需要 Python 3.10+。

```bash
cd douyin-ip-monitor
python -m venv venv
# Windows:
venv\Scripts\activate
# Linux / macOS:
source venv/bin/activate

pip install -r requirements.txt
playwright install chromium
```

Linux 服务器如缺少浏览器依赖，再执行：`playwright install-deps chromium`。

## 命令行模式的首次登录（网页版可跳过）

如果只用命令行模式，需要执行下面命令；网页版请在「登录管理」里操作。

```bash
python monitor.py --login
```

程序会打开浏览器，请登录抖音（扫码或手机号均可），完成后回到终端按 Enter。登录态保存到 `state/browser_state.json`。

## 配置

编辑 `config.yaml`：

- `check_interval_minutes`：检查间隔（分钟），建议 ≥ 30。
- `users`：要监控的账号。`name` 是备注名，`sec_uid` 是主页 URL 中 `douyin.com/user/` 后面那串 ID；也可直接填完整 `url`（只允许 douyin.com 域名）。
- `notify`：按需开启 Bark、邮件、企业微信机器人或 Telegram；未开启的渠道保持 `enabled: false`。
- `delay_between_users_seconds`：多账号之间的随机等待区间（秒）。

## 命令行模式运行

```bash
python monitor.py --once    # 只检查一次，用于验证配置
python monitor.py           # 常驻运行，按配置间隔定时检查
```

网页版用户直接运行 `python web_app.py` 即可，无需同时运行 `monitor.py`。

日志同时输出到终端和 `logs/monitor.log`。

## GitHub Actions 免费方案（无 Visa / 无需常驻电脑）

传统云函数（腾讯云 SCF、阿里云 FC）更适合短请求，不是长期跑 Playwright 浏览器的理想方案：免费额度通常只覆盖新用户前几个月，浏览器内核和数据持久化都要额外处理，而且云函数出口 IP 更容易触发抖音风控。当前仓库内置了一套 GitHub Actions 方案：

- 公开仓库使用标准 GitHub-hosted runner **免费**；私有仓库会消耗账户每月 Actions 额度，长期每 5 分钟跑不建议用私有仓库。
- 不依赖 GitHub 原生定时器：工作流启动后会连续运行约 5 小时 45 分钟，每 5 分钟抓取一次；启动时先把下一轮工作流排进队列，当前轮结束后自动接上，形成 24 小时循环。
- 运行时数据放在独立的 `runtime` 分支：`data/records.db`、`screenshots/`、`index.html`、`data.json`；该分支每轮用提交修正（amend）后强推，避免每天产生几百条历史提交。
- GitHub Pages 直接使用 `runtime` 分支根目录，手机打开同一个链接即可查看。
- 因为 GitHub 原生 `schedule` 在新仓库可能长期不触发，这套方案改用“工作流自己排队下一轮”的方式，不再等待 cron。

### 首次配置

1. 在电脑上双击 `login.bat` 重新登录一次抖音。脚本会生成：
   - `state/browser_state.json`：本地线上网页版继续使用
   - `state/browser_state_cookie_only.json`：GitHub Actions 专用精简登录态
2. 新建 GitHub 仓库，建议设为 **Public**（免费且不消耗 Actions 分钟数），把本项目代码推送上去。`state/`、`data/`、`screenshots/`、`logs/` 默认不会上传。
3. 在仓库 `Settings → Secrets and variables → Actions → New repository secret` 添加：
   - `DOUYIN_STORAGE_STATE`：必填，打开 `state/browser_state_cookie_only.json`，把全部内容复制进去。注意这是账号凭据，不要发到任何聊天或公开仓库文件里。
   - `BARK_DEVICE_KEY`：可选，Bark App 推送 URL 里的设备 Key。
   - `BARK_SERVER`：可选，自建 Bark 服务器地址；不填默认 `https://api.day.app`。
   - `BARK_GROUP` / `BARK_SOUND`：可选，Bark 分组与声音。
   - `DOUYIN_USERS_JSON`：可选。可用 JSON 数组覆盖 `config.yaml` 里的账号列表，例如：
     ```json
     [{"name":"洋洋","url":"https://www.douyin.com/user/MS4wLjABAAAA..."}]
     ```
     注意：运行产生的数据库和报告会提交到仓库；公开仓库里不要监控不希望公开的账号。
   - `DOUYIN_CONFIG_JSON`：可选，用于覆盖任意配置项。
4. 打开 `Actions` 页，确认 `Douyin Monitor Loop` 已启用，点一次 `Run workflow`。它会立即抓取一次，并把下一轮排进队列。
5. 到 `Settings → Pages`，Source 选择 `Deploy from a branch`，Branch 选 `runtime` / `/`。之后手机打开 GitHub Pages 链接即可查看报告。
6. 想暂停监控时，在 `Actions` 里选择 `Douyin Monitor Loop`，点 `Disable workflow`，并取消当前正在运行的任务。

### GitHub Actions 方案的限制

- 公开仓库里的数据库、截图和报告文件是公开的；里面只应放公开账号的公开信息，不要放私密账号或凭据。
- 登录态 Cookie 会过期；失效后在电脑上重新双击 `login.bat`，再更新 `DOUYIN_STORAGE_STATE` Secret。
- GitHub Actions 的 IP 是数据中心 IP，和当前线上沙箱一样可能被抖音触发滑块或验证码；若频繁出现登录失效，需要降低频率或换网络环境更好的常驻服务器。
- 这是一条长时间运行的自续期任务，不是 GitHub 原生 cron；如果队列中的下一轮意外丢失，需要手动点一次 `Run workflow` 重新接上。
- `runtime` 分支每 5 分钟强推一次，GitHub Pages 会随之重新构建；频繁构建可能带来几分钟延迟。

## 国内镜像（GitHub Pages 打不开时用这个）

GitHub Pages 的域名在国内经常被提示风险或直接打不开，所以 `mirror/` 是一套只做“中转 + 展示”的镜像服务，跑在 WorkBuddy 的托管沙箱里：

- 采集完全不经过镜像，仍然由 GitHub Actions 每 5 分钟写一次 `runtime` 分支。
- 镜像服务端去拉 `runtime` 分支的 `data.json` 和 `screenshots/`，按顺序试 `raw.githubusercontent.com` → `ghproxy.net` → `gh-proxy.com` → GitHub Pages → jsDelivr；浏览器只访问镜像域名，不直连 GitHub。
- 拉到就写本地磁盘缓存；上游全部失败时继续展示上一次成功的数据，页面不会白屏。
- 带 gzip：72 万字符的 `data.json` 压到约 12KB，手机流量友好。
- 带新鲜度守卫：CDN 返回旧数据时不会覆盖掉缓存里更新的数据。
- 页面每 60 秒自动拉一次，并显示“多少秒前同步”。

本地运行：

```bash
cd mirror
PORT=8899 python app.py
# 打开 http://127.0.0.1:8899/
```

依赖只有 Python 标准库，不需要 `pip install`，可以直接部署到任意单端口 HTTP 平台。

## 部署到线上服务器

### Linux（systemd 常驻）

网页版请使用 `deploy/douyin-web.service`（命令行版用 `deploy/douyin-monitor.service`）。

1. 将项目上传到 `/opt/douyin-ip-monitor`，创建 venv 并安装依赖（含 `playwright install chromium --with-deps`）。
2. 登录态可在有图形界面的机器执行 `--login` 后，把 `state/browser_state.json` 上传到服务器对应目录；若 Cookie 失效需重新登录生成。
3. 修改 `deploy/douyin-monitor.service` 中的 `User`、`WorkingDirectory`、`ExecStart` 为实际路径。
4. 启用服务：

```bash
sudo cp deploy/douyin-web.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now douyin-web
sudo systemctl status douyin-web
```

### Windows（任务计划，跑单次模式）

先在命令行测试 `python monitor.py --once` 正常，再创建每 60 分钟执行一次的任务（详见 `deploy/windows_task.md`）。注意：使用任务计划时不要再常驻运行 `python monitor.py`，两种方式二选一。

## 数据

所有记录保存在 `data/records.db`（SQLite）：

| 字段 | 含义 |
| --- | --- |
| `name` / `sec_uid` / `url` | 账号标识 |
| `location` | 本轮识别到的属地 |
| `api_candidates` | 从公开响应中捕获的候选字段（诊断用） |
| `error` | 本轮异常信息 |
| `checked_at` | 检查时间 |

查询示例：

```bash
sqlite3 data/records.db "SELECT checked_at, location FROM records WHERE sec_uid='xxx' ORDER BY id DESC LIMIT 10;"
```

## 常见问题

- **未获取到属地**：抖音存在版本/灰度差异，部分主页不展示该字段。可尝试在 `users[].url` 中填该用户有评论的视频页（评论区会展示属地）；`api_candidates` 字段也可辅助判断。
- **出现登录失效或验证码**：适当增大 `check_interval_minutes`，重新执行 `--login` 刷新登录态。
- **通知没收到**：检查渠道 `enabled` 与凭据配置，查看 `logs/monitor.log` 中的发送错误。
- **扫码出现滑块验证**：这是抖音对云端数据中心 IP 的正常风控，不是程序故障。推荐改用「粘贴 Cookie」登录：在浏览器登录抖音后，按 F12 → 网络 → 刷新 → 点第一个请求 → 标头 → 请求标头 → 复制 Cookie 整行，粘贴到网页即可。Cookie 可能一段时间后失效，届时重新复制粘贴一次。
- **属地为什么会变**：平台展示的是账号最近一次发文或评论时的网络位置，使用代理/VPN、运营商 IP 分配变化都会导致属地变化，不一定代表本人实际移动。
