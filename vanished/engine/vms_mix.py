"""Final mix: concat the section clips, duck the music under the voice, loudness-normalise, write the SRT and chapters.
Usage (cwd and VMS_PROJECT = project folder):  python vms_mix.py <output-name>
Needs out/timeline.json (vms_build.py), out/voice.wav, out/music.wav, out/sfx.wav (vms_audio.py), out/clips/*.mp4."""
import os, sys, json, subprocess, textwrap
P = os.environ['VMS_PROJECT']; sys.path.insert(0, P); os.chdir(P)
from narr import S
name = sys.argv[1] if len(sys.argv) > 1 else 'video'
tl = json.load(open('out/timeline.json')); TOT = tl['total']; NT = len(S) - 2
os.makedirs('final', exist_ok=True)
order = ['sec0', 'intro'] + [f'sec{i}' for i in range(1, NT + 2)]
open('out/concat.txt', 'w').write(''.join(f"file '{P}/out/clips/{n}.mp4'\n" for n in order))
subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', 'out/concat.txt', '-c', 'copy', 'out/video_only.mp4'], check=True)
fc = ("[0:a]aresample=48000,highpass=f=70,acompressor=threshold=0.1:ratio=3:attack=5:release=90:makeup=2.5,equalizer=f=3200:t=q:w=1:g=2,pan=stereo|c0=c0|c1=c0,asplit=2[v][vs];"
      "[1:a]aresample=48000,volume=0.39[m0];[m0][vs]sidechaincompress=threshold=0.02:ratio=9:attack=20:release=450:makeup=1[md];"
      "[2:a]aresample=48000,volume=0.85[fx];"
      "[v][md][fx]amix=inputs=3:normalize=0:duration=longest,atrim=0:%.3f,loudnorm=I=-16:TP=-1.5:LRA=11[a]" % TOT)
subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', 'out/voice.wav', '-i', 'out/music.wav', '-i', 'out/sfx.wav', '-filter_complex', fc,
                '-map', '[a]', '-c:a', 'aac', '-b:a', '192k', 'out/audio_mix.m4a'], check=True)
subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', 'out/video_only.mp4', '-i', 'out/audio_mix.m4a', '-map', '0:v', '-map', '1:a',
                '-c:v', 'copy', '-c:a', 'copy', '-shortest', '-movflags', '+faststart', f'final/{name}.mp4'], check=True)

def ts(t):
    h = int(t // 3600); m = int(t % 3600 // 60); s = t % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}".replace('.', ',')
out = []; n = 1
for sc in tl['sections']:
    i = sc['i']
    for j, (txt, p) in enumerate(S[i]['sents']):
        st = sc['start'] + sc['sents'][str(j)]['start']; sp = sc['sents'][str(j)]['speech']
        if i > 0: st += tl['intro']
        words = txt.split(); chunks = []; cur = []
        for w in words:
            cur.append(w)
            if len(' '.join(cur)) >= 70 and w[-1] in ',.:;?' or len(' '.join(cur)) >= 84: chunks.append(' '.join(cur)); cur = []
        if cur: chunks.append(' '.join(cur))
        tot = sum(len(c) for c in chunks) or 1; t = st
        for c in chunks:
            d = sp * len(c) / tot
            out.append(f"{n}\n{ts(t)} --> {ts(t + d - 0.03)}\n" + '\n'.join(textwrap.wrap(c, 42)) + "\n"); n += 1; t += d
open(f'final/{name}.srt', 'w').write('\n'.join(out))

def clock(t):
    t = int(t); return f"{t // 60}:{t % 60:02d}" if t < 3600 else f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"
lines = []
for sc in tl['sections']:
    i = sc['i']; st = sc['start'] + (tl['intro'] if i > 0 else 0)
    label = 'The question' if i == 0 else ('Which town next?' if i == NT + 1 else S[i]['title'].title())
    lines.append(f"{clock(st if i else 0)} {label}")
open(f'final/{name}_chapters.txt', 'w').write('\n'.join(lines) + '\n')
print('done', name, round(TOT, 1), 's')
