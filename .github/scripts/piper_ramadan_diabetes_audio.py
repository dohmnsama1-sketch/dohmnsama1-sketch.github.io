from __future__ import annotations

import hashlib
import json
import pathlib
import re
import subprocess
import unicodedata

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel
from huggingface_hub import model_info, snapshot_download

P = pathlib.Path
ROOT = P.cwd()
OUT = ROOT / "output"
EVIDENCE = ROOT / "evidence"
WORK = ROOT / "work"
CACHE = ROOT / "model-cache"
VOICE = CACHE / "piper-clartts"
for directory in (OUT, EVIDENCE, WORK, CACHE, VOICE):
    directory.mkdir(exist_ok=True)

APPROVED = (
    "هل ستصوم رمضان وأنت تستخدم دواء للسكري؟ لا تغير جرعة الدواء أو توقيتها بنفسك. "
    "فالصيام قد يسبب هبوط السكر أو ارتفاعه أو الجفاف، ويختلف الخطر حسب نوع السكري والعلاج والمضاعفات. "
    "راجع فريقك الصحي قبل رمضان بستة إلى ثمانية أسابيع لتقييم قدرتك على الصيام، ووضع خطة شخصية للدواء وقياس السكر، ومعرفة متى يجب قطع الصيام. "
    "قياس السكر أثناء النهار لا يفسد الصيام بحسب وزارة الصحة السعودية. "
    "إذا شعرت بأعراض هبوط أو ارتفاع السكر أو مرض حاد، افحص السكر واتبع خطتك الطبية، ولا تواصل الصيام على حساب سلامتك."
)
SCRIPT_SHA = "4ee08df2713510f72d0006a8c964e56d355c4f26ca4b77a14af53cfdfed493a0"
if hashlib.sha256(APPROVED.encode()).hexdigest() != SCRIPT_SHA:
    raise RuntimeError("Approved script SHA drift")

CUES = [
    "هل ستصوم رمضان وأنت تستخدم دواء للسكري؟",
    "لا تغير جرعة الدواء أو توقيتها بنفسك.",
    "فالصيام قد يسبب هبوط السكر أو ارتفاعه أو الجفاف، ويختلف الخطر حسب نوع السكري والعلاج والمضاعفات.",
    "راجع فريقك الصحي قبل رمضان بستة إلى ثمانية أسابيع لتقييم قدرتك على الصيام، ووضع خطة شخصية للدواء وقياس السكر، ومعرفة متى يجب قطع الصيام.",
    "قياس السكر أثناء النهار لا يفسد الصيام بحسب وزارة الصحة السعودية.",
    "إذا شعرت بأعراض هبوط أو ارتفاع السكر أو مرض حاد، افحص السكر واتبع خطتك الطبية.",
    "ولا تواصل الصيام على حساب سلامتك.",
]
CRITICAL = [
    "لا تغير جرعة الدواء",
    "قبل رمضان بستة إلى ثمانية أسابيع",
    "قياس السكر أثناء النهار",
    "لا يفسد الصيام",
    "متى يجب قطع الصيام",
    "افحص السكر واتبع خطتك الطبية",
    "لا تواصل الصيام على حساب سلامتك",
]
marks = dict.fromkeys(map(ord, "ًٌٍَُِّْـ"), None)

def norm(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).translate(marks)
    value = value.replace("إ", "ا").replace("أ", "ا").replace("آ", "ا")
    value = value.replace("ى", "ي").replace("ة", "ه")
    return " ".join(re.sub(r"[^\u0600-\u06FF0-9 ]+", " ", value).split())

def wer(reference: str, observed: str) -> float:
    left, right = norm(reference).split(), norm(observed).split()
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1] / max(1, len(left))

def sha(path: P) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

repo = "rhasspy/piper-voices"
voice_revision = model_info(repo).sha
allow = [
    "ar/ar_JO/clartts/medium/ar_JO-clartts-medium.onnx",
    "ar/ar_JO/clartts/medium/ar_JO-clartts-medium.onnx.json",
    "ar/ar_JO/clartts/medium/MODEL_CARD",
]
snapshot_download(repo, revision=voice_revision, allow_patterns=allow, local_dir=VOICE)
base = VOICE / "ar/ar_JO/clartts/medium"
model = base / "ar_JO-clartts-medium.onnx"
config = base / "ar_JO-clartts-medium.onnx.json"
card = base / "MODEL_CARD"
if not all(path.is_file() for path in (model, config, card)):
    raise RuntimeError("Pinned Piper voice files missing")
card_text = card.read_text()
if "Attribution 4.0 International" not in card_text or "https://www.clartts.com/" not in card_text:
    raise RuntimeError("Arabic voice license provenance not confirmed")

asr_repo = "Systran/faster-whisper-small"
asr_revision = model_info(asr_repo).sha
asr_dir = CACHE / "asr"
snapshot_download(asr_repo, revision=asr_revision, local_dir=asr_dir)
asr = WhisperModel(str(asr_dir), device="cpu", compute_type="int8")

parts = []
caption_cues = []
cursor = 0.0
source_rate = None
for index, text in enumerate(CUES):
    path = WORK / f"piper-cue-{index:02d}.wav"
    subprocess.run([
        "python", "-m", "piper_tts", "-m", str(model), "-c", str(config),
        "-f", str(path), "--sentence-silence", "0.0", "--", text
    ], check=True)
    audio, rate = sf.read(path, dtype="float32")
    if audio.ndim == 2:
        audio = audio.mean(axis=1)
    if audio.size == 0 or not np.isfinite(audio).all():
        raise RuntimeError(f"Invalid Piper cue {index}")
    if source_rate is None:
        source_rate = rate
    if rate != source_rate:
        raise RuntimeError("Piper cue sample-rate drift")
    start = cursor
    end = start + len(audio) / rate
    caption_cues.append({"start": start, "end": end, "text": text})
    parts.append(audio)
    cursor = end
    if index != len(CUES) - 1:
        pause = np.zeros(round(rate * 0.18), dtype=np.float32)
        parts.append(pause)
        cursor += len(pause) / rate

combined = np.concatenate(parts)
peak = float(np.max(np.abs(combined)))
if peak > 0.97:
    combined *= 0.97 / peak
output = OUT / "YHS-RAMADAN-DIABETES-20261211-piper-clartts-v1.wav"
sf.write(output, combined, source_rate, subtype="PCM_16")

segments, _ = asr.transcribe(str(output), language="ar", beam_size=5, vad_filter=True, word_timestamps=True)
rows = list(segments)
transcript = " ".join(row.text.strip() for row in rows).strip()
tokens = [token for row in rows for token in (row.words or [])]
probabilities = [float(token.probability) for token in tokens if token.probability is not None]
duration = len(combined) / source_rate
final_wer = wer(APPROVED, transcript)
failed = [phrase for phrase in CRITICAL if norm(phrase) not in norm(transcript)]
rms = float(np.sqrt(np.mean(combined * combined)))
clipping = float(np.mean(np.abs(combined) >= 0.999))
silence = float(np.mean(np.abs(combined) < 0.003))
wps = len(norm(transcript).split()) / max(0.001, duration)
mean_probability = float(sum(probabilities) / max(1, len(probabilities)))
low_confidence = float(sum(value < 0.65 for value in probabilities) / max(1, len(probabilities)))
signal_pass = 15 <= duration <= 60 and rms >= 0.01 and clipping <= 0.001 and silence <= 0.50 and 1.0 <= wps <= 4.5
asr_pass = final_wer <= 0.12 and not failed and mean_probability >= 0.78 and low_confidence <= 0.12
status = "AUDIO_QA_PASS" if signal_pass and asr_pass else "HOLD_AUDIO"

manifest = {
    "content_id": "BANK-202702-RAMADAN-DIABETES",
    "planned_date": "2027-02-06",
    "script_sha256": SCRIPT_SHA,
    "status": status,
    "release_authorized": False,
    "publication_attempted": False,
    "asset": output.name,
    "sha256": sha(output),
    "duration_seconds": duration,
    "sample_rate": source_rate,
    "rms": rms,
    "clipping_fraction": clipping,
    "silence_fraction": silence,
    "words_per_second": wps,
    "wer": final_wer,
    "mean_word_probability": mean_probability,
    "low_confidence_fraction": low_confidence,
    "critical_phrases": CRITICAL,
    "failed_critical_phrases": failed,
    "reference_text": APPROVED,
    "transcript": transcript,
    "caption_cues": caption_cues,
    "signal_and_prosody_screen_pass": signal_pass,
    "automated_audio_acceptance_pass": asr_pass,
    "human_listening": False,
    "engine": "piper-tts",
    "engine_version": "1.9.0",
    "engine_license": "GPL-3.0-or-later",
    "voice": "ar_JO-clartts-medium",
    "voice_revision": voice_revision,
    "voice_model_sha256": sha(model),
    "voice_config_sha256": sha(config),
    "voice_model_card_sha256": sha(card),
    "voice_dataset": "https://www.clartts.com/",
    "voice_dataset_license": "CC BY 4.0",
    "attribution_required": True,
    "asr_revision": asr_revision,
}
payload = json.dumps(manifest, ensure_ascii=False, indent=2)
(EVIDENCE / "piper-clartts-audio-qa.json").write_text(payload)
(EVIDENCE / "silma-qa.json").write_text(payload)
print(json.dumps(manifest, ensure_ascii=False))
if status != "AUDIO_QA_PASS":
    raise RuntimeError("Independent Piper narration did not pass exact automated audio QA")
