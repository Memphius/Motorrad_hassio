"""Generate original, non-BMW-trademark motorcycle brand artwork (Pillow)."""
from PIL import Image, ImageDraw, ImageFont
from pathlib import Path

p = Path(__file__).resolve().parents[1] / "custom_components/bmw_motorrad_connectedride/brand"
S = 4
im = Image.new("RGBA", (256*S, 256*S))
d = ImageDraw.Draw(im)
def pts(seq):
    return [(int(x*S), int(y*S)) for x,y in seq]
def line(seq, col, width):
    d.line(pts(seq), fill=col, width=width*S, joint="curve")
def poly(seq,col):
    d.polygon(pts(seq),fill=col)
def circ(x,y,r,col,stroke=None,w=1):
    d.ellipse((int((x-r)*S),int((y-r)*S),int((x+r)*S),int((y+r)*S)),fill=col,outline=stroke,width=w*S)
navy,white,blue,steel = "#102438","#EAF3FA","#51C8EE","#7897AB"
d.rounded_rectangle((8*S,8*S,248*S,248*S),radius=52*S,fill=navy)
for x in (61,195):
    circ(x,181,37,navy,white,7); circ(x,181,26,navy,steel,2)
    for dx,dy in ((0,-25),(22,12),(-22,12)):
        line([(x,181),(x+dx,181+dy)],steel,2)
    circ(x,181,5,blue)
line([(61,181),(105,165),(140,126),(183,138),(195,181)],white,8)
line([(105,165),(143,175),(183,138)],blue,7)
line([(175,104),(195,181)],steel,7)
line([(166,104),(187,103),(192,116)],white,5)
poly([(113,143),(140,140),(155,160),(144,178),(116,174),(106,160)],steel)
line([(110,155),(97,155),(91,164),(103,174),(126,168)],white,5)
poly([(37,124),(79,119),(99,127),(116,108),(151,96),(175,105),(181,128),(159,143),(118,138),(96,139),(76,133),(40,135)],white)
poly([(116,108),(152,96),(175,105),(178,120),(151,123),(130,135),(106,135)],blue)
# A swept-back handlebar connected to the triple clamp; grip is horizontal.
line([(169,105),(164,91),(153,80)],steel,5)
line([(141,79),(154,79),(160,83)],white,5)
# Separate windscreen, leaning toward the rider, not a floating handlebar.
poly([(176,98),(167,73),(182,75),(190,98)],steel)
line([(176,98),(190,98),(196,113),(207,123)],white,4)
line([(175,148),(195,143),(215,152)],blue,5)
line([(40,124),(26,116),(55,116)],steel,5)
im = im.resize((256,256), Image.Resampling.LANCZOS)
p.mkdir(exist_ok=True)
im.save(p/"icon.png",optimize=True)
for file,c1,c2 in [("logo.png","#102438","#43667D"),("dark_logo.png","#F1F7FB","#9AB8CD")]:
    banner=Image.new("RGBA",(640,180))
    banner.alpha_composite(im.resize((168,168),Image.Resampling.LANCZOS),(6,6))
    draw=ImageDraw.Draw(banner)
    f=ImageFont.truetype("DejaVuSans-Bold.ttf",42)
    sub=ImageFont.truetype("DejaVuSans.ttf",25)
    draw.text((190,45),"Motorrad",font=f,fill=c1)
    draw.text((192,102),"ConnectedRide · Home Assistant",font=sub,fill=c2)
    banner.save(p/file,optimize=True)
