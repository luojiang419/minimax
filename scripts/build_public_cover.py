"""生成应用市场用品牌封面；仅排版文字和图形，不包含用户素材。"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parents[1]
image=Image.new('RGB',(1200,630))
draw=ImageDraw.Draw(image)
for y in range(630):
    for x in range(1200):
        t=(x/1200+y/630)/2
        image.putpixel((x,y),(int(16+9*t),int(30+32*t),int(44+10*t)))
font=Path('C:/Windows/Fonts/msyh.ttc')
bold=Path('C:/Windows/Fonts/msyhbd.ttc')
def face(size,heavy=False):return ImageFont.truetype(str(bold if heavy and bold.exists() else font),size)
draw.rounded_rectangle((80,78,154,152),radius=20,fill='#a8e6cb')
draw.text((96,83),'诗',font=face(44,True),fill='#183c31')
draw.text((80,206),'诗影 AI 工作台',font=face(70,True),fill='#f1f7fa')
draw.text((84,327),'视频创作 · 素材克隆 · DeepSeek Flash',font=face(29),fill='#a8e6cb')
draw.rounded_rectangle((820,170,1050,375),radius=20,outline='#a8e6cb',width=3)
draw.polygon([(904,224),(971,273),(904,322)],fill='#a8e6cb')
draw.text((84,486),'Powered by MiniMax H3',font=face(24),fill='#b4c6d2')
draw.text((84,539),'使用自己的 AI 助手 Key · 开机自动启动',font=face(20),fill='#87a199')
target=ROOT/'public-release/docs/cover.png'
image.save(target,optimize=True)
print(target)
