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

sentence_texts = [
    "قد يوجد السكري من النوع الثاني أو مرحلة ما قبل السكري من دون أعراض واضحة. لذلك شعورك بأنك بخير لا يستبعدهما.",
    "للبالغين الذين لا توجد لديهم أسباب أخرى للفحص، توصي معايير الجمعية الأمريكية للسكري لعام ألفين وستة وعشرين ببدء الفحص من عمر خمسة وثلاثين عاما. وقد يبدأ أبكر مع زيادة الوزن أو السمنة ووجود عوامل خطر أخرى.",
    "قد يشمل الفحص سكر الصيام، وتحليل السكر التراكمي، أو اختبار تحمل سكر الغلوكوز.",
    "قراءة منزلية واحدة لا تثبت التشخيص. اسأل مختصك الصحي إن كان الفحص مناسبا لك.",
]
text = " ".join(sentence_texts)
script_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
if script_sha256 != "4d8de47b868daedbf6d44ecc691af95ec4d60939fde31ae3a28b6a0dfeb32c26":
    raise RuntimeError("Reserved script hash drift")
critical_phrases = [
    "من دون أعراض واضحة",
    "خمسة وثلاثين",
    "سكر الصيام",
    "السكر التراكمي",
    "اختبار تحمل سكر الغلوكوز",
    "قراءة منزلية واحدة لا تثبت التشخيص",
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
out = OUT / "YHS_DIABETES_SCREENING_silma_sentence_v2.wav"
pieces = []
segment_manifest = []
file_sr = None
for index, sentence in enumerate(sentence_texts):
    segment_path = OUT / f"segment-{index:02d}.wav"
    _, sr, _ = tts.infer(
        ref_file=str(ref),
        ref_text=ref_text,
        gen_text=sentence,
        file_wave=str(segment_path),
        seed=202612120 + index,
        speed=0.95,
        normalize_numbers=False,
        force_tashkeel=False,
    )
    segment_data, segment_sr = sf.read(segment_path, dtype="float32")
    if segment_sr != sr or segment_data.size == 0 or not np.isfinite(segment_data).all():
        raise RuntimeError(f"Invalid SILMA segment {index}")
    mono_segment = segment_data.mean(axis=1) if segment_data.ndim == 2 else segment_data
    if file_sr is None:
        file_sr = segment_sr
    if segment_sr != file_sr:
        raise RuntimeError("Segment sample-rate drift")
    segment_manifest.append({
        "index": index,
        "text": sentence,
        "sha256": hashlib.sha256(segment_path.read_bytes()).hexdigest(),
        "duration_seconds": len(mono_segment) / float(segment_sr),
        "seed": 202612120 + index,
    })
    pieces.append(mono_segment)
    if index < len(sentence_texts) - 1:
        pieces.append(np.zeros(int(segment_sr * 0.18), dtype=np.float32))
data = np.concatenate(pieces)
sf.write(out, data, file_sr, subtype="PCM_16")
data, verified_sr = sf.read(out, dtype="float32")
if verified_sr != file_sr or data.size == 0 or not np.isfinite(data).all():
    raise RuntimeError("Invalid concatenated SILMA output WAV")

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
    "content_id": "BANK-202611-DIABETES-DAY",
    "medical_sources": [
        "https://www.cdc.gov/diabetes/testing/index.html",
        "https://www.cdc.gov/diabetes/signs-symptoms/index.html",
        "https://diabetesjournals.org/care/issue/49/Supplement_1",
        "https://www.who.int/news-room/fact-sheets/detail/diabetes",
    ],
    "status": status,
    "release_authorized": False,
    "publication_attempted": False,
    "repair_from_runs": [48826824864],
    "repair_strategy": "Four-sentence SILMA synthesis at speed 0.95 after R1 exact-final ASR failed three clinically material phrases",
    "asset": out.name,
    "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
    "reference_voice_file": ref.name,
    "reference_voice_sha256": hashlib.sha256(ref.read_bytes()).hexdigest(),
    "commercial_reference_voice_used": True,
    "seeds": [202612120, 202612121, 202612122, 202612123],
    "sentence_level_synthesis": True,
    "segment_manifest": segment_manifest,
    "script_sha256": script_sha256,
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
