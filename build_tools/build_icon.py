from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "assets" / "app_icon.ico"
OUT.parent.mkdir(parents=True, exist_ok=True)
size = 256
image = Image.new("RGBA", (size, size), "#0b1220")
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((20, 20, 236, 236), radius=42, fill="#111b2e", outline="#38bdf8", width=10)
draw.line((56, 166, 94, 90, 128, 150, 166, 72, 204, 166), fill="#6ee7b7", width=15, joint="curve")
draw.ellipse((111, 111, 145, 145), fill="#38bdf8")
image.save(OUT, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(OUT)
