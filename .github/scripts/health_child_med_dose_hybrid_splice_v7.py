from __future__ import annotations
import difflib, hashlib, json, os, re, unicodedata
from pathlib import Path
import numpy as np, soundfile as sf
from faster_whisper import WhisperModel
from huggingface_hub import snapshot_download

ROOT=Path.cwd(); OUT=ROOT/"output"; EVIDENCE=ROOT/"evidence"; CACHE=ROOT/"model-cache"
V4=ROOT/"v4"/"output"; V5=ROOT/"v5"/"output"; V6=ROOT/"v6"/"output"
for p in (OUT,EVIDENCE,CACHE): p.mkdir(exist_ok=True)
BASE_SHA="a152ca52a3d27bc13ed29dffa22f53fe4f1b6792e7796037b01ccde4353d4740"
WEIGHT_SHA="94cdcb4aada4630b116957ae97fc4df0c08b69b01ed24b57aefcf885a2d86391"
ML_SHA="b236e34b85f3142694bdd0ad35b56a1736e38dd81167bd713dab9dc727f287ae"
canonical=[
"ملعقة المطبخ ليست أداة آمنة لقياس دواء طفلك؛ فحجمها يختلف وقد تعطي جرعة أكبر أو أصغر.",
"اقرأ الملصق في كل مرة، واتبع حدود العمر والوزن.",
"وإذا كانت الجرعة مبنية على الوزن، استخدم وزنًا حديثًا ولا تخمّن.",
"قِس الدواء السائل بالمليلتر باستخدام الأداة المرفقة؛ والسرنجة الفموية غالبًا أدق للكميات الصغيرة.",
"لا تستخدم أداة دواء آخر، ولا تجمع منتجين قد يحتويان المادة الفعالة نفسها.",
"إذا لم تكن الجرعة أو التركيز واضحين، اسأل الطبيب أو الصيدلي قبل إعطاء الدواء."]
canonical_text=" ".join(canonical)
script_sha=hashlib.sha256(canonical_text.encode()).hexdigest()
if script_sha!="b1e83b928ec21c91648e91934315148781f5aa9d801ce3182655e5566977d0a7": raise RuntimeError("script drift")
base_final=V4/"YHS_CHILD_MED_DOSE_hybrid_v4.wav"; weight_src=V5/"part-2b-v2-s86.wav"; ml_src=V6/"piper-segment-03-v1-l96.wav"
for path,expected in ((base_final,BASE_SHA),(weight_src,WEIGHT_SHA),(ml_src,ML_SHA)):
 if hashlib.sha256(path.read_bytes()).hexdigest()!=expected: raise RuntimeError("source hash mismatch "+path.name)
marks=dict.fromkeys(map(ord,"ًٌٍَُِّْـ"),None)
def norm(v):
 v=unicodedata.normalize("NFKC",v).translate(marks); v=re.sub(r"[أإآٱ]","ا",v).replace("ى","ي")
 return " ".join(re.sub(r"[^\u0600-\u06FF0-9 ]+"," ",v).split())
def wer(a,b):
 a,b=norm(a).split(),norm(b).split(); prev=list(range(len(b)+1))
 for i,x in enumerate(a,1):
  cur=[i]
  for j,y in enumerate(b,1): cur.append(min(cur[-1]+1,prev[j]+1,prev[j-1]+(x!=y)))
  prev=cur
 return prev[-1]/max(1,len(a))
asr_dir=CACHE/"asr"; snapshot_download("Systran/faster-whisper-small",revision=os.environ["ASR_MODEL_REV"],local_dir=asr_dir)
asr=WhisperModel(str(asr_dir),device="cpu",compute_type="int8")
def transcribe(path):
 segs,_=asr.transcribe(str(path),language="ar",beam_size=5,vad_filter=True,word_timestamps=True)
 segs=list(segs); words=[w for s in segs for w in (s.words or [])]
 return " ".join(s.text.strip() for s in segs).strip(),words
def load(path):
 x,sr=sf.read(path,dtype="float32")
 if sr!=24000: raise RuntimeError("unexpected sample rate")
 return x.mean(axis=1) if x.ndim==2 else x
def crop_words(audio,words,start_i,end_i,pad=.04):
 start=max(0,float(words[start_i].start)-pad); end=min(len(audio)/24000,float(words[end_i].end)+pad)
 return audio[int(start*24000):int(end*24000)],(start,end)
def best_window(words,target,count):
 target=norm(target).replace(" ","")
 best=None
 for i in range(0,len(words)-count+1):
  s="".join(norm(w.word) for w in words[i:i+count])
  score=difflib.SequenceMatcher(None,s,target).ratio()
  if best is None or score>best[0]: best=(score,i,i+count-1,s)
 return best
def best_word(words,target):
 target=norm(target)
 return max((difflib.SequenceMatcher(None,norm(w.word),target).ratio(),i,norm(w.word)) for i,w in enumerate(words))
def cross_join(a,b,n=480):
 n=min(n,len(a),len(b))
 if n<=0:return np.concatenate([a,b])
 fade=np.linspace(0,1,n,dtype=np.float32)
 return np.concatenate([a[:-n],a[-n:]*(1-fade)+b[:n]*fade,b[n:]])
def replace(audio,start,end,insert):
 local=audio[int(start*24000):int(end*24000)]
 target_rms=float(np.sqrt(np.mean(local*local))) if len(local) else .1
 source_rms=float(np.sqrt(np.mean(insert*insert)))
 insert=insert*min(1.8,target_rms/max(source_rms,1e-6))
 return cross_join(cross_join(audio[:int(start*24000)],insert),audio[int(end*24000):])

seg2=load(V4/"hybrid-segment-02.wav"); seg3=load(V4/"hybrid-segment-03.wav")
weight=load(weight_src); ml=load(ml_src)
seg2_path=OUT/"base-seg2.wav"; seg3_path=OUT/"base-seg3.wav"; sf.write(seg2_path,seg2,24000); sf.write(seg3_path,seg3,24000)
weight_path=OUT/"weight-source.wav"; ml_path=OUT/"ml-source.wav"; sf.write(weight_path,weight,24000); sf.write(ml_path,ml,24000)
seg2_tx,seg2_words=transcribe(seg2_path); seg3_tx,seg3_words=transcribe(seg3_path)
weight_tx,weight_words=transcribe(weight_path); ml_tx,ml_words=transcribe(ml_path)
ws=best_window(weight_words,"استخدم وزنا حديثا",3)
if ws[0]<.75: raise RuntimeError("weight source phrase not alignable")
weight_clip,weight_span=crop_words(weight,weight_words,ws[1],ws[2])
wt=best_window(seg2_words,"استخدم وزنا حديثا",3)
if wt[0]<.55: raise RuntimeError("weight target phrase not alignable")
weight_target=(max(0,float(seg2_words[wt[1]].start)-.04),min(len(seg2)/24000,float(seg2_words[wt[2]].end)+.04))
mw=best_word(ml_words,"بالمليلتر")
if mw[0]<.80: raise RuntimeError("millilitre source word not alignable")
ml_clip,ml_span=crop_words(ml,ml_words,mw[1],mw[1])
mt=best_word(seg3_words,"بالمليلتر")
if mt[0]<.45: raise RuntimeError("millilitre target word not alignable")
ml_target=(max(0,float(seg3_words[mt[1]].start)-.04),min(len(seg3)/24000,float(seg3_words[mt[1]].end)+.04))
repaired2=replace(seg2,*weight_target,weight_clip); repaired3=replace(seg3,*ml_target,ml_clip)
r2=OUT/"hybrid-splice-segment-02.wav"; r3=OUT/"hybrid-splice-segment-03.wav"; sf.write(r2,repaired2,24000,subtype="PCM_16"); sf.write(r3,repaired3,24000,subtype="PCM_16")
r2_tx,r2_words=transcribe(r2); r3_tx,r3_words=transcribe(r3)
retained={i:load(V4/f"hybrid-segment-{i:02d}.wav") for i in (0,1,4,5)}
segments=[retained[0],retained[1],repaired2,repaired3,retained[4],retained[5]]
pieces=[]
for i,x in enumerate(segments):
 pieces.append(x)
 if i<5: pieces.append(np.zeros(int(.25*24000),dtype=np.float32))
final=np.concatenate(pieces); final_path=OUT/"YHS_CHILD_MED_DOSE_hybrid_token_splice_v7.wav"; sf.write(final_path,final,24000,subtype="PCM_16")
audio,sr=sf.read(final_path,dtype="float32"); final_tx,probs_words=transcribe(final_path)
probs=[float(w.probability) for w in probs_words if w.probability is not None]
critical=["ملعقة المطبخ ليست أداة آمنة","حدود العمر والوزن","استخدم وزنا حديثا","بالمليلتر","السرنجة الفموية","المادة الفعالة نفسها","الطبيب أو الصيدلي"]
failed=[x for x in critical if norm(x) not in norm(final_tx)]
mono=audio.mean(axis=1) if audio.ndim==2 else audio; duration=len(mono)/sr; rms=float(np.sqrt(np.mean(mono*mono)))
clipping=float(np.mean(np.abs(mono)>=.999)); silence=float(np.mean(np.abs(mono)<.003)); final_wer=wer(canonical_text,final_tx)
mean_prob=float(sum(probs)/max(1,len(probs))); low_conf=float(sum(p<.65 for p in probs)/max(1,len(probs)))
segment_rms=[float(np.sqrt(np.mean(x*x))) for x in segments]; continuity=max(segment_rms)/max(min(segment_rms),1e-6)<=1.8
signal_pass=6<=duration<=60 and rms>=.01 and clipping<=.001 and silence<=.45 and continuity
component_pass=norm("استخدم وزنا حديثا") in norm(r2_tx) and norm("بالمليلتر") in norm(r3_tx) and norm("السرنجة الفموية") in norm(r3_tx)
asr_pass=final_wer<=.12 and not failed and mean_prob>=.80 and low_conf<=.10 and component_pass
status="AUDIO_QA_PASS_COMPONENT_ONLY" if signal_pass and asr_pass else "HOLD"
manifest={"content_id":"BANK-202702-CHILD-MED-DOSE","registry_row":51,"fixed_planned_date":"2027-02-20",
"status":status,"release_authorized":False,"publication_attempted":False,"accepted_for_downstream":bool(status.startswith("AUDIO_QA_PASS")),
"strategy":"hash-guarded crossfade splice of standalone ASR-passing weight phrase and Piper millilitre token into best v4 segments",
"base_audio_sha256":BASE_SHA,"script_sha256":script_sha,"asset":final_path.name,"sha256":hashlib.sha256(final_path.read_bytes()).hexdigest(),
"sample_rate":sr,"duration_seconds":duration,"rms":rms,"clipping_fraction":clipping,"silence_fraction":silence,
"segment_rms_continuity_pass":continuity,"wer":final_wer,"transcript":final_tx,"failed_critical_phrases":failed,
"critical_phrase_pass":not failed,"component_critical_pass":component_pass,"mean_word_probability":mean_prob,
"low_confidence_fraction":low_conf,"signal_and_prosody_screen_pass":signal_pass,"human_listening":False,
"segment_2":{"before":seg2_tx,"after":r2_tx,"source":weight_tx,"source_sha256":WEIGHT_SHA,"source_alignment":ws,"target_alignment":wt,"source_span":weight_span,"target_span":weight_target},
"segment_3":{"before":seg3_tx,"after":r3_tx,"source":ml_tx,"source_sha256":ML_SHA,"source_alignment":mw,"target_alignment":mt,"source_span":ml_span,"target_span":ml_target},
"asr_revision":os.environ["ASR_MODEL_REV"],"piper_voice_license":"CC BY 4.0","piper_voice_revision":"613b6e5ad36ddca4e70e171957291483dc244d9f"}
(EVIDENCE/"hybrid-token-splice-v7-qa.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
print(json.dumps(manifest,ensure_ascii=False))
