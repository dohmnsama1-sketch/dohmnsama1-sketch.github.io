from __future__ import annotations
import hashlib, json, os, re, subprocess, unicodedata
from pathlib import Path
import numpy as np, soundfile as sf
from scipy.signal import resample_poly
from faster_whisper import WhisperModel
from huggingface_hub import hf_hub_download, snapshot_download

ROOT=Path.cwd(); OUT=ROOT/"output"; EVIDENCE=ROOT/"evidence"; CACHE=ROOT/"model-cache"; PRIOR=ROOT/"prior"/"output"
for p in (OUT,EVIDENCE,CACHE): p.mkdir(exist_ok=True)
VOICE_REPO="rhasspy/piper-voices"; VOICE_REV=os.environ["PIPER_VOICE_REV"]; ASR_REV=os.environ["ASR_MODEL_REV"]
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
def tx(path):
 segs,_=asr.transcribe(str(path),language="ar",beam_size=5,vad_filter=True,word_timestamps=True)
 segs=list(segs); text=" ".join(x.text.strip() for x in segs).strip()
 probs=[float(w.probability) for x in segs for w in (x.words or []) if w.probability is not None]
 return text,probs

base="ar/ar_JO/clartts/medium/"
model=Path(hf_hub_download(VOICE_REPO,base+"ar_JO-clartts-medium.onnx",revision=VOICE_REV,cache_dir=CACHE/"piper"))
config=Path(hf_hub_download(VOICE_REPO,base+"ar_JO-clartts-medium.onnx.json",revision=VOICE_REV,cache_dir=CACHE/"piper"))
card=Path(hf_hub_download(VOICE_REPO,base+"MODEL_CARD",revision=VOICE_REV,cache_dir=CACHE/"piper"))
card_text=card.read_text()
if "Attribution 4.0 International" not in card_text or "rdh base model" not in card_text: raise RuntimeError("voice license/training chain guard failed")
asr_dir=CACHE/"asr"; snapshot_download("Systran/faster-whisper-small",revision=ASR_REV,local_dir=asr_dir)
asr=WhisperModel(str(asr_dir),device="cpu",compute_type="int8")

prompts=[
"قِسِ الدَّوَاءَ السَّائِلَ بِالْمِلِّيلِتْرِ بِاسْتِخْدَامِ الْأَدَاةِ الْمُرْفَقَةِ، وَالسِّرِنْجَةُ الْفَمَوِيَّةُ غَالِبًا أَدَقُّ لِلْكَمِّيَّاتِ الصَّغِيرَةِ.",
"قِسِ الدَّوَاءَ السَّائِلَ بِالْمِلِّيلِتْرِ. اسْتَخْدِمِ الْأَدَاةَ الْمُرْفَقَةَ. وَالسِّرِنْجَةُ الْفَمَوِيَّةُ غَالِبًا أَدَقُّ لِلْكَمِّيَّاتِ الصَّغِيرَةِ.",
"قِسِ الدَّوَاءَ السَّائِلَ، بِالْمِلِّيلِتْرِ، بِاسْتِخْدَامِ الْأَدَاةِ الْمُرْفَقَةِ؛ وَالسِّرِنْجَةُ الْفَمَوِيَّةُ غَالِبًا أَدَقُّ لِلْكَمِّيَّاتِ الصَّغِيرَةِ."]
rows=[]; best=None
for vi,prompt in enumerate(prompts):
 for length in (0.88,0.96,1.04):
  raw=OUT/f"piper-raw-v{vi}-l{int(length*100)}.wav"
  cmd=["python","-m","piper_tts","-m",str(model),"-f",str(raw),"--length-scale",str(length),"--sentence-silence","0.08","--",prompt]
  subprocess.run(cmd,check=True)
  audio,sr=sf.read(raw,dtype="float32"); audio=audio.mean(axis=1) if audio.ndim==2 else audio
  if sr!=24000: audio=resample_poly(audio,24000,sr).astype(np.float32)
  path=OUT/f"piper-segment-03-v{vi}-l{int(length*100)}.wav"; sf.write(path,audio,24000,subtype="PCM_16")
  text,probs=tx(path); failed=[p for p in ("بالمليلتر","السرنجة الفموية") if norm(p) not in norm(text)]
  row={"variant":vi,"length_scale":length,"prompt":prompt,"transcript":text,"wer":wer(canonical[3],text),
       "failed_critical_phrases":failed,"critical_pass":not failed,"mean_probability":sum(probs)/max(1,len(probs)),
       "sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"duration":len(audio)/24000,"path":str(path)}
  row["score"]=row["wer"]+len(failed)+max(0,.82-row["mean_probability"]); rows.append(row)
  if best is None or row["score"]<best["score"]: best=row

seg3,sr=sf.read(best["path"],dtype="float32"); seg3=seg3.mean(axis=1) if seg3.ndim==2 else seg3
retained={}
for i in (0,1,2,4,5):
 x,sr=sf.read(PRIOR/f"hybrid-segment-{i:02d}.wav",dtype="float32"); retained[i]=x.mean(axis=1) if x.ndim==2 else x
target_rms=float(np.median([np.sqrt(np.mean(x*x)) for x in retained.values()]))
seg3=seg3*min(1.8,target_rms/max(float(np.sqrt(np.mean(seg3*seg3))),1e-6))
segments=[retained[0],retained[1],retained[2],seg3,retained[4],retained[5]]
final=np.concatenate([z for i,x in enumerate(segments) for z in ([x,np.zeros(int(.18*24000),dtype=np.float32)] if i<5 else [x])])
final_path=OUT/"YHS_CHILD_MED_DOSE_piper_segment03_v6.wav"; sf.write(final_path,final,24000,subtype="PCM_16")
audio,sr=sf.read(final_path,dtype="float32"); text,probs=tx(final_path)
critical=["ملعقة المطبخ ليست أداة آمنة","حدود العمر والوزن","استخدم وزنا حديثا","بالمليلتر","السرنجة الفموية","المادة الفعالة نفسها","الطبيب أو الصيدلي"]
failed=[x for x in critical if norm(x) not in norm(text)]
mono=audio.mean(axis=1) if audio.ndim==2 else audio; duration=len(mono)/sr; rms=float(np.sqrt(np.mean(mono*mono)))
clipping=float(np.mean(np.abs(mono)>=.999)); silence=float(np.mean(np.abs(mono)<.003)); final_wer=wer(canonical_text,text)
mean_prob=float(sum(probs)/max(1,len(probs))); low_conf=float(sum(p<.65 for p in probs)/max(1,len(probs)))
segment_rms=[float(np.sqrt(np.mean(x*x))) for x in segments]; continuity=max(segment_rms)/max(min(segment_rms),1e-6)<=1.8
signal_pass=6<=duration<=60 and rms>=.01 and clipping<=.001 and silence<=.45 and continuity
asr_pass=final_wer<=.12 and not failed and mean_prob>=.80 and low_conf<=.10 and best["critical_pass"]
status="AUDIO_QA_PASS_COMPONENT_ONLY" if signal_pass and asr_pass else "HOLD"
manifest={"content_id":"BANK-202702-CHILD-MED-DOSE","registry_row":51,"fixed_planned_date":"2027-02-20",
"status":status,"release_authorized":False,"publication_attempted":False,"accepted_for_downstream":bool(status.startswith("AUDIO_QA_PASS")),
"strategy":"retain best v4 checkpoint; replace only segment 3 with ASR-ranked Piper clartts CC-BY-4.0 candidates",
"prior_audio_sha256":PRIOR_SHA,"script_sha256":script_sha,"asset":final_path.name,
"sha256":hashlib.sha256(final_path.read_bytes()).hexdigest(),"sample_rate":sr,"duration_seconds":duration,
"rms":rms,"clipping_fraction":clipping,"silence_fraction":silence,"segment_rms_continuity_pass":continuity,
"wer":final_wer,"transcript":text,"failed_critical_phrases":failed,"critical_phrase_pass":not failed,
"segment_3_individual_critical_pass":best["critical_pass"],"segment_3_individual_wer":best["wer"],
"mean_word_probability":mean_prob,"low_confidence_fraction":low_conf,"signal_and_prosody_screen_pass":signal_pass,
"human_listening":False,"candidate_count":len(rows),"selected_segment_3":{k:v for k,v in best.items() if k!="path"},
"piper_version":"1.9.2","voice_repository":VOICE_REPO,"voice_revision":VOICE_REV,
"voice_model_sha256":hashlib.sha256(model.read_bytes()).hexdigest(),"voice_config_sha256":hashlib.sha256(config.read_bytes()).hexdigest(),
"voice_model_card_sha256":hashlib.sha256(card.read_bytes()).hexdigest(),"voice_dataset_license":"CC BY 4.0",
"voice_attribution":"ClArTTS classical Arabic audiobook dataset; ar_JO-clartts-medium Piper voice",
"voice_model_card_url":"https://huggingface.co/rhasspy/piper-voices/blob/"+VOICE_REV+"/"+base+"MODEL_CARD",
"asr_revision":ASR_REV}
(EVIDENCE/"piper-clartts-v6-candidates.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2))
(EVIDENCE/"piper-clartts-v6-qa.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
print(json.dumps(manifest,ensure_ascii=False))
