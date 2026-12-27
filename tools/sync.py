#!/usr/bin/env python3
"""直播相册 · 数据同步与审核合入工具

用途：
  1) 重建运行时数据包 data/album-data.js（改完 config.json / photos.json 后必做）
  2) 把 inbox/ 中「审核通过」的照片压缩去重后合入正式相册
  3) 可选自动 git commit & push 到 GitHub Pages 仓库

示例：
  python3 tools/sync.py                              # 仅重建 album-data.js
  python3 tools/sync.py --ingest                     # 导入 inbox/ 全部图片
  python3 tools/sync.py --ingest --csv approved.csv  # 仅导入 CSV 标记为通过的图片
  python3 tools/sync.py --ingest --push -m "现场照片更新"
  python3 tools/sync.py --clear-samples              # 清空示例照片（换活动时）
"""
import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone, timedelta

from PIL import Image, ImageOps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config.json")
PHOTOS_JSON = os.path.join(ROOT, "data", "photos.json")
BUNDLE = os.path.join(ROOT, "data", "album-data.js")
PHOTOS_DIR = os.path.join(ROOT, "photos")
INBOX_DIR = os.path.join(ROOT, "inbox")
EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".bmp"}
PASS_WORDS = {"pass", "通过", "1", "yes", "y", "ok", "true"}


def now_iso():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def build_bundle(config, photos, updated_at=None):
    with open(BUNDLE, "w", encoding="utf-8") as f:
        f.write("/* 自动生成，请勿手改；修改 config.json 或 data/photos.json 后运行 tools/sync.py */\n")
        f.write("window.ALBUM_DATA = ")
        json.dump({"config": config, "photos": photos, "updatedAt": updated_at or now_iso()},
                  f, ensure_ascii=False, separators=(",", ":"))
        f.write(";\n")


def read_approved(csv_path):
    """返回 {文件名: {section, caption, author}}；None 表示不做 CSV 过滤"""
    if not csv_path:
        return None
    result = {}
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            status = str(row.get("status", "")).lower()
            name = row.get("filename") or row.get("文件") or row.get("name") or ""
            if status in PASS_WORDS and name:
                result[os.path.basename(name)] = {
                    "section": row.get("section") or row.get("分区") or "",
                    "caption": row.get("caption") or row.get("说明") or "",
                    "author": row.get("author") or row.get("投稿人") or "",
                }
    return result


def process_image(src, dst, max_side=1600, quality=84):
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.save(dst, "WEBP", quality=quality, method=5)
        return im.size


def ingest(args, config, data):
    approved = read_approved(args.csv)
    if not os.path.isdir(INBOX_DIR):
        print("inbox/ 不存在，跳过导入")
        return 0
    existing = {p.get("sha256") for p in data["photos"] if p.get("sha256")}
    existing_ids = {p["id"] for p in data["photos"]}
    sections = config.get("sections") or []
    default_section = args.section or (sections[1] if len(sections) > 1 else "现场")
    added = 0
    files = sorted(os.listdir(INBOX_DIR))
    for name in files:
        src = os.path.join(INBOX_DIR, name)
        if not os.path.isfile(src) or os.path.splitext(name)[1].lower() not in EXTS:
            continue
        meta = {}
        if approved is not None:
            if name not in approved:
                print(f"  [跳过-未通过/未列入] {name}")
                continue
            meta = approved[name]
        h = sha256_file(src)
        if h in existing:
            print(f"  [跳过-重复] {name}")
            if not args.dry_run:
                os.remove(src)
            continue
        stamp = datetime.now().strftime("%Y%m%d%H%M%S")
        pid = f"p-{stamp}-{added+1:02d}"
        while pid in existing_ids:
            pid += "x"
        rel = f"photos/{pid}.webp"
        dst = os.path.join(ROOT, rel)
        if args.dry_run:
            print(f"  [预览-将导入] {name} -> {rel}")
            added += 1
            continue
        w, h_px = process_image(src, dst, args.max_side)
        data["photos"].append({
            "id": pid,
            "file": rel,
            "w": w,
            "h": h_px,
            "section": meta.get("section") or default_section,
            "caption": meta.get("caption") or os.path.splitext(name)[0],
            "author": meta.get("author") or "来宾投稿",
            "source": "guest",
            "time": now_iso(),
            "sha256": h,
        })
        os.remove(src)
        existing.add(h)
        existing_ids.add(pid)
        print(f"  [已导入] {name} -> {rel} ({w}x{h_px})")
        added += 1
    return added


def clear_samples(data, dry_run=False):
    removed = 0
    keep = []
    for p in data["photos"]:
        if str(p.get("id", "")).startswith("sample-"):
            fp = os.path.join(ROOT, p["file"])
            if os.path.exists(fp) and not dry_run:
                os.remove(fp)
            removed += 1
        else:
            keep.append(p)
    data["photos"] = keep
    print(f"已清理示例照片 {removed} 张")
    return removed


def git_push(message):
    cmds = [
        ["git", "add", "-A"],
        ["git", "commit", "-m", message],
        ["git", "push"],
    ]
    for c in cmds:
        r = subprocess.run(c, cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            print(f"Git 失败: {' '.join(c)}\n{r.stdout}{r.stderr}", file=sys.stderr)
            sys.exit(1)
        print(r.stdout.strip())


def main():
    global args
    ap = argparse.ArgumentParser(description="直播相册数据同步工具")
    ap.add_argument("--ingest", action="store_true", help="导入 inbox/ 中审核通过的照片")
    ap.add_argument("--csv", help="审核清单 CSV 路径（含 filename,status,section,caption,author）")
    ap.add_argument("--section", help="导入照片的默认分区")
    ap.add_argument("--max-side", type=int, default=1600, help="压缩长边上限，默认 1600")
    ap.add_argument("--clear-samples", action="store_true", help="清空示例照片")
    ap.add_argument("--push", action="store_true", help="git commit 并 push")
    ap.add_argument("-m", "--message", default="更新直播相册照片", help="git 提交说明")
    ap.add_argument("--dry-run", action="store_true", help="只预览，不写文件")
    args = ap.parse_args()

    config = load_json(CONFIG, {})
    data = load_json(PHOTOS_JSON, {"updatedAt": "", "photos": []})
    if "photos" not in data:
        data["photos"] = []

    if args.clear_samples:
        clear_samples(data, args.dry_run)
    if args.ingest:
        n = ingest(args, config, data)
        print(f"本次导入 {n} 张")

    if args.dry_run:
        print("dry-run 模式，未写入文件")
        return

    data["updatedAt"] = now_iso()
    save_json(PHOTOS_JSON, data)
    build_bundle(config, data["photos"], data.get("updatedAt"))
    print(f"已生成 data/album-data.js，共 {len(data['photos'])} 张照片")

    if args.push:
        git_push(args.message)


if __name__ == "__main__":
    main()
