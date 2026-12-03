"""Create a simple document-and-magnifier Windows icon."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

out = Path(__file__).resolve().parent / "assets" / "viewer.ico"
out.parent.mkdir(parents=True, exist_ok=True)
size = 256
im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
d.rounded_rectangle((12, 12, 244, 244), radius=48, fill="#252c55")
d.rounded_rectangle((48, 38, 188, 202), radius=16, fill="#f5f7ff")
d.polygon([(155, 39), (188, 72), (155, 72)], fill="#b6c6fb")
for y in (94, 121, 148):
    d.rounded_rectangle((65, y, 155, y + 10), radius=4, fill="#8a9ed3")
d.ellipse((125, 130, 213, 218), fill="#3258b7", outline="#ffffff", width=8)
d.ellipse((144, 148, 193, 197), fill="#ecf6ff")
d.line((198, 203, 226, 231), fill="#ffffff", width=17)
d.line((198, 203, 226, 231), fill="#3258b7", width=9)
im.save(out, sizes=[(16,16), (24,24), (32,32), (48,48), (64,64), (128,128), (256,256)])
print(out)
