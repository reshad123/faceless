import numpy as np, random, glob, os, subprocess
from PIL import Image, ImageFilter, ImageOps, ImageDraw, ImageFont
random.seed(7)
import json
CFG=json.load(open('intro.json'))   # {sets:{town:[paths]}, number, line1, line2, tagline}
sets=CFG['sets']
# interleave towns, 4-5 per town
order=[]
pools={k:[p for p in v if os.path.exists(p)] for k,v in sets.items()}
for k in pools: random.shuffle(pools[k])
keys=list(pools)
while sum(len(v) for v in pools.values())>0 and len(order)<30:
    for k in keys:
        if pools[k]: order.append(pools[k].pop())
order=order[:28]
W,H,FPS,DUR=1920,1080,30,9.0
def card(path,h):
    im=Image.open(path).convert('RGB'); im=ImageOps.grayscale(im); im=ImageOps.autocontrast(im,cutoff=1)
    w=int(im.width*h/im.height); im=im.resize((w,h),Image.LANCZOS)
    tint=Image.merge('RGB',[im.point(lambda v:min(255,int(v*1.03))),im,im.point(lambda v:int(v*0.93))])
    b=int(h*0.035)+8
    c=Image.new('RGB',(w+2*b,h+2*b),(232,226,212)); c.paste(tint,(b,b))
    return c
def make(path,h,ang):
    c=card(path,h).convert('RGBA'); pad=60
    sh=Image.new('RGBA',(c.width+2*pad,c.height+2*pad),(0,0,0,0))
    a=Image.new('L',(c.width+2*pad,c.height+2*pad),0); ImageDraw.Draw(a).rectangle([pad+8,pad+14,pad+c.width+8,pad+c.height+14],fill=150)
    a=a.filter(ImageFilter.GaussianBlur(16)); sh.putalpha(a); sh.paste(c,(pad,pad),c)
    return sh.rotate(ang,expand=True,resample=Image.BICUBIC)
# schedule
n=len(order); times=[]; t=0.3; dt=0.30
for i in range(n): times.append(t); t+=dt; dt=max(0.085,dt*0.9)
LAST=times[-1]+0.15
cards=[]
for i,p in enumerate(order):
    h=random.choice([430,500,560,620]); ang=random.uniform(-8,8)
    cx=random.gauss(W/2,330); cy=random.gauss(H/2,150); cx=min(max(cx,520),1400); cy=min(max(cy,330),760)
    cards.append((make(p,h,ang),cx,cy))
TITLE_T=LAST+0.15
# background
bg=np.zeros((H,W,3),np.float32); yy,xx=np.mgrid[0:H,0:W]; v=1-0.5*(((xx-W/2)/(W*0.75))**2+((yy-H/2)/(H*0.8))**2)
bg[:]=np.array([14,15,18],np.float32)*v[...,None]*1.0+4
base=Image.fromarray(bg.clip(0,255).astype(np.uint8)).convert('RGBA')
F=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'fonts')+'/'
f_big=ImageFont.truetype(F+'IBMPlexSansCondensed-Bold.ttf',420)
f_mid=ImageFont.truetype(F+'IBMPlexSansCondensed-Bold.ttf',120)
f_sm=ImageFont.truetype(F+'IBMPlexMono-Regular.ttf',34)
def ease(x): x=min(1,max(0,x)); return 1-(1-x)**3
def title_layer(a):
    L=Image.new('RGBA',(W,H),(0,0,0,0)); d=ImageDraw.Draw(L)
    col=(236,234,228,int(255*a)); red=(255,74,46,int(255*a))
    d.text((W/2-290,H/2-12),str(CFG['number']),font=f_big,fill=col,anchor='rm')
    d.text((W/2-250,H/2-110),CFG['line1'],font=f_mid,fill=col,anchor='lm')
    d.text((W/2-250,H/2+30),CFG['line2'],font=f_mid,fill=col,anchor='lm')
    d.rectangle([W/2-250,H/2+105,W/2-250+int(560*ease((a))),H/2+110],fill=red)
    d.text((W/2-250,H/2+160),CFG['tagline'],font=f_sm,fill=(139,144,151,int(255*a)),anchor='lm')
    return L
os.makedirs('fr',exist_ok=True)
pile=base.copy(); landed=0
N=int(DUR*FPS)
for f in range(N):
    t=f/FPS; frame=pile.copy()
    while landed<n and times[landed]+0.14<=t:
        im,cx,cy=cards[landed]; pile.alpha_composite(im,(int(cx-im.width/2),int(cy-im.height/2))); landed+=1
        frame=pile.copy()
    for i in range(landed,n):
        td=t-times[i]
        if td<0: break
        im,cx,cy=cards[i]; p=ease(td/0.14); s=1.22-0.22*p
        a=min(1,td/0.05)
        im2=im.resize((int(im.width*s),int(im.height*s)),Image.BILINEAR)
        if a<1: al=im2.getchannel('A').point(lambda v:int(v*a)); im2.putalpha(al)
        frame.alpha_composite(im2,(int(cx-im2.width/2),int(cy-im2.height/2)))
    # camera push
    z=1.0+0.05*(t/DUR); w2,h2=W/z,H/z; box=((W-w2)/2,(H-h2)/2,(W+w2)/2,(H+h2)/2)
    fr=frame.convert('RGB').resize((W,H),Image.BILINEAR,box=box)
    # title phase
    if t>=TITLE_T:
        q=ease((t-TITLE_T)/0.5)
        arr=np.asarray(fr).astype(np.float32)*(1-0.80*q)
        fr=Image.fromarray(arr.clip(0,255).astype(np.uint8))
        L=title_layer(q); fr=Image.alpha_composite(fr.convert('RGBA'),L).convert('RGB')
        # white flash
        if t<TITLE_T+0.12:
            fl=1-(t-TITLE_T)/0.12; fr=Image.blend(fr,Image.new('RGB',(W,H),(255,255,255)),0.55*fl)
    if t>DUR-0.6:
        k=(t-(DUR-0.6))/0.6; fr=Image.blend(fr,Image.new('RGB',(W,H),(0,0,0)),k)
    fr.save(f'fr/{f:04d}.jpg',quality=93)
print('frames',N,'drops',n,'title',round(TITLE_T,2),'last',round(LAST,2))
open('times.txt','w').write(' '.join(f'{x:.3f}' for x in times)+f'\n{TITLE_T:.3f}\n')
