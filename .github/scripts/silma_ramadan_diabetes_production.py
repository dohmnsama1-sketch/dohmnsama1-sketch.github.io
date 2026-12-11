from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import unicodedata

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel
from huggingface_hub import model_info, snapshot_download

SILMA_REV = os.environ["SILMA_MODEL_REV"]
ROOT = Path.cwd()
OUT = ROOT / "output"
EVIDENCE = ROOT / "evidence"
CACHE = ROOT / "model-cache"
WORK = ROOT / "work"
for p in (OUT, EVIDENCE, CACHE, WORK):
    p.mkdir(exist_ok=True)

api_path = ROOT / "silma-tts/src/silma_tts/api.py"
source = api_path.read_text()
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
if old_ckpt not in source or old_vocab not in source:
    raise RuntimeError("Pinned SILMA API source did not match expected guards")
api_path.write_text(source.replace(old_ckpt, new_ckpt).replace(old_vocab, new_vocab))

silma_dir = CACHE / "silma"
vocos_dir = CACHE / "vocos"
asr_dir = CACHE / "asr"
snapshot_download("silma-ai/silma-tts", revision=SILMA_REV, allow_patterns=["model.pt", "vocab.txt", "config.yaml"], local_dir=silma_dir)
vocos_rev = model_info("charactr/vocos-mel-24khz").sha
snapshot_download("charactr/vocos-mel-24khz", revision=vocos_rev, allow_patterns=["config.yaml", "pytorch_model.bin"], local_dir=vocos_dir)
asr_rev = model_info("Systran/faster-whisper-small").sha
snapshot_download("Systran/faster-whisper-small", revision=asr_rev, local_dir=asr_dir)

from silma_tts.api import SilmaTTS

sentences = [
    "هل ستصوم رمضان وأنت تستخدم دواء للسكري؟",
    "لا تغير جرعة الدواء أو توقيتها بنفسك.",
    "فالصيام قد يسبب هبوط السكر أو ارتفاعه أو الجفاف، ويختلف الخطر حسب نوع السكري والعلاج والمضاعفات.",
    "راجع فريقك الصحي قبل رمضان بستة إلى ثمانية أسابيع لتقييم قدرتك على الصيام، ووضع خطة شخصية للدواء وقياس السكر، ومعرفة متى يجب قطع الصيام.",
    "قياس السكر أثناء النهار لا يفسد الصيام بحسب وزارة الصحة السعودية.",
    "إذا شعرت بأعراض هبوط أو ارتفاع السكر أو مرض حاد، افحص السكر واتبع خطتك الطبية.",
    "ولا تواصل الصيام على حساب سلامتك.",
]
text = " ".join(sentences[:5] + [sentences[5].rstrip(".") + "، " + sentences[6]])
synthesis_units = [
    ("هل ستصوم رمضان وأنتَ تستخدم دواءً للسكري؟", sentences[0]),
    (sentences[1], sentences[1]),
    (sentences[2], sentences[2]),
    ("راجع فريقك الصحي قبل رمضان بستة إلى ثمانية أسابيع لتقييم قدرتك على الصيام.", "راجع فريقك الصحي قبل رمضان بستة إلى ثمانية أسابيع لتقييم قدرتك على الصيام."),
    ("ووضع خطة شخصية للدواء وقياس السكر.", "ووضع خطة شخصية للدواء وقياس السكر."),
    ("ومعرفة متى يجب قطع الصيام.", "ومعرفة متى يجب قطع الصيام."),
    (sentences[4], sentences[4]),
    ("إذا شعرت بأعراض هبوط أو ارتفاع السكر أو مرض حاد.", "إذا شعرت بأعراض هبوط أو ارتفاع السكر أو مرض حاد."),
    ("افحص السكر. واتبع خطتك الطبية.", "افحص السكر واتبع خطتك الطبية."),
    (sentences[6], sentences[6]),
]
expected_sha = "4ee08df2713510f72d0006a8c964e56d355c4f26ca4b77a14af53cfdfed493a0"
if hashlib.sha256(text.encode()).hexdigest() != expected_sha:
    raise RuntimeError("Approved script SHA mismatch")
critical_phrases = [
    "لا تغير جرعة الدواء",
    "قبل رمضان بستة إلى ثمانية أسابيع",
    "قياس السكر أثناء النهار",
    "لا يفسد الصيام",
    "لا تواصل الصيام على حساب سلامتك",
    "متى يجب قطع الصيام",
    "افحص السكر واتبع خطتك الطبية",
]
ref = ROOT / "silma-tts/src/silma_tts/infer/ref_audio_samples/silma-ref-voice-commercial.wav"
if not ref.is_file() or ref.stat().st_size == 0:
    raise RuntimeError("Commercial reference voice is missing")

asr = WhisperModel(str(asr_dir), device="cpu", compute_type="int8")
ref_segments, _ = asr.transcribe(str(ref), language="ar", beam_size=5, vad_filter=True)
ref_text = " ".join(s.text.strip() for s in ref_segments).strip()
if not ref_text:
    raise RuntimeError("Commercial reference voice transcription is empty")

tts = SilmaTTS(
    ckpt_file=str(silma_dir / "model.pt"),
    vocab_file=str(silma_dir / "vocab.txt"),
    vocoder_local_path=str(vocos_dir),
    device="cpu",
    enable_normalizer=False,
    force_tashkeel=False,
)
parts = []
cue_rows = []
cursor = 0.0
sample_rate = None
pause_seconds = 0.18
for i, (spoken, caption) in enumerate(synthesis_units):
    part_path = WORK / f"sentence-{i:02d}.wav"
    _, sr, _ = tts.infer(
        ref_file=str(ref),
        ref_text=ref_text,
        gen_text=spoken,
        file_wave=str(part_path),
        seed=202612110 + i,
        speed=1.0,
        normalize_numbers=False,
        force_tashkeel=False,
    )
    data, file_sr = sf.read(part_path, dtype="float32")
    if file_sr != sr or data.size == 0 or not np.isfinite(data).all():
        raise RuntimeError(f"Invalid sentence WAV {i}")
    if data.ndim == 2:
        data = data.mean(axis=1)
    if sample_rate is None:
        sample_rate = file_sr
    if file_sr != sample_rate:
        raise RuntimeError("Sentence sample rates differ")
    start = cursor
    end = start + len(data) / sample_rate
    cue_rows.append({"start": start, "end": end, "text": caption})
    parts.append(data)
    cursor = end
    if i != len(synthesis_units) - 1:
        pause = np.zeros(round(sample_rate * pause_seconds), dtype=np.float32)
        parts.append(pause)
        cursor += len(pause) / sample_rate

combined = np.concatenate(parts)
out = OUT / "YHS-RAMADAN-DIABETES-20261211-silma-v2.wav"
sf.write(out, combined, sample_rate, subtype="PCM_16")

segments, _ = asr.transcribe(str(out), language="ar", beam_size=5, vad_filter=True, word_timestamps=True)
segments = list(segments)
transcript = " ".join(s.text.strip() for s in segments).strip()
words = [w for s in segments for w in (s.words or [])]
probs = [float(w.probability) for w in words if w.probability is not None]

marks = dict.fromkeys(map(ord, "ًٌٍَُِّْـ"), None)
def norm(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).translate(marks)
    value = value.replace("ى", "ي").replace("ة", "ه")
    value = re.sub(r"[^\u0600-\u06FF0-9 ]+", " ", value)
    return " ".join(value.split())

reference_words = norm(text).split()
observed_words = norm(transcript).split()
previous = list(range(len(observed_words) + 1))
for i, left in enumerate(reference_words, 1):
    current = [i]
    for j, right in enumerate(observed_words, 1):
        current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (left != right)))
    previous = current
wer = previous[-1] / max(1, len(reference_words))

mono = combined
duration = len(mono) / float(sample_rate)
rms = float(np.sqrt(np.mean(mono * mono)))
clipping = float(np.mean(np.abs(mono) >= 0.999))
silence = float(np.mean(np.abs(mono) < 0.003))
wps = len(observed_words) / max(duration, 0.001)
mean_prob = float(sum(probs) / max(1, len(probs)))
low_conf = float(sum(p < 0.65 for p in probs) / max(1, len(probs)))
failed_critical = [p for p in critical_phrases if norm(p) not in norm(transcript)]
signal_pass = 15 <= duration <= 60 and rms >= 0.01 and clipping <= 0.001 and silence <= 0.50 and 1.0 <= wps <= 4.5
asr_pass = wer <= 0.12 and not failed_critical and mean_prob >= 0.78 and low_conf <= 0.12
status = "AUDIO_QA_PASS" if signal_pass and asr_pass else "HOLD_AUDIO"

manifest = {
    "content_id": "BANK-202702-RAMADAN-DIABETES",
    "planned_date": "2027-02-06",
    "script_sha256": expected_sha,
    "medical_sources": [
        "https://idf.org/managing-diabetes/fasting/",
        "https://www.moh.gov.sa/healthawareness/educationalcontent/diseases/diabetic/pages/diabetes-and-ramadan-.aspx",
    ],
    "status": status,
    "release_authorized": False,
    "publication_attempted": False,
    "asset": out.name,
    "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
    "reference_voice_file": ref.name,
    "reference_voice_sha256": hashlib.sha256(ref.read_bytes()).hexdigest(),
    "commercial_reference_voice_used": True,
    "sample_rate": sample_rate,
    "duration_seconds": duration,
    "rms": rms,
    "clipping_fraction": clipping,
    "silence_fraction": silence,
    "words_per_second": wps,
    "wer": wer,
    "critical_phrases": critical_phrases,
    "failed_critical_phrases": failed_critical,
    "mean_word_probability": mean_prob,
    "low_confidence_fraction": low_conf,
    "reference_text": text,
    "transcript": transcript,
    "caption_cues": cue_rows,
    "sentence_level_synthesis": True,
    "repair_from_run": 48682822831,
    "repair_strategy": "split long sentence and isolate medically material imperatives while preserving approved semantic script hash",
    "pause_seconds": pause_seconds,
    "signal_and_prosody_screen_pass": signal_pass,
    "human_listening": False,
    "silma_code_commit": os.environ["SILMA_CODE_COMMIT"],
    "silma_model_revision": SILMA_REV,
    "vocos_revision": vocos_rev,
    "asr_revision": asr_rev,
}
(EVIDENCE / "silma-qa.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
print(json.dumps(manifest, ensure_ascii=False))
