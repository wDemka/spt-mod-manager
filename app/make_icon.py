from PIL import Image, ImageDraw, ImageFont
import os

S = 256
img = Image.new('RGBA', (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([8, 8, S - 8, S - 8], 46, fill=(16, 19, 15, 255),
                    outline=(226, 181, 60, 255), width=6)
d.rounded_rectangle([24, 24, S - 24, S - 24], 34, outline=(226, 181, 60, 70), width=2)


def font(px):
    for p in (r'C:\Windows\Fonts\segoeuib.ttf', r'C:\Windows\Fonts\arialbd.ttf',
              r'C:\Windows\Fonts\tahoma.ttf'):
        if os.path.isfile(p):
            return ImageFont.truetype(p, px)
    return ImageFont.load_default()


def text(xy, s, f, fill):
    b = d.textbbox((0, 0), s, font=f)
    d.text((xy[0] - (b[2] - b[0]) / 2 - b[0], xy[1] - (b[3] - b[1]) / 2 - b[1]), s, font=f, fill=fill)


text((S / 2, 104), 'SPT', font(96), (226, 181, 60, 255))
text((S / 2, 190), 'MODS', font(44), (158, 194, 66, 255))
img.save('icon.ico', sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
img.save('icon.png')
print('icon ok')
