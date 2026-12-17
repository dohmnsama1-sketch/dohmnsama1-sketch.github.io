from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel
from huggingface_hub import snapshot_download

ROOT = Path.cwd()
SOURCE_ROOT = ROOT / "source_artifact"
SOURCE_OUTPUT = SOURCE_ROOT / "output"
OUT = ROOT / "output-repair"
EVIDENCE = ROOT / "evidence-repair"
CACHE = ROOT / "model-cache-repair"
for directory in (OUT, EVIDENCE, CACHE):
    directory.mkdir(exist_ok=True)

SILMA_CODE_COMMIT = os.environ["SILMA_CODE_COMMIT"]
SILMA_MODEL_REV = os.environ["SILMA_MODEL_REV"]
ASR_REVISION = "536b0662742c02347bc0e980a01041f333bce120"
EXPECTED_SOURCE_SHA256 = "f2438ef9225e6bb477387afdfb6284c95fa5c5faa9cf3c4c0357ae89dfff6217"
SCRIPT_SHA256 = "caf480a84d649679ed1e302b10f081b159893769bc55ebd30ca722daf42fbc67"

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

source_full = SOURCE_OUTPUT / "YHS_ANEMIA_silma_sentence_v1.wav"
if not source_full.is_file():
    raise RuntimeError("Verified source WAV missing")
source_sha = hashlib.sha256(source_full.read_bytes()).hexdigest()
if source_sha != EXPECTED_SOURCE_SHA256:
    raise RuntimeError(f"Verified source WAV hash mismatch: {source_sha}")
for index in range(5):
    if not (SOURCE_OUTPUT / f"segment-{index:02d}.wav").is_file():
        raise RuntimeError(f"Verified source segment {index} missing")

revisions_file = SOURCE_ROOT / "evidence" / "revisions.json"
if not revisions_file.is_file():
    raise RuntimeError("Pinned original revision evidence missing")
source_revisions = json.loads(revisions_file.read_text())
if source_revisions.get("silma_code_commit") != SILMA_CODE_COMMIT:
    raise RuntimeError("SILMA code revision drift")
if source_revisions.get("silma_model_revision") != SILMA_MODEL_REV:
    raise RuntimeError("SILMA model revision drift")
VOCOS_REVISION = source_revisions["vocos_revision"]

api_path = ROOT / "silma-tts/src/silma_tts/api.py"
api_source = api_path.read_text()
old_ckpt = """        ckpt_file = str(
            cached_path(f"hf://silma-ai/silma-tts/model.pt", cache_dir=hf_cache_dir)
        )
"""
new_ckpt = """        if not ckpt_file:
            ckpt_file = str(
                cached_path(f"hf://silma-ai/silma-tts/model.pt", cache_dir=hf_cache_dir)
            )
"""
old_vocab = """        vocab_file = str(
            cached_path(f"hf://silma-ai/silma-tts/vocab.txt", cache_dir=hf_cache_dir)
        )
"""
new_vocab = """        if not vocab_file:
            vocab_file = str(
                cached_path(f"hf://silma-ai/silma-tts/vocab.txt", cache_dir=hf_cache_dir)
            )
"""
if old_ckpt not in api_source or old_vocab not in api_source:
    raise RuntimeError("Pinned SILMA API guards changed")
api_path.write_text(api_source.replace(old_ckpt, new_ckpt).replace(old_vocab, new_vocab))

silma_dir = CACHE / "silma"
vocos_dir = CACHE / "vocos"
asr_dir = CACHE / "asr"
snapshot_download("silma-ai/silma-tts", revision=SILMA_MODEL_REV,
                  allow_patterns=["model.pt", "vocab.txt", "config.yaml"], local_dir=silma_dir)
snapshot_download("charactr/vocos-mel-24khz", revision=VOCOS_REVISION,
                  allow_patterns=["config.yaml", "pytorch_model.bin"], local_dir=vocos_dir)
snapshot_download("Systran/faster-whisper-small", revision=ASR_REVISION, local_dir=asr_dir)

from silma_tts.api import SilmaTTS

marks = dict.fromkeys(map(ord, "ًٌٍَُِّْـ"), None)
def basic_norm(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).translate(marks).lower()
    value = re.sub(r"[،؛؟۔]+", " ", value)
    value = re.sub(r"[^\u0600-\u06FFa-z0-9 ]+", " ", value)
    return " ".join(value.split())

def clinical_norm(value: str) -> str:
    value = basic_norm(value)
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
            current.append(min(current[-1] + 1, previous[j] + 1,
                               previous[j - 1] + (a != b)))
        previous = current
    return previous[-1] / max(1, len(left))

asr = WhisperModel(str(asr_dir), device="cpu", compute_type="int8")
ref = ROOT / "silma-tts/src/silma_tts/infer/ref_audio_samples/silma-ref-voice-commercial.wav"
if not ref.is_file() or ref.stat().st_size == 0:
    raise RuntimeError("Commercial SILMA reference voice missing")
ref_segments, _ = asr.transcribe(str(ref), language="ar", beam_size=5, vad_filter=True)
ref_text = " ".join(segment.text.strip() for segment in ref_segments).strip()
if not ref_text:
    raise RuntimeError("Commercial reference transcription empty")

tts = SilmaTTS(
    ckpt_file=str(silma_dir / "model.pt"),
    vocab_file=str(silma_dir / "vocab.txt"),
    vocoder_local_path=str(vocos_dir),
    device="cpu",
    enable_normalizer=False,
    force_tashkeel=False,
)

target_requirements = {
    2: ["فيتامينات", "اضطراب"],
    4: ["تقييما"],
}
candidate_settings = [
    (2026121720, 0.92),
    (2026121721, 0.96),
    (2026121722, 1.00),
    (2026121723, 1.04),
]
candidate_evidence = {}
selected = {}

for index, required_terms in target_requirements.items():
    rows = []
    for ordinal, (seed_base, speed) in enumerate(candidate_settings):
        candidate_path = OUT / f"segment-{index:02d}-candidate-{ordinal:02d}.wav"
        seed = seed_base + index * 100
        _, model_sr, _ = tts.infer(
            ref_file=str(ref),
            ref_text=ref_text,
            gen_text=sentence_texts[index],
            file_wave=str(candidate_path),
            seed=seed,
            speed=speed,
            normalize_numbers=False,
            force_tashkeel=False,
        )
        data, sample_rate = sf.read(candidate_path, dtype="float32")
        mono = data.mean(axis=1) if data.ndim == 2 else data
        if sample_rate != model_sr or sample_rate != 24000 or mono.size == 0 or not np.isfinite(mono).all():
            raise RuntimeError(f"Invalid candidate segment {index}/{ordinal}")
        segments, _ = asr.transcribe(
            str(candidate_path), language="ar", beam_size=5,
            vad_filter=True, word_timestamps=True,
        )
        segments = list(segments)
        transcript = " ".join(segment.text.strip() for segment in segments).strip()
        words = [word for segment in segments for word in (segment.words or [])]
        probabilities = [float(word.probability) for word in words if word.probability is not None]
        normalized = clinical_norm(transcript)
        missing = [term for term in required_terms if clinical_norm(term) not in normalized]
        row = {
            "path": str(candidate_path),
            "index": index,
            "ordinal": ordinal,
            "seed": seed,
            "speed": speed,
            "sha256": hashlib.sha256(candidate_path.read_bytes()).hexdigest(),
            "duration_seconds": len(mono) / float(sample_rate),
            "transcript": transcript,
            "normalized_transcript": normalized,
            "wer": word_error_rate(sentence_texts[index], transcript),
            "required_terms": required_terms,
            "missing_required_terms": missing,
            "mean_word_probability": float(sum(probabilities) / max(1, len(probabilities))),
        }
        rows.append(row)
    rows.sort(key=lambda row: (
        len(row["missing_required_terms"]),
        row["wer"],
        -row["mean_word_probability"],
    ))
    candidate_evidence[str(index)] = rows
    selected[index] = Path(rows[0]["path"])

pieces = []
segment_manifest = []
file_sr = None
for index, sentence in enumerate(sentence_texts):
    segment_path = selected.get(index, SOURCE_OUTPUT / f"segment-{index:02d}.wav")
    data, sample_rate = sf.read(segment_path, dtype="float32")
    mono = data.mean(axis=1) if data.ndim == 2 else data
    if file_sr is None:
        file_sr = sample_rate
    if sample_rate != file_sr or sample_rate != 24000 or mono.size == 0:
        raise RuntimeError(f"Invalid selected segment {index}")
    pieces.append(mono)
    segment_manifest.append({
        "index": index,
        "text": sentence,
        "source": "targeted_resynthesis" if index in selected else "retained_verified_v1",
        "sha256": hashlib.sha256(segment_path.read_bytes()).hexdigest(),
        "duration_seconds": len(mono) / float(sample_rate),
    })
    if index < len(sentence_texts) - 1:
        pieces.append(np.zeros(int(sample_rate * 0.18), dtype=np.float32))

final_path = OUT / "YHS_ANEMIA_silma_targeted_repair_v3.wav"
sf.write(final_path, np.concatenate(pieces), file_sr, subtype="PCM_16")
data, sample_rate = sf.read(final_path, dtype="float32")
mono = data.mean(axis=1) if data.ndim == 2 else data
segments, _ = asr.transcribe(
    str(final_path), language="ar", beam_size=5,
    vad_filter=True, word_timestamps=True,
)
segments = list(segments)
transcript = " ".join(segment.text.strip() for segment in segments).strip()
words = [word for segment in segments for word in (segment.words or [])]
probabilities = [float(word.probability) for word in words if word.probability is not None]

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
failed_critical = [
    phrase for phrase in critical_phrases
    if clinical_norm(phrase) not in normalized_transcript
]
wer = word_error_rate(reference_text, transcript)
duration = len(mono) / float(sample_rate)
rms = float(np.sqrt(np.mean(mono * mono)))
clipping = float(np.mean(np.abs(mono) >= 0.999))
silence = float(np.mean(np.abs(mono) < 0.003))
wps = len(clinical_norm(transcript).split()) / max(duration, 0.001)
mean_prob = float(sum(probabilities) / max(1, len(probabilities)))
low_conf = float(sum(probability < 0.65 for probability in probabilities) / max(1, len(probabilities)))
signal_pass = (
    12 <= duration <= 65 and sample_rate == 24000 and rms >= 0.01
    and clipping <= 0.001 and silence <= 0.45 and 1.0 <= wps <= 4.5
)
asr_pass = (
    wer <= 0.12 and not failed_critical and mean_prob >= 0.80
    and low_conf <= 0.10
)
status = "AUDIO_QA_PASS" if signal_pass and asr_pass else "HOLD"

manifest = {
    "content_id": "BANK-202703-ANEMIA",
    "status": status,
    "release_authorized": False,
    "publication_attempted": False,
    "asset": final_path.name,
    "sha256": hashlib.sha256(final_path.read_bytes()).hexdigest(),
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
    "retained_segment_indices": [0, 1, 3],
    "repaired_segment_indices": [2, 4],
    "segment_manifest": segment_manifest,
    "candidate_evidence": candidate_evidence,
    "source_wav_sha256": source_sha,
    "source_workflow_run_id": 49847130013,
    "source_artifact_id": 17024083167,
    "silma_code_commit": SILMA_CODE_COMMIT,
    "silma_model_revision": SILMA_MODEL_REV,
    "vocos_revision": VOCOS_REVISION,
    "asr_revision": ASR_REVISION,
    "normalization_equivalences": {
        "cbc": "سي بي سي",
        "الهيموجلوبين": "الهيموغلوبين",
    },
    "normalization_scope": "orthographic equivalents only; no other ASR errors are corrected",
}
(EVIDENCE / "anemia-targeted-sentence-repair-v3.json").write_text(
    json.dumps(manifest, ensure_ascii=False, indent=2)
)
(EVIDENCE / "candidate-selection-v3.json").write_text(
    json.dumps(candidate_evidence, ensure_ascii=False, indent=2)
)
print(json.dumps(manifest, ensure_ascii=False))
