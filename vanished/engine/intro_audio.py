import numpy as np, soundfile as sf
from scipy.signal import butter, sosfilt
SR=44100; D=9.0; N=int(SR*D); rng=np.random.default_rng(2); t=np.arange(N)/SR
tm=[float(x) for x in open('times.txt').read().split('\n')[0].split()]; TT=float(open('times.txt').read().split('\n')[1])
out=np.zeros(N)
def add(x,s,g=1):
    i=int(s*SR); m=min(len(x),N-i); out[i:i+m]+=x[:m]*g
def thud(f=85,d=.16):
    n=int(SR*d); tt=np.arange(n)/SR; x=np.sin(2*np.pi*(f+60*np.exp(-tt*40))*tt)*np.exp(-tt*28)
    nz=sosfilt(butter(2,[1500,5000],'bp',fs=SR,output='sos'),rng.normal(size=n))*np.exp(-tt*90)*.5
    return x+nz
for s in tm: add(thud(rng.uniform(70,100)),s+.10,.30)
# title: sub boom + shimmer
n=int(SR*2.2); tt=np.arange(n)/SR
add(np.sin(2*np.pi*48*tt)*np.exp(-tt*2.2),TT,.5)
add(sosfilt(butter(2,[2500,7000],'bp',fs=SR,output='sos'),rng.normal(size=n))*np.exp(-tt*3)*.08,TT,1)
# very quiet bed (kept low)
bed=(np.sin(2*np.pi*73.4*t)+.5*np.sin(2*np.pi*110*t+1)+.3*np.sin(2*np.pi*146.8*t))
e=np.clip(t/1.5,0,1)*np.clip((D-t)/1.0,0,1); out+=bed*e*0.045
out/=max(1,np.abs(out).max()/.8); sf.write('a.wav',out,SR)
