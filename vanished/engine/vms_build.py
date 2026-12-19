import os, sys, json, subprocess, hashlib, math
P=os.environ['VMS_PROJECT']; sys.path.insert(0,P)
import numpy as np, soundfile as sf
from PIL import Image, ImageDraw, ImageFont
import gfx, subanim
from gfx import W,H,FPS
import photo
photo.IMG=P+'/photos_up/'; photo.ST=P+'/out/stills/'; os.makedirs(photo.ST,exist_ok=True)
from narr import S
NT=len(S)-2   # number of town sections: 0=hook, 1..NT=towns, NT+1=outro
import cues, trans
Z=cues.Z
OUT=P+'/out'; CL=OUT+'/clips'; OVD=OUT+'/ov'
for d in (OUT,CL,OVD): os.makedirs(d,exist_ok=True)
fr=lambda s: round(s*FPS)/FPS
LEAD=4.5; INTRO=9.0
# ------------------------------------------------------------ timeline
def trimmed(i,j):
    a,sr=sf.read(f'{P}/audio/s{i}_{j:02d}.wav',dtype='float32')
    if a.ndim>1: a=a.mean(1)
    e=np.where(np.abs(a)>0.012)[0]
    if len(e)==0: return a[:int(0.2*sr)] if len(a) else np.zeros(int(0.2*sr),np.float32),sr
    s0,s1=max(0,e[0]-int(0.03*sr)),min(len(a),e[-1]+int(0.06*sr)); return a[s0:s1],sr
secs=[]; t=0.0
for i,s in enumerate(S):
    lead=LEAD if 1<=i<=NT else 0.0; cur=lead; st={}
    for j,(txt,pause) in enumerate(s['sents']):
        a,sr=trimmed(i,j); sp=len(a)/sr
        slot=fr(sp+pause+(0.5 if j==len(s['sents'])-1 and i not in (0,NT+1) else 0))
        if i==NT+1 and j==len(s['sents'])-1: slot=fr(sp+0.8+6.0)
        if i==0 and j==len(s['sents'])-1: slot=fr(sp+0.6)
        st[j]=dict(start=cur,speech=sp,slot=slot); cur+=slot
    total=fr(cur); secs.append(dict(i=i,start=t,lead=lead,total=total,sents=st)); t+=total
    if i==0: t+=INTRO
TOTAL=t; title_start=secs[0]['total']
def off_of(i,j,o,key='slot'):
    if isinstance(o,str): return float(o.strip('%'))/100.0*secs[i]['sents'][j][key]
    return float(o)
# ------------------------------------------------------------ plan
CHAIN=['card','push','zoom','wipe','strips']
def plan(i):
    sc=secs[i]; z=Z[i]; shots=[]; seen=set(); prev=None; ti=i
    for k,(sj,o,(code,m,l,kw)) in enumerate(z['shots']):
        b=fr(sc['sents'][sj]['start']+off_of(i,sj,o))
        if k==0: tr='cut'
        elif z.get('cut'): tr='cut'
        elif prev==code: tr='fade'
        else: tr=CHAIN[ti%5]; ti+=1
        first=(code not in seen); seen.add(code)
        cred=cues.CRED.get(code) if (first and 1<=i<=NT) else None
        shots.append(dict(b=b,code=code,m=m,l=l,kw=kw,tr=tr,cred=cred)); prev=code
    ovs=[]
    for (sj,o,d,kind,kw) in z['ovs']:
        s0=sc['sents'][sj]; b=s0['start']+off_of(i,sj,o)
        if d is None: dd=max(1.2,s0['start']+s0['speech']+0.25-b)
        else: dd=d
        dd=min(dd,sc['total']-b-0.05); ovs.append((fr(b),max(0.8,dd),kind,kw))
    return shots,ovs
FMT={'dec':lambda v:f'{v:.1f}'}
def make_overlay(kind,kw,dur):
    n=fr(dur); h=hashlib.md5((kind+repr(sorted(kw.items()))+str(n)).encode()).hexdigest()[:12]; out=f'{OVD}/{kind}_{h}.mov'
    if os.path.exists(out): return out
    kw=dict(kw)
    if kind=='slam': g=gfx.ov_slam(kw.pop('text'),n,**kw)
    elif kind=='stamp': g=gfx.ov_stamp(kw['text'],n)
    elif kind=='counter': g=gfx.ov_counter(kw.pop('frm'),kw.pop('to'),n,kw.pop('label'),**kw)
    elif kind=='tag': g=gfx.ov_tag(kw['main'],kw.get('sub'),n)
    elif kind=='sub': g=subanim.ov_subscribe(n)   # subscribe button; cue: (sentence, 0.4, 4.5, 'sub', {})
    return gfx.render_overlay(g,out)
# ------------------------------------------------------------ frames
FD=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'fonts')+'/'
fh=ImageFont.truetype(FD+'IBMPlexSansCondensed-Bold.ttf',40); ft=ImageFont.truetype(FD+'IBMPlexMono-SemiBold.ttf',22); fm=ImageFont.truetype(FD+'IBMPlexMono-Regular.ttf',24)
def credit_sprite(name,src):
    tmp=Image.new('RGBA',(10,10)); d=ImageDraw.Draw(tmp)
    f1=fh if d.textlength(name,font=fh)<=760 else ImageFont.truetype(FD+'IBMPlexSansCondensed-Bold.ttf',30)
    w=int(max(d.textlength(name,font=f1),d.textlength(src or '',font=fm) if src else 0,148))+52; h=112 if src else 76
    L=Image.new('RGBA',(w,h+36),(0,0,0,0)); d=ImageDraw.Draw(L)
    d.rectangle([0,0,148,36],fill=(230,40,40,255)); d.text((16,5),'SOURCE',font=ft,fill=(255,255,255,255))
    d.rectangle([0,36,w,36+h],fill=(11,12,14,228)); d.text((24,36+(10 if src else 16)),name,font=f1,fill=(236,234,228,255))
    if src: d.text((24,36+66),src,font=fm,fill=(170,175,182,255))
    a=np.asarray(L).astype(np.float32); return a[...,:3],a[...,3:]/255.0
_cs={}
_stills={}
def still_of(sh):
    key=(sh['code'],sh['l'],repr(sorted(sh['kw'].items())))
    if key not in _stills:
        if len(_stills)>6: _stills.pop(next(iter(_stills)))
        p=photo.still(cues.path(sh['code']),sh['l'],**sh['kw']); _stills[key]=Image.open(p).convert('RGB')
    return _stills[key]
def ease3(p): return 3*p*p-2*p**3
def shot_frame(sh,u):
    im=still_of(sh); CW,CH=im.size; amp=0.055 if sh['l']=='card' else 0.11; m=sh['m']; e=ease3(min(1,max(0,u)))
    z={'in':1+amp*e,'out':1+amp*(1-e)}.get(m,1+amp); w2,h2=CW/z,CH/z
    dx=5*math.sin(u*9.0)*2; dy=4*math.cos(u*7.0)*2
    if m=='r': x0=(CW-w2)*e; y0=(CH-h2)/2+dy
    elif m=='l': x0=(CW-w2)*(1-e); y0=(CH-h2)/2+dy
    elif m=='up': x0=(CW-w2)/2+dx; y0=(CH-h2)*(1-e)
    elif m=='down': x0=(CW-w2)/2+dx; y0=(CH-h2)*e
    else: x0=(CW-w2)/2+dx; y0=(CH-h2)/2+dy
    x0=min(max(x0,0),CW-w2); y0=min(max(y0,0),CH-h2)
    return im.resize((W,H),Image.BILINEAR,box=(x0,y0,x0+w2,y0+h2))
rng=np.random.default_rng(5); NZ=[rng.normal(0,5.5,(H,W,1)).astype(np.float32) for _ in range(6)]
def render_photo_part(i):
    sc=secs[i]; shots,ovs=plan(i); lead=sc['lead']; T=sc['total']; TL=T-lead
    out=f'{CL}/ph{i}.mp4'
    if os.path.exists(out): return out
    n=len(shots); B=[s['b']-lead for s in shots]; B[0]=0.0; B.append(TL)
    D=[0.0]+[trans.TR_DUR[shots[k]['tr']] for k in range(1,n)]
    cmd=['ffmpeg','-y','-loglevel','error','-f','rawvideo','-pix_fmt','rgb24','-s',f'{W}x{H}','-r',str(FPS),'-i','-']; fl=[]; idx=1
    cmd+=['-stream_loop','-1','-i',OUT+'/dust.mp4']; di=idx; idx+=1
    fl.append('[0:v]format=yuv420p[g]'); fl.append(f"[{di}:v]fps={FPS},format=yuv420p,trim=duration={TL:.3f},setpts=PTS-STARTPTS[d]")
    fl.append("[g][d]blend=c0_mode=screen:c0_opacity=0.55:c1_expr='A':c2_expr='A',format=yuv420p[gd]"); last='gd'
    for q,(b,dd,kind,kw) in enumerate(ovs):
        p=make_overlay(kind,kw,dd); cmd+=['-i',p]
        fl.append(f"[{idx}:v]format=rgba,setpts=PTS-STARTPTS+{b-lead:.3f}/TB[o{q}]"); fl.append(f"[{last}][o{q}]overlay=eof_action=pass:repeatlast=0:format=auto[y{q}]"); last=f'y{q}'; idx+=1
    fl.append(f"[{last}]fade=t=in:st=0:d=0.5:color=black,fade=t=out:st={TL-0.5:.3f}:d=0.5:color=black,format=yuv420p[out]")
    tmp=out+'.tmp.mp4'
    cmd+=['-filter_complex',';'.join(fl),'-map','[out]','-r',str(FPS),'-c:v','libx264','-crf','23','-maxrate','12M','-bufsize','24M','-preset','veryfast','-pix_fmt','yuv420p','-threads','1',tmp]
    pr=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    N=int(round(TL*FPS)); k=0
    for f in range(N):
        t=f/FPS
        while k+1<n and t>=B[k+1]-1e-6: k+=1
        sh=shots[k]; len_k=(B[k+1]-B[k])+(D[k+1] if k+1<n else 0)*0+0.0
        def uu(kk,tt): return (tt-B[kk])/max(0.5,(B[kk+1]-B[kk])+(D[kk+1] if kk+1<n else 0))
        td=D[k]
        if k>0 and td>0 and t<B[k]+td:
            A=np.asarray(shot_frame(shots[k-1],uu(k-1,t))).astype(np.float32); Bf=np.asarray(shot_frame(sh,uu(k,t))).astype(np.float32)
            p=(t-B[k])/td; arr=trans.TR_FN[sh['tr']](A,Bf,min(1,max(0,p)))
        else:
            arr=np.asarray(shot_frame(sh,uu(k,t))).astype(np.float32)
        arr=arr+NZ[f%6]
        # credit box
        if sh['cred']:
            tl=t-B[k]; name,src=sh['cred']; a=min(1,max(0,(tl-(td+0.25))/0.25))*min(1,max(0,(td+3.7-tl)/0.3))
            if a>0:
                key=(name,src)
                if key not in _cs: _cs[key]=credit_sprite(name,src)
                rgb,al=_cs[key]; h,w=rgb.shape[:2]; x0,y0=70,860-36
                reg=arr[y0:y0+h,x0:x0+w]; arr[y0:y0+h,x0:x0+w]=reg*(1-al*a)+rgb*(al*a)
        pr.stdin.write(arr.clip(0,255).astype(np.uint8).tobytes())
        if f%300==0: print(i,f,N,flush=True)
    pr.stdin.close(); rc=pr.wait()
    if rc: raise SystemExit('ffmpeg failed %d'%rc)
    os.rename(tmp,out); return out
def render_card(i):
    return f"{P}/cards/out/{cues.CARD_KEYS[i]}.mp4"
def render_section(i):
    out=f'{CL}/sec{i}.mp4'
    if os.path.exists(out): return out
    ph=render_photo_part(i)
    if secs[i]['lead']>0:
        lst=f'{CL}/sec{i}.txt'; open(lst,'w').write(f"file '{render_card(i)}'\nfile '{ph}'\n")
        subprocess.run(['ffmpeg','-y','-loglevel','error','-f','concat','-safe','0','-i',lst,'-c','copy',out+'.tmp.mp4'],check=True); os.rename(out+'.tmp.mp4',out)
    else: os.rename(ph,out)
    return out
def dump_timeline():
    tl=dict(total=TOTAL,title_start=title_start,intro=INTRO,lead=LEAD,sections=[dict(i=s['i'],start=s['start'],total=s['total'],lead=s['lead'],sents={str(j):v for j,v in s['sents'].items()}) for s in secs])
    json.dump(tl,open(OUT+'/timeline.json','w'),indent=1)
def voice_track():
    SR=24000; v=np.zeros(int((TOTAL+3)*SR),np.float32)
    for sc in secs:
        for j,st in sc['sents'].items():
            a,sr=trimmed(sc['i'],j); k=int((sc['start']+st['start'])*SR); v[k:k+len(a)]+=a
    sf.write(OUT+'/voice.wav',v,SR)
if __name__=='__main__':
    dump_timeline(); print('TOTAL',round(TOTAL,1),[round(s['total'],1) for s in secs])
    if '--timeline' in sys.argv: sys.exit()
    if not os.path.exists(OUT+'/voice.wav') or '--force' in sys.argv: voice_track()
    which=[int(a) for a in sys.argv[1:] if a.isdigit()]
    for s in secs:
        if not which or s['i'] in which: print('render',s['i'],flush=True); render_section(s['i'])
    print('DONE')
