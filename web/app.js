const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[ch]));
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch (e) { /* ignore */ }
    throw new Error(detail);
  }
  return res.json();
}

function toast(message, type = 'ok') {
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = message;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

function openModal(title, html) {
  $('modalTitle').textContent = title;
  $('modalBody').innerHTML = html;
  $('modalMask').classList.add('show');
}

function closeModal() {
  $('modalMask').classList.remove('show');
}

$('modalClose').onclick = closeModal;
$('modalMask').addEventListener('click', (e) => {
  if (e.target === $('modalMask')) closeModal();
});

const pageInfo = {
  dashboard: ['总览', '平台公开展示的 IP 属地变化监控'],
  users: ['账号管理', '添加、编辑或删除需要监控的抖音账号'],
  history: ['历史记录', '查看每次检查结果与属地变更'],
  settings: ['系统设置', '检查间隔与通知渠道配置'],
};
let currentPage = 'dashboard';
let cachedUsers = [];
let currentTab = 'records';

document.querySelectorAll('.nav-item').forEach((btn) => {
  btn.addEventListener('click', () => {
    if (btn.dataset.action === 'login') { openLoginModal(); return; }
    document.querySelectorAll('.nav-item').forEach((b) => b.classList.remove('active'));
    document.querySelectorAll(`.nav-item[data-page="${btn.dataset.page}"]`).forEach((b) => b.classList.add('active'));
    currentPage = btn.dataset.page;
    document.querySelectorAll('.page').forEach((p) => p.classList.remove('active'));
    $('page-' + currentPage).classList.add('active');
    $('pageTitle').textContent = pageInfo[currentPage][0];
    $('pageSubtitle').textContent = pageInfo[currentPage][1];
    refreshPage();
  });
});

function refreshPage() {
  if (currentPage === 'dashboard') loadDashboard();
  else if (currentPage === 'users') loadUsers();
  else if (currentPage === 'history') loadHistory();
  else if (currentPage === 'settings') loadSettings();
}

function updateLoginState(saved) {
  $('loginDot').className = 'dot ' + (saved ? 'ok' : 'warn');
  $('loginState').textContent = saved ? '登录态已配置' : '登录态未配置';
}

function formatCount(value) {
  if (value === null || value === undefined) return '—';
  const n = Number(value);
  if (!Number.isFinite(n)) return '—';
  if (n >= 100000000) return (n / 100000000).toFixed(1) + '亿';
  if (n >= 10000) return (n / 10000).toFixed(1) + '万';
  return String(n);
}

function screenshotCell(row) {
  if (!row.screenshot) return '<span class="muted">—</span>';
  return `<button class="btn btn-small" onclick="viewScreenshot('${escapeHtml(row.screenshot)}')">查看</button>`;
}

function viewScreenshot(filename) {
  const sharecode = new URLSearchParams(location.search).get('sharecode') || '';
  const src = '/api/screenshot/' + encodeURIComponent(filename) + '?sharecode=' + encodeURIComponent(sharecode);
  openModal('非正常截图', `<img src="${src}" alt="截图" style="max-width:100%;border-radius:8px;display:block;margin:auto">`);
}

function statusBadge(user) {
  if (user.last_error) return '<span class="badge err">异常</span>';
  if (user.location) return '<span class="badge ok">正常</span>';
  return '<span class="badge warn">未获取</span>';
}

async function loadDashboard() {
  try {
    const [stats, users, logs] = await Promise.all([
      api('/api/stats'), api('/api/users'), api('/api/logs'),
    ]);
    $('statUsers').textContent = stats.users;
    $('statChecks').textContent = stats.checks;
    $('statChanges').textContent = stats.changes;
    $('statLogin').textContent = stats.login ? '已配置' : '未配置';
    updateLoginState(stats.login);

    const sorted = [...users].sort((a, b) =>
      (b.last_check || '').localeCompare(a.last_check || ''));
    $('recentList').innerHTML = sorted.length
      ? sorted.map((u) => `
        <div class="recent-item">
          <span class="recent-name">${escapeHtml(u.name)}</span>
          <span class="recent-loc">${u.location ? escapeHtml(u.location) : '—'}</span>
          ${statusBadge(u)}
          <span class="recent-time">${u.last_check ? escapeHtml(u.last_check.replace('T', ' ')) : '尚未检查'}</span>
        </div>`).join('')
      : '<div class="empty">还没有监控账号，去「账号管理」添加吧</div>';

    $('logBox').textContent = logs.length ? logs.join('\n') : '暂无日志';
  } catch (e) {
    toast('加载总览失败：' + e.message, 'err');
  }
}

async function loadUsers() {
  try {
    const users = await api('/api/users');
    cachedUsers = users;
    const body = $('userTable').querySelector('tbody');
    body.innerHTML = users.length
      ? users.map((u) => `
        <tr>
          <td data-label="备注名">${escapeHtml(u.name)}</td>
          <td data-label="当前属地">${u.location ? escapeHtml(u.location) : '—'}</td>
          <td data-label="粉丝">${formatCount(u.followers)}</td>
          <td data-label="关注">${formatCount(u.followings)}</td>
          <td data-label="获赞">${formatCount(u.likes)}</td>
          <td class="muted" data-label="上次检查">${u.last_check ? escapeHtml(u.last_check.replace('T', ' ')) : '—'}</td>
          <td data-label="操作">
            <div class="actions">
              <button class="btn btn-small" data-act="check" data-index="${u.index}">检查</button>
              <button class="btn btn-small" data-act="edit" data-index="${u.index}">编辑</button>
              <button class="btn btn-small btn-danger" data-act="delete" data-index="${u.index}">删除</button>
            </div>
          </td>
        </tr>`).join('')
      : '<tr><td colspan="7" class="empty">暂无账号，点击右上角添加</td></tr>';
  } catch (e) {
    toast('加载账号失败：' + e.message, 'err');
  }
}

$('userTable').querySelector('tbody').addEventListener('click', (e) => {
  const btn = e.target.closest('button[data-act]');
  if (!btn) return;
  const user = cachedUsers[Number(btn.dataset.index)];
  if (!user) return;
  if (btn.dataset.act === 'check') doCheck({ sec_uid: user.sec_uid || user.url });
  else if (btn.dataset.act === 'edit') openUserModal(user.index);
  else if (btn.dataset.act === 'delete') removeUser(user.index);
});

function openUserModal(index = null) {
  const user = index === null
    ? { name: '', sec_uid: '', url: '' }
    : cachedUsers[index];
  openModal(index === null ? '添加账号' : '编辑账号', `
    <p class="hint">sec_uid 可在用户主页地址 douyin.com/user/ 后面找到；也可以直接填写完整主页 URL。</p>
    <div class="field" style="margin-bottom:14px"><span>备注名 *</span><input id="uName" value="${escapeHtml(user.name)}"></div>
    <div class="field" style="margin-bottom:14px"><span>sec_uid</span><input id="uSec" value="${escapeHtml(user.sec_uid)}"></div>
    <div class="field"><span>主页 URL（可选）</span><input id="uUrl" value="${escapeHtml(user.url)}"></div>
    <div class="modal-actions">
      <button class="btn" onclick="closeModal()">取消</button>
      <button class="btn btn-primary" id="btnSaveUser">保存</button>
    </div>
  `);
  $('btnSaveUser').onclick = async () => {
    const payload = {
      name: $('uName').value.trim(),
      sec_uid: $('uSec').value.trim(),
      url: $('uUrl').value.trim(),
    };
    try {
      if (index === null) {
        await api('/api/users', { method: 'POST', body: JSON.stringify(payload) });
      } else {
        await api('/api/users/' + index, { method: 'PUT', body: JSON.stringify(payload) });
      }
      closeModal();
      toast('已保存', 'ok');
      loadUsers();
    } catch (e) {
      toast('保存失败：' + e.message, 'err');
    }
  };
}

async function removeUser(index) {
  if (!confirm('确定删除这个账号吗？历史记录不会被删除。')) return;
  try {
    await api('/api/users/' + index, { method: 'DELETE' });
    toast('已删除', 'ok');
    loadUsers();
  } catch (e) {
    toast('删除失败：' + e.message, 'err');
  }
}

function doCheck(payload) {
  api('/api/check', { method: 'POST', body: JSON.stringify(payload) })
    .then((r) => {
      if (!r.ok) toast(r.message, 'warn');
      else { toast('检查已开始'); pollCheck(); }
    })
    .catch((e) => toast('启动检查失败：' + e.message, 'err'));
}

async function pollCheck() {
  try {
    const s = await api('/api/check/status');
    $('checkStatus').textContent = s.running
      ? s.message
      : (s.last_finished ? '上次检查：' + s.last_finished.replace('T', ' ') : '');
    if (s.running) {
      setTimeout(pollCheck, 1500);
    } else {
      if (s.error) toast('检查失败：' + s.error, 'err');
      else if (s.message === '检查完成') toast('检查完成', 'ok');
      refreshPage();
    }
  } catch (e) { /* ignore */ }
}

$('btnCheckAll').onclick = () => doCheck({});
$('btnRefresh').onclick = loadDashboard;
$('btnAddUser').onclick = () => openUserModal();

function openLoginModal() {
  openModal('快速登录', `
    <p class="hint" style="font-size:13px;line-height:1.8">
      <b>只需 3 步，不用安装任何软件：</b><br>
      ① 在浏览器打开 <a href="https://www.douyin.com" target="_blank" style="color:var(--accent-2)">douyin.com</a> 并登录<br>
      ② 按 <b>F12</b> → 点「网络 / Network」→ 刷新页面 → 点第一个请求 →「标头 / Headers」→ 在「请求标头」里找到 <code>Cookie</code> 那一行，复制整行内容<br>
      ③ 粘贴到下面，点保存
    </p>
    <textarea id="cookieInput" rows="5" placeholder="在此粘贴 Cookie，例如： sessionid=xxx; uid_tt=xxx; ..."></textarea>
    <div id="loginModalStatus" class="badge warn" style="display:inline-block;margin:10px 0">检测中…</div>
    <div class="modal-actions">
      <button class="btn btn-primary" id="btnPasteCookie">保存并登录</button>
    </div>
    <details style="margin-top:16px;border-top:1px solid var(--border);padding-top:14px">
      <summary class="muted" style="cursor:pointer;font-size:12px">其他登录方式（扫码 / 上传文件）</summary>
      <div style="margin-top:14px">
        <div id="loginQrBox" style="text-align:center;min-height:80px">
          <div class="muted">尚未生成二维码</div>
        </div>
        <div class="modal-actions" style="margin:8px 0 14px">
          <button class="btn" id="btnStartLogin">获取登录二维码</button>
          <button class="btn" id="btnConfirmLogin">手动保存</button>
        </div>
        <p class="hint">或上传本地生成的登录态文件：</p>
        <input type="file" id="stateFile" accept=".json,application/json">
        <button class="btn" id="btnUploadState" style="margin-top:10px">上传并保存</button>
      </div>
    </details>
  `);
  $('btnPasteCookie').onclick = async () => {
    const cookie = $('cookieInput').value.trim();
    if (!cookie) { toast('请先粘贴 Cookie', 'warn'); return; }
    try {
      const r = await api('/api/login/paste-cookie', {
        method: 'POST',
        body: JSON.stringify({ cookie }),
      });
      toast(`登录已保存（${r.count} 项），可以开始检测了`, 'ok');
      $('cookieInput').value = '';
      pollLogin();
    } catch (e) {
      toast('保存失败：' + e.message, 'err');
    }
  };
  $('btnStartLogin').onclick = async () => {
    try {
      const r = await api('/api/login/start', { method: 'POST' });
      toast(r.message || '正在生成二维码…', 'ok');
      pollLogin();
    } catch (e) {
      toast('启动失败：' + e.message, 'err');
    }
  };
  $('btnConfirmLogin').onclick = async () => {
    try {
      await api('/api/login/confirm', { method: 'POST' });
      toast('正在保存…', 'ok');
      pollLogin();
    } catch (e) {
      toast(e.message, 'err');
    }
  };
  $('btnUploadState').onclick = async () => {
    const file = $('stateFile').files[0];
    if (!file) { toast('请先选择登录态文件', 'warn'); return; }
    try {
      const state = JSON.parse(await file.text());
      await api('/api/login/upload-state', {
        method: 'POST',
        body: JSON.stringify({ state }),
      });
      toast('登录态已上传并保存', 'ok');
      pollLogin();
    } catch (e) {
      toast('上传失败：' + e.message, 'err');
    }
  };
  pollLogin();
}

$('btnLogin').onclick = openLoginModal;

async function pollLogin() {
  try {
    const s = await api('/api/login/status');
    updateLoginState(s.saved);
    const el = $('loginModalStatus');
    if (!el) {
      if (s.active) setTimeout(pollLogin, 1500);
      return;
    }
    const qrBox = $('loginQrBox');
    if (qrBox && s.qr) {
      qrBox.innerHTML = `<img src="${s.qr}" alt="登录二维码" style="max-width:100%;border-radius:8px;border:1px solid var(--border)">`;
    }
    let text, cls;
    if (s.error) { text = '错误：' + s.error; cls = 'err'; }
    else if (s.active && s.status === 'waiting') { text = '请用抖音 App 扫码，等待登录…'; cls = 'warn'; }
    else if (s.active) { text = '正在保存登录态…'; cls = 'warn'; }
    else if (s.saved) { text = '登录态已配置，可关闭窗口'; cls = 'ok'; }
    else { text = '尚未配置登录态'; cls = 'warn'; }
    el.textContent = text;
    el.className = 'badge ' + cls;
    if (s.active) setTimeout(pollLogin, 1500);
  } catch (e) { /* ignore */ }
}

document.querySelectorAll('.tab').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    currentTab = btn.dataset.tab;
    renderHistory();
  });
});

async function loadHistory() {
  try {
    const users = await api('/api/users');
    const sel = $('historyUser');
    const previous = sel.value;
    sel.innerHTML = users.map((u) =>
      `<option value="${escapeHtml(u.sec_uid || u.url)}">${escapeHtml(u.name)}</option>`).join('');
    if (previous && [...sel.options].some((o) => o.value === previous)) sel.value = previous;
    sel.onchange = renderHistory;
    await renderHistory();
  } catch (e) {
    toast('加载历史失败：' + e.message, 'err');
  }
}

async function renderHistory() {
  const secUid = $('historyUser').value;
  const container = $('historyContent');
  if (!secUid) {
    container.innerHTML = '<div class="empty">暂无账号</div>';
    return;
  }
  container.innerHTML = '<div class="empty">加载中…</div>';
  try {
    const rows = currentTab === 'records'
      ? await api('/api/history?sec_uid=' + encodeURIComponent(secUid))
      : await api('/api/changes?sec_uid=' + encodeURIComponent(secUid));
    if (!rows.length) {
      container.innerHTML = '<div class="empty">暂无记录</div>';
      return;
    }

    const statusBadge = (r) => {
      if (r.status === 'abnormal') return '<span class="badge err">非正常</span>';
      if (r.status === 'error' || r.error) return '<span class="badge warn">异常</span>';
      return '<span class="badge ok">正常</span>';
    };

    if (currentTab === 'changes' || currentTab === 'abnormalOnly') {
      container.innerHTML = `<table class="table"><thead><tr><th>时间</th><th>状态</th><th>变更内容</th><th>当时属地</th><th>粉丝</th><th>关注</th><th>截图</th></tr></thead><tbody>${rows.map((r) => `
        <tr>
          <td data-label="时间">${escapeHtml(String(r.checked_at).replace('T', ' '))}</td>
          <td data-label="状态">${statusBadge(r)}</td>
          <td data-label="变更内容" style="color:var(--accent-2)">${escapeHtml(r.change_summary || '—')}</td>
          <td data-label="当时属地">${r.location ? escapeHtml(r.location) : '—'}</td>
          <td data-label="粉丝">${formatCount(r.followers)}</td>
          <td data-label="关注">${formatCount(r.followings)}</td>
          <td data-label="截图">${screenshotCell(r)}</td>
        </tr>`).join('')}</tbody></table>`;
    } else {
      container.innerHTML = `<table class="table"><thead><tr><th>时间</th><th>属地</th><th>粉丝</th><th>关注</th><th>获赞</th><th>状态</th><th>变更内容</th><th>截图</th><th>候选字段</th></tr></thead><tbody>${rows.map((r) => `
        <tr>
          <td data-label="时间">${escapeHtml(String(r.checked_at).replace('T', ' '))}</td>
          <td data-label="属地">${r.location ? escapeHtml(r.location) : '—'}</td>
          <td data-label="粉丝">${formatCount(r.followers)}</td>
          <td data-label="关注">${formatCount(r.followings)}</td>
          <td data-label="获赞">${formatCount(r.likes)}</td>
          <td data-label="状态">${statusBadge(r)}</td>
          <td data-label="变更内容" style="color:var(--accent-2)">${escapeHtml(r.change_summary || '—')}</td>
          <td data-label="截图">${screenshotCell(r)}</td>
          <td class="mono" data-label="候选字段">${escapeHtml(r.api_candidates || '')}</td>
        </tr>`).join('')}</tbody></table>`;
    }
  } catch (e) {
    container.innerHTML = '<div class="empty">加载失败：' + escapeHtml(e.message) + '</div>';
  }
}

async function loadSettings() {
  try {
    const cfg = await api('/api/config');
    $('cfgInterval').value = cfg.check_interval_minutes ?? 60;
    $('cfgTimeout').value = cfg.page_timeout_ms ?? 60000;
    const delays = cfg.delay_between_users_seconds || [5, 12];
    $('cfgDelayMin').value = delays[0] ?? 5;
    $('cfgDelayMax').value = delays[1] ?? 12;
    $('cfgHeadless').checked = cfg.headless !== false;

    const notify = cfg.notify || {};
    const bark = notify.bark || {};
    $('barkEnabled').checked = !!bark.enabled;
    $('barkKey').value = bark.device_key || '';
    $('barkServer').value = bark.server || 'https://api.day.app';
    $('barkGroup').value = bark.group || '抖音属地监控';

    const mail = notify.email || {};
    $('mailEnabled').checked = !!mail.enabled;
    $('mailHost').value = mail.host || '';
    $('mailPort').value = mail.port || 465;
    $('mailUser').value = mail.username || '';
    $('mailPass').value = mail.password || '';
    $('mailTo').value = mail.to || '';

    const wework = notify.wework || {};
    $('weworkEnabled').checked = !!wework.enabled;
    $('weworkUrl').value = wework.webhook_url || '';

    const telegram = notify.telegram || {};
    $('tgEnabled').checked = !!telegram.enabled;
    $('tgToken').value = telegram.bot_token || '';
    $('tgChat').value = telegram.chat_id || '';
  } catch (e) {
    toast('加载设置失败：' + e.message, 'err');
  }
}

$('btnSaveSettings').onclick = async () => {
  const payload = {
    check_interval_minutes: Number($('cfgInterval').value) || 5,
    page_timeout_ms: Number($('cfgTimeout').value) || 60000,
    delay_between_users_seconds: [
      Number($('cfgDelayMin').value) || 0,
      Number($('cfgDelayMax').value) || 0,
    ],
    headless: $('cfgHeadless').checked,
    notify: {
      bark: {
        enabled: $('barkEnabled').checked,
        device_key: $('barkKey').value.trim(),
        server: $('barkServer').value.trim() || 'https://api.day.app',
        group: $('barkGroup').value.trim(),
      },
      email: {
        enabled: $('mailEnabled').checked,
        host: $('mailHost').value.trim(),
        port: Number($('mailPort').value) || 465,
        username: $('mailUser').value.trim(),
        password: $('mailPass').value,
        to: $('mailTo').value.trim(),
      },
      wework: {
        enabled: $('weworkEnabled').checked,
        webhook_url: $('weworkUrl').value.trim(),
      },
      telegram: {
        enabled: $('tgEnabled').checked,
        bot_token: $('tgToken').value.trim(),
        chat_id: $('tgChat').value.trim(),
      },
    },
  };
  try {
    await api('/api/config', { method: 'PUT', body: JSON.stringify(payload) });
    toast('设置已保存，定时任务已重新调度', 'ok');
  } catch (e) {
    toast('保存失败：' + e.message, 'err');
  }
};

loadDashboard();
setInterval(() => {
  if (currentPage === 'dashboard') loadDashboard();
}, 30000);

api('/api/check/status')
  .then((s) => { if (s.running) pollCheck(); })
  .catch(() => {});
