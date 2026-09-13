from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
W = H = 1080
BG = "#0d1214"
PANEL = "#171e22"
PANEL_2 = "#20292f"
TEXT = "#f4f7f6"
MUTED = "#a8b6b2"
GREEN = "#5ddbb8"
YELLOW = "#f2c96d"
RED = "#f07178"
FONT_PATH = "C:/Windows/Fonts/simhei.ttf"


def font(size):
    return ImageFont.truetype(FONT_PATH, size)


def canvas():
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)
    draw.ellipse((-280, -320, 610, 560), fill="#123d38")
    draw.ellipse((730, 650, 1320, 1240), fill="#48272e")
    return img.filter(ImageFilter.GaussianBlur(55))


def rr(draw, box, radius=24, fill=PANEL, outline=None, width=1):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def text(draw, xy, value, size, fill=TEXT, anchor=None):
    draw.text(xy, value, font=font(size), fill=fill, anchor=anchor, spacing=8)


def fit(img, box, crop=True):
    x1, y1, x2, y2 = box
    tw, th = x2 - x1, y2 - y1
    ratio = max(tw / img.width, th / img.height) if crop else min(tw / img.width, th / img.height)
    resized = img.resize((int(img.width * ratio), int(img.height * ratio)), Image.Resampling.LANCZOS)
    left = max(0, (resized.width - tw) // 2)
    top = max(0, (resized.height - th) // 2)
    return resized.crop((left, top, left + tw, top + th))


def header(draw, index, kicker, title_value, subtitle=None):
    text(draw, (64, 54), f"MINIMAX H3  /  {index:02d}", 24, GREEN)
    text(draw, (64, 103), kicker, 25, MUTED)
    text(draw, (64, 152), title_value, 58, TEXT)
    if subtitle:
        text(draw, (64, 226), subtitle, 26, MUTED)


def save(img, name):
    path = OUT / name
    img.save(path, quality=95)
    return path


def cover():
    img = canvas(); d = ImageDraw.Draw(img)
    text(d, (64, 68), "MINIMAX H3", 34, GREEN)
    text(d, (64, 142), "本地视频生成器", 70)
    text(d, (64, 236), "告别复杂节点", 88, YELLOW)
    text(d, (64, 342), "填参数 · 传素材 · 出视频", 39, TEXT)
    rr(d, (64, 430, 1016, 850), 30, PANEL, "#35444a", 2)
    # Visual contrast: node maze versus simple workflow.
    text(d, (105, 474), "传统 ComfyUI", 24, MUTED)
    nodes = [(105,545,255,610), (300,520,455,585), (300,650,455,715), (505,575,660,640)]
    for b in nodes:
        rr(d, b, 12, "#283137", "#4b5a60", 2)
    for a,b in [((255,577),(300,552)),((255,577),(300,682)),((455,552),(505,607)),((455,682),(505,607))]:
        d.line((*a,*b), fill="#738087", width=4)
    text(d, (178, 782), "连节点 / 找参数 / 排错", 22, RED, "mm")
    text(d, (705, 474), "MiniMax H3 面板", 24, GREEN)
    for y, label in [(540,"① 写提示词"),(622,"② 上传参考"),(704,"③ 开始生成")]:
        rr(d, (705,y,960,y+58), 14, "#123c35", "#4ecbaa", 2)
        text(d, (832,y+29), label, 23, TEXT, "mm")
    text(d, (540, 923), "无需手动操作 ComfyUI", 32, TEXT, "mm")
    text(d, (540, 974), "Windows 本地部署 · 图形化工作台", 24, MUTED, "mm")
    return save(img, "01-闲鱼封面.png")


def advantage():
    img = canvas(); d = ImageDraw.Draw(img); header(d,2,"核心优势","复杂流程，收进一个面板","面向创作者，而不是节点工程师")
    items = [
        ("01","普通表单操作","不用理解节点、连线和工作流结构"),
        ("02","素材直接上传","参考图最多 9 张，参考视频最多 3 个"),
        ("03","任务自动排队","提交后自动等待、计时并更新状态"),
        ("04","作品集中管理","历史作品可播放、下载、删除和回填"),
    ]
    y=318
    for no,title,desc in items:
        rr(d,(64,y,1016,y+142),22,PANEL,"#334149",2)
        rr(d,(88,y+29,166,y+107),18,"#123c35")
        text(d,(127,y+68),no,28,GREEN,"mm")
        text(d,(200,y+28),title,31,TEXT)
        text(d,(200,y+79),desc,23,MUTED)
        y+=158
    text(d,(540,1011),"一套面板完成从素材到成片",25,YELLOW,"mm")
    return save(img,"02-核心优势.png")


def modes():
    img=canvas(); d=ImageDraw.Draw(img); header(d,3,"生成能力","三种常用视频生成方式","同一个工作台内切换")
    data=[("文生视频","只写提示词","适合创意探索与快速出片","TXT"),
          ("首尾帧生成","上传起始与结束画面","控制开场、动作过渡和收尾","A→B"),
          ("多参考素材","图片 0–9 张 / 视频 0–3 个","人物、场景、动作与声音均可引用","REF")]
    y=325
    for title,sub,desc,tag in data:
        rr(d,(64,y,1016,y+190),26,PANEL,"#35444a",2)
        rr(d,(92,y+38,242,y+152),22,"#102c29","#2d8877",2)
        text(d,(167,y+95),tag,31,GREEN,"mm")
        text(d,(280,y+30),title,35,TEXT)
        text(d,(280,y+84),sub,24,YELLOW)
        text(d,(280,y+128),desc,22,MUTED)
        y+=210
    rr(d,(64,970,1016,1028),16,"#123c35")
    text(d,(540,999),"分辨率 / 时长 / Steps / Seed 均可调",25,TEXT,"mm")
    return save(img,"03-三种生成模式.png")


def screenshot_card(index, name, kicker, title_value, subtitle, screenshot_path, steps):
    img=canvas(); d=ImageDraw.Draw(img); header(d,index,kicker,title_value,subtitle)
    shot=Image.open(screenshot_path).convert("RGB")
    box=(64,310,1016,820)
    rr(d,(54,300,1026,830),24,"#080b0d","#46565c",2)
    img.paste(fit(shot,box),box[:2])
    y=870
    widths=[int((952-(len(steps)-1)*12)/len(steps))]*len(steps)
    x=64
    for i,(label,desc) in enumerate(steps,1):
        w=widths[i-1]
        rr(d,(x,y,x+w,y+142),20,PANEL,"#35444a",2)
        text(d,(x+20,y+18),f"{i:02d}",22,GREEN)
        text(d,(x+20,y+53),label,25,TEXT)
        text(d,(x+20,y+96),desc,18,MUTED)
        x+=w+12
    return save(img,name)


def system_detail():
    img=canvas(); d=ImageDraw.Draw(img); header(d,6,"稳定与效率","生成过程看得见，也管得住","适合本地长任务与低显存环境")
    items=[("任务队列","自动等待，不用反复点生成"),("系统资源","CPU / 内存 / 磁盘 / GPU 实时查看"),
           ("显存预留","办公、多任务、挂机按场景选择"),("四档加速","标准 / Sage / Turbo / 组合模式"),
           ("历史持久化","服务重启后仍可查询和下载"),("一键维护","释放缓存、打开日志与生成目录")]
    for idx,(title,desc) in enumerate(items):
        col=idx%2; row=idx//2; x=64+col*486; y=320+row*210
        rr(d,(x,y,x+466,y+185),24,PANEL,"#35444a",2)
        rr(d,(x+24,y+24,x+82,y+82),14,"#123c35")
        text(d,(x+53,y+53),str(idx+1),23,GREEN,"mm")
        text(d,(x+104,y+25),title,29,TEXT)
        d.line((x+104,y+72,x+420,y+72),fill="#344149",width=2)
        text(d,(x+24,y+105),desc,21,MUTED)
    rr(d,(64,970,1016,1028),16,"#3c3120")
    text(d,(540,999),"本地运行 · 数据与作品留在自己的电脑",24,YELLOW,"mm")
    return save(img,"06-稳定与效率.png")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    cover(); advantage(); modes()
    screenshot_card(4,"04-工作台操作图.png","操作演示","三步提交一个视频任务","真实 MiniMax H3 Web 工作台",
        ROOT/".tmp/web-workbench.png",[("写提示词","描述画面与动作"),("上传素材","图片或参考视频"),("开始生成","自动排队并计时")])
    screenshot_card(5,"05-控制面板操作图.png","桌面控制","服务与资源一屏管理","真实 Windows 控制面板",
        ROOT/".tmp/control-panel.png",[("启动服务","一键启动或重启"),("查看资源","监控 CPU 与 GPU"),("调整设置","显存与加速方案")])
    system_detail()
