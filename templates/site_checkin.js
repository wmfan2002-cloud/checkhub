(async () => {
  const C = __NEWAPI_CHECKIN_CONFIG__;
  if (C.type === 'chatflows') {
    let ok = 0, already = 0, failed = 0;
    for (const account of C.accounts) {
      try {
        const headers = { Authorization: 'Bearer ' + account.access_token, Accept: 'application/json' };
        const status = async () => {
          const r = await fetch(C.path.replace(/\/+$/, '') + '/status', { headers, credentials: 'omit' });
          const p = await r.json();
          if (!r.ok || p.code !== 0 || typeof p.data?.can_checkin !== 'boolean') throw new Error(p.message || '无法确认签到状态');
          return p.data;
        };
        if (!(await status()).can_checkin) { already++; console.log(account.name + ': 本轮已签到'); continue; }
        const r = await fetch(C.path, { method: 'POST', headers, credentials: 'omit' });
        const p = await r.json();
        if (r.status === 409 || p.code === 409) {
          if ((await status()).can_checkin) throw new Error('签到冲突，未确认本轮已签');
          already++; console.log(account.name + ': 本轮已签到');
        } else if (r.ok && p.code === 0 && Number.isFinite(Number(p.data?.amount)) && p.data?.amount != null && Number(p.data.amount) >= 0) {
          ok++; console.log(account.name + ': 签到成功，获得 ' + p.data.amount + ' 额度');
        } else { throw new Error(p.message || ('HTTP ' + r.status)); }
      } catch (error) { failed++; console.error(account.name + ': ' + error.message); }
    }
    console.log('新签 ' + ok + ' · 已签 ' + already + ' · 失败 ' + failed + '，回项目同步状态');
    return;
  }
  const needsTurnstile = C.turnstile_enabled !== false;
  if (needsTurnstile && !C.site_key) { console.error('未拿到 sitekey，请重新生成签到脚本'); return; }
  if (needsTurnstile && !window.turnstile) {
    await new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js';
      script.onload = resolve; script.onerror = reject;
      document.head.appendChild(script);
    });
    await new Promise(resolve => setTimeout(resolve, 1500));
  }
  const box = document.createElement('div');
  box.style.cssText = 'position:fixed;right:12px;bottom:12px;z-index:99999;background:#fff;padding:8px;border-radius:8px;box-shadow:0 2px 12px rgba(0,0,0,.3)';
  document.body.appendChild(box);
  let widget = null, seq = 0, pending = null;
  const settle = (s, error, token) => {
    if (s !== seq || !pending) return;
    const p = pending; pending = null;
    error ? p.reject(new Error(error)) : p.resolve(token);
  };
  const getToken = () => {
    if (!needsTurnstile) return Promise.resolve('');
    const s = ++seq;
    return new Promise((resolve, reject) => {
      pending = { resolve, reject };
      if (widget === null) {
        widget = turnstile.render(box, {
          sitekey: C.site_key,
          callback: token => settle(seq, null, token),
          'error-callback': error => settle(seq, 'Turnstile 错误 ' + error),
          'timeout-callback': () => settle(seq, 'Turnstile 超时'),
        });
      } else { turnstile.reset(widget); }
      setTimeout(() => settle(s, 'Turnstile 30s 超时'), 30000);
    });
  };
  let ok = 0, already = 0, failed = 0;
  try {
    for (const account of C.accounts) {
      try {
        const token = await getToken();
        const headers = { Authorization: 'Bearer ' + account.access_token, Accept: 'application/json' };
        let url = C.path;
        const options = { method: 'POST', credentials: 'omit', headers };
        if (C.type === 'sub2api') {
          headers['Content-Type'] = 'application/json';
          options.body = JSON.stringify({ turnstile_token: token });
        } else {
          if (C.api_user_key) headers[C.api_user_key] = account.user_id;
          if (token) url += '?turnstile=' + encodeURIComponent(token);
        }
        const response = await fetch(url, options);
        const data = await response.json();
        const success = response.ok && (C.type === 'sub2api' ? data.code === 0 && data.data : data.success);
        const message = String(data.message || '');
        const done = response.ok && (C.type === 'sub2api' ? data.code === 0 && data.data?.already_checked_in : message.includes('已签') || /already (checked[ -]in|signed)/i.test(message));
        if (done) { already++; console.log(account.name + ': 今日已签到'); }
        else if (success) { ok++; console.log(account.name + ': 签到成功'); }
        else { failed++; console.warn(account.name + ': ' + (data.message || ('HTTP ' + response.status))); }
      } catch (error) { failed++; console.error(account.name + ': ' + error.message); }
    }
  } finally {
    try { if (widget !== null) turnstile.remove(widget); } catch {}
    box.remove();
  }
  console.log('新签 ' + ok + ' · 已签 ' + already + ' · 失败 ' + failed + '，回项目同步状态');
})();
