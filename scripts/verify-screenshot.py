import sys
from PIL import Image

path = sys.argv[1]
scroll_h = int(sys.argv[2]) if len(sys.argv) > 2 else 0
im = Image.open(path)
w, h = im.size
ok_w = w >= 1400
ok_h = h > 1000 if scroll_h > 1100 else True
print(f"{w}x{h} ok_w={ok_w} ok_h={ok_h}")
