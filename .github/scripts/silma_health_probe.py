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
OUT.mkdir(exist_ok=True)
EVIDENCE.mkdir(exist_ok=True)
CACHE.mkdir(exist_ok=True)

# Patch the pinned upstream implementation so caller-supplied, pinned local
# model files are honored. Abort if the exact pinned source no longer matches.
api_path = ROOT / "silma-tts/src/silma_tts/api.py"
source = api_path.read_text()
old_ckpt = '''        ckpt_file = str(
            cached_path(f"hf://silma-ai/silma-tts/model.pt", cache_dir=hf_cache_dir)
        )
'''
new_ckpt = '''        if not ckpt_file:
            ckpt_file = str(
                cached_path(f"hf://silma-ai/silma-tts/model.pt", cache_dir=hf_cache_dir)
            )
'''
old_vocab = '''        vocab_file = str(
            cached_path(f"hf://silma-ai/silma-tts/vocab.txt", cache_dir=hf_cache_dir)
        )
'''
new_vocab = '''        if not vocab_file:
            vocab_file = str(
                cached_path(f"hf://silma-ai/silma-tts/vocab.txt", cache_dir=hf_cache_dir)
            )
'''
if old_ckpt not in source or old_vocab not in source:
    raise RuntimeError("Pinned SILMA API source did not match the expected patch guards")
api_path.write_text(source.replace(old_ckpt, new_ckpt).replace(old_vocab, new_vocab))

silma_dir = CACHE / "silma"
vocos_dir = CACHE / "vocos"
asr_dir = CACHE / "asr"
snapshot_download(
    "silma-ai/silma-tts",
    revision=SILMA_REV,
    allow_patterns=["model.pt", "vocab.txt", "config.yaml"],
    local_dir=silma_dir,
)
vocos_rev = model_info("charactr/vocos-mel-24khz").sha
snapshot_download(
    "charactr/vocos-mel-24khz",
    revision=vocos_rev,
    allow_patterns=["config.yaml", "pytorch_model.bin"],
    local_dir=vocos_dir,
)
asr_rev = model_info("Systran/faster-whisper-small").sha
snapshot_download(
    "Systran/faster-whisper-small",
    revision=asr_rev,
    local_dir=asr_dir,
)

from silma_tts.api import SilmaTTS

text = (
    "الخفقان هو إحساس بأن القلب يسرع أو يرفرف أو يتخطى نبضة. "
    "هو عرض وليس تشخيصا. "
    "إذا لم يهدأ أو صاحبه ألم في الصدر أو ضيق في التنفس أو دوخة شديدة أو إغماء. "
    "اطلب الإسعاف فورا. لا تقد السيارة بنفسك. "
    "إذا تكرر الخفقان أو طال فاحجز تقييما طبيا حتى إن اختفى. "
    "قد يحتاج الطبيب إلى تخطيط القلب أو جهاز مراقبة. "
    "سجل مدة النوبة وما سبقها ولا تفترض أن السبب قلق أو قهوة من دون تقييم."
)
critical_phrases = [
    "ألم في الصدر",
    "ضيق في التنفس",
    "دوخة شديدة",
    "إغماء",
    "اطلب الإسعاف فورا",
]
ref = ROOT / "silma-tts/src/silma_tts/infer/ref_audio_samples/silma-ref-voice-commercial.wav"
if not ref.is_file() or ref.stat().st_size == 0:
    raise RuntimeError("Commercial reference voice is missing")

asr = WhisperModel(str(asr_dir), device="cpu", compute_type="int8")
segments, _ = asr.transcribe(str(ref), language="ar", beam_size=5, vad_filter=True)
ref_text = " ".join(s.text.strip() for s in segments).strip()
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
out = OUT / "YHS_PALPITATIONS_silma_v2.wav"
wav, sr, _ = tts.infer(
    ref_file=str(ref),
    ref_text=ref_text,
    gen_text=text,
    file_wave=str(out),
    seed=202612050,
    speed=1.0,
    normalize_numbers=False,
    force_tashkeel=False,
)
data, file_sr = sf.read(out, dtype="float32")
if file_sr != sr or data.size == 0 or not np.isfinite(data).all():
    raise RuntimeError("Invalid SILMA output WAV")

segments, _ = asr.transcribe(
    str(out), language="ar", beam_size=5, vad_filter=True, word_timestamps=True
)
segments = list(segments)
transcript = " ".join(s.text.strip() for s in segments).strip()
words = [w for s in segments for w in (s.words or [])]
probs = [float(w.probability) for w in words if w.probability is not None]

marks = dict.fromkeys(map(ord, "ًٌٍَُِّْـ"), None)
def norm(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).translate(marks)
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

mono = data.mean(axis=1) if data.ndim == 2 else data
duration = len(mono) / float(file_sr)
rms = float(np.sqrt(np.mean(mono * mono)))
clipping = float(np.mean(np.abs(mono) >= 0.999))
silence = float(np.mean(np.abs(mono) < 0.003))
wps = len(observed_words) / max(duration, 0.001)
mean_prob = float(sum(probs) / max(1, len(probs)))
low_conf = float(sum(p < 0.65 for p in probs) / max(1, len(probs)))
failed_critical_phrases = [p for p in critical_phrases if norm(p) not in norm(transcript)]
critical_pass = not failed_critical_phrases
signal_pass = (
    6 <= duration <= 60
    and rms >= 0.01
    and clipping <= 0.001
    and silence <= 0.45
    and 1.0 <= wps <= 4.5
)
asr_pass = wer <= 0.12 and critical_pass and mean_prob >= 0.80 and low_conf <= 0.10
status = "AUDIO_QA_PASS" if signal_pass and asr_pass else "HOLD"

manifest = {
    "content_id": "BANK-202701-PALPITATION",
    "medical_sources": [
        "https://www.heart.org/en/news/2026/02/09/how-serious-are-heart-palpitations-causes-symptoms-and-when-to-worry",
        "https://www.nhs.uk/symptoms/heart-palpitations/",
    ],
    "status": status,
    "release_authorized": False,
    "publication_attempted": False,
    "repair_from_runs": [47290063611, 47290604705, 47326735715],
    "repair_strategy": "SILMA commercial-reference repair: isolated the clinically identical emergency imperative as its own sentence after r1 preserved four of five critical phrases",
    "asset": out.name,
    "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
    "reference_voice_file": ref.name,
    "reference_voice_sha256": hashlib.sha256(ref.read_bytes()).hexdigest(),
    "commercial_reference_voice_used": True,
    "seed": 202612050,
    "sample_rate": file_sr,
    "duration_seconds": duration,
    "rms": rms,
    "clipping_fraction": clipping,
    "silence_fraction": silence,
    "words_per_second": wps,
    "wer": wer,
    "critical_phrases": critical_phrases,
    "failed_critical_phrases": failed_critical_phrases,
    "critical_phrase_pass": critical_pass,
    "mean_word_probability": mean_prob,
    "low_confidence_fraction": low_conf,
    "reference_text": text,
    "transcript": transcript,
    "signal_and_prosody_screen_pass": signal_pass,
    "human_listening": False,
    "silma_model_revision": SILMA_REV,
    "vocos_revision": vocos_rev,
    "asr_revision": asr_rev,
}
(EVIDENCE / "silma-qa.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
(EVIDENCE / "revisions.json").write_text(
    json.dumps(
        {
            "silma_code_commit": os.environ["SILMA_CODE_COMMIT"],
            "silma_model_revision": SILMA_REV,
            "vocos_revision": vocos_rev,
            "asr_revision": asr_rev,
        },
        indent=2,
    )
)
print(json.dumps(manifest, ensure_ascii=False))
