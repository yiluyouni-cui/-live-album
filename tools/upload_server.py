#!/usr/bin/env python3
"""直播相册 · 会场局域网直传服务（零第三方依赖，断外网可用）

用法：
  python3 tools/upload_server.py --admin-pass "审核口令"
  python3 tools/upload_server.py --port 8080 --admin-pass "审核口令" [--upload-pass "来宾口令"]

启动后自动：
  1. 检测本机局域网 IP，打印来宾访问地址
  2. 更新 config.json 的 submitUrl 与 qr-submit.png / qr-submit-card.png，重建 album-data.js
  3. 提供手机上传页 /、审核台 /admin、待审图 /inbox/<文件名>

来宾扫码 → 选图（前端压至 1600px WebP）→ 落到 inbox/ → 管理员在 /admin 勾选通过
→ 调用 sync.py --ingest 合入并重建数据包 → 相册 10 秒刷新上墙；可选一键 push 上线。
"""
import argparse
import base64
import csv
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, unquote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INBOX = os.path.join(ROOT, "inbox")
META = os.path.join(INBOX, ".meta.json")
CONFIG = os.path.join(ROOT, "config.json")
PHOTOS_JSON = os.path.join(ROOT, "data", "photos.json")
SYNC = os.path.join(ROOT, "tools", "sync.py")
MAX_BODY = 18 * 1024 * 1024

STATE = {
    "port": 8080,
    "admin_pass": "",
    "upload_pass": "",
    "auto_push": False,
    "lan_ip": "127.0.0.1",
    "lock": threading.Lock(),
}


def now_iso():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def detect_lan_ip():
    """优先选 192.168.x.x / 10.x.x.x / 172.16-31.x.x，避开 169.254 无效地址"""
    candidates = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        candidates.append(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            candidates.append(info[4][0])
    except Exception:
        pass

    def score(ip):
        if ip.startswith("192.168.") or ip.startswith("10."):
            return 0
        parts = ip.split(".")
        if len(parts) == 4 and parts[0] == "172" and parts[1].isdigit() and 16 <= int(parts[1]) <= 31:
            return 1
        return 2

    valid = [ip for ip in candidates
             if not ip.startswith("127.") and not ip.startswith("169.254.") and ip]
    return sorted(valid, key=score)[0] if valid else "127.0.0.1"


def read_meta():
    with STATE["lock"]:
        return load_json(META, {})


def write_meta(meta):
    with STATE["lock"]:
        save_json(META, meta)


def known_hashes():
    hashes = set()
    data = load_json(PHOTOS_JSON, {"photos": []})
    for p in data.get("photos", []):
        if p.get("sha256"):
            hashes.add(p["sha256"])
    for m in read_meta().values():
        if m.get("sha256"):
            hashes.add(m["sha256"])
    return hashes


def refresh_qr(url):
    """更新投稿二维码与配置，使相册页按钮与桌牌都指向局域网上传页"""
    try:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import make_qr
        cfg = load_json(CONFIG, {})
        f = cfg.setdefault("features", {})
        f["submitUrl"] = url
        f["submitQr"] = "qr-submit.png"
        save_json(CONFIG, cfg)
        make_qr.qr_card(url, "扫码投稿 · 审核后上墙", "提交现场照片，工作人员审核后自动出现",
                        False, os.path.join(ROOT, "qr-submit.png"), plain=True)
        make_qr.qr_card(url, "扫码投稿 · 审核后上墙", "提交现场照片，工作人员审核后自动出现",
                        False, os.path.join(ROOT, "qr-submit-card.png"))
        subprocess.run([sys.executable, SYNC], cwd=ROOT, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("[二维码] 已更新 qr-submit.png / qr-submit-card.png ->", url)
    except Exception as e:
        print("[二维码] 生成失败（不影响上传服务）:", e, file=sys.stderr)


UPLOAD_HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>现场照片上传 · 时间的朋友 2027</title>
<style>
:root{--bg:#FAF6EE;--surface:#FFFDF9;--ink:#13294B;--accent:#E8622A;--blue:#0E3B8C;--muted:#6B7280;--line:#E6DFD2}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;padding:0 0 40px}
.top{background:var(--blue);color:#fff;padding:22px 18px 20px;position:relative}
.top:after{content:"";position:absolute;left:0;right:0;bottom:0;height:4px;background:var(--accent)}
.top h1{margin:0;font-size:23px;letter-spacing:.02em}.top p{margin:7px 0 0;font-size:12px;opacity:.86;line-height:1.6}
.wrap{max-width:520px;margin:0 auto;padding:18px}
.tip{background:#FFF3E8;border:1px solid #F6C9A8;color:#9A4418;border-radius:8px;padding:10px 12px;font-size:12px;line-height:1.6;margin-bottom:16px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:14px}
label{display:block;font-size:13px;font-weight:700;margin-bottom:8px}
input,select,textarea{width:100%;border:1px solid var(--line);border-radius:8px;padding:11px 12px;font-size:15px;background:#fff;color:var(--ink);font-family:inherit}
textarea{min-height:64px;resize:vertical}
.drop{border:2px dashed #C8BEA9;border-radius:10px;padding:26px 14px;text-align:center;background:#FFFBF4;cursor:pointer}
.drop:hover{border-color:var(--accent)}
.drop b{display:block;font-size:15px;color:var(--blue);margin-bottom:6px}
.drop span{font-size:12px;color:var(--muted)}
.thumbs{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-top:12px}
.thumbs img{width:100%;aspect-ratio:1;object-fit:cover;border-radius:6px;border:1px solid var(--line)}
button{width:100%;background:var(--accent);color:#fff;border:0;border-radius:9px;padding:14px;font-size:16px;font-weight:700;cursor:pointer;font-family:inherit}
button:disabled{opacity:.5;cursor:not-allowed}
.log{margin-top:12px;font-size:13px;line-height:1.7;color:var(--muted)}
.log b{color:var(--blue)}
.foot{text-align:center;font-size:11px;color:var(--muted);margin-top:18px;line-height:1.7}
</style></head><body>
<div class="top"><h1>把此刻传上墙</h1><p>时间的朋友 2027 · 河南医药人分会场｜照片经工作人员审核后，约 10 秒出现在直播相册</p></div>
<div class="wrap">
  <div class="tip">如微信内无法打开，请点右上角「···」→「在浏览器中打开」，或连接会场 Wi-Fi 后直接用手机浏览器扫码。</div>
  <div class="card">
    <label>1 · 选择环节</label>
    <select id="section">__SECTIONS__</select>
  </div>
  <div class="card">
    <label>2 · 昵称（选填）</label>
    <input id="author" maxlength="30" placeholder="怎么称呼你">
    <label style="margin-top:14px">3 · 一句话说明（选填）</label>
    <textarea id="caption" maxlength="60" placeholder="例如：王法老师演讲现场"></textarea>
  </div>
  <div class="card">
    <label>4 · 选择或拍摄照片（可多选）</label>
    <div class="drop" id="drop"><b>＋ 点击选择照片 / 拍照</b><span>自动压缩至 1600px，支持多张，单张不超过 12MB</span></div>
    <input type="file" id="files" accept="image/*" multiple hidden>
    <div class="thumbs" id="thumbs"></div>
    <div style="margin-top:16px"><button id="send" disabled>上传照片</button></div>
    <div class="log" id="log"></div>
  </div>
  <div class="foot">请勿上传含敏感信息的画面；照片将用于活动相册公开展示。<br>现场直传 · 不依赖外网</div>
</div>
<script>
var files=[], busy=false;
var passRequired=__PASS_REQUIRED__;
var $=function(id){return document.getElementById(id)};
$('drop').onclick=function(){$('files').click()};
$('files').onchange=function(e){files=Array.prototype.slice.call(e.target.files||[]);showThumbs()};
function showThumbs(){var box=$('thumbs');box.innerHTML='';files.forEach(function(f){var u=URL.createObjectURL(f),im=document.createElement('img');im.src=u;box.appendChild(im)})}
function compress(file){
  return new Promise(function(resolve,reject){
    var reader=new FileReader();
    reader.onerror=function(){reject(new Error('读取失败'))};
    reader.onload=function(){
      var img=new Image();
      img.onerror=function(){reject(new Error('图片解析失败'))};
      img.onload=function(){
        var s=Math.min(1,1600/Math.max(img.width,img.height));
        var w=Math.max(1,Math.round(img.width*s)),h=Math.max(1,Math.round(img.height*s));
        var c=document.createElement('canvas');c.width=w;c.height=h;
        c.getContext('2d').drawImage(img,0,0,w,h);
        resolve(c.toDataURL('image/webp',0.82));
      };
      img.src=reader.result;
    };
    reader.readAsDataURL(file);
  });
}
$('send').onclick=async function(){
  if(!files.length||busy)return;
  busy=true;$('send').disabled=true;$('send').textContent='上传中…';
  var ok=0,fail=0;
  for(var i=0;i<files.length;i++){
    try{
      if(files[i].size>12*1024*1024)throw new Error('超过 12MB');
      var dataUrl=await compress(files[i]);
      var pass=passRequired?prompt('请输入来宾上传口令'):'';
      var res=await fetch('/api/upload',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({dataUrl:dataUrl,section:$('section').value,author:$('author').value.trim(),
          caption:$('caption').value.trim(),pass:pass||''})});
      var j=await res.json();
      if(j.ok)ok++;else throw new Error(j.error||'上传失败');
    }catch(e){fail++;$('log').innerHTML+='<div>✗ '+files[i].name+'：'+e.message+'</div>'}
  }
  $('log').innerHTML='<div><b>完成：'+ok+' 张成功'+(fail?'，'+fail+' 张失败':'')+'</b> · 等待工作人员审核后上墙</div>'+$('log').innerHTML;
  files=[];$('files').value='';showThumbs();
  busy=false;$('send').disabled=false;$('send').textContent='上传照片';
};
</script></body></html>"""

ADMIN_HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>审核台 · 时间的朋友 2027</title>
<style>
:root{--bg:#FAF6EE;--surface:#FFFDF9;--ink:#13294B;--accent:#E8622A;--blue:#0E3B8C;--muted:#6B7280;--line:#E6DFD2}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;padding:0 0 40px}
.top{background:var(--blue);color:#fff;padding:20px 18px}.top:after{content:"";position:absolute;left:0;right:0;bottom:0;height:4px;background:var(--accent)}
.top h1{margin:0;font-size:21px}.top p{margin:6px 0 0;font-size:12px;opacity:.86}
.wrap{max-width:960px;margin:0 auto;padding:18px}
.bar{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:14px;display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:16px}
input,select{font-family:inherit;font-size:14px;border:1px solid var(--line);border-radius:7px;padding:9px 10px;background:#fff;color:var(--ink)}
button{font-family:inherit;font-size:14px;font-weight:700;border:0;border-radius:7px;padding:10px 16px;cursor:pointer}
.b1{background:var(--accent);color:#fff}.b2{background:#B3292A;color:#fff}.b3{background:var(--blue);color:#fff}
button:disabled{opacity:.5;cursor:not-allowed}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:14px}
.item{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:10px}
.item img{width:100%;aspect-ratio:4/3;object-fit:cover;border-radius:6px;background:#eee}
.item .row{display:flex;align-items:center;gap:6px;margin:8px 0;font-size:12px;color:var(--muted)}
.item input[type=text]{width:100%;margin-bottom:6px;font-size:12px;padding:7px}
.item select{width:100%;font-size:12px;padding:7px}
.empty{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:36px;text-align:center;color:var(--muted)}
.msg{margin-top:12px;font-size:13px;color:var(--blue);white-space:pre-line;line-height:1.7}
label.ck{display:flex;align-items:center;gap:6px;font-size:13px;color:var(--ink)}
</style></head><body>
<div class="top"><h1>来宾照片审核台</h1><p>通过的照片将合入相册并重建数据包，本地相册约 10 秒刷新；勾选「同步上线」则一并推送 GitHub</p></div>
<div class="wrap">
  <div class="bar">
    <input id="pass" type="password" placeholder="审核台口令" style="width:160px">
    <button class="b3" id="load">加载待审</button>
    <button class="b1" id="approve">通过所选</button>
    <button class="b2" id="reject">删除所选</button>
    <label class="ck"><input type="checkbox" id="push" __PUSH_DEFAULT__> 同步上线</label>
    <span id="count" style="font-size:13px;color:var(--muted)"></span>
  </div>
  <div class="grid" id="grid"></div>
  <div class="msg" id="msg"></div>
</div>
<script>
var $=function(id){return document.getElementById(id)}, items=[];
var SECTIONS=__SECTIONS__;
function headers(){return {'Content-Type':'application/json','X-Admin-Pass':$('pass').value}}
$('load').onclick=async function(){
  try{
    var r=await fetch('/api/pending',{headers:headers()}),j=await r.json();
    if(!r.ok)throw new Error(j.error||'鉴权失败');
    items=j.items||[];render();
  }catch(e){$('msg').textContent='✗ '+e.message}
};
function render(){
  var g=$('grid');g.innerHTML='';$('count').textContent='待审 '+items.length+' 张';
  if(!items.length){g.innerHTML='<div class="empty">暂无待审照片</div>';return}
  items.forEach(function(it){
    var d=document.createElement('div');d.className='item';
    var opts=SECTIONS.map(function(s){return '<option'+(s===it.section?' selected':'')+'>'+s+'</option>'}).join('');
    d.innerHTML='<label class="row"><input type="checkbox" class="sel" checked> '+it.name+'</label>'
      +'<img src="'+it.url+'" alt="">'
      +'<div style="margin-top:8px"><select class="sec">'+opts+'</select></div>'
      +'<input type="text" class="cap" value="'+(it.caption||'').replace(/"/g,'&quot;')+'" placeholder="一句话说明">'
      +'<input type="text" class="aut" value="'+(it.author||'').replace(/"/g,'&quot;')+'" placeholder="昵称">';
    g.appendChild(d);
  });
}
function collect(){
  return items.map(function(it,idx){
    var d=$('grid').children[idx];
    return {name:it.name,section:d.querySelector('.sec').value,caption:d.querySelector('.cap').value.trim(),
      author:d.querySelector('.aut').value.trim(),selected:d.querySelector('.sel').checked};
  });
}
$('approve').onclick=async function(){
  var list=collect(),sel=list.filter(function(x){return x.selected});
  if(!sel.length){$('msg').textContent='请先勾选要通过的照片';return}
  if(!confirm('确认通过 '+sel.length+' 张照片？'))return;
  try{
    var r=await fetch('/api/approve',{method:'POST',headers:headers(),
      body:JSON.stringify({items:list,push:$('push').checked})}),j=await r.json();
    if(!r.ok)throw new Error(j.error||'操作失败');
    $('msg').textContent='✓ '+j.message;items=[];render();
  }catch(e){$('msg').textContent='✗ '+e.message}
};
$('reject').onclick=async function(){
  var list=collect(),sel=list.filter(function(x){return x.selected}).map(function(x){return x.name});
  if(!sel.length){$('msg').textContent='请先勾选要删除的照片';return}
  if(!confirm('确认删除 '+sel.length+' 张待审照片？'))return;
  try{
    var r=await fetch('/api/reject',{method:'POST',headers:headers(),body:JSON.stringify({names:sel})}),j=await r.json();
    if(!r.ok)throw new Error(j.error||'操作失败');
    $('msg').textContent='✓ '+j.message;items=[];render();
  }catch(e){$('msg').textContent='✗ '+e.message}
};
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("[%s] %s" % (self.address_string(), fmt % args))

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, text, code=200):
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return None
        return self.rfile.read(n) if n else b""

    def check_admin(self):
        h = self.headers.get("X-Admin-Pass") or ""
        return bool(STATE["admin_pass"]) and h == STATE["admin_pass"]

    def cfg(self):
        return load_json(CONFIG, {})

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        if path in ("/", "/index.html"):
            cfg = self.cfg()
            sections = cfg.get("sections") or ["签到", "演讲", "互动", "合影"]
            opts = "".join('<option value="%s">%s</option>' % (s, s) for s in sections)
            html = (UPLOAD_HTML
                    .replace("__SECTIONS__", opts)
                    .replace("__PASS_REQUIRED__", "true" if STATE["upload_pass"] else "false"))
            return self.send_html(html)
        if path == "/admin":
            cfg = self.cfg()
            html = (ADMIN_HTML
                    .replace("__SECTIONS__", json.dumps(cfg.get("sections") or [], ensure_ascii=False))
                    .replace("__PUSH_DEFAULT__", "checked" if STATE["auto_push"] else ""))
            return self.send_html(html)
        if path == "/api/pending":
            if not self.check_admin():
                return self.send_json({"ok": False, "error": "审核口令不正确"}, 401)
            meta = read_meta()
            items = [{"name": k, "url": "/inbox/" + k, **v} for k, v in sorted(meta.items())]
            return self.send_json({"ok": True, "items": items})
        if path == "/api/health":
            return self.send_json({"ok": True, "lan": "http://%s:%d/" % (STATE["lan_ip"], STATE["port"]),
                                   "pending": len(read_meta())})
        if path.startswith("/inbox/"):
            name = os.path.basename(path[len("/inbox/"):])
            fp = os.path.join(INBOX, name)
            if not name or not os.path.isfile(fp):
                return self.send_json({"ok": False, "error": "Not Found"}, 404)
            with open(fp, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/webp")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_json({"ok": False, "error": "Not Found"}, 404)

    def do_POST(self):
        path = unquote(urlparse(self.path).path)
        raw = self.read_body()
        if raw is None:
            return self.send_json({"ok": False, "error": "请求体过大"}, 413)
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            return self.send_json({"ok": False, "error": "请求格式错误"}, 400)

        if path == "/api/upload":
            if STATE["upload_pass"] and body.get("pass") != STATE["upload_pass"]:
                return self.send_json({"ok": False, "error": "来宾上传口令不正确"}, 401)
            url = str(body.get("dataUrl") or "")
            if not url.startswith("data:image/"):
                return self.send_json({"ok": False, "error": "缺少图片数据"}, 400)
            try:
                b64 = url.split(",", 1)[1]
                img = base64.b64decode(b64, validate=True)
            except Exception:
                return self.send_json({"ok": False, "error": "图片解码失败"}, 400)
            if len(img) > 12 * 1024 * 1024 or len(img) < 100:
                return self.send_json({"ok": False, "error": "图片大小异常"}, 400)
            if not (img[:4] == b"RIFF" and img[8:12] == b"WEBP") and not img[:3] == b"\xff\xd8\xff" and not img[:8] == b"\x89PNG\r\n\x1a\n":
                return self.send_json({"ok": False, "error": "仅支持 WebP / JPEG / PNG"}, 400)
            h = hashlib.sha256(img).hexdigest()
            if h in known_hashes():
                return self.send_json({"ok": False, "error": "这张照片已上传过，请勿重复提交"})
            os.makedirs(INBOX, exist_ok=True)
            name = "lan-%s-%s.webp" % (datetime.now().strftime("%Y%m%d%H%M%S"), h[:6])
            with open(os.path.join(INBOX, name), "wb") as f:
                f.write(img)
            meta = read_meta()
            meta[name] = {
                "section": str(body.get("section") or "")[:30],
                "caption": str(body.get("caption") or "")[:80],
                "author": str(body.get("author") or "")[:30],
                "sha256": h,
                "time": now_iso(),
            }
            write_meta(meta)
            return self.send_json({"ok": True, "name": name, "pending": len(meta)})

        if path in ("/api/approve", "/api/reject"):
            if not self.check_admin():
                return self.send_json({"ok": False, "error": "审核口令不正确"}, 401)
            meta = read_meta()
            if path == "/api/reject":
                names = body.get("names") or []
                for name in names:
                    name = os.path.basename(str(name))
                    fp = os.path.join(INBOX, name)
                    if os.path.isfile(fp):
                        os.remove(fp)
                    meta.pop(name, None)
                write_meta(meta)
                return self.send_json({"ok": True, "message": "已删除 %d 张待审照片" % len(names)})

            items = body.get("items") or []
            sel = [x for x in items if x.get("selected") and x.get("name") in meta]
            if not sel:
                return self.send_json({"ok": False, "error": "没有选中的照片"})
            os.makedirs(INBOX, exist_ok=True)
            csv_path = os.path.join(INBOX, ".approved.csv")
            with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["filename", "status", "section", "caption", "author"])
                for x in sel:
                    w.writerow([x["name"], "pass", x.get("section") or "",
                                x.get("caption") or "", x.get("author") or ""])
            cmd = [sys.executable, SYNC, "--ingest", "--csv", csv_path]
            r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
            if r.returncode != 0:
                return self.send_json({"ok": False, "error": "合入失败：" + (r.stderr or r.stdout)[:300]}, 500)
            approved_names = {x["name"] for x in sel}
            for name in approved_names:
                fp = os.path.join(INBOX, name)
                if os.path.isfile(fp):
                    os.remove(fp)
                meta.pop(name, None)
            write_meta(meta)
            if os.path.exists(csv_path):
                os.remove(csv_path)
            msg = "已通过 %d 张，本地相册已更新" % len(sel)
            if body.get("push"):
                r2 = subprocess.run(["git", "add", "-A"], cwd=ROOT, capture_output=True, text=True)
                r3 = subprocess.run(["git", "commit", "-m", "现场投稿审核上墙"], cwd=ROOT,
                                    capture_output=True, text=True)
                r4 = subprocess.run(["git", "push"], cwd=ROOT, capture_output=True, text=True)
                if r4.returncode == 0:
                    msg += "，并已推送上线"
                else:
                    msg += "；自动推送失败（现场电脑需先配置 git 凭据），请在项目目录运行：python3 tools/sync.py --push"
            return self.send_json({"ok": True, "message": msg})

        self.send_json({"ok": False, "error": "Not Found"}, 404)


def main():
    ap = argparse.ArgumentParser(description="直播相册 · 会场局域网直传服务")
    ap.add_argument("--port", type=int, default=8080, help="监听端口，默认 8080")
    ap.add_argument("--admin-pass", default=os.environ.get("ADMIN_PASS", ""),
                    help="审核台口令（必填，或设 ADMIN_PASS 环境变量）")
    ap.add_argument("--upload-pass", default=os.environ.get("UPLOAD_PASS", ""),
                    help="来宾上传口令（可选，留空则不设门槛）")
    ap.add_argument("--auto-push", action="store_true", help="审核台默认勾选「同步上线」")
    ap.add_argument("--ip", default="", help="手动指定局域网 IP（自动探测不准时使用）")
    ap.add_argument("--no-qr", action="store_true", help="不覆盖投稿二维码（调试用）")
    args = ap.parse_args()
    if not args.admin_pass:
        print("错误：请用 --admin-pass 或环境变量 ADMIN_PASS 设置审核台口令", file=sys.stderr)
        sys.exit(1)
    STATE.update({"port": args.port, "admin_pass": args.admin_pass,
                  "upload_pass": args.upload_pass, "auto_push": args.auto_push})
    STATE["lan_ip"] = args.ip.strip() or detect_lan_ip()
    if STATE["lan_ip"] == "127.0.0.1":
        print("警告：未探测到局域网 IP，请用 ipconfig 查电脑 IP 后加 --ip 参数指定", file=sys.stderr)
    url = "http://%s:%d/" % (STATE["lan_ip"], args.port)
    os.makedirs(INBOX, exist_ok=True)
    if not args.no_qr:
        refresh_qr(url)
    srv = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print("\n" + "=" * 56)
    print("  直播相册 · 局域网直传服务已启动")
    print("  来宾上传页：%s" % url)
    print("  审核台：    %sadmin" % url)
    print("  二维码：    qr-submit.png / qr-submit-card.png（已指向上面地址）")
    print("  待审目录：  inbox/     Ctrl+C 停止")
    print("=" * 56 + "\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")
        srv.shutdown()


if __name__ == "__main__":
    main()
