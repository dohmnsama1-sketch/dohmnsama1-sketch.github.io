"""Conservative automated Arabic speech QA. ASR is not human listening.
Bind all results to exact media; do not grant release from this report alone."""
import argparse, hashlib, json, pathlib, re, unicodedata, math, traceback, wave

def norm(s):
    s=unicodedata.normalize("NFKC",s)
    s="".join(c for c in s if not unicodedata.combining(c))
    s=s.replace("ـ","").translate(str.maketrans("أإآٱى","ااااي"))
    return re.findall(r"[^\W_]+",s.lower(),flags=re.UNICODE)

def distance(a,b):
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        nxt=[i]
        for j,y in enumerate(b,1): nxt.append(min(nxt[-1]+1,row[j]+1,row[j-1]+(x!=y)))
        row=nxt
    return row[-1]

def evaluate(reference, observed, critical, confidence):
    a,b=norm(reference),norm(observed)
    wer=distance(a,b)/max(1,len(a))
    phrases=[p for p in critical if not (" "+" ".join(norm(p))+" ") in (" "+" ".join(b)+" ")]
    scores=list(confidence)
    ok=bool(a and b and critical and scores) and all(isinstance(x,(int,float)) and math.isfinite(x) and 0<=x<=1 for x in scores)
    mean=sum(scores)/len(scores) if ok else None
    low=sum(x<0.5 for x in scores)/len(scores) if ok else None
    # Conservative initial engineering thresholds, not a validated pronunciation metric.
    passed=bool(ok and wer<=0.08 and not phrases and mean>=0.80 and low<=0.05)
    return dict(status="PASS_AUTOMATED_INTELLIGIBILITY" if passed else "HOLD",
                wer=round(wer,5),missing_critical_phrases=phrases,mean_word_probability=mean,
                low_confidence_fraction=low,reference_words=len(a),observed_words=len(b),
                human_listening=False,prosody_validated=False,release_authorized=False)

def decode_pcm_for_asr(file):
    """Decode PCM WAV with stdlib and resample to 16 kHz mono float32."""
    import numpy as np
    with wave.open(str(file),"rb") as w:
        channels=w.getnchannels(); width=w.getsampwidth(); rate=w.getframerate(); frames=w.getnframes()
        if width != 2 or channels < 1 or rate < 8000:
            raise ValueError(f"unsupported WAV layout: channels={channels}, width={width}, rate={rate}")
        raw=w.readframes(frames)
    pcm=np.frombuffer(raw,dtype="<i2").reshape(-1,channels).astype(np.float32).mean(axis=1)/32768.0
    if rate != 16000:
        out_n=max(1,round(pcm.size*16000/rate))
        pcm=np.interp(np.arange(out_n,dtype=np.float64)*rate/16000.0,np.arange(pcm.size,dtype=np.float64),pcm).astype(np.float32)
    if pcm.size < 1600 or not np.isfinite(pcm).all():
        raise ValueError("decoded audio is empty, too short, or non-finite")
    return pcm

