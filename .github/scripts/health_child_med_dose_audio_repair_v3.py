from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import unicodedata

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel
from huggingface_hub import model_info, snapshot_download

SILMA_REV = os.environ["SILMA_MODEL_REV"]
ROOT = Path.cwd()
PRIOR = ROOT / "prior" / "output"
OUT = ROOT / "output"
EVIDENCE = ROOT / "evidence"
CACHE = ROOT / "model-cache"
OUT.mkdir(exist_ok=True)
EVIDENCE.mkdir(exist_ok=True)
CACHE.mkdir(exist_ok=True)

expected_prior = {
    0: "fe6c85a76ca2bf62fdb9b3a1999869454bd3fc09c31ad1191320df9977a032df",
    1: "edca53d0d2c67d977a9276116dba746aaa4597f0c17213cfa7311ac80e0e34bc",
    2: "2f5139e2407cc7c9fc96fc711f8a009ea0bb1ded5ffd818d46a28551280c2407",
    3: "121e94c0fae28a03156b021c57e6916eca3bf620ac3030f8ca0ac1e77a5aa615",
    4: "7cd6331f8e54c562a56dabb94b0221450553b412392ad228f17ed437b0b1cafc",
    5: "a6a6d65ddf5e07a6655064f208b6ef60604e1448b8cbb399c7243187f7d7eeee",
}
for index, expected in expected_prior.items():
    path = PRIOR / f"segment-{index:02d}.wav"
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise RuntimeError(f"Prior v2 segment {index} missing or hash drifted")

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
    raise RuntimeError("Pinned SILMA API source did not match expected patch guards")
api_path.write_text(source.replace(old_ckpt, new_ckpt).replace(old_vocab, new_vocab))

silma_dir = CACHE / "silma"
vocos_dir = CACHE / "vocos"
asr_dir = CACHE / "asr"
snapshot_download("silma-ai/silma-tts", revision=SILMA_REV,
                  allow_patterns=["model.pt", "vocab.txt", "config.yaml"], local_dir=silma_dir)
vocos_rev = model_info("charactr/vocos-mel-24khz").sha
snapshot_download("charactr/vocos-mel-24khz", revision=vocos_rev,
                  allow_patterns=["config.yaml", "pytorch_model.bin"], local_dir=vocos_dir)
asr_rev = model_info("Systran/faster-whisper-small").sha
snapshot_download("Systran/faster-whisper-small", revision=asr_rev, local_dir=asr_dir)

from silma_tts.api import SilmaTTS

sentence_texts = [
    "ملعقة المطبخ ليست أداة آمنة لقياس دواء طفلك؛ فحجمها يختلف وقد تعطي جرعة أكبر أو أصغر.",
    "اقرأ الملصق في كل مرة، واتبع حدود العمر والوزن.",
    "وإذا كانت الجرعة مبنية على الوزن، استخدم وزنًا حديثًا ولا تخمّن.",
    "قِس الدواء السائل بالمليلتر باستخدام الأداة المرفقة؛ والسرنجة الفموية غالبًا أدق للكميات الصغيرة.",
    "لا تستخدم أداة دواء آخر، ولا تجمع منتجين قد يحتويان المادة الفعالة نفسها.",
    "إذا لم تكن الجرعة أو التركيز واضحين، اسأل الطبيب أو الصيدلي قبل إعطاء الدواء.",
]
text = " ".join(sentence_texts)
script_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
if script_sha256 != "b1e83b928ec21c91648e91934315148781f5aa9d801ce3182655e5566977d0a7":
    raise RuntimeError("Reserved script hash drift")

critical_phrases = [
    "ملعقة المطبخ ليست أداة آمنة",
    "حدود العمر والوزن",
    "استخدم وزنا حديثا",
    "بالمليلتر",
    "السرنجة الفموية",
    "المادة الفعالة نفسها",
    "الطبيب أو الصيدلي",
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

repair_parts = {
    2: [
        ("وَإِذَا كَانَتِ الْجُرْعَةُ مَبْنِيَّةً عَلَى الْوَزْنِ.", 202612330, 0.90),
        ("اِسْتَخْدِمْ وَزْنًا حَدِيثًا، وَلَا تُخَمِّنْ.", 202612331, 0.88),
    ],
    3: [
        ("قِسِ الدَّوَاءَ السَّائِلَ بِالْمِلِّيلِتْرِ.", 202612332, 0.88),
        ("اِسْتَخْدِمِ الْأَدَاةَ الْمُرْفَقَةَ.", 202612333, 0.90),
        ("وَالسِّرِنْجَةُ الْفَمَوِيَّةُ غَالِبًا أَدَقُّ لِلْكَمِّيَّاتِ الصَّغِيرَةِ.", 202612334, 0.90),
    ],
}
repair_manifest = []
for sentence_index, parts in repair_parts.items():
    arrays = []
    sample_rate = None
    for part_index, (prompt, seed, speed) in enumerate(parts):
        part_path = OUT / f"repair-{sentence_index:02d}-{part_index:02d}.wav"
        _, sr, _ = tts.infer(
            ref_file=str(ref), ref_text=ref_text, gen_text=prompt,
            file_wave=str(part_path), seed=seed, speed=speed,
            normalize_numbers=False, force_tashkeel=False,
        )
        part_data, part_sr = sf.read(part_path, dtype="float32")
        mono = part_data.mean(axis=1) if part_data.ndim == 2 else part_data
        if part_sr != sr or mono.size == 0 or not np.isfinite(mono).all():
            raise RuntimeError(f"Invalid repair part {sentence_index}/{part_index}")
        if sample_rate is None:
            sample_rate = part_sr
        if part_sr != sample_rate:
            raise RuntimeError("Repair part sample-rate drift")
        arrays.append(mono)
        repair_manifest.append({
            "sentence_index": sentence_index,
            "part_index": part_index,
            "prompt": prompt,
            "seed": seed,
            "speed": speed,
            "sha256": hashlib.sha256(part_path.read_bytes()).hexdigest(),
            "duration_seconds": len(mono) / float(part_sr),
        })
        if part_index < len(parts) - 1:
            arrays.append(np.zeros(int(part_sr * 0.10), dtype=np.float32))
    repaired = np.concatenate(arrays)
    sf.write(OUT / f"segment-{sentence_index:02d}.wav", repaired, sample_rate, subtype="PCM_16")

for index in (0, 1, 4, 5):
    shutil.copy2(PRIOR / f"segment-{index:02d}.wav", OUT / f"segment-{index:02d}.wav")

pieces = []
segment_manifest = []
file_sr = None
for index, sentence in enumerate(sentence_texts):
    segment_path = OUT / f"segment-{index:02d}.wav"
    segment_data, segment_sr = sf.read(segment_path, dtype="float32")
    mono = segment_data.mean(axis=1) if segment_data.ndim == 2 else segment_data
    if mono.size == 0 or not np.isfinite(mono).all():
        raise RuntimeError(f"Invalid assembled segment {index}")
    if file_sr is None:
        file_sr = segment_sr
    if segment_sr != file_sr:
        raise RuntimeError("Assembled segment sample-rate drift")
    segment_manifest.append({
        "index": index,
        "text": sentence,
        "sha256": hashlib.sha256(segment_path.read_bytes()).hexdigest(),
        "duration_seconds": len(mono) / float(segment_sr),
        "source": "regenerated_v3" if index in repair_parts else "retained_v2",
        "prior_sha256": expected_prior[index],
    })
    pieces.append(mono)
    if index < len(sentence_texts) - 1:
        pieces.append(np.zeros(int(segment_sr * 0.18), dtype=np.float32))

out = OUT / "YHS_CHILD_MED_DOSE_silma_audio_v3.wav"
data = np.concatenate(pieces)
sf.write(out, data, file_sr, subtype="PCM_16")
data, verified_sr = sf.read(out, dtype="float32")
if verified_sr != file_sr or data.size == 0 or not np.isfinite(data).all():
    raise RuntimeError("Invalid concatenated repaired WAV")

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
    value = re.sub(r"[أإآٱ]", "ا", value)
    value = value.replace("ى", "ي")
    value = re.sub(r"[^\u0600-\u06FF0-9 ]+", " ", value)
    return " ".join(value.split())

reference_words = norm(text).split()
observed_words = norm(transcript).split()
previous = list(range(len(observed_words) + 1))
for i, left in enumerate(reference_words, 1):
    current = [i]
    for j, right in enumerate(observed_words, 1):
        current.append(min(current[-1] + 1, previous[j] + 1,
                           previous[j - 1] + (left != right)))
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
    6 <= duration <= 60 and rms >= 0.01 and clipping <= 0.001
    and silence <= 0.45 and 1.0 <= wps <= 4.5
)
asr_pass = wer <= 0.12 and critical_pass and mean_prob >= 0.80 and low_conf <= 0.10
status = "AUDIO_QA_PASS" if signal_pass and asr_pass else "HOLD"

manifest = {
    "content_id": "BANK-202702-CHILD-MED-DOSE",
    "canonical_registry_row": 51,
    "fixed_planned_date": "2027-02-20",
    "status": status,
    "release_authorized": False,
    "publication_attempted": False,
    "repair_from_run": 49077063264,
    "repair_from_artifact": 16660249934,
    "repair_strategy": "Retain v2 segments 0,1,4,5; regenerate segments 2 and 3 with fully diacritized pronunciation-specific subsegments",
    "arabic_orthographic_normalization": "NFKC; remove tashkeel/tatweel; normalize hamza-on-alif to alif and alif-maqsura to ya; punctuation removed",
    "asset": out.name,
    "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
    "script_sha256": script_sha256,
    "reference_voice_file": ref.name,
    "reference_voice_sha256": hashlib.sha256(ref.read_bytes()).hexdigest(),
    "commercial_reference_voice_used": True,
    "repair_manifest": repair_manifest,
    "segment_manifest": segment_manifest,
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
(EVIDENCE / "silma-qa-v3.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
(EVIDENCE / "revisions.json").write_text(json.dumps({
    "silma_code_commit": os.environ["SILMA_CODE_COMMIT"],
    "silma_model_revision": SILMA_REV,
    "vocos_revision": vocos_rev,
    "asr_revision": asr_rev,
}, indent=2))
print(json.dumps(manifest, ensure_ascii=False))
