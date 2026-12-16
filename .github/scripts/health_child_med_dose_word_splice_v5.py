from __future__ import annotations
import hashlib, json, os, re, unicodedata
from pathlib import Path
import numpy as np, soundfile as sf, torch
from faster_whisper import WhisperModel
from huggingface_hub import hf_hub_download, snapshot_download
from arabic_g2p import EXTRA_SYMBOLS, clean_phonemes
from kokoro import KModel, KPipeline
from kokoro import pipeline as kp

ROOT=Path.cwd(); OUT=ROOT/"output"; EVIDENCE=ROOT/"evidence"; CACHE=ROOT/"model-cache"; PRIOR=ROOT/"prior"/"output"
for p in (OUT,EVIDENCE,CACHE): p.mkdir(exist_ok=True)
NABRA_REPO="oddadmix/Nabra-82M-v0.1"; NABRA_REV=os.environ["NABRA_MODEL_REV"]; ASR_REV=os.environ["ASR_MODEL_REV"]
PRIOR_SHA="a152ca52a3d27bc13ed29dffa22f53fe4f1b6792e7796037b01ccde4353d4740"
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
prior_final=PRIOR/"YHS_CHILD_MED_DOSE_hybrid_v4.wav"
if hashlib.sha256(prior_final.read_bytes()).hexdigest()!=PRIOR_SHA: raise RuntimeError("prior hash mismatch")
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
def transcribe(path):
 segs,_=asr.transcribe(str(path),language="ar",beam_size=5,vad_filter=True,word_timestamps=True)
 segs=list(segs); text=" ".join(x.text.strip() for x in segs).strip()
 probs=[float(w.probability) for x in segs for w in (x.words or []) if w.probability is not None]
 return text,probs

config=hf_hub_download(NABRA_REPO,"config.json",revision=NABRA_REV,cache_dir=CACHE/"nabra")
weights=hf_hub_download(NABRA_REPO,"kokoro_arabic.pth",revision=NABRA_REV,cache_dir=CACHE/"nabra")
voice_path=hf_hub_download(NABRA_REPO,"af_msa.pt",revision=NABRA_REV,cache_dir=CACHE/"nabra")
readme=hf_hub_download(NABRA_REPO,"README.md",revision=NABRA_REV,cache_dir=CACHE/"nabra")
asr_dir=CACHE/"asr"; snapshot_download("Systran/faster-whisper-small",revision=ASR_REV,local_dir=asr_dir)
model=KModel(repo_id=NABRA_REPO,config=config,model=weights,disable_complex=True).eval(); model.vocab.update(EXTRA_SYMBOLS)
kp.LANG_CODES.setdefault("ar","ar"); pipeline=KPipeline(lang_code="ar",repo_id=NABRA_REPO,model=model)
old=pipeline.g2p
def g2p(v):
 p,t=old(v); return clean_phonemes(p),t
pipeline.g2p=g2p
voice=torch.load(voice_path,map_location="cpu",weights_only=True)
asr=WhisperModel(str(asr_dir),device="cpu",compute_type="int8")

parts={
"2a":("وإذا كانت الجرعة مبنية على الوزن",["وَإِذَا كَانَتِ الْجُرْعَةُ مَبْنِيَّةً عَلَى الْوَزْنِ"]),
"2b":("استخدم وزنا حديثا",["اِسْتَخْدِمْ وَزْنًا حَدِيثًا","اِسْتَخْدِمْ. وَزْنًا حَدِيثًا","اِسْتَخْدِمْ وَزَنًا حَدِيثًا","اِسْتَخْدِمْ وَزْنَنْ حَدِيثَنْ"]),
"2c":("ولا تخمن",["وَلَا تُخَمِّنْ"]),
"3a":("قس الدواء السائل",["قِسِ الدَّوَاءَ السَّائِلَ"]),
"3b":("بالمليلتر",["بِالْمِلِّيلِتْرِ","بِالْمِلِّي لِتْرِ","بِالْمِلِّي لِيتْرِ","بِالْمِلِيلِتْرْ","بِالْمِلْلِيلِتْرِ"]),
"3c":("باستخدام الأداة المرفقة",["بِاسْتِخْدَامِ الْأَدَاةِ الْمُرْفَقَةِ"]),
"3d":("والسرنجة الفموية غالبا أدق للكميات الصغيرة",["وَالسِّرِنْجَةُ الْفَمَوِيَّةُ غَالِبًا أَدَقُّ لِلْكَمِّيَّاتِ الصَّغِيرَةِ"])}
critical_keys={"2b","3b"}
rows=[]; chosen={}
for key,(target,variants) in parts.items():
 best=None; speeds=(0.86,0.92,0.98) if key in critical_keys else (0.90,0.97)
 for vi,prompt in enumerate(variants):
  for speed in speeds:
   torch.manual_seed(202612160+sum(map(ord,key))+vi*11+int(speed*100))
   chunks=[a.detach().cpu().numpy() for _,_,a in pipeline(prompt,voice=voice,speed=speed)]
   audio=np.concatenate(chunks).astype(np.float32)
   path=OUT/f"part-{key}-v{vi}-s{int(speed*100)}.wav"; sf.write(path,audio,24000,subtype="PCM_16")
   tx,probs=transcribe(path); cp=norm(target) in norm(tx)
   row={"key":key,"target":target,"prompt":prompt,"speed":speed,"path":str(path),"transcript":tx,
        "wer":wer(target,tx),"critical_pass":cp if key in critical_keys else None,
        "mean_probability":sum(probs)/max(1,len(probs)),"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
        "duration":len(audio)/24000}
   row["score"]=row["wer"]+(0 if key not in critical_keys or cp else 2)+max(0,0.82-row["mean_probability"])
   rows.append(row)
   if best is None or row["score"]<best["score"]: best=row
 chosen[key]=best

retained={}
for i in (0,1,4,5):
 x,sr=sf.read(PRIOR/f"hybrid-segment-{i:02d}.wav",dtype="float32")
 retained[i]=x.mean(axis=1) if x.ndim==2 else x
target_rms=float(np.median([np.sqrt(np.mean(x*x)) for x in retained.values()]))
def build_segment(keys,index):
 pieces=[]; manifest=[]
 for n,key in enumerate(keys):
  x,sr=sf.read(chosen[key]["path"],dtype="float32"); x=x.mean(axis=1) if x.ndim==2 else x
  rms=float(np.sqrt(np.mean(x*x))); x=x*min(1.8,target_rms/max(rms,1e-6))
  pieces.append(x); manifest.append({k:v for k,v in chosen[key].items() if k!="path"})
  if n+1<len(keys): pieces.append(np.zeros(int(.075*24000),dtype=np.float32))
 y=np.concatenate(pieces); path=OUT/f"word-splice-segment-{index:02d}.wav"; sf.write(path,y,24000,subtype="PCM_16")
 tx,probs=transcribe(path)
 return y,{"index":index,"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"duration":len(y)/24000,
           "transcript":tx,"wer":wer(canonical[index],tx),"parts":manifest}
seg2,m2=build_segment(["2a","2b","2c"],2); seg3,m3=build_segment(["3a","3b","3c","3d"],3)
segments=[retained[0],retained[1],seg2,seg3,retained[4],retained[5]]
pieces=[]
for i,x in enumerate(segments):
 pieces.append(x)
 if i<5: pieces.append(np.zeros(int(.18*24000),dtype=np.float32))
final=np.concatenate(pieces); final_path=OUT/"YHS_CHILD_MED_DOSE_word_splice_v5.wav"; sf.write(final_path,final,24000,subtype="PCM_16")
audio,sr=sf.read(final_path,dtype="float32"); tx,probs=transcribe(final_path)
critical=["ملعقة المطبخ ليست أداة آمنة","حدود العمر والوزن","استخدم وزنا حديثا","بالمليلتر","السرنجة الفموية","المادة الفعالة نفسها","الطبيب أو الصيدلي"]
failed=[x for x in critical if norm(x) not in norm(tx)]
mono=audio.mean(axis=1) if audio.ndim==2 else audio; duration=len(mono)/sr; rms=float(np.sqrt(np.mean(mono*mono)))
clipping=float(np.mean(np.abs(mono)>=.999)); silence=float(np.mean(np.abs(mono)<.003))
final_wer=wer(canonical_text,tx); mean_prob=float(sum(probs)/max(1,len(probs))); low_conf=float(sum(p<.65 for p in probs)/max(1,len(probs)))
segment_rms=[float(np.sqrt(np.mean(x*x))) for x in segments]; continuity=max(segment_rms)/max(min(segment_rms),1e-6)<=1.8
signal_pass=6<=duration<=60 and rms>=.01 and clipping<=.001 and silence<=.45 and continuity
parts_pass=all(chosen[k]["critical_pass"] for k in critical_keys)
asr_pass=final_wer<=.12 and not failed and mean_prob>=.80 and low_conf<=.10 and parts_pass
status="AUDIO_QA_PASS_COMPONENT_ONLY" if signal_pass and asr_pass else "HOLD"
manifest={"content_id":"BANK-202702-CHILD-MED-DOSE","registry_row":51,"fixed_planned_date":"2027-02-20",
"status":status,"release_authorized":False,"publication_attempted":False,"accepted_for_downstream":bool(status.startswith("AUDIO_QA_PASS")),
"strategy":"retain passing v4 segments; rebuild only segments 2 and 3 from ASR-ranked word/subphrase candidates",
"prior_audio_sha256":PRIOR_SHA,"script_sha256":script_sha,"asset":final_path.name,
"sha256":hashlib.sha256(final_path.read_bytes()).hexdigest(),"sample_rate":sr,"duration_seconds":duration,
"rms":rms,"clipping_fraction":clipping,"silence_fraction":silence,"segment_rms_continuity_pass":continuity,
"wer":final_wer,"transcript":tx,"failed_critical_phrases":failed,"critical_phrase_pass":not failed,
"critical_parts_individual_pass":parts_pass,"mean_word_probability":mean_prob,"low_confidence_fraction":low_conf,
"signal_and_prosody_screen_pass":signal_pass,"human_listening":False,"segment_repairs":[m2,m3],
"candidate_count":len(rows),"nabra_revision":NABRA_REV,"asr_revision":ASR_REV,"model_license":"Apache-2.0",
"source_model_card_sha256":hashlib.sha256(Path(readme).read_bytes()).hexdigest()}
(EVIDENCE/"word-splice-v5-candidates.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2))
(EVIDENCE/"word-splice-v5-qa.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
print(json.dumps(manifest,ensure_ascii=False))
