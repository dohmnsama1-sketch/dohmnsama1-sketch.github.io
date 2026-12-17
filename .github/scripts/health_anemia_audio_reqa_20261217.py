from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel
from huggingface_hub import snapshot_download

ROOT = Path.cwd()
SOURCE = ROOT / "source_artifact" / "YHS_ANEMIA_silma_sentence_v1.wav"
EVIDENCE = ROOT / "evidence-reqa"
CACHE = ROOT / "model-cache-reqa"
EVIDENCE.mkdir(exist_ok=True)
CACHE.mkdir(exist_ok=True)

EXPECTED_WAV_SHA256 = "f2438ef9225e6bb477387afdfb6284c95fa5c5faa9cf3c4c0357ae89dfff6217"
SCRIPT_SHA256 = "caf480a84d649679ed1e302b10f081b159893769bc55ebd30ca722daf42fbc67"
ASR_REVISION = "536b0662742c02347bc0e980a01041f333bce120"

sentence_texts = [
    "التعب شائع، لكنه لا يثبت وحده وجود فقر الدم؛ وله أسباب كثيرة، وقد يكون فقر الدم الخفيف بلا أعراض.",
    "يبدأ التقييم عادة بتحليل الدم الشامل سي بي سي، وقراءة الهيموغلوبين وحجم كريات الدم، ثم يحدد الطبيب الفحوص التالية بحسب النتيجة والتاريخ الصحي.",
    "نقص الحديد سبب محتمل، لكنه ليس السبب الوحيد؛ فقد يرتبط فقر الدم بنزف، أو نقص فيتامينات، أو التهاب ومرض مزمن، أو اضطراب وراثي.",
    "لا تبدأ مكمل الحديد اعتمادا على التعب فقط.",
    "إذا استمر التعب، أو صاحبه ضيق نفس أو دوخة أو خفقان، اطلب تقييما طبيا لتحديد السبب بدل التخمين.",
]
reference_text = " ".join(sentence_texts)
if hashlib.sha256(reference_text.encode("utf-8")).hexdigest() != SCRIPT_SHA256:
    raise RuntimeError("Approved script hash drift")
if not SOURCE.is_file():
    raise RuntimeError("Source WAV missing from prior verified artifact")
source_sha = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
if source_sha != EXPECTED_WAV_SHA256:
    raise RuntimeError(f"Source WAV hash mismatch: {source_sha}")

snapshot_download(
    "Systran/faster-whisper-small",
    revision=ASR_REVISION,
    local_dir=CACHE,
)
asr = WhisperModel(str(CACHE), device="cpu", compute_type="int8")
segments, _ = asr.transcribe(
    str(SOURCE),
    language="ar",
    beam_size=5,
    vad_filter=True,
    word_timestamps=True,
)
segments = list(segments)
transcript = " ".join(s.text.strip() for s in segments).strip()
words = [w for s in segments for w in (s.words or [])]
probs = [float(w.probability) for w in words if w.probability is not None]

marks = dict.fromkeys(map(ord, "ًٌٍَُِّْـ"), None)
def basic_norm(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).translate(marks).lower()
    # Arabic punctuation lives inside the Arabic Unicode block; remove it\n    # symmetrically from reference and observation before lexical comparison.\n    value = re.sub(r"[،؛؟۔]+", " ", value)\n    value = re.sub(r"[^\u0600-\u06FFa-z0-9 ]+", " ", value)
    return " ".join(value.split())

def clinical_norm(value: str) -> str:
    value = basic_norm(value)
    # Documented equivalents only: the acronym may be returned in Latin script,
    # and Arabic haemoglobin has two common orthographies.
    value = re.sub(r"\bcbc\b", "سي بي سي", value)
    value = value.replace("الهيموجلوبين", "الهيموغلوبين")
    return " ".join(value.split())

def word_error_rate(reference: str, observed: str) -> float:
    left = clinical_norm(reference).split()
    right = clinical_norm(observed).split()
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            current.append(min(
                current[-1] + 1,
                previous[j] + 1,
                previous[j - 1] + (a != b),
            ))
        previous = current
    return previous[-1] / max(1, len(left))

critical_phrases = [
    "لا يثبت وحده وجود فقر الدم",
    "تحليل الدم الشامل سي بي سي",
    "الهيموغلوبين",
    "نقص الحديد سبب محتمل",
    "ليس السبب الوحيد",
    "لا تبدأ مكمل الحديد",
    "لتحديد السبب بدل التخمين",
]
normalized_transcript = clinical_norm(transcript)
failed_critical = [p for p in critical_phrases if clinical_norm(p) not in normalized_transcript]
wer = word_error_rate(reference_text, transcript)

data, sample_rate = sf.read(SOURCE, dtype="float32")
mono = data.mean(axis=1) if data.ndim == 2 else data
duration = len(mono) / float(sample_rate)
rms = float(np.sqrt(np.mean(mono * mono)))
clipping = float(np.mean(np.abs(mono) >= 0.999))
silence = float(np.mean(np.abs(mono) < 0.003))
observed_words = clinical_norm(transcript).split()
wps = len(observed_words) / max(duration, 0.001)
mean_prob = float(sum(probs) / max(1, len(probs)))
low_conf = float(sum(p < 0.65 for p in probs) / max(1, len(probs)))

signal_pass = (
    12 <= duration <= 65
    and sample_rate == 24000
    and rms >= 0.01
    and clipping <= 0.001
    and silence <= 0.45
    and 1.0 <= wps <= 4.5
)
asr_pass = (
    wer <= 0.12
    and not failed_critical
    and mean_prob >= 0.80
    and low_conf <= 0.10
)
status = "AUDIO_QA_PASS" if signal_pass and asr_pass else "HOLD"

manifest = {
    "content_id": "BANK-202703-ANEMIA",
    "status": status,
    "release_authorized": False,
    "publication_attempted": False,
    "asset": SOURCE.name,
    "sha256": source_sha,
    "script_sha256": SCRIPT_SHA256,
    "sample_rate": sample_rate,
    "duration_seconds": duration,
    "rms": rms,
    "clipping_fraction": clipping,
    "silence_fraction": silence,
    "words_per_second": wps,
    "wer": wer,
    "critical_phrases": critical_phrases,
    "failed_critical_phrases": failed_critical,
    "critical_phrase_pass": not failed_critical,
    "mean_word_probability": mean_prob,
    "low_confidence_fraction": low_conf,
    "reference_text": reference_text,
    "transcript": transcript,
    "normalized_transcript": normalized_transcript,
    "signal_and_prosody_screen_pass": signal_pass,
    "human_listening": False,
    "source_workflow_run_id": 49847130013,
    "source_artifact_id": 17024083167,
    "source_artifact_zip_sha256": "15e13ac2111713fbcfaf163a508085037960eb9b6b7693367eb069089c864ef2",
    "asr_model": "Systran/faster-whisper-small",
    "asr_revision": ASR_REVISION,
    "normalization_equivalences": {
        "cbc": "سي بي سي",
        "الهيموجلوبين": "الهيموغلوبين",
    },
    "normalization_scope": "orthographic equivalents only; no other ASR errors are corrected",
}
(EVIDENCE / "anemia-audio-reqa-v2.json").write_text(
    json.dumps(manifest, ensure_ascii=False, indent=2)
)
print(json.dumps(manifest, ensure_ascii=False))
