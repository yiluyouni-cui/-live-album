#!/usr/bin/env python3
"""直播相册 · 二维码与现场入口海报生成工具

链接来源优先级：命令行参数 > config.json > 占位文本。
填好真实链接后重跑一次，即可覆盖旧二维码与海报，无需改页面代码。

示例：
  python3 tools/make_qr.py
  python3 tools/make_qr.py --submit-url "https://docs.qq.com/form/page/xxx" \
                           --album-url "https://<owner>.github.io/live-album/"
"""
import argparse
import json
import os
import qrcode
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config.json")
FONT_B = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
FONT_R = "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc"

CREAM = (250, 246, 238)
WHITE = (255, 253, 249)
INK = (19, 41, 75)
BLUE = (14, 59, 140)
ORANGE = (232, 98, 42)
RED = (193, 39, 39)
MUTED = (107, 114, 128)
LINE = (230, 223, 210)


def font(path, size):
    return ImageFont.truetype(path, size)


def make_qr(url, size=420):
    q = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M,
                      box_size=10, border=2)
    q.add_data(url)
    q.make(fit=True)
    im = q.make_image(fill_color=INK, back_color=WHITE).convert("RGB")
    return im.resize((size, size), Image.Resampling.LANCZOS)


def qr_card(url, title, subtitle, placeholder, out_path, size=420, plain=False):
    """生成独立二维码卡片（可直接贴桌牌 / 易拉宝 / 公众号图文）"""
    if plain:
        qr = make_qr(url, size)
        pad = 14
        im = Image.new("RGB", (size + pad * 2, size + pad * 2), WHITE)
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([0, 0, size + pad * 2, size + pad * 2], radius=12,
                            fill=WHITE, outline=LINE, width=2)
        im.paste(qr, (pad, pad))
        if placeholder:
            d.rectangle([0, size + pad * 2 - 8, size + pad * 2, size + pad * 2], fill=RED)
        im.save(out_path, "PNG", optimize=True)
        print("已生成", out_path, im.size)
        return
    pad = 56
    top = 96
    bottom = 96
    w = size + pad * 2
    h = top + size + bottom
    im = Image.new("RGB", (w, h), CREAM)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, w, 8], fill=BLUE)
    d.rectangle([w - 160, 0, w, 8], fill=ORANGE)
    d.text((pad, 30), title, font=font(FONT_B, 38), fill=INK)
    d.rounded_rectangle([pad - 10, top - 10, pad + size + 10, top + size + 10],
                        radius=12, fill=WHITE, outline=LINE, width=2)
    im.paste(make_qr(url, size), (pad, top))
    if placeholder:
        d.rounded_rectangle([pad, top + size + 20, w - pad, top + size + 62],
                            radius=8, fill=RED)
        d.text((pad + 14, top + size + 28), "占位链接 · 填好真实地址后重跑本脚本",
               font=font(FONT_B, 20), fill=WHITE)
    else:
        d.text((pad, top + size + 24), subtitle, font=font(FONT_R, 22), fill=MUTED)
    im.save(out_path, "PNG", optimize=True)
    print("已生成", out_path, im.size)


def entry_poster(cfg, album_url, placeholder, out_path):
    """在原邀请函下方拼接相册二维码区，不遮挡原海报任何内容"""
    src = os.path.join(ROOT, cfg["event"].get("cover", "assets/poster.jpg"))
    if not os.path.exists(src):
        print("未找到海报底图，跳过现场入口海报：", src)
        return
    poster = Image.open(src).convert("RGB")
    w = poster.width
    band_h = int(w * 0.44)
    canvas = Image.new("RGB", (w, poster.height + band_h), CREAM)
    canvas.paste(poster, (0, 0))
    d = ImageDraw.Draw(canvas)
    y0 = poster.height
    d.rectangle([0, y0, w, y0 + 10], fill=BLUE)
    d.rectangle([int(w * 0.72), y0, w, y0 + 10], fill=ORANGE)

    qr_size = int(w * 0.30)
    qr = make_qr(album_url, qr_size)
    qr_x = w - qr_size - int(w * 0.07)
    qr_y = y0 + int(band_h * 0.14)
    d.rounded_rectangle([qr_x - 14, qr_y - 14, qr_x + qr_size + 14, qr_y + qr_size + 14],
                        radius=16, fill=WHITE, outline=LINE, width=3)
    canvas.paste(qr, (qr_x, qr_y))

    tx = int(w * 0.07)
    d.text((tx, y0 + int(band_h * 0.15)), "扫码进入直播相册",
           font=font(FONT_B, int(w * 0.062)), fill=BLUE)
    d.text((tx, y0 + int(band_h * 0.31)), "现场照片实时上墙 · 可投稿 · 可回看",
           font=font(FONT_R, int(w * 0.032)), fill=INK)
    d.line([(tx, y0 + int(band_h * 0.46)), (qr_x - int(w * 0.06), y0 + int(band_h * 0.46))],
           fill=LINE, width=2)
    d.text((tx, y0 + int(band_h * 0.54)), cfg["event"].get("title", ""),
           font=font(FONT_B, int(w * 0.030)), fill=INK)
    d.text((tx, y0 + int(band_h * 0.64)), cfg["event"].get("tagline", ""),
           font=font(FONT_R, int(w * 0.026)), fill=MUTED)
    if placeholder:
        d.rounded_rectangle([tx, y0 + int(band_h * 0.77), qr_x - int(w * 0.06), y0 + int(band_h * 0.87)],
                            radius=8, fill=RED)
        d.text((tx + 14, y0 + int(band_h * 0.79)), "二维码为占位链接 · 部署后重跑替换",
               font=font(FONT_B, int(w * 0.022)), fill=WHITE)
    else:
        d.text((tx, y0 + int(band_h * 0.79)), "照片每 10 秒自动更新 · 来宾投稿需审核后展示",
               font=font(FONT_R, int(w * 0.022)), fill=MUTED)
    canvas.save(out_path, "PNG", optimize=True)
    print("已生成", out_path, canvas.size)


def main():
    ap = argparse.ArgumentParser(description="生成直播相册二维码与现场入口海报")
    ap.add_argument("--submit-url", help="公网上传页链接（Cloudflare Worker 地址）")
    ap.add_argument("--album-url", help="GitHub Pages 相册线上地址")
    args = ap.parse_args()

    with open(CONFIG, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    f = cfg.setdefault("features", {})
    submit = (args.submit_url or f.get("submitUrl") or "").strip()
    album = (args.album_url or f.get("albumUrl") or "").strip()

    changed = False
    if args.submit_url and args.submit_url.strip() != f.get("submitUrl"):
        f["submitUrl"] = submit; changed = True
    if args.album_url and args.album_url.strip() != f.get("albumUrl"):
        f["albumUrl"] = album; changed = True
    # 展示页投稿入口默认使用本工具生成的二维码卡片
    if f.get("submitQr") in (None, ""):
        f["submitQr"] = "qr-submit.png"; changed = True
    if changed:
        with open(CONFIG, "w", encoding="utf-8") as fp:
            json.dump(cfg, fp, ensure_ascii=False, indent=2)
            fp.write("\n")
        print("已同步 config.json")

    submit_ph = not submit
    album_ph = not album
    submit_url = submit or "https://docs.qq.com/form/page/REPLACE_WITH_YOUR_FORM_URL"
    album_url = album or "https://REPLACE-WITH-YOUR-NAME.github.io/live-album/"

    qr_card(submit_url, "扫码投稿 · 审核后上墙", "提交现场照片，工作人员审核后自动出现",
            submit_ph, os.path.join(ROOT, "qr-submit.png"), plain=True)
    qr_card(submit_url, "扫码投稿 · 审核后上墙", "提交现场照片，工作人员审核后自动出现",
            submit_ph, os.path.join(ROOT, "qr-submit-card.png"))
    qr_card(album_url, "扫码看直播相册", "现场照片实时更新 · 支持回看",
            album_ph, os.path.join(ROOT, "qr-album.png"))
    entry_poster(cfg, album_url, album_ph, os.path.join(ROOT, "现场入口海报.png"))
    if submit_ph or album_ph:
        print("\n提示：当前含占位链接，请勿直接印刷；填好链接后重跑本脚本即可覆盖。")


if __name__ == "__main__":
    main()
