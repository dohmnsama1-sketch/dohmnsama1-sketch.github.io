from __future__ import annotations
import difflib, hashlib, json, os, re, unicodedata
from pathlib import Path
import numpy as np, soundfile as sf
from faster_whisper import WhisperModel
from huggingface_hub import snapshot_download
ROOT=Path.cwd(); OUT=ROOT/"output"; EVIDENCE=ROOT/"evidence"; CACHE=ROOT/"model-cache"; V4=ROOT/"v4"/"output"; V6=ROOT/"v6"/"output"
for p in (OUT,EVIDENCE,CACHE):p.mkdir(exist_ok=True)
BASE_SHA="a152ca52a3d27bc13ed29dffa22f53fe4f1b6792e7796037b01ccde4353d4740"; ML_SHA="b236e34b85f3142694bdd0ad35b56a1736e38dd81167bd713dab9dc727f287ae"
canonical=["ملعقة المطبخ ليست أداة آمنة لقياس دواء طفلك؛ فحجمها يختلف وقد تعطي جرعة أكبر أو أصغر.","اقرأ الملصق في كل مرة، واتبع حدود العمر والوزن.","وإذا كانت الجرعة مبنية على الوزن، استخدم وزنًا حديثًا ولا تخمّن.","قِس الدواء السائل بالمليلتر باستخدام الأداة المرفقة؛ والسرنجة الفموية غالبًا أدق للكميات الصغيرة.","لا تستخدم أداة دواء آخر، ولا تجمع منتجين قد يحتويان المادة الفعالة نفسها.","إذا لم تكن الجرعة أو التركيز واضحين، اسأل الطبيب أو الصيدلي قبل إعطاء الدواء."]
canonical_text=" ".join(canonical); script_sha=hashlib.sha256(canonical_text.encode()).hexdigest()
if script_sha!="b1e83b928ec21c91648e91934315148781f5aa9d801ce3182655e5566977d0a7":raise RuntimeError("script drift")
base=V4/"YHS_CHILD_MED_DOSE_hybrid_v4.wav"; ml_src=V6/"piper-segment-03-v1-l96.wav"
if hashlib.sha256(base.read_bytes()).hexdigest()!=BASE_SHA or hashlib.sha256(ml_src.read_bytes()).hexdigest()!=ML_SHA:raise RuntimeError("source hash mismatch")
marks=dict.fromkeys(map(ord,"ًٌٍَُِّْـ"),None)
def norm(v):
 v=unicodedata.normalize("NFKC",v).translate(marks);v=re.sub(r"[أإآٱ]","ا",v).replace("ى","ي")
 return " ".join(re.sub(r"[^\u0600-\u06FF0-9 ]+"," ",v).split())
def wer(a,b):
 a,b=norm(a).split(),norm(b).split();p=list(range(len(b)+1))
 for i,x in enumerate(a,1):
  c=[i]
  for j,y in enumerate(b,1):c.append(min(c[-1]+1,p[j]+1,p[j-1]+(x!=y)))
  p=c
 return p[-1]/max(1,len(a))
asr_dir=CACHE/"asr";snapshot_download("Systran/faster-whisper-small",revision=os.environ["ASR_MODEL_REV"],local_dir=asr_dir);asr=WhisperModel(str(asr_dir),device="cpu",compute_type="int8")
def tx(path):
 s,_=asr.transcribe(str(path),language="ar",beam_size=5,vad_filter=True,word_timestamps=True);s=list(s);w=[x for z in s for x in(z.words or [])]
 return " ".join(z.text.strip() for z in s).strip(),w
def load(path):
 x,sr=sf.read(path,dtype="float32")
 if sr!=24000:raise RuntimeError("sample rate")
 return x.mean(axis=1) if x.ndim==2 else x
def best_window(words,target,count):
 target=norm(target).replace(" ","");best=None
 for i in range(len(words)-count+1):
  got="".join(norm(w.word) for w in words[i:i+count]);score=difflib.SequenceMatcher(None,got,target).ratio()
  if best is None or score>best[0]:best=(score,i,i+count-1,got)
 return best
def best_word(words,target):
 return max((difflib.SequenceMatcher(None,norm(w.word),norm(target)).ratio(),i,norm(w.word)) for i,w in enumerate(words))
def cross(a,b,n=360):
 n=min(n,len(a),len(b))
 if n<=0:return np.concatenate([a,b])
 f=np.linspace(0,1,n,dtype=np.float32);return np.concatenate([a[:-n],a[-n:]*(1-f)+b[:n]*f,b[n:]])
seg2=load(V4/"hybrid-segment-02.wav");seg3=load(V4/"hybrid-segment-03.wav");ml=load(ml_src)
p2=OUT/"base2.wav";p3=OUT/"base3.wav";pm=OUT/"ml.wav";sf.write(p2,seg2,24000);sf.write(p3,seg3,24000);sf.write(pm,ml,24000)
t2,w2=tx(p2);t3,w3=tx(p3);tm,wm=tx(pm)
use=best_word(w2,"استخدم")
if use[0]<.7:raise RuntimeError("use word not alignable")
pause_at=int(float(w2[use[1]].end)*24000);repaired2=np.concatenate([seg2[:pause_at],np.zeros(int(.085*24000),dtype=np.float32),seg2[pause_at:]])
src=best_window(wm,"بالمليلتر",2);tgt=best_window(w3,"بالمليلتر",2)
if src[0]<.75 or tgt[0]<.65:raise RuntimeError("two-token millilitre span not alignable")
ss=max(0,float(wm[src[1]].start)-.035);se=min(len(ml)/24000,float(wm[src[2]].end)+.035);clip=ml[int(ss*24000):int(se*24000)]
ts=max(0,float(w3[tgt[1]].start)-.035);te=min(len(seg3)/24000,float(w3[tgt[2]].end)+.035);local=seg3[int(ts*24000):int(te*24000)]
clip=clip*min(1.8,float(np.sqrt(np.mean(local*local)))/max(float(np.sqrt(np.mean(clip*clip))),1e-6))
repaired3=cross(cross(seg3[:int(ts*24000)],clip),seg3[int(te*24000):])
r2=OUT/"boundary-pause-segment-02.wav";r3=OUT/"two-token-splice-segment-03.wav";sf.write(r2,repaired2,24000,subtype="PCM_16");sf.write(r3,repaired3,24000,subtype="PCM_16")
r2tx,_=tx(r2);r3tx,_=tx(r3)
ret={i:load(V4/f"hybrid-segment-{i:02d}.wav") for i in(0,1,4,5)};segments=[ret[0],ret[1],repaired2,repaired3,ret[4],ret[5]]
pieces=[]
for i,x in enumerate(segments):
 pieces.append(x)
 if i<5:pieces.append(np.zeros(int(.25*24000),dtype=np.float32))
final=np.concatenate(pieces);fp=OUT/"YHS_CHILD_MED_DOSE_boundary_repair_v8.wav";sf.write(fp,final,24000,subtype="PCM_16")
audio,sr=sf.read(fp,dtype="float32");text,words=tx(fp);probs=[float(w.probability) for w in words if w.probability is not None]
critical=["ملعقة المطبخ ليست أداة آمنة","حدود العمر والوزن","استخدم وزنا حديثا","بالمليلتر","السرنجة الفموية","المادة الفعالة نفسها","الطبيب أو الصيدلي"];failed=[x for x in critical if norm(x) not in norm(text)]
mono=audio.mean(axis=1) if audio.ndim==2 else audio;duration=len(mono)/sr;rms=float(np.sqrt(np.mean(mono*mono)));clipf=float(np.mean(np.abs(mono)>=.999));sil=float(np.mean(np.abs(mono)<.003));fw=wer(canonical_text,text);mp=float(sum(probs)/max(1,len(probs)));lc=float(sum(p<.65 for p in probs)/max(1,len(probs)))
srms=[float(np.sqrt(np.mean(x*x))) for x in segments];cont=max(srms)/max(min(srms),1e-6)<=1.8;signal=6<=duration<=60 and rms>=.01 and clipf<=.001 and sil<=.45 and cont
component=norm("استخدم وزنا حديثا") in norm(r2tx) and norm("بالمليلتر") in norm(r3tx) and norm("السرنجة الفموية") in norm(r3tx);passed=fw<=.12 and not failed and mp>=.80 and lc<=.10 and component
status="AUDIO_QA_PASS_COMPONENT_ONLY" if signal and passed else "HOLD"
m={"content_id":"BANK-202702-CHILD-MED-DOSE","registry_row":51,"fixed_planned_date":"2027-02-20","status":status,"release_authorized":False,"publication_attempted":False,"accepted_for_downstream":bool(status.startswith("AUDIO_QA_PASS")),"strategy":"restore v4 segment 2 with 85ms boundary pause; replace full two-token Piper millilitre span in v4 segment 3","base_audio_sha256":BASE_SHA,"script_sha256":script_sha,"asset":fp.name,"sha256":hashlib.sha256(fp.read_bytes()).hexdigest(),"sample_rate":sr,"duration_seconds":duration,"rms":rms,"clipping_fraction":clipf,"silence_fraction":sil,"segment_rms_continuity_pass":cont,"wer":fw,"transcript":text,"failed_critical_phrases":failed,"critical_phrase_pass":not failed,"component_critical_pass":component,"mean_word_probability":mp,"low_confidence_fraction":lc,"signal_and_prosody_screen_pass":signal,"human_listening":False,"segment_2":{"before":t2,"after":r2tx,"pause_after_word_index":use},"segment_3":{"before":t3,"after":r3tx,"source":tm,"source_alignment":src,"target_alignment":tgt,"source_span":[ss,se],"target_span":[ts,te],"source_sha256":ML_SHA},"asr_revision":os.environ["ASR_MODEL_REV"],"piper_voice_license":"CC BY 4.0","piper_voice_revision":"613b6e5ad36ddca4e70e171957291483dc244d9f"}
(EVIDENCE/"boundary-repair-v8-qa.json").write_text(json.dumps(m,ensure_ascii=False,indent=2));print(json.dumps(m,ensure_ascii=False))
