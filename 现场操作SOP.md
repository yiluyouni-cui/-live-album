# 直播相册 · 现场操作 SOP（v1.0）

> 通用活动模板，换活动只改 `config.json` + 换照片，不动代码。
> **当前已预填**：「时间的朋友 2027 · 罗振宇跨年演讲河南医药人分会场」（2026.12.31 15:30–00:30，紫荆山路56号华林新时代广场），主题、当天流程、红色 Logo 与海报素材均已配置。
> **线上地址**：`https://yiluyouni-cui.github.io/-live-album/`（仓库 `yiluyouni-cui/-live-album`，Pages 已开启，分支 `main` / 根目录）；大屏轮播在同地址后加 `?screen=1`。
> 当前主题 `time-friend`：米白 `#FAF6EE` + 深蓝 `#13294B` / `#0E3B8C` + 暖橙 `#E8622A`，沿用红色原版 Logo。

---

## 一、文件结构

| 文件 | 作用 | 谁改 |
|---|---|---|
| `index.html` | 展示页（手机瀑布流 / 大屏轮播 / 灯箱 / 分区筛选） | 一般不动 |
| `admin-upload.html` | 摄影组上传器（免审直传 GitHub / 离线导出） | 浏览器打开 |
| `config.json` | **活动配置中心**：标题、日期地点、配色、分区、投稿入口、口令 | 每次换活动必改 |
| `data/photos.json` | 照片清单（人可读，工具写入） | 工具维护 |
| `data/album-data.js` | **运行时数据包**（自动生成，页面实际读取它） | 由 `tools/sync.py` 生成 |
| `photos/` | 已上墙照片（WebP，长边 ≤1600px） | 工具维护 |
| `inbox/` | 来宾投稿审核通过后的待导入照片 | 管理员放入 |
| `assets/` | 活动 Logo（`logo-red.png`）、海报主视觉（`poster.jpg`） | 换活动时替换 |
| `tools/sync.py` | 审核合入 + 重建数据包 + 可选自动 push | 命令行运行 |
| `tools/make_qr.py` | 一键生成投稿码、相册码、现场入口海报 | 命令行运行 |
| `tools/upload_server.py` | **会场局域网直传服务**（上传页 + 审核台 + 自动合入，零外网依赖） | 现场电脑运行 |
| `cloudflare/worker.js` | 公网直传服务（上传页 + 审核台 + KV 暂存 + GitHub 合入）；微信内 `workers.dev` 常超时，仅作备用 | 已部署到 Cloudflare |
| `cloudflare/wrangler.toml` / `deploy.sh` | Worker 配置与一键部署脚本 | 命令行运行 |
| `qr-submit.png` 等 | 二维码卡片与现场入口海报（占位版可预览，填链接后重跑替换） | 由 `make_qr.py` 生成 |

**红线：改完 `config.json` 或 `data/photos.json`，必须运行 `python3 tools/sync.py` 重建 `data/album-data.js`，否则页面看不到变化。**

---

## 二、上线前配置（改 `config.json`）

1. `event`：改 `title`（活动名）、`subtitle`、`date`、`location`、`description`、`tagline`，以及 `logo`（页头与大屏左上角的透明 PNG Logo）和 `cover`（海报主视觉，供现场物料复用）。
2. `theme.preset`：五套预设任选其一，或直接改 `bg / surface / ink / accent / accent2 / muted / line` 自定义色值。
   - `time-friend` 米白+深蓝+暖橙（当前活动）
   - `medical-cream` 米白+黑+医学绿
   - `midnight` 深墨+薄荷绿
   - `crimson-gold` 暖白+朱红
   - `ocean-blue` 浅灰白+海蓝
3. `sections`：按活动环节改分区名，当前为 `["签到","破冰","演讲","圆桌","晚餐","抽奖","跨年"]`。
4. `schedule`：当天流程数组，每项含 `time / title / section`；页面展示「当天流程速览」，活动当天会自动高亮当前环节，点击任一行可筛选对应分区照片。用 `features.showSchedule: false` 可关闭。
5. `features`：
   - `refreshSeconds: 10`：每 10 秒自动刷新一次（最小 3 秒）
   - `submitUrl`：填公网上传页链接（Cloudflare Worker 地址）；`submitQr`：填二维码图片路径（如 `qr-submit.png`）
   - `screenIntervalSeconds: 6`：大屏每张停留秒数
   - `showLikes / showDownload`：按需开启（点赞仅本机记录，不跨设备同步）
5. `admin`：改 `passcode`（管理口令），填 `owner` / `repo` 方便摄影组上传器预填。
6. 清空示例：运行 `python3 tools/sync.py --clear-samples` 删除 8 张示例图及其条目。

改完执行：
```bash
python3 tools/sync.py
```

---

## 三、发布到 GitHub Pages

1. 在 GitHub 新建**公开仓库**（如 `live-album`），勾选 Add a README（可选）。
2. 把本目录全部文件推上去：
   ```bash
   cd live-album
   git init && git add -A && git commit -m "init live album"
   git remote add origin https://github.com/<owner>/<repo>.git
   git branch -M main && git push -u origin main
   ```
   或用 GitHub Desktop / 网页 Upload files 上传整个文件夹。
3. 仓库 → **Settings → Pages → Build and deployment** → Source 选 `Deploy from a branch`，Branch 选 `main` / `/ (root)` → Save。
4. 等 1～2 分钟，访问正式地址（当前为 `https://yiluyouni-cui.github.io/-live-album/`）。
5. 加 `?screen=1` 直达大屏轮播：`https://yiluyouni-cui.github.io/-live-album/?screen=1`。

> 若后续修改了 `config.json`，可在第 2 步后统一用 `python3 tools/sync.py --push -m "配置更新"` 一步提交推送。

---

## 四、来宾投稿入口（公网直传 · Cloudflare Workers）

来宾扫投稿码 → 打开公网上传页 → 选图/拍照直接上传（前端自动压到 1600px WebP）→ 暂存 Cloudflare KV → 管理员在审核台勾选通过 → Worker 直接 commit 到 GitHub → 相册 10 秒刷新上墙。**未审核照片不进公开仓库**，零自建服务器。

1. 按第十节部署 Worker，拿到上传页地址（如 `https://live-album-upload.<子域>.workers.dev/`）与审核台地址（同地址加 `/admin`）。
2. **先用微信真机打开上传页**，确认不被拦截、能正常选图上传一张测试图并在 `/admin` 看到；如被拦，见第十节兜底方案。
3. 运行一条命令生成**全部二维码与现场入口海报**：
   ```bash
   python3 tools/make_qr.py --submit-url "https://<worker地址>/" --album-url "https://yiluyouni-cui.github.io/-live-album/"
   ```
   脚本自动写回 `config.json` 的 `submitUrl / albumUrl / submitQr`，并生成：
   - `qr-submit.png`：纯投稿二维码（展示页「我要投稿」弹窗自动读取）
   - `qr-submit-card.png`：带标题的投稿桌牌
   - `qr-album.png`：带标题的相册入口码
   - `现场入口海报.png`：在原邀请函下方拼接相册二维码区，可直接用于现场物料
4. 重新运行 `python3 tools/sync.py --push -m "更新投稿与相册二维码"` 上线。
5. 现场把展示页二维码与投稿二维码分开摆放：**看相册扫码 → 展示页；投稿扫码 → 上传页**。
6. 未填链接时脚本会生成带红色「占位链接」标记的预览版，**切勿直接印刷**；填好链接后重跑即覆盖。

---

## 五、现场加图三条通道

### 通道 A｜摄影师直传（免审，即刻上墙）

1. 本地双击打开 `admin-upload.html`，输入 `config.json` 里的管理口令。
2. 选图（可拖拽多选）→ 选分区、署名、说明前缀，图片自动旋转并压缩为 1600px WebP。
3. 填 GitHub `owner / repo / branch` 与 **Fine-grained Personal Access Token**（仅授权该仓库 `Contents: Read and write`）。
4. 点「上传并发布」，页面约 1 分钟内自动刷新可见。

> **离线兜底**：无网络时不填 Token，点「导出本地文件包」，把 WebP 放进 `photos/`、两个 JSON/JS 覆盖 `data/`，再运行 `python3 tools/sync.py`。

### 通道 B｜来宾投稿审核（需审核）

**常规路径（公网直传）**：管理员打开 Worker 审核台 `<上传页地址>/admin`，输入 `ADMIN_PASS` → 查看待审缩略图、逐张改分区/说明 → 勾选「通过所选」即自动写入 GitHub 上墙；不合适的勾选「删除所选」。

**兜底路径（公网不可用 / 收集表或群内收图）**：把审核通过的照片放进 `inbox/`；如需指定分区/说明，准备一份 `approved.csv`：
```csv
filename,status,section,caption,author
IMG_1024.jpg,pass,互动,现场问答,张三
IMG_1025.jpg,pass,合影,大合影,李四
```
`status` 为 `pass / 通过 / 1` 才导入；不提供 CSV 则默认导入 `inbox/` 全部图片。执行：
```bash
python3 tools/sync.py --ingest --csv approved.csv --push -m "来宾投稿审核上墙"
```
工具自动去重（按文件内容 SHA-256）、压缩、追加清单、重建数据包并推送。

### 通道 C｜手动改清单

直接编辑 `data/photos.json` 追加条目，然后运行 `python3 tools/sync.py`。字段：`id / file / w / h / section / caption / author / source / time`。

---

## 六、大屏轮播与断网兜底

- **进入大屏**：点页面右上角「▣ 大屏轮播」，或地址后加 `?screen=1`；浏览器按 F11 全屏。
- **快捷键**：`←` / `→` 切图，`ESC` 退出。
- **会场断网**：在本地双击 `index.html`（无需服务器、无需联网），按 F11 全屏即可播放；照片与配置都在本地目录里。
- **备份**：上线前把整个 `live-album` 文件夹复制一份到 U 盘或另一台电脑，作为现场应急副本。

---

## 七、微信真机自测清单（上线前必做）

- [ ] 用**微信内置浏览器**打开线上地址，确认页面不被拦截、图片正常加载
- [ ] 用手机流量 + 会场 Wi-Fi 各测一次，确认 10 秒轮询能刷出新增照片
- [ ] 现场电脑启动局域网直传服务，手机连同一 Wi-Fi 后扫码上传一张测试图并在 `/admin` 审核通过
- [ ] 用大屏浏览器打开 `?screen=1`，确认 16:9 全屏无裁切、轮播正常
- [ ] 现场告知来宾照片将用于活动相册公开展示（肖像与隐私提示）

---

## 八、风险红线

1. **Token 只留管理员本地**：Fine-grained 最小权限，不要给全仓库或全账号权限，不要发给来宾，不要写进代码或 `config.json`。
2. **来宾投稿必须审核**：未审核照片不得进入公开仓库；现场屏蔽敏感、糊图、无关内容。
3. **公开仓库即公开可见**：活动相册内所有照片任何人可访问，涉及肖像须现场提示。
4. **链接兜底**：GitHub Pages 在微信内可能被折叠或限制，务必提前真机验证；如异常，改用公众号图文跳转或备用短链。

---

## 九、上线前 TODO

- [x] 核对已预填的 `config.json`（主题、日程、Logo、时间地点），预填 GitHub owner/repo
- [x] 推送 GitHub 并开启 Pages（正式地址 `https://yiluyouni-cui.github.io/-live-album/`）
- [x] 用正式相册地址生成 `qr-album.png` 与 `现场入口海报.png`（相册码占位提示已消失）
- [x] 运行 `python3 tools/sync.py --clear-samples` 清空 8 张示例照片（2026-12-27 已完成并上线）
- [x] 改 `config.json` 中的 `admin.passcode` 管理口令，运行 `python3 tools/sync.py` 重建数据包（2026-12-27 已完成并上线）
- [x] 部署 Cloudflare Workers 上传页并生成正式投稿二维码（2026-12-27）
- [ ] **现场主通道二选一**：启动局域网直传服务（第十一节）自动刷新投稿码；或用微信群二维码图片直接覆盖 `qr-submit.png`
- [ ] 上传一张测试图并在审核台通过，确认 10 秒内上墙后删除测试图
- [ ] 用微信真机测一次大屏 `?screen=1`，并撤销已明文出现的 GitHub 令牌与 Cloudflare API Token
- [ ] 复制一份离线备份到现场电脑 / U 盘

---

## 十、公网直传部署（Cloudflare Workers + KV）

### 需要的凭据

1. **Cloudflare API Token**：<https://dash.cloudflare.com/profile/api-tokens> → Create Token → Policies 直接选预置模板 **`Edit Cloudflare Workers`**（13 项权限，已含 `Workers Scripts:Edit`、`Workers KV Storage:Edit`、`Account Settings:Read`、`User Details:Read`）。不要选 `Read all resources` 或 Global API Key；Token expiration 建议 30 天；Client IP filtering 保持 `Allow`（部署服务器 IP 不固定）。
2. **GitHub Fine-grained Token**：仅授权 `yiluyouni-cui/-live-album`，`Contents: Read and write`。
3. Cloudflare 首次使用需激活 Workers 免费套餐并创建 `workers.dev` 子域（网页会引导，免费）。

### 一键部署

```bash
cd live-album
export CF_API_TOKEN="Cloudflare API Token"
export ADMIN_PASS="审核台口令"
export GITHUB_TOKEN="GitHub 最小权限令牌"
# 可选：export UPLOAD_PASS="来宾上传口令"（留空则不设门槛）
bash cloudflare/deploy.sh
```

脚本自动创建/复用 KV namespace `live-album-inbox`、写入 `wrangler.toml`、部署 Worker、把全部 Secrets 加密存到 Cloudflare。**所有凭据只经环境变量与 stdin 传递，不写入任何文件。**

> 当前部署实况：`live-album-inbox` KV 已创建、Worker `live-album-upload` 已部署、账号子域 `yiluyouni-album.workers.dev` 已启用，上传地址为 `https://live-album-upload.yiluyouni-album.workers.dev/`、审核台为 `https://live-album-upload.yiluyouni-album.workers.dev/admin`（独立 `ADMIN_PASS` 已写入 Secrets，口令仅管理员保存，不落盘）。微信真机已实测 `/api/health` 与上传页均可正常打开。若某环境 npm 镜像禁用远程包（wrangler 无法安装），可直接用 Cloudflare REST API 上传 multipart 脚本与 `secret_text` Secrets 完成等价部署。

### 部署后验证

- 打开 `https://live-album-upload.<子域>.workers.dev/api/health` 应返回 `{"ok":true,...}`。
- 打开上传页选一张图上传，再打开 `/admin` 输入 `ADMIN_PASS`，应能看到待审图并可通过。
- **微信真机测一次上传页**（这是最关键的放行测试）。

### 风险与兜底

| 风险 | 说明 | 兜底 |
|---|---|---|
| `*.workers.dev` 在微信内被拦或超时 | **2026-12-27 微信真机实测上传页与审核台持续转圈超时**；无自有域名，无法换自定义域名规避 | 主通道改用第十一节「会场局域网直传」或「微信群收图」，Worker 仅作备用 |
| 国内访问 `workers.dev` 偏慢 | 现场多人同时传图可能超时 | 上传页已压到 1600px WebP；现场备好热点与摄影组直传通道 |
| KV 免费额度 1000 写/天 | 每张照片上传+审核约 5 次写入，即约 200 张/天 | 足够单场活动；暂存 7 天自动过期 |
| GitHub API 5000 次/小时 | 每张约 4 次调用 | 足够单场活动；超限会报错并暂停通过，照片仍留在 KV 待审 |

> **安全提醒**：`ADMIN_PASS` 与 `GITHUB_TOKEN` 存在 Cloudflare Secrets 中，活动结束后建议到 Cloudflare 删除该 Worker 与 KV，并撤销 GitHub 令牌。

---

## 十一、现场投稿主通道（微信打不开 `workers.dev` 时使用）

> 2026-12-27 微信真机实测：`https://live-album-upload.yiluyouni-album.workers.dev/` 与 `/admin` 持续转圈超时。Cloudflare 服务端已复查完好，属于 `workers.dev` 在国内微信生态的链路问题。无自有域名时无法换自定义域名，故现场投稿以本节两条通道为准，Worker 保留不删。

### 通道 A｜局域网直传（推荐，扫码即传、断外网可用）

**现场准备**
1. 现场电脑（Windows）连上会场 Wi-Fi，或用手机热点让电脑与来宾手机处于同一网络。
2. 若会场 Wi-Fi 开了「AP 隔离 / 设备隔离」（手机搜得到 Wi-Fi 却连不上电脑），改用自带便携路由器或手机热点。
3. 电脑打开 `live-album` 目录，在此处打开命令行，运行：

```bash
python3 tools/upload_server.py --admin-pass "现场审核口令"
```

> Windows 若 `python3` 不可用改用 `python`；自动探测不到正确 IP 时，先用 `ipconfig` 查无线局域网 IPv4 地址，再加 `--ip 192.168.x.x`。可选 `--upload-pass "来宾口令"` 给来宾上传加门槛、`--auto-push` 让审核台默认勾选同步上线。

**启动后自动完成**：打印来宾上传页与审核台地址，并把 `qr-submit.png`、`qr-submit-card.png`、`config.json` 的 `submitUrl` 与 `data/album-data.js` 全部更新为 `http://<电脑IP>:8080/`。

**现场操作**
| 角色 | 操作 |
|---|---|
| 来宾 | 扫 `qr-submit-card.png` 桌牌，或在相册点「我要投稿」→ 选环节、填昵称/说明、选图或拍照 → 点「上传照片」。若微信内打不开，点右上角「···」→「在浏览器中打开」 |
| 管理员 | 浏览器打开 `http://<电脑IP>:8080/admin`，输入审核口令 → 看缩略图、改分区/说明 → 勾「通过所选」；勾选「同步上线」则一并 `git push` |
| 大屏 | 浏览器打开线上相册 `?screen=1`；断外网时本地双击 `index.html` 加 `?screen=1` 或 F11 全屏 |

**同步上线**：审核通过会立即更新本地 `data/album-data.js`（本地相册 10 秒刷新）；要让线上来宾也看到，现场电脑需配置好 git 凭据并勾选「同步上线」，或在项目目录手动运行 `python3 tools/sync.py --push -m "现场照片更新"`。

**红线**：局域网二维码里的 IP 是现场电脑的临时地址，**不要提前印刷**；活动当天启动服务后再打印 `qr-submit-card.png`，或当天现场摆出。

### 通道 B｜微信群收图（零技术风险兜底）

1. 建一个活动投稿群，把群二维码图片直接覆盖 `qr-submit.png`（同时更新 `qr-submit-card.png` 桌牌）。
2. 来宾扫码入群直接发图；群内天然完成初筛，糊图、错图、无关内容不收。
3. 工作人员在电脑端微信把通过的照片另存到 `inbox/`，如需指定分区/说明可写 `approved.csv`：
   ```csv
   filename,status,section,caption,author
   IMG_1024.jpg,pass,演讲,王法老师现场,张三
   ```
4. 运行 `python3 tools/sync.py --ingest --csv approved.csv --push -m "来宾投稿审核上墙"` 一键上墙。

### 通道 C｜摄影组免审直传

摄影师用 `admin-upload.html`（口令 `2026-2027` + GitHub Token）直传，不依赖现场网络链路，适合关键镜头第一时间上墙。
