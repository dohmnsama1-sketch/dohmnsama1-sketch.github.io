from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import unicodedata

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel
from huggingface_hub import model_info, snapshot_download

ROOT = Path.cwd()
OUT = ROOT / "output"
EVIDENCE = ROOT / "evidence"
CACHE = ROOT / "model-cache"
SEGMENTS_DIR = ROOT / "segments"
for directory in (OUT, EVIDENCE, CACHE, SEGMENTS_DIR):
    directory.mkdir(exist_ok=True)

VOICE_REPO = "rhasspy/piper-voices"
VOICE_REV = os.environ["PIPER_VOICE_REV"]
VOICE_ROOT = "ar/ar_JO/clartts/medium"
voice_dir = CACHE / "piper-voice"
asr_dir = CACHE / "asr"
snapshot_download(
    VOICE_REPO,
    revision=VOICE_REV,
    allow_patterns=[
        f"{VOICE_ROOT}/MODEL_CARD",
        f"{VOICE_ROOT}/ar_JO-clartts-medium.onnx",
        f"{VOICE_ROOT}/ar_JO-clartts-medium.onnx.json",
    ],
    local_dir=voice_dir,
)
model = voice_dir / VOICE_ROOT / "ar_JO-clartts-medium.onnx"
config = voice_dir / VOICE_ROOT / "ar_JO-clartts-medium.onnx.json"
card = voice_dir / VOICE_ROOT / "MODEL_CARD"
card_text = card.read_text(encoding="utf-8")
if "License: Attribution 4.0 International" not in card_text:
    raise RuntimeError("Pinned voice model card does not state CC BY 4.0")

asr_rev = model_info("Systran/faster-whisper-small").sha
snapshot_download("Systran/faster-whisper-small", revision=asr_rev, local_dir=asr_dir)

# Each sentence is synthesized independently. The safety-critical commands use
# explicit Arabic diacritics to preserve their imperative form.
segments = [
    ("أول أكسيد الكربون غاز لا لون له ولا رائحة.", "أول أكسيد الكربون غاز لا لون له ولا رائحة"),
    ("قد يتجمع عند احتراق الغاز أو الفحم أو الحطب في مكان مغلق.", "قد يتجمع عند احتراق الغاز أو الفحم أو الحطب في مكان مغلق"),
    ("الصداع والدوار والغثيان والارتباك قد تكون علامات تسمم.", "الصداع والدوار والغثيان والارتباك قد تكون علامات تسمم"),
    ("إذا ظهرت هذه الأعراض،", "إذا ظهرت هذه الأعراض"),
    ("اُخْرُجْ فَوْرًا.", "أخرج فورا"),
    ("اِذْهَبْ إِلَى الْهَوَاءِ الطَّلْقِ.", "اذهب إلى الهواء الطلق"),
    ("اِتَّصِلْ بِالطَّوَارِئِ.", "اتصل بالطوارئ"),
    ("اُطْلُبِ الْمُسَاعَدَةَ الطِّبِّيَّةَ.", "اطلب المساعدة الطبية"),
    ("للوقاية، لا تستخدم الفحم أو فرن الغاز للتدفئة.", "للوقاية لا تستخدم الفحم أو فرن الغاز للتدفئة"),
    ("اهتم بالتهوية والصيانة.", "اهتم بالتهوية والصيانة"),
    ("ثبت كاشف أول أكسيد الكربون قرب غرف النوم.", "ثبت كاشف أول أكسيد الكربون قرب غرف النوم"),
]
critical_phrases = [
    "أخرج فورا",
    "اذهب إلى الهواء الطلق",
    "اتصل بالطوارئ",
    "اطلب المساعدة الطبية",
]

rendered = []
sample_rate = None
for index, (tts_text, _) in enumerate(segments):
    path = SEGMENTS_DIR / f"segment-{index:02d}.wav"
    subprocess.run(
        ["piper", "--model", str(model), "--config", str(config), "--output-file", str(path)],
        input=tts_text,
        text=True,
        check=True,
    )
    data, sr = sf.read(path, dtype="float32")
    if data.ndim == 2:
        data = data.mean(axis=1)
    if data.size == 0 or not np.isfinite(data).all():
        raise RuntimeError(f"Invalid segment {index}")
    if sample_rate is None:
        sample_rate = sr
    elif sr != sample_rate:
        raise RuntimeError("Segment sample-rate mismatch")
    rendered.append(data)

pause = np.zeros(int(sample_rate * 0.28), dtype=np.float32)
merged = []
for index, data in enumerate(rendered):
    merged.append(data)
    if index != len(rendered) - 1:
        merged.append(pause)
mono = np.concatenate(merged)
out = OUT / "YHS_CO_HEATER_piper_clartts_segmented_v2.wav"
sf.write(out, mono, sample_rate, subtype="PCM_16")

asr = WhisperModel(str(asr_dir), device="cpu", compute_type="int8")
asr_segments, _ = asr.transcribe(
    str(out), language="ar", beam_size=5, vad_filter=True, word_timestamps=True
)
asr_segments = list(asr_segments)
transcript = " ".join(s.text.strip() for s in asr_segments).strip()
words = [w for s in asr_segments for w in (s.words or [])]
probs = [float(w.probability) for w in words if w.probability is not None]

marks = dict.fromkeys(map(ord, "ًٌٍَُِّْـ"), None)
def norm(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).translate(marks)
    value = (
        value.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        .replace("ؤ", "و").replace("ئ", "ي").replace("ى", "ي")
    )
    value = re.sub(r"[^\u0600-\u06FF0-9 ]+", " ", value)
    return " ".join(value.split())

reference_text = " ".join(reference for _, reference in segments)
reference_words = norm(reference_text).split()
observed_words = norm(transcript).split()
previous = list(range(len(observed_words) + 1))
for i, left in enumerate(reference_words, 1):
    current = [i]
    for j, right in enumerate(observed_words, 1):
        current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (left != right)))
    previous = current
wer = previous[-1] / max(1, len(reference_words))

data, file_sr = sf.read(out, dtype="float32")
duration = len(data) / float(file_sr)
rms = float(np.sqrt(np.mean(data * data)))
clipping = float(np.mean(np.abs(data) >= 0.999))
silence = float(np.mean(np.abs(data) < 0.003))
wps = len(observed_words) / max(duration, 0.001)
mean_prob = float(sum(probs) / max(1, len(probs)))
low_conf = float(sum(p < 0.65 for p in probs) / max(1, len(probs)))
normalized_transcript = norm(transcript)
critical_results = {phrase: norm(phrase) in normalized_transcript for phrase in critical_phrases}
critical_pass = all(critical_results.values())
signal_pass = (
    6 <= duration <= 60
    and rms >= 0.01
    and clipping <= 0.001
    and silence <= 0.45
    and 1.0 <= wps <= 4.5
)
asr_pass = wer <= 0.15 and critical_pass and mean_prob >= 0.80 and low_conf <= 0.10
status = "AUDIO_QA_PASS" if signal_pass and asr_pass else "HOLD"

manifest = {
    "content_id": "BANK-202612-CO-HEATER",
    "status": status,
    "release_authorized": False,
    "publication_attempted": False,
    "repair_from_run_id": 47128814692,
    "repair_strategy": "sentence-level synthesis, explicit imperative diacritics, 280ms joins, and orthographic-only hamza normalization",
    "engine": "piper-tts",
    "engine_version": os.environ["PIPER_VERSION"],
    "engine_license": "GPL-3.0-or-later",
    "voice_repo": VOICE_REPO,
    "voice_revision": VOICE_REV,
    "voice_model": "ar_JO-clartts-medium",
    "voice_dataset_license": "Attribution 4.0 International",
    "attribution_required": True,
    "model_card_sha256": hashlib.sha256(card.read_bytes()).hexdigest(),
    "model_sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
    "config_sha256": hashlib.sha256(config.read_bytes()).hexdigest(),
    "asr_revision": asr_rev,
    "asset": out.name,
    "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
    "bytes": out.stat().st_size,
    "sample_rate": file_sr,
    "channels": 1,
    "duration_seconds": duration,
    "rms": rms,
    "clipping_fraction": clipping,
    "silence_fraction": silence,
    "words_per_second": wps,
    "wer": wer,
    "critical_phrase_results": critical_results,
    "critical_phrase_pass": critical_pass,
    "mean_word_probability": mean_prob,
    "low_confidence_fraction": low_conf,
    "reference_text": reference_text,
    "transcript": transcript,
    "signal_and_prosody_screen_pass": signal_pass,
    "automated_audio_acceptance": bool(signal_pass and asr_pass),
    "human_listening": False,
    "segment_count": len(segments),
    "join_silence_ms": 280,
    "medical_sources": [
        "https://www.cdc.gov/carbon-monoxide/about/index.html",
        "https://www.moh.gov.sa/healthawareness/educationalcontent/publichealth/pages/heating-inside-house.aspx",
        "https://www.998.gov.sa/Ar/Documents/%D9%A2%D9%A3%D9%A1%D9%A1%D9%A1%D9%A4%D9%A3%D9%A6.pdf",
    ],
}
(EVIDENCE / "piper-clartts-segmented-qa.json").write_text(
    json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
)
(EVIDENCE / "MODEL_CARD").write_text(card_text, encoding="utf-8")
print(json.dumps(manifest, ensure_ascii=False))
if status != "AUDIO_QA_PASS":
    print("Segmented audio remains HOLD; evidence retained.")
