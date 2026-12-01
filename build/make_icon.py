"""Draws the program icon into build/claude_pokemon.ico (the exe) and watcher/assets/icon.png (the window):
a Poké Ball in Claude's colours, warm orange over cream, with a small sunburst on its button."""
import math
from pathlib import Path

from PIL import Image, ImageDraw

S, K = 256, 4            # final size, supersampling (drawn 4x bigger, then reduced: smooth edges)
ORANGE, CREAM, INK = (217, 119, 87), (250, 246, 238), (43, 36, 32)
LIGHT = (240, 168, 138)  # highlight on the orange half

N = S * K
img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
# (the ball fills its square: with a wider margin it looked smaller than the taskbar's other icons)
m, edge = 1 * K, 13 * K
box = (m, m, N - m, N - m)
d.ellipse(box, fill=CREAM, outline=INK, width=edge)
d.pieslice(box, 180, 360, fill=ORANGE, outline=INK, width=edge)
d.rectangle((m + edge // 2, N // 2 - 9 * K, N - m - edge // 2, N // 2 + 9 * K), fill=INK)
c, r = N // 2, 44 * K
d.ellipse((c - r, c - r, c + r, c + r), fill=INK)
d.ellipse((c - r + 12 * K, c - r + 12 * K, c + r - 12 * K, c + r - 12 * K), fill=CREAM)
# the sunburst: twelve rays of uneven length around the button's centre
for i in range(12):
    a = math.radians(i * 30 + 8)
    length = (25 if i % 2 == 0 else 19) * K
    x, y = c + math.cos(a) * length, c + math.sin(a) * length
    d.line((c, c, x, y), fill=ORANGE, width=6 * K)
    d.ellipse((x - 3 * K, y - 3 * K, x + 3 * K, y + 3 * K), fill=ORANGE)
d.ellipse((c - 6 * K, c - 6 * K, c + 6 * K, c + 6 * K), fill=ORANGE)
d.ellipse((m + 42 * K, m + 34 * K, m + 88 * K, m + 62 * K), fill=LIGHT)  # highlight
img = img.resize((S, S), Image.LANCZOS)

here = Path(__file__).resolve().parent
out = here / "claude_pokemon.ico"
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
png = here.parent / "watcher" / "assets" / "icon.png"
if png.parent.is_dir():
    img.save(png)
print(out)
