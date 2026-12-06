# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["pillow"]
# ///
"""SIGHT SOS 훈련용 표지 만들기 (로고 없이 글자만, '훈련용' 표시).

출력:
  data/photos/sign_{cu,seven,addr,covered}.png      — VLM 비교·fixture용 (사진처럼 약간 기울이고 잡음)
  data/print/training_signs.pdf                      — 인쇄용 A4 가로 4장 (CU / 세븐일레븐 / 주소판 / 가림 연습용)
"""
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
A4 = (3508, 2480)  # 300dpi 가로


def font(size, bold=True):
    return ImageFont.truetype(FONT, size, index=6 if bold else 0)


def sign(title: str, sub: str, bg: str, fg: str, covered: bool = False) -> Image.Image:
    img = Image.new("RGB", A4, bg)
    d = ImageDraw.Draw(img)
    d.rectangle([60, 60, A4[0] - 60, A4[1] - 60], outline=fg, width=24)
    big = font(520)
    w = d.textlength(title, font=big)
    d.text(((A4[0] - w) / 2, 620), title, font=big, fill=fg)
    mid = font(300)
    w2 = d.textlength(sub, font=mid)
    d.text(((A4[0] - w2) / 2, 1320), sub, font=mid, fill=fg)
    small = font(90, bold=False)
    note = "SIGHT SOS 해커톤 훈련용 표지 · 실제 점포 표지 아님"
    d.text(((A4[0] - d.textlength(note, font=small)) / 2, A4[1] - 260), note, font=small, fill=fg)
    if covered:
        d.rectangle([380, 1260, A4[0] - 380, 1700], fill="#777777")
    return img


def addr_plate() -> Image.Image:
    img = Image.new("RGB", A4, "#1f3f8f")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([200, 300, A4[0] - 200, A4[1] - 300], radius=80, outline="white", width=30)
    d.text((420, 620), "테헤란로88길", font=font(380), fill="white")
    d.text((A4[0] - 1250, 520), "10", font=font(900), fill="white")
    d.text((420, 1280), "Teheran-ro 88-gil", font=font(180, bold=False), fill="white")
    note = "SIGHT SOS 해커톤 훈련용 주소판"
    d.text(((A4[0] - d.textlength(note, font=font(90, False))) / 2, A4[1] - 260), note, font=font(90, False), fill="white")
    return img


def photoish(img: Image.Image, seed: int) -> Image.Image:
    random.seed(seed)
    small = img.resize((1600, int(1600 * img.height / img.width)))
    canvas = Image.new("RGB", (1800, 1300), (120 + seed * 7 % 40, 120, 115))
    rot = small.rotate(random.uniform(-6, 6), expand=True, fillcolor=(110, 110, 105))
    canvas.paste(rot, (100 - rot.width // 2 + 800, 650 - rot.height // 2))
    canvas = canvas.filter(ImageFilter.GaussianBlur(1.2))
    px = canvas.load()
    for _ in range(40000):
        x, y = random.randrange(canvas.width), random.randrange(canvas.height)
        r, g, b = px[x, y]; n = random.randint(-25, 25)
        px[x, y] = (max(0, min(255, r + n)), max(0, min(255, g + n)), max(0, min(255, b + n)))
    return canvas


def main() -> None:
    photos = ROOT / "data/photos"; prints = ROOT / "data/print"
    photos.mkdir(parents=True, exist_ok=True); prints.mkdir(parents=True, exist_ok=True)
    pages = {
        "cu": sign("CU", "대치메트로칸점", "#ffffff", "#5b2d8e"),
        "seven": sign("세븐일레븐", "메트로칸점", "#ffffff", "#0b7a3e"),
        "addr": addr_plate(),
        "covered": sign("CU", "대치메트로칸점", "#ffffff", "#5b2d8e", covered=True),
    }
    for i, (name, page) in enumerate(pages.items()):
        photoish(page, i + 1).save(photos / f"sign_{name}.png")
    first, *rest = list(pages.values())
    first.save(prints / "training_signs.pdf", save_all=True, append_images=rest, resolution=300)
    print("saved:", ", ".join(f"data/photos/sign_{n}.png" for n in pages), "+ data/print/training_signs.pdf")


if __name__ == "__main__":
    main()
