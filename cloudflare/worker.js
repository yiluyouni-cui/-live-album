/**
 * 时间的朋友 2027 · 河南医药人分会场 — 来宾照片公网直传与审核服务
 * 单文件 Cloudflare Worker：上传页 + 审核台 + KV 暂存 + GitHub 合入
 *
 * 绑定：KV namespace = ALBUM_INBOX
 * Secrets：ADMIN_PASS, GITHUB_TOKEN, GITHUB_OWNER, GITHUB_REPO, GITHUB_BRANCH
 * 可选 Secret：UPLOAD_PASS（来宾上传口令，留空则不设门槛）
 */

const EVENT_TITLE = '时间的朋友 2027 · 河南医药人分会场';
const ALBUM_URL = 'https://yiluyouni-cui.github.io/-live-album/';
const SECTIONS = ['签到', '破冰', '演讲', '圆桌', '晚餐', '抽奖', '跨年'];
const TTL = 60 * 60 * 24 * 7; // 暂存 7 天自动清理

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;
    try {
      if (path === '/' || path === '/index.html') return html(renderUploadHtml(env));
      if (path === '/admin') return html(ADMIN_HTML.replace(/__SECTIONS__/g, JSON.stringify(SECTIONS)));
      if (path === '/api/health') return json({ ok: true, event: EVENT_TITLE, sections: SECTIONS });
      if (path === '/api/upload' && request.method === 'POST') return handleUpload(request, env);
      if (path === '/api/pending') return handlePending(request, env, url);
      if (path === '/api/thumb') return handleThumb(request, env, url);
      if (path === '/api/approve' && request.method === 'POST') return handleApprove(request, env);
      if (path === '/api/reject' && request.method === 'POST') return handleReject(request, env);
      return new Response('Not Found', { status: 404 });
    } catch (e) {
      return json({ ok: false, error: String((e && e.message) || e) }, { status: 500 });
    }
  }
};

function json(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' }
  });
}
function html(body) {
  return new Response(body, {
    headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' }
  });
}
function utf8ToBase64(str) {
  const bytes = new TextEncoder().encode(str);
  let out = '';
  for (let i = 0; i < bytes.length; i += 0x8000) {
    out += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  }
  return btoa(out);
}
function base64ToBytes(b64) {
  const bin = atob(b64);
  const arr = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
  return arr;
}
function checkAdmin(request, env, url) {
  const pass = request.headers.get('X-Admin-Pass') || url.searchParams.get('pass') || '';
  return Boolean(env.ADMIN_PASS) && pass === env.ADMIN_PASS;
}
function ghHeaders(env) {
  return {
    Authorization: 'Bearer ' + env.GITHUB_TOKEN,
    Accept: 'application/vnd.github+json',
    'User-Agent': 'live-album-worker'
  };
}
async function ghGet(path, env) {
  const u = 'https://api.github.com/repos/' + env.GITHUB_OWNER + '/' + env.GITHUB_REPO +
    '/contents/' + path + '?ref=' + encodeURIComponent(env.GITHUB_BRANCH || 'main');
  const r = await fetch(u, { headers: ghHeaders(env) });
  if (r.status === 404) return null;
  if (!r.ok) throw new Error('GitHub 读取 ' + path + ' 失败: ' + r.status + ' ' + (await r.text()).slice(0, 200));
  return await r.json();
}
async function ghPut(path, env, contentB64, sha, message) {
  const body = { message, content: contentB64, branch: env.GITHUB_BRANCH || 'main' };
  if (sha) body.sha = sha;
  const r = await fetch('https://api.github.com/repos/' + env.GITHUB_OWNER + '/' + env.GITHUB_REPO +
    '/contents/' + path, {
    method: 'PUT',
    headers: Object.assign({ 'Content-Type': 'application/json' }, ghHeaders(env)),
    body: JSON.stringify(body)
  });
  if (!r.ok) throw new Error('GitHub 写入 ' + path + ' 失败: ' + r.status + ' ' + (await r.text()).slice(0, 300));
  return await r.json();
}

async function handleUpload(request, env) {
  const raw = await request.text();
  if (raw.length > 6 * 1024 * 1024) return json({ ok: false, error: '图片过大，请让系统压缩后再试' }, 413);
  let body;
  try { body = JSON.parse(raw); } catch (e) { return json({ ok: false, error: '请求格式错误' }, 400); }

  if (env.UPLOAD_PASS && body.pass !== env.UPLOAD_PASS) {
    return json({ ok: false, error: '上传口令不正确' }, 403);
  }
  const m = /^data:image\/(webp|jpeg|png);base64,([A-Za-z0-9+/=]+)$/.exec(body.dataUrl || '');
  if (!m) return json({ ok: false, error: '仅支持压缩后的 WebP / JPEG / PNG 图片' }, 400);
  const b64 = m[2];
  if (b64.length > 5 * 1024 * 1024) return json({ ok: false, error: '图片过大（上限约 3.5MB）' }, 413);
  if (b64.length < 200) return json({ ok: false, error: '图片内容无效' }, 400);

  // 简易限流：同一 IP 每分钟最多 30 张
  const ip = request.headers.get('CF-Connecting-IP') || 'unknown';
  const minute = new Date().toISOString().slice(0, 16);
  const rateKey = 'rate/' + ip + '/' + minute;
  const cnt = Number((await env.ALBUM_INBOX.get(rateKey)) || 0) + 1;
  if (cnt > 30) return json({ ok: false, error: '上传太频繁，请稍后再试' }, 429);
  await env.ALBUM_INBOX.put(rateKey, String(cnt), { expirationTtl: 180 });

  const sha256 = String(body.sha256 || '').slice(0, 64);
  if (sha256 && /^[0-9a-f]{64}$/.test(sha256)) {
    const dup = await env.ALBUM_INBOX.get('hash/' + sha256);
    if (dup) return json({ ok: true, duplicate: true, message: '该照片已上传，请勿重复提交' });
  }

  const id = 'g-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8);
  const section = SECTIONS.includes(body.section) ? body.section : SECTIONS[0];
  const meta = {
    id,
    section,
    caption: String(body.caption || '').slice(0, 80),
    author: String(body.author || '来宾投稿').slice(0, 30),
    w: Number(body.w) || 0,
    h: Number(body.h) || 0,
    sha256,
    mime: m[1] === 'jpeg' ? 'image/jpeg' : 'image/webp',
    size: Math.round(b64.length * 0.75),
    time: new Date().toISOString()
  };
  await env.ALBUM_INBOX.put('img/' + id, b64, { expirationTtl: TTL });
  await env.ALBUM_INBOX.put('meta/' + id, JSON.stringify(meta), { expirationTtl: TTL });
  if (sha256 && /^[0-9a-f]{64}$/.test(sha256)) {
    await env.ALBUM_INBOX.put('hash/' + sha256, id, { expirationTtl: TTL });
  }
  return json({ ok: true, id, message: '上传成功，等待工作人员审核上墙' });
}

async function handlePending(request, env, url) {
  if (!checkAdmin(request, env, url)) return json({ ok: false, error: '管理员口令不正确' }, 401);
  const list = await env.ALBUM_INBOX.list({ prefix: 'meta/' });
  const items = await Promise.all(list.keys.map(async k => {
    const txt = await env.ALBUM_INBOX.get(k.name);
    try { return JSON.parse(txt || '{}'); } catch (e) { return null; }
  }));
  items.sort((a, b) => String(b.time).localeCompare(String(a.time)));
  return json({ ok: true, count: items.length, items: items.filter(Boolean) });
}

async function handleThumb(request, env, url) {
  if (!checkAdmin(request, env, url)) return new Response('Unauthorized', { status: 401 });
  const id = String(url.searchParams.get('id') || '').replace(/[^a-zA-Z0-9_-]/g, '');
  const b64 = await env.ALBUM_INBOX.get('img/' + id);
  if (!b64) return new Response('Not Found', { status: 404 });
  const meta = JSON.parse((await env.ALBUM_INBOX.get('meta/' + id)) || '{}');
  return new Response(base64ToBytes(b64), {
    headers: { 'Content-Type': meta.mime || 'image/webp', 'Cache-Control': 'no-store' }
  });
}

async function handleReject(request, env) {
  if (!env.ADMIN_PASS || request.headers.get('X-Admin-Pass') !== env.ADMIN_PASS) {
    return json({ ok: false, error: '口令不正确' }, 401);
  }
  const body = await request.json().catch(() => ({}));
  const ids = Array.isArray(body.ids) ? body.ids : (body.id ? [body.id] : []);
  for (const raw of ids) {
    const id = String(raw).replace(/[^a-zA-Z0-9_-]/g, '');
    if (!id) continue;
    const meta = JSON.parse((await env.ALBUM_INBOX.get('meta/' + id)) || '{}');
    await env.ALBUM_INBOX.delete('img/' + id);
    await env.ALBUM_INBOX.delete('meta/' + id);
    if (meta.sha256) await env.ALBUM_INBOX.delete('hash/' + meta.sha256);
  }
  return json({ ok: true, removed: ids.length });
}

async function handleApprove(request, env) {
  const pass = request.headers.get('X-Admin-Pass') || '';
  if (!env.ADMIN_PASS || pass !== env.ADMIN_PASS) return json({ ok: false, error: '管理员口令不正确' }, 401);
  const body = await request.json().catch(() => ({}));
  const ids = Array.isArray(body.ids) ? body.ids : (body.id ? [body.id] : []);
  const overrides = body.overrides || {};
  if (!ids.length) return json({ ok: false, error: '未选择照片' }, 400);

  // 读取仓库当前配置与清单
  let cfgFile = await ghGet('config.json', env);
  let pjFile = await ghGet('data/photos.json', env);
  let bundleFile = await ghGet('data/album-data.js', env);
  if (!cfgFile || !pjFile) throw new Error('仓库缺少 config.json 或 data/photos.json');
  const config = JSON.parse(decodeB64Utf8(cfgFile.content));
  const photos = JSON.parse(decodeB64Utf8(pjFile.content)).photos || [];
  const existingIds = new Set(photos.map(p => p.id));
  const existingSha = new Set(photos.map(p => p.sha256).filter(Boolean));
  let pjSha = pjFile.sha;
  let bundleSha = bundleFile ? bundleFile.sha : null;
  let added = 0;
  const errors = [];

  for (const raw of ids) {
    const id = String(raw).replace(/[^a-zA-Z0-9_-]/g, '');
    if (!id) continue;
    const b64 = await env.ALBUM_INBOX.get('img/' + id);
    const metaTxt = await env.ALBUM_INBOX.get('meta/' + id);
    if (!b64 || !metaTxt) { errors.push(id + ': 暂存已过期'); continue; }
    const meta = JSON.parse(metaTxt);
    if (meta.sha256 && existingSha.has(meta.sha256)) {
      errors.push(id + ': 与已上墙照片重复');
      await env.ALBUM_INBOX.delete('img/' + id);
      await env.ALBUM_INBOX.delete('meta/' + id);
      continue;
    }
    const ov = overrides[id] || {};
    let pid = 'p-' + new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14) + '-' + String(added + 1).padStart(2, '0');
    while (existingIds.has(pid)) pid += 'x';
    const ext = meta.mime === 'image/jpeg' ? 'jpg' : 'webp';
    const rel = 'photos/' + pid + '.' + ext;
    await ghPut(rel, env, b64, null, '上墙来宾照片 ' + pid);
    const entry = {
      id: pid,
      file: rel,
      w: meta.w || 0,
      h: meta.h || 0,
      section: ov.section || meta.section || SECTIONS[0],
      caption: ov.caption !== undefined ? ov.caption : (meta.caption || meta.author || '来宾投稿'),
      author: meta.author || '来宾投稿',
      source: 'guest',
      time: new Date().toISOString(),
      sha256: meta.sha256 || ''
    };
    photos.push(entry);
    existingIds.add(pid);
    if (meta.sha256) existingSha.add(meta.sha256);
    const pj = await ghPut('data/photos.json', env, utf8ToBase64(JSON.stringify({ updatedAt: entry.time, photos }, null, 2) + '\n'), pjSha, '更新照片清单 +1');
    pjSha = pj.content.sha;
    await env.ALBUM_INBOX.delete('img/' + id);
    await env.ALBUM_INBOX.delete('meta/' + id);
    if (meta.sha256) await env.ALBUM_INBOX.delete('hash/' + meta.sha256);
    added++;
  }

  if (added > 0) {
    const updatedAt = new Date().toISOString();
    const bundle = '/* 自动生成，请勿手改；修改 config.json 或 data/photos.json 后运行 tools/sync.py */\n' +
      'window.ALBUM_DATA = ' + JSON.stringify({ config, photos, updatedAt }) + ';\n';
    const b = await ghPut('data/album-data.js', env, utf8ToBase64(bundle), bundleSha, '重建运行时数据包 +' + added);
    bundleSha = b.content.sha;
  }
  return json({ ok: true, added, total: photos.length, errors });
}

function decodeB64Utf8(b64) {
  return new TextDecoder().decode(base64ToBytes(String(b64 || '').replace(/\s/g, '')));
}
function renderUploadHtml(env) {
  return UPLOAD_HTML
    .replace(/__SECTIONS__/g, JSON.stringify(SECTIONS))
    .replace(/__ALBUM_URL__/g, ALBUM_URL)
    .replace(/__UPLOAD_PASS_REQUIRED__/g, env.UPLOAD_PASS ? 'true' : 'false');
}

/* ==================== 来宾上传页 ==================== */
const UPLOAD_HTML = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#FAF6EE">
<title>现场照片上传 · 时间的朋友 2027</title>
<style>
:root{--bg:#FAF6EE;--surface:#FFFDF9;--ink:#13294B;--accent:#E8622A;--accent2:#0E3B8C;--muted:#6B7280;--line:#E6DFD2}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;padding:0 0 40px}
.top{height:5px;background:linear-gradient(90deg,var(--accent2) 0 70%,var(--accent) 70% 100%)}
.wrap{max-width:560px;margin:0 auto;padding:22px 18px}
.brand{display:flex;align-items:center;gap:10px;margin-bottom:14px}
.brand .dot{width:8px;height:8px;border-radius:50%;background:var(--accent);box-shadow:0 0 0 4px rgba(232,98,42,.15)}
.brand span{font-size:11px;font-weight:700;letter-spacing:.14em;color:var(--accent2)}
h1{font-size:24px;line-height:1.3;margin:0 0 6px;font-weight:800}
.sub{color:var(--muted);font-size:13px;margin:0 0 20px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:18px;margin-bottom:14px;box-shadow:0 6px 20px rgba(19,41,75,.05)}
.label{font-size:12px;font-weight:700;color:var(--accent2);letter-spacing:.06em;margin:0 0 10px}
.tabs{display:flex;flex-wrap:wrap;gap:7px}
.tab{border:1px solid var(--line);background:#fff;color:var(--ink);border-radius:999px;padding:6px 13px;font-size:13px;cursor:pointer}
.tab.on{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:700}
input[type=text],input[type=password]{width:100%;border:1px solid var(--line);border-radius:8px;padding:10px 12px;font-size:14px;background:#fff;color:var(--ink);outline:none}
input:focus{border-color:var(--accent)}
.row{display:flex;gap:10px;margin-top:12px}
.row>div{flex:1}
.pick{display:block;border:2px dashed var(--accent);border-radius:12px;background:rgba(232,98,42,.04);padding:26px 14px;text-align:center;cursor:pointer;transition:.2s}
.pick:active{background:rgba(232,98,42,.1)}
.pick .ico{font-size:32px;line-height:1;margin-bottom:8px}
.pick b{display:block;font-size:16px;color:var(--accent)}
.pick small{color:var(--muted);font-size:12px}
#files{display:none}
.bar{height:6px;background:var(--line);border-radius:99px;overflow:hidden;margin:14px 0 8px;display:none}
.bar>i{display:block;height:100%;background:var(--accent);width:0;transition:width .2s}
.log{font-size:12px;color:var(--muted);margin-top:8px;min-height:20px}
.log .ok{color:#1B7A4B}.log .err{color:#C0392B}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;border:0;border-radius:8px;padding:11px 18px;font-size:14px;font-weight:700;cursor:pointer;background:var(--accent);color:#fff;width:100%}
.btn:disabled{opacity:.5;cursor:default}
.foot{text-align:center;font-size:12px;color:var(--muted);margin-top:18px}
.foot a{color:var(--accent2);font-weight:700;text-decoration:none}
.tip{font-size:12px;color:var(--muted);margin:10px 0 0}
</style>
</head>
<body>
<div class="top"></div>
<div class="wrap">
  <div class="brand"><span class="dot"></span><span>LIVE PHOTO UPLOAD</span></div>
  <h1>把此刻传上墙</h1>
  <p class="sub">时间的朋友 2027 · 河南医药人分会场｜照片经工作人员审核后，约 10 秒出现在直播相册</p>

  <div class="card">
    <p class="label">1 · 选择环节</p>
    <div class="tabs" id="tabs"></div>
    <div class="row">
      <div><p class="label" style="margin-top:14px">2 · 昵称（选填）</p><input type="text" id="author" maxlength="20" placeholder="如：张经理"></div>
      <div><p class="label" style="margin-top:14px">3 · 一句话说明（选填）</p><input type="text" id="caption" maxlength="60" placeholder="如：开场合影"></div>
    </div>
    <div id="uploadPassBox" style="display:none;margin-top:12px"><p class="label">上传口令</p><input type="password" id="uploadPass" placeholder="现场工作人员提供"></div>
  </div>

  <div class="card">
    <p class="label">4 · 选择或拍摄照片（可多选）</p>
    <label class="pick" for="files">
      <div class="ico">＋</div>
      <b>点击选择照片 / 拍照</b>
      <small>自动压缩至 1600px，支持多张，单张不超过 12MB</small>
    </label>
    <input type="file" id="files" accept="image/*" multiple>
    <div class="bar" id="bar"><i></i></div>
    <div class="log" id="log">等待选择照片</div>
    <button class="btn" id="start" style="display:none;margin-top:10px" disabled>开始上传</button>
    <p class="tip">请勿上传含敏感信息的画面；照片将用于活动相册公开展示。</p>
  </div>

  <div class="foot">已有照片？<a href="__ALBUM_URL__" target="_blank">查看直播相册 →</a></div>
</div>
<script>
var SECTIONS = __SECTIONS__;
var ALBUM_URL = '__ALBUM_URL__';
var selected = [];
var section = SECTIONS[0];
var passRequired = __UPLOAD_PASS_REQUIRED__;

function guessSection(){
  var d = new Date(), m = d.getHours()*60 + d.getMinutes();
  if(m < 16*60) return '签到';
  if(m < 16*60+30) return '破冰';
  if(m < 18*60+30) return '演讲';
  if(m < 19*60) return '圆桌';
  if(m < 20*60+10) return '晚餐';
  if(m < 20*60+25) return '抽奖';
  return '跨年';
}
function renderTabs(){
  var box = document.getElementById('tabs');
  box.innerHTML = '';
  SECTIONS.forEach(function(s){
    var b = document.createElement('button');
    b.className = 'tab' + (s===section?' on':'');
    b.textContent = s;
    b.onclick = function(){ section = s; renderTabs(); };
    box.appendChild(b);
  });
}
section = guessSection();
renderTabs();
if(passRequired) document.getElementById('uploadPassBox').style.display = '';

function sha256Hex(buf){
  return crypto.subtle.digest('SHA-256', buf).then(function(h){
    return Array.prototype.map.call(new Uint8Array(h), function(x){ return ('0'+x.toString(16)).slice(-2); }).join('');
  });
}
function compress(file){
  return new Promise(function(resolve, reject){
    var reader = new FileReader();
    reader.onerror = function(){ reject(new Error('读取文件失败')); };
    reader.onload = function(){
      var img = new Image();
      img.onerror = function(){ reject(new Error('图片解析失败')); };
      img.onload = function(){
        var max = 1600, w = img.naturalWidth, h = img.naturalHeight;
        var scale = Math.min(1, max / Math.max(w, h));
        var cw = Math.round(w*scale), ch = Math.round(h*scale);
        var cv = document.createElement('canvas');
        cv.width = cw; cv.height = ch;
        var ctx = cv.getContext('2d');
        ctx.drawImage(img, 0, 0, cw, ch);
        var dataUrl = cv.toDataURL('image/webp', 0.82);
        if(dataUrl.indexOf('data:image/webp') !== 0) dataUrl = cv.toDataURL('image/jpeg', 0.84);
        sha256Hex(reader.result).then(function(sha){
          resolve({ dataUrl: dataUrl, w: cw, h: ch, sha256: sha, size: file.size });
        }).catch(function(){ resolve({ dataUrl: dataUrl, w: cw, h: ch, sha256: '', size: file.size }); });
      };
      img.src = reader.result;
    };
    reader.readAsArrayBuffer(file);
  });
}
function log(msg, cls){
  document.getElementById('log').innerHTML = '<span class="'+(cls||'')+'">'+msg+'</span>';
}
document.getElementById('files').addEventListener('change', function(e){
  var arr = Array.prototype.slice.call(e.target.files || []);
  if(!arr.length) return;
  log('正在压缩 ' + arr.length + ' 张照片…');
  var out = [];
  var chain = Promise.resolve();
  arr.forEach(function(f){
    chain = chain.then(function(){
      if(f.size > 12*1024*1024) throw new Error(f.name + ' 超过 12MB');
      return compress(f);
    }).then(function(r){ out.push(r); }).catch(function(err){ log('跳过 ' + f.name + '：' + err.message, 'err'); });
  });
  chain.then(function(){
    selected = out;
    var btn = document.getElementById('start');
    btn.style.display = out.length ? '' : 'none';
    btn.disabled = !out.length;
    btn.textContent = '上传 ' + out.length + ' 张照片';
    log('已就绪 ' + out.length + ' 张，点击按钮上传');
  });
});
document.getElementById('start').onclick = function(){
  var btn = this;
  btn.disabled = true;
  var bar = document.getElementById('bar');
  bar.style.display = 'block';
  var author = document.getElementById('author').value.trim();
  var caption = document.getElementById('caption').value.trim();
  var pass = document.getElementById('uploadPass').value.trim();
  var ok = 0, dup = 0, fail = [];
  var chain = Promise.resolve();
  selected.forEach(function(item, i){
    chain = chain.then(function(){
      var payload = {
        dataUrl: item.dataUrl, w: item.w, h: item.h, sha256: item.sha256,
        section: section, caption: caption, author: author || '来宾投稿', pass: pass
      };
      return fetch('/api/upload', {
        method: 'POST', headers: { 'Content-Type':'application/json' }, body: JSON.stringify(payload)
      }).then(function(r){ return r.json(); }).then(function(j){
        if(j.ok && j.duplicate) dup++;
        else if(j.ok) ok++;
        else fail.push(j.error || '上传失败');
      }).catch(function(){ fail.push('网络异常'); });
    }).then(function(){
      bar.firstElementChild.style.width = Math.round((i+1)/selected.length*100) + '%';
      log('上传中 ' + (i+1) + '/' + selected.length);
    });
  });
  chain.then(function(){
    btn.textContent = '上传完成';
    var msg = '成功 ' + ok + ' 张' + (dup ? '，重复跳过 ' + dup + ' 张' : '') + (fail.length ? '，失败 ' + fail.length + ' 张（'+fail[0]+'）' : '');
    log(msg + '。请等待审核上墙', fail.length ? 'err' : 'ok');
    selected = [];
    document.getElementById('files').value = '';
  });
};
</script>
</body>
</html>`;

/* ==================== 管理员审核台 ==================== */
const ADMIN_HTML = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>审核台 · 时间的朋友 2027</title>
<style>
:root{--bg:#FAF6EE;--surface:#FFFDF9;--ink:#13294B;--accent:#E8622A;--accent2:#0E3B8C;--muted:#6B7280;--line:#E6DFD2}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;padding:0 0 40px}
.top{height:5px;background:linear-gradient(90deg,var(--accent2) 0 70%,var(--accent) 70% 100%)}
.wrap{max-width:1080px;margin:0 auto;padding:22px 18px}
h1{font-size:22px;margin:0 0 4px}
.sub{color:var(--muted);font-size:13px;margin:0 0 18px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:16px;margin-bottom:14px}
.inline{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
input,select{border:1px solid var(--line);border-radius:8px;padding:8px 10px;font-size:13px;background:#fff;color:var(--ink)}
.btn{border:0;border-radius:8px;padding:9px 15px;font-size:13px;font-weight:700;cursor:pointer;background:var(--accent);color:#fff}
.btn.sec{background:var(--accent2)}
.btn.ghost{background:#fff;color:var(--ink);border:1px solid var(--line)}
.btn:disabled{opacity:.5}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:14px}
.item{background:var(--surface);border:1px solid var(--line);border-radius:10px;overflow:hidden}
.item img{width:100%;height:160px;object-fit:cover;display:block;background:#eee}
.item .body{padding:10px}
.item .meta{font-size:11px;color:var(--muted);margin-bottom:8px}
.item select,.item input{width:100%;margin-bottom:6px}
.msg{font-size:13px;margin:10px 0;color:var(--accent2)}
.empty{padding:40px;text-align:center;color:var(--muted)}
</style>
</head>
<body>
<div class="top"></div>
<div class="wrap">
  <h1>来宾照片审核台</h1>
  <p class="sub">通过的照片将直接写入 GitHub 仓库，直播相册约 10 秒后自动刷新上墙</p>
  <div class="card inline">
    <input type="password" id="pass" placeholder="管理员口令" style="min-width:180px">
    <button class="btn sec" id="load">加载待审</button>
    <button class="btn" id="approve" disabled>通过所选</button>
    <button class="btn ghost" id="reject" disabled>删除所选</button>
    <span id="count" style="margin-left:auto;color:var(--muted)"></span>
  </div>
  <div class="msg" id="msg"></div>
  <div class="grid" id="grid"></div>
</div>
<script>
var SECTIONS = __SECTIONS__;
var items = [];
var pass = sessionStorage.getItem('album_admin_pass') || '';
document.getElementById('pass').value = pass;
function setMsg(t){ document.getElementById('msg').textContent = t; }
function headers(){ return { 'X-Admin-Pass': pass }; }
function load(){
  pass = document.getElementById('pass').value.trim();
  sessionStorage.setItem('album_admin_pass', pass);
  setMsg('正在加载…');
  fetch('/api/pending', { headers: headers() }).then(function(r){ return r.json(); }).then(function(j){
    if(!j.ok){ setMsg(j.error || '加载失败'); return; }
    items = j.items || [];
    document.getElementById('count').textContent = '待审 ' + items.length + ' 张';
    render();
    setMsg('');
  }).catch(function(){ setMsg('网络异常'); });
}
function render(){
  var grid = document.getElementById('grid');
  grid.innerHTML = '';
  if(!items.length){ grid.innerHTML = '<div class="empty">暂无待审照片</div>'; return; }
  items.forEach(function(it){
    var el = document.createElement('div');
    el.className = 'item';
    var img = document.createElement('img');
    img.src = '/api/thumb?id=' + encodeURIComponent(it.id) + '&pass=' + encodeURIComponent(pass);
    var body = document.createElement('div');
    body.className = 'body';
    var meta = document.createElement('div');
    meta.className = 'meta';
    meta.textContent = (it.author || '来宾') + ' · ' + (it.w||'?') + '×' + (it.h||'?') + ' · ' + Math.round((it.size||0)/1024) + 'KB';
    var cb = document.createElement('label');
    cb.style.cssText = 'display:flex;align-items:center;gap:6px;margin-bottom:8px;font-size:12px';
    var box = document.createElement('input');
    box.type = 'checkbox'; box.className = 'sel'; box.checked = true;
    cb.appendChild(box); cb.appendChild(document.createTextNode('选中'));
    var sel = document.createElement('select');
    sel.className = 'sec-sel';
    SECTIONS.forEach(function(s){
      var o = document.createElement('option'); o.value = s; o.textContent = s;
      if(s === it.section) o.selected = true;
      sel.appendChild(o);
    });
    var cap = document.createElement('input');
    cap.type = 'text'; cap.className = 'cap'; cap.value = it.caption || ''; cap.placeholder = '说明（选填）';
    body.appendChild(meta); body.appendChild(cb); body.appendChild(sel); body.appendChild(cap);
    el.appendChild(img); el.appendChild(body);
    grid.appendChild(el);
  });
}
function checkedIds(){
  var ids = [], overrides = {};
  Array.prototype.forEach.call(document.querySelectorAll('.item'), function(el, i){
    if(!el.querySelector('.sel').checked) return;
    var id = items[i].id;
    ids.push(id);
    overrides[id] = { section: el.querySelector('.sec-sel').value, caption: el.querySelector('.cap').value.trim() };
  });
  return { ids: ids, overrides: overrides };
}
document.getElementById('load').onclick = load;
document.getElementById('approve').onclick = function(){
  var c = checkedIds();
  if(!c.ids.length){ setMsg('请先勾选照片'); return; }
  setMsg('正在写入 ' + c.ids.length + ' 张照片，请勿关闭页面…');
  fetch('/api/approve', {
    method:'POST', headers: Object.assign({'Content-Type':'application/json'}, headers()),
    body: JSON.stringify(c)
  }).then(function(r){ return r.json(); }).then(function(j){
    if(!j.ok){ setMsg(j.error || '通过失败'); return; }
    setMsg('已上墙 ' + j.added + ' 张，相册现有 ' + j.total + ' 张' + (j.errors && j.errors.length ? '；提示：' + j.errors.join('；') : ''));
    load();
  }).catch(function(){ setMsg('网络异常'); });
};
document.getElementById('reject').onclick = function(){
  var c = checkedIds();
  if(!c.ids.length){ setMsg('请先勾选照片'); return; }
  if(!confirm('确认删除所选 ' + c.ids.length + ' 张待审照片？')) return;
  fetch('/api/reject', {
    method:'POST', headers: Object.assign({'Content-Type':'application/json'}, headers()),
    body: JSON.stringify({ ids: c.ids })
  }).then(function(r){ return r.json(); }).then(function(j){
    setMsg('已删除 ' + j.removed + ' 张');
    load();
  }).catch(function(){ setMsg('网络异常'); });
};
document.addEventListener('change', function(){
  var n = document.querySelectorAll('.sel:checked').length;
  document.getElementById('approve').disabled = !n;
  document.getElementById('reject').disabled = !n;
});
if(pass) load();
</script>
</body>
</html>`;
