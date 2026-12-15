from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import unicodedata

import numpy as np
import soundfile as sf
import torch
from faster_whisper import WhisperModel
from huggingface_hub import hf_hub_download, snapshot_download
from arabic_g2p import EXTRA_SYMBOLS, clean_phonemes
from kokoro import KModel, KPipeline
from kokoro import pipeline as kp

ROOT = Path.cwd()
OUT = ROOT / "output"
EVIDENCE = ROOT / "evidence"
CACHE = ROOT / "model-cache"
PRIOR = ROOT / "prior" / "output"
for path in (OUT, EVIDENCE, CACHE):
    path.mkdir(exist_ok=True)

NABRA_REPO = "oddadmix/Nabra-82M-v0.1"
NABRA_REV = os.environ["NABRA_MODEL_REV"]
ASR_REV = os.environ["ASR_MODEL_REV"]
KOKORO_COMMIT = os.environ["KOKORO_COMMIT"]
PRIOR_SHA = "3eaf65ebf380c810cfc553b332fdc40fd51eaa83f2c5f10fbbe61a5688b2bc75"

canonical = [
    "ملعقة المطبخ ليست أداة آمنة لقياس دواء طفلك؛ فحجمها يختلف وقد تعطي جرعة أكبر أو أصغر.",
    "اقرأ الملصق في كل مرة، واتبع حدود العمر والوزن.",
    "وإذا كانت الجرعة مبنية على الوزن، استخدم وزنًا حديثًا ولا تخمّن.",
    "قِس الدواء السائل بالمليلتر باستخدام الأداة المرفقة؛ والسرنجة الفموية غالبًا أدق للكميات الصغيرة.",
    "لا تستخدم أداة دواء آخر، ولا تجمع منتجين قد يحتويان المادة الفعالة نفسها.",
    "إذا لم تكن الجرعة أو التركيز واضحين، اسأل الطبيب أو الصيدلي قبل إعطاء الدواء.",
]
canonical_text = " ".join(canonical)
script_sha = hashlib.sha256(canonical_text.encode()).hexdigest()
if script_sha != "b1e83b928ec21c91648e91934315148781f5aa9d801ce3182655e5566977d0a7":
    raise RuntimeError("Reserved script hash drift")
prior_final = PRIOR / "YHS_CHILD_MED_DOSE_silma_audio_v2.wav"
if hashlib.sha256(prior_final.read_bytes()).hexdigest() != PRIOR_SHA:
    raise RuntimeError("Prior SILMA v2 hash mismatch")

marks = dict.fromkeys(map(ord, "ًٌٍَُِّْـ"), None)
def norm(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).translate(marks)
    value = re.sub(r"[أإآٱ]", "ا", value).replace("ى", "ي")
    value = re.sub(r"[^\u0600-\u06FF0-9 ]+", " ", value)
    return " ".join(value.split())

def wer(reference: str, observed: str) -> float:
    left, right = norm(reference).split(), norm(observed).split()
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1] / max(1, len(left))

config = hf_hub_download(NABRA_REPO, "config.json", revision=NABRA_REV, cache_dir=CACHE / "nabra")
weights = hf_hub_download(NABRA_REPO, "kokoro_arabic.pth", revision=NABRA_REV, cache_dir=CACHE / "nabra")
voice_path = hf_hub_download(NABRA_REPO, "af_msa.pt", revision=NABRA_REV, cache_dir=CACHE / "nabra")
readme = hf_hub_download(NABRA_REPO, "README.md", revision=NABRA_REV, cache_dir=CACHE / "nabra")
asr_dir = CACHE / "asr"
snapshot_download("Systran/faster-whisper-small", revision=ASR_REV, local_dir=asr_dir)
model = KModel(repo_id=NABRA_REPO, config=config, model=weights, disable_complex=True).eval()
model.vocab.update(EXTRA_SYMBOLS)
kp.LANG_CODES.setdefault("ar", "ar")
pipeline = KPipeline(lang_code="ar", repo_id=NABRA_REPO, model=model)
original_g2p = pipeline.g2p
pipeline.g2p = lambda value: (clean_phonemes(original_g2p(value)[0]), original_g2p(value)[1])
voice = torch.load(voice_path, map_location="cpu", weights_only=True)
asr = WhisperModel(str(asr_dir), device="cpu", compute_type="int8")

prompt_variants = {
    2: [
        "وَإِذَا كَانَتِ الْجُرْعَةُ مَبْنِيَّةً عَلَى الْوَزْنِ، اِسْتَخْدِمْ وَزْنًا حَدِيثًا، وَلَا تُخَمِّنْ.",
        "وَإِذَا كَانَتِ الْجُرْعَةُ مَبْنِيَّةً عَلَى الْوَزْنِ. اِسْتَخْدِمْ وَزْنًا حَدِيثًا. وَلَا تُخَمِّنْ.",
        "وَإِذَا كَانَتِ الْجُرْعَةُ مَبْنِيَّةً عَلَى الْوَزْنِ، اِسْتَخْدِمْ وَزْنَنْ حَدِيثَنْ وَلَا تُخَمِّنْ.",
    ],
    3: [
        "قِسِ الدَّوَاءَ السَّائِلَ بِالْمِلِّيلِتْرِ، بِاسْتِخْدَامِ الْأَدَاةِ الْمُرْفَقَةِ؛ وَالسِّرِنْجَةُ الْفَمَوِيَّةُ غَالِبًا أَدَقُّ لِلْكَمِّيَّاتِ الصَّغِيرَةِ.",
        "قِسِ الدَّوَاءَ السَّائِلَ بِالْمِلِّيلِتْرِ. اِسْتَخْدِمِ الْأَدَاةَ الْمُرْفَقَةَ. وَالسِّرِنْجَةُ الْفَمَوِيَّةُ غَالِبًا أَدَقُّ لِلْكَمِّيَّاتِ الصَّغِيرَةِ.",
        "قِسِ الدَّوَاءَ السَّائِلَ، بِالْمِلِّي لِتْرِ، بِاسْتِخْدَامِ الْأَدَاةِ الْمُرْفَقَةِ؛ وَالسِّرِنْجَةُ الْفَمَوِيَّةُ غَالِبًا أَدَقُّ لِلْكَمِّيَّاتِ الصَّغِيرَةِ.",
    ],
}
critical_by_segment = {2: "استخدم وزنا حديثا", 3: "بالمليلتر"}

candidate_rows = []
selected = {}
for index in (2, 3):
    best = None
    for variant, prompt in enumerate(prompt_variants[index]):
        for speed in (0.88, 0.94, 1.00):
            torch.manual_seed(202612150 + index * 100 + variant * 10 + int(speed * 100))
            chunks = [a.detach().cpu().numpy() for _, _, a in pipeline(prompt, voice=voice, speed=speed)]
            audio = np.concatenate(chunks).astype(np.float32)
            path = OUT / f"candidate-{index:02d}-v{variant}-s{int(speed*100)}.wav"
            sf.write(path, audio, 24000, subtype="PCM_16")
            segs, _ = asr.transcribe(str(path), language="ar", beam_size=5, vad_filter=True, word_timestamps=True)
            segs = list(segs)
            transcript = " ".join(x.text.strip() for x in segs).strip()
            probs = [float(w.probability) for x in segs for w in (x.words or []) if w.probability is not None]
            row = {
                "index": index, "variant": variant, "speed": speed, "prompt": prompt,
                "path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "duration": len(audio) / 24000.0, "transcript": transcript,
                "wer": wer(canonical[index], transcript),
                "critical_pass": norm(critical_by_segment[index]) in norm(transcript),
                "mean_probability": sum(probs) / max(1, len(probs)),
            }
            row["score"] = row["wer"] + (0 if row["critical_pass"] else 1.0) + max(0, 0.82-row["mean_probability"])
            candidate_rows.append(row)
            if best is None or row["score"] < best["score"]:
                best = row
    selected[index] = best

retained = {}
for index in (0, 1, 4, 5):
    audio, sr = sf.read(PRIOR / f"segment-{index:02d}.wav", dtype="float32")
    if sr != 24000:
        raise RuntimeError("Unexpected prior segment sample rate")
    retained[index] = audio.mean(axis=1) if audio.ndim == 2 else audio
target_rms = float(np.median([np.sqrt(np.mean(x*x)) for x in retained.values()]))
segments = []
segment_manifest = []
for index in range(6):
    if index in selected:
        audio, sr = sf.read(selected[index]["path"], dtype="float32")
        audio = audio.mean(axis=1) if audio.ndim == 2 else audio
        current = float(np.sqrt(np.mean(audio*audio)))
        audio = audio * min(1.8, target_rms / max(current, 1e-6))
        source = "nabra_candidate_search"
        selected_meta = {k:v for k,v in selected[index].items() if k != "path"}
    else:
        audio = retained[index]
        source = "silma_v2_retained"
        selected_meta = None
    out_segment = OUT / f"hybrid-segment-{index:02d}.wav"
    sf.write(out_segment, audio, 24000, subtype="PCM_16")
    segment_manifest.append({"index": index, "source": source, "sha256": hashlib.sha256(out_segment.read_bytes()).hexdigest(), "duration": len(audio)/24000.0, "selected": selected_meta})
    segments.append(audio)

pieces = []
for i, audio in enumerate(segments):
    pieces.append(audio)
    if i < 5:
        pieces.append(np.zeros(int(0.18*24000), dtype=np.float32))
final_audio = np.concatenate(pieces)
final_path = OUT / "YHS_CHILD_MED_DOSE_hybrid_v4.wav"
sf.write(final_path, final_audio, 24000, subtype="PCM_16")
audio, sr = sf.read(final_path, dtype="float32")
segs, _ = asr.transcribe(str(final_path), language="ar", beam_size=5, vad_filter=True, word_timestamps=True)
segs = list(segs)
transcript = " ".join(x.text.strip() for x in segs).strip()
probs = [float(w.probability) for x in segs for w in (x.words or []) if w.probability is not None]
critical = ["ملعقة المطبخ ليست أداة آمنة", "حدود العمر والوزن", "استخدم وزنا حديثا", "بالمليلتر", "السرنجة الفموية", "المادة الفعالة نفسها", "الطبيب أو الصيدلي"]
failed = [x for x in critical if norm(x) not in norm(transcript)]
mono = audio.mean(axis=1) if audio.ndim == 2 else audio
duration = len(mono)/sr
rms = float(np.sqrt(np.mean(mono*mono)))
clipping = float(np.mean(np.abs(mono) >= 0.999))
silence = float(np.mean(np.abs(mono) < 0.003))
final_wer = wer(canonical_text, transcript)
mean_prob = float(sum(probs)/max(1,len(probs)))
low_conf = float(sum(p < 0.65 for p in probs)/max(1,len(probs)))
segment_rms = [float(np.sqrt(np.mean(x*x))) for x in segments]
continuity = max(segment_rms)/max(min(segment_rms),1e-6) <= 1.8
signal_pass = 6 <= duration <= 60 and rms >= .01 and clipping <= .001 and silence <= .45 and continuity
asr_pass = final_wer <= .12 and not failed and mean_prob >= .80 and low_conf <= .10
status = "AUDIO_QA_PASS" if signal_pass and asr_pass else "HOLD"
manifest = {
    "content_id":"BANK-202702-CHILD-MED-DOSE", "registry_row":51, "fixed_planned_date":"2027-02-20",
    "status":status, "release_authorized":False, "publication_attempted":False,
    "strategy":"retain passing SILMA v2 segments; replace only 2 and 3 by ASR-ranked Nabra candidates",
    "prior_audio_sha256":PRIOR_SHA, "script_sha256":script_sha, "asset":final_path.name,
    "sha256":hashlib.sha256(final_path.read_bytes()).hexdigest(), "sample_rate":sr, "duration_seconds":duration,
    "rms":rms, "clipping_fraction":clipping, "silence_fraction":silence, "segment_rms_continuity_pass":continuity,
    "wer":final_wer, "failed_critical_phrases":failed, "critical_phrase_pass":not failed,
    "mean_word_probability":mean_prob, "low_confidence_fraction":low_conf,
    "signal_and_prosody_screen_pass":signal_pass, "human_listening":False,
    "transcript":transcript, "segment_manifest":segment_manifest,
    "candidate_count":len(candidate_rows), "nabra_revision":NABRA_REV, "kokoro_commit":KOKORO_COMMIT,
    "asr_revision":ASR_REV, "model_license":"Apache-2.0", "source_model_card_sha256":hashlib.sha256(Path(readme).read_bytes()).hexdigest(),
}
(EVIDENCE/"hybrid-v4-candidates.json").write_text(json.dumps(candidate_rows,ensure_ascii=False,indent=2))
(EVIDENCE/"hybrid-v4-qa.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
print(json.dumps(manifest,ensure_ascii=False))
