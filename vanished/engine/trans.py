import numpy as np, math
from PIL import Image, ImageDraw, ImageFilter
W,H=1920,1080
yy,xx=np.mgrid[0:H,0:W]
def ease(p): return p*p*(3-2*p)
def mblur(a,px):
    if px<2: return a
    acc=np.zeros_like(a); k=7
    for j in range(k):
        s=int((j/(k-1)-0.5)*px); acc+=np.roll(a,s,axis=1)
    return acc/k
def card_t(A,B,p):
    e=ease(p); out=A*(1-0.35*e); sc=0.80+0.20*e*e; ang=8*(1-e)-1*e
    t2=min(1,p/0.65); cx=W/2+(1-ease(t2))*W*0.85
    im=Image.fromarray(B.astype(np.uint8)); bw=int(26*(1-e))
    c=Image.new('RGB',(W+2*bw,H+2*bw),(232,226,212)); c.paste(im,(bw,bw))
    c=c.resize((int(c.width*sc),int(c.height*sc)),Image.BILINEAR).convert('RGBA')
    sh=Image.new('RGBA',(c.width+120,c.height+120),(0,0,0,0)); m=Image.new('L',sh.size,0)
    ImageDraw.Draw(m).rectangle([70,80,70+c.width,80+c.height],fill=int(170*(1-0.6*e))); m=m.filter(ImageFilter.GaussianBlur(18)); sh.putalpha(m); sh.alpha_composite(c,(60,60))
    sh=sh.rotate(ang,expand=True,resample=Image.BICUBIC)
    base=Image.fromarray(out.astype(np.uint8)).convert('RGBA'); base.alpha_composite(sh,(int(cx-sh.width/2),int(H/2-sh.height/2)))
    return np.asarray(base.convert('RGB')).astype(np.float32)
def push_t(A,B,p):
    e=ease(p); sh=int(e*W); blur=int(70*math.sin(math.pi*p))
    out=np.concatenate([A[:,sh:],B[:,:sh]],axis=1) if sh>0 else A
    return mblur(out,blur)
def zoom_t(A,B,p):
    e=ease(p); sa=1+0.9*e; sb=1.35-0.35*e
    def sc(X,s):
        im=Image.fromarray(X.astype(np.uint8)); w2,h2=W/s,H/s
        return np.asarray(im.resize((W,H),Image.BILINEAR,box=((W-w2)/2,(H-h2)/2,(W+w2)/2,(H+h2)/2))).astype(np.float32)
    a=sc(A,sa); b=sc(B,sb); mix=min(1,max(0,(p-0.3)/0.4)); out=a*(1-mix)+b*mix
    flash=max(0,1-abs(p-0.5)/0.15)*0.35; return out*(1-flash)+255*flash
def wipe_t(A,B,p):
    e=ease(p); ang=math.radians(-18); c,s=math.cos(ang),math.sin(ang)
    proj=(xx-W/2)*c+(yy-H/2)*s; ext=abs((W/2)*c)+abs((H/2)*s)+60; th=-ext+2*ext*e
    mask=(proj<th).astype(np.float32)[...,None]; out=B*mask+A*(1-mask)
    edge=(np.abs(proj-th)<9).astype(np.float32)[...,None]; shadow=np.clip(1-(proj-th)/80,0,1)*(proj>=th)*0.35
    out=out*(1-shadow[...,None]); return out*(1-edge)+np.array([232,226,212],np.float32)*edge
def strips_t(A,B,p):
    out=A.copy(); k=8; sw=W//k
    for i in range(k):
        q=min(1,max(0,(p-i*0.045)/0.55)); e=ease(q); off=int((1-e)*H); x0=i*sw; x1=W if i==k-1 else x0+sw
        if off<H: out[off:,x0:x1]=B[:H-off,x0:x1]
        if 0<off<H: out[off:off+10,x0:x1]*=0.5
    return out
def fade_t(A,B,p):
    e=ease(p); return A*(1-e)+B*e
def flip_t(A,B,p):
    if p<0.5: s=math.cos(p*math.pi); X=A
    else: s=math.cos((1-p)*math.pi); X=B
    dark=1-0.5*(1-s); w=max(2,int(W*s)); im=Image.fromarray(X.astype(np.uint8)).resize((w,H),Image.BILINEAR)
    out=np.full((H,W,3),12,np.float32); x0=(W-w)//2; out[:,x0:x0+w]=np.asarray(im).astype(np.float32)*dark; return out
TR_FN={'card':card_t,'push':push_t,'zoom':zoom_t,'wipe':wipe_t,'strips':strips_t,'fade':fade_t,'flip':flip_t}
TR_DUR={'card':0.8,'push':0.8,'zoom':0.8,'wipe':0.8,'strips':0.8,'fade':0.5,'flip':0.8,'cut':0.0}
