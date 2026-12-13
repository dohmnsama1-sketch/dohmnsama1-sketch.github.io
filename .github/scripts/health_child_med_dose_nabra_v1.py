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
OUT.mkdir(exist_ok=True)
EVIDENCE.mkdir(exist_ok=True)
CACHE.mkdir(exist_ok=True)

NABRA_REPO = "oddadmix/Nabra-82M-v0.1"
NABRA_REV = os.environ["NABRA_MODEL_REV"]
ASR_REV = os.environ["ASR_MODEL_REV"]
KOKORO_COMMIT = os.environ["KOKORO_COMMIT"]

config_path = hf_hub_download(NABRA_REPO, "config.json", revision=NABRA_REV, cache_dir=CACHE / "nabra")
model_path = hf_hub_download(NABRA_REPO, "kokoro_arabic.pth", revision=NABRA_REV, cache_dir=CACHE / "nabra")
voice_path = hf_hub_download(NABRA_REPO, "af_msa.pt", revision=NABRA_REV, cache_dir=CACHE / "nabra")
readme_path = hf_hub_download(NABRA_REPO, "README.md", revision=NABRA_REV, cache_dir=CACHE / "nabra")
asr_dir = CACHE / "asr"
snapshot_download("Systran/faster-whisper-small", revision=ASR_REV, local_dir=asr_dir)

model = KModel(
    repo_id=NABRA_REPO,
    config=config_path,
    model=model_path,
    disable_complex=True,
).eval()
model.vocab.update(EXTRA_SYMBOLS)
kp.LANG_CODES.setdefault("ar", "ar")
pipeline = KPipeline(lang_code="ar", repo_id=NABRA_REPO, model=model)
original_g2p = pipeline.g2p
pipeline.g2p = lambda value: (
    clean_phonemes(original_g2p(value)[0]),
    original_g2p(value)[1],
)
voice = torch.load(voice_path, map_location="cpu", weights_only=True)
torch.manual_seed(202612130)
np.random.seed(202612130)

canonical_sentences = [
    "ملعقة المطبخ ليست أداة آمنة لقياس دواء طفلك؛ فحجمها يختلف وقد تعطي جرعة أكبر أو أصغر.",
    "اقرأ الملصق في كل مرة، واتبع حدود العمر والوزن.",
    "وإذا كانت الجرعة مبنية على الوزن، استخدم وزنًا حديثًا ولا تخمّن.",
    "قِس الدواء السائل بالمليلتر باستخدام الأداة المرفقة؛ والسرنجة الفموية غالبًا أدق للكميات الصغيرة.",
    "لا تستخدم أداة دواء آخر، ولا تجمع منتجين قد يحتويان المادة الفعالة نفسها.",
    "إذا لم تكن الجرعة أو التركيز واضحين، اسأل الطبيب أو الصيدلي قبل إعطاء الدواء.",
]
diacritized_sentences = [
    "مِلْعَقَةُ الْمَطْبَخِ لَيْسَتْ أَدَاةً آمِنَةً لِقِيَاسِ دَوَاءِ طِفْلِكَ؛ فَحَجْمُهَا يَخْتَلِفُ وَقَدْ تُعْطِي جُرْعَةً أَكْبَرَ أَوْ أَصْغَرَ.",
    "اِقْرَأِ الْمُلْصَقَ فِي كُلِّ مَرَّةٍ، وَاتَّبِعْ حُدُودَ الْعُمُرِ وَالْوَزْنِ.",
    "وَإِذَا كَانَتِ الْجُرْعَةُ مَبْنِيَّةً عَلَى الْوَزْنِ، اِسْتَخْدِمْ وَزْنًا حَدِيثًا وَلَا تُخَمِّنْ.",
    "قِسِ الدَّوَاءَ السَّائِلَ بِالْمِلِّيلِتْرِ بِاسْتِخْدَامِ الْأَدَاةِ الْمُرْفَقَةِ؛ وَالسِّرِنْجَةُ الْفَمَوِيَّةُ غَالِبًا أَدَقُّ لِلْكَمِّيَّاتِ الصَّغِيرَةِ.",
    "لَا تَسْتَخْدِمْ أَدَاةَ دَوَاءٍ آخَرَ، وَلَا تَجْمَعْ مُنْتَجَيْنِ قَدْ يَحْتَوِيَانِ الْمَادَّةَ الْفَعَّالَةَ نَفْسَهَا.",
    "إِذَا لَمْ تَكُنِ الْجُرْعَةُ أَوِ التَّرْكِيزُ وَاضِحَيْنِ، فَاسْأَلِ الطَّبِيبَ أَوِ الصَّيْدَلِيَّ قَبْلَ إِعْطَاءِ الدَّوَاءِ.",
]
canonical_text = " ".join(canonical_sentences)
script_sha256 = hashlib.sha256(canonical_text.encode("utf-8")).hexdigest()
if script_sha256 != "b1e83b928ec21c91648e91934315148781f5aa9d801ce3182655e5566977d0a7":
    raise RuntimeError("Reserved script hash drift")

pieces = []
segment_manifest = []
for index, (canonical, spoken) in enumerate(zip(canonical_sentences, diacritized_sentences)):
    chunks = [audio.detach().cpu().numpy() for _, _, audio in pipeline(spoken, voice=voice, speed=0.98)]
    if not chunks:
        raise RuntimeError(f"Nabra returned no audio for sentence {index}")
    segment = np.concatenate(chunks).astype(np.float32)
    if segment.size == 0 or not np.isfinite(segment).all():
        raise RuntimeError(f"Invalid Nabra segment {index}")
    segment_path = OUT / f"segment-{index:02d}.wav"
    sf.write(segment_path, segment, 24000, subtype="PCM_16")
    segment_manifest.append({
        "index": index,
        "canonical_text": canonical,
        "diacritized_prompt": spoken,
        "sha256": hashlib.sha256(segment_path.read_bytes()).hexdigest(),
        "duration_seconds": len(segment) / 24000.0,
        "chunk_count": len(chunks),
    })
    pieces.append(segment)
    if index < len(canonical_sentences) - 1:
        pieces.append(np.zeros(int(24000 * 0.18), dtype=np.float32))

out = OUT / "YHS_CHILD_MED_DOSE_nabra_v1.wav"
audio = np.concatenate(pieces)
sf.write(out, audio, 24000, subtype="PCM_16")
audio, sample_rate = sf.read(out, dtype="float32")
if sample_rate != 24000 or audio.size == 0 or not np.isfinite(audio).all():
    raise RuntimeError("Invalid concatenated Nabra WAV")

asr = WhisperModel(str(asr_dir), device="cpu", compute_type="int8")
segments, _ = asr.transcribe(str(out), language="ar", beam_size=5, vad_filter=True, word_timestamps=True)
segments = list(segments)
transcript = " ".join(segment.text.strip() for segment in segments).strip()
words = [word for segment in segments for word in (segment.words or [])]
probs = [float(word.probability) for word in words if word.probability is not None]

marks = dict.fromkeys(map(ord, "ًٌٍَُِّْـ"), None)
def norm(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).translate(marks)
    value = re.sub(r"[أإآٱ]", "ا", value)
    value = value.replace("ى", "ي")
    value = re.sub(r"[^\u0600-\u06FF0-9 ]+", " ", value)
    return " ".join(value.split())

reference_words = norm(canonical_text).split()
observed_words = norm(transcript).split()
previous = list(range(len(observed_words) + 1))
for i, left in enumerate(reference_words, 1):
    current = [i]
    for j, right in enumerate(observed_words, 1):
        current.append(min(current[-1] + 1, previous[j] + 1,
                           previous[j - 1] + (left != right)))
    previous = current
wer = previous[-1] / max(1, len(reference_words))

critical_phrases = [
    "ملعقة المطبخ ليست أداة آمنة",
    "حدود العمر والوزن",
    "استخدم وزنا حديثا",
    "بالمليلتر",
    "السرنجة الفموية",
    "المادة الفعالة نفسها",
    "الطبيب أو الصيدلي",
]
failed_critical_phrases = [
    phrase for phrase in critical_phrases if norm(phrase) not in norm(transcript)
]
mono = audio.mean(axis=1) if audio.ndim == 2 else audio
duration = len(mono) / float(sample_rate)
rms = float(np.sqrt(np.mean(mono * mono)))
clipping = float(np.mean(np.abs(mono) >= 0.999))
silence = float(np.mean(np.abs(mono) < 0.003))
wps = len(observed_words) / max(duration, 0.001)
mean_prob = float(sum(probs) / max(1, len(probs)))
low_conf = float(sum(prob < 0.65 for prob in probs) / max(1, len(probs)))
segment_duration_pass = all(1.0 <= item["duration_seconds"] <= 15.0 for item in segment_manifest)
signal_pass = (
    6 <= duration <= 60
    and rms >= 0.01
    and clipping <= 0.001
    and silence <= 0.45
    and 1.0 <= wps <= 4.5
    and segment_duration_pass
)
critical_pass = not failed_critical_phrases
asr_pass = wer <= 0.12 and critical_pass and mean_prob >= 0.80 and low_conf <= 0.10
status = "AUDIO_QA_PASS" if signal_pass and asr_pass else "HOLD"

manifest = {
    "content_id": "BANK-202702-CHILD-MED-DOSE",
    "canonical_registry_row": 51,
    "fixed_planned_date": "2027-02-20",
    "status": status,
    "release_authorized": False,
    "publication_attempted": False,
    "engine": "Nabra-82M-v0.1",
    "model_license": "Apache-2.0",
    "nabra_model_revision": NABRA_REV,
    "kokoro_commit": KOKORO_COMMIT,
    "arabic_g2p_source_revision": "827b541c892a862f9ef3b44006a6e27b100d1bdd",
    "asr_revision": ASR_REV,
    "asset": out.name,
    "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
    "script_sha256": script_sha256,
    "model_file_sha256": hashlib.sha256(Path(model_path).read_bytes()).hexdigest(),
    "voice_file_sha256": hashlib.sha256(Path(voice_path).read_bytes()).hexdigest(),
    "config_file_sha256": hashlib.sha256(Path(config_path).read_bytes()).hexdigest(),
    "readme_file_sha256": hashlib.sha256(Path(readme_path).read_bytes()).hexdigest(),
    "seed": 202612130,
    "speed": 0.98,
    "sentence_level_synthesis": True,
    "segment_manifest": segment_manifest,
    "sample_rate": sample_rate,
    "duration_seconds": duration,
    "rms": rms,
    "clipping_fraction": clipping,
    "silence_fraction": silence,
    "words_per_second": wps,
    "segment_duration_screen_pass": segment_duration_pass,
    "wer": wer,
    "critical_phrases": critical_phrases,
    "failed_critical_phrases": failed_critical_phrases,
    "critical_phrase_pass": critical_pass,
    "mean_word_probability": mean_prob,
    "low_confidence_fraction": low_conf,
    "reference_text": canonical_text,
    "diacritized_prompts": diacritized_sentences,
    "transcript": transcript,
    "signal_and_prosody_screen_pass": signal_pass,
    "human_listening": False,
}
(EVIDENCE / "nabra-qa-v1.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
(EVIDENCE / "nabra-model-card.md").write_bytes(Path(readme_path).read_bytes())
print(json.dumps(manifest, ensure_ascii=False))
