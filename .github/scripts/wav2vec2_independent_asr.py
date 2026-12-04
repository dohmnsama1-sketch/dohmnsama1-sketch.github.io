from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import unicodedata

import numpy as np
import soundfile as sf
import torch
from huggingface_hub import repo_info, snapshot_download
from transformers import AutoModelForCTC, AutoProcessor

ROOT = Path.cwd()
INPUT = ROOT / "input"
EVIDENCE = ROOT / "evidence"
CACHE = ROOT / "model-cache"
for directory in (EVIDENCE, CACHE):
    directory.mkdir(exist_ok=True)

CONTENT_ID = "BANK-202612-CO-HEATER"
INPUT_SHA256 = "2cdd03c9979d6a38fb749e832b63e46b3c79a45a1c8ed6b182f5d293f4b9fc6b"
MODEL_REPO = "jonatasgrosman/wav2vec2-large-xlsr-53-arabic"

def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def norm(value: str) -> str:
    marks = dict.fromkeys(map(ord, "ًٌٍَُِّْـ"), None)
    value = unicodedata.normalize("NFKC", value).translate(marks)
    value = (value.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
                  .replace("ؤ", "و").replace("ئ", "ي").replace("ى", "ي"))
    value = re.sub(r"[^\u0600-\u06FF0-9 ]+", " ", value)
    return " ".join(value.split())

def word_error_rate(reference: str, observed: str) -> float:
    left = norm(reference).split()
    right = norm(observed).split()
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1] / max(1, len(left))

wav_files = list(INPUT.rglob("*.wav"))
if len(wav_files) != 1:
    raise RuntimeError(f"Expected exactly one input WAV, found {len(wav_files)}")
source = wav_files[0]
if sha256(source) != INPUT_SHA256:
    raise RuntimeError("Input WAV SHA256 mismatch; refusing verification of ambiguous bytes")

model_revision = repo_info(MODEL_REPO, repo_type="model").sha
model_dir = Path(snapshot_download(
    MODEL_REPO,
    repo_type="model",
    revision=model_revision,
    local_dir=CACHE / "wav2vec2-arabic",
))
readme = (model_dir / "README.md").read_text(encoding="utf-8")
if "apache-2.0" not in readme.lower():
    raise RuntimeError("Pinned model card does not establish Apache-2.0")

audio, sample_rate = sf.read(source, dtype="float32")
if audio.ndim == 2:
    audio = audio.mean(axis=1)
if audio.ndim != 1 or not np.isfinite(audio).all() or sample_rate <= 0:
    raise RuntimeError("Invalid source audio")
if sample_rate != 16000:
    waveform = torch.from_numpy(audio).view(1, 1, -1)
    target_length = round(audio.shape[0] * 16000 / sample_rate)
    waveform = torch.nn.functional.interpolate(
        waveform, size=target_length, mode="linear", align_corners=False
    )
    audio = waveform.view(-1).numpy().astype(np.float32)
sample_rate = 16000
if audio.ndim != 1 or not np.isfinite(audio).all():
    raise RuntimeError("Invalid in-memory 16 kHz mono audio")

processor = AutoProcessor.from_pretrained(model_dir, local_files_only=True)
model = AutoModelForCTC.from_pretrained(model_dir, local_files_only=True)
model.eval()
inputs = processor(audio, sampling_rate=16000, return_tensors="pt", padding=True)
with torch.inference_mode():
    logits = model(**inputs).logits
predicted_ids = torch.argmax(logits, dim=-1)
transcript = processor.batch_decode(predicted_ids)[0].strip()

reference = "أول أكسيد الكربون غاز لا لون له ولا رائحة قد يتجمع عند احتراق الغاز أو الفحم أو الحطب في مكان مغلق الصداع والدوار والغثيان والارتباك قد تكون علامات تسمم إذا ظهرت هذه الأعراض أخرج فورا اذهب إلى الهواء الطلق اتصل بالإسعاف فورا اطلب المساعدة الطبية للوقاية لا تستخدم الفحم أو فرن الغاز للتدفئة اهتم بالتهوية والصيانة ثبت كاشف أول أكسيد الكربون قرب غرف النوم"
critical_phrases = [
    "أخرج فورا",
    "اذهب إلى الهواء الطلق",
    "اتصل بالإسعاف",
    "اطلب المساعدة الطبية",
]
material_phrases = [
    "أول أكسيد الكربون",
    "غاز لا لون له ولا رائحة",
    "احتراق الغاز",
    "الفحم",
    "الحطب",
    "مكان مغلق",
    "الصداع",
    "الدوار",
    "الغثيان",
    "الارتباك",
    "علامات تسمم",
    "فرن الغاز",
    "التدفئة",
    "التهوية",
    "الصيانة",
    "كاشف أول أكسيد الكربون",
    "غرف النوم",
]
normalized = norm(transcript)
critical_results = {phrase: norm(phrase) in normalized for phrase in critical_phrases}
material_results = {phrase: norm(phrase) in normalized for phrase in material_phrases}
wer = word_error_rate(reference, transcript)
critical_pass = all(critical_results.values())
material_pass = all(material_results.values())
independent_acceptance = bool(wer <= 0.25 and critical_pass and material_pass)
manifest = {
    "content_id": CONTENT_ID,
    "status": "INDEPENDENT_ASR_PASS" if independent_acceptance else "HOLD",
    "input_wav": source.name,
    "input_sha256": sha256(source),
    "input_bytes": source.stat().st_size,
    "input_artifact_id": 15784353773,
    "input_workflow_run_id": 47228969493,
    "input_audio_signal_screen": "PASS_RETAINED_FROM_HASH_BOUND_PRIOR_QA",
    "model_repo": MODEL_REPO,
    "model_revision": model_revision,
    "model_license": "Apache-2.0",
    "model_card_sha256": sha256(model_dir / "README.md"),
    "asr_architecture": "Wav2Vec2 XLSR-53 CTC",
    "independent_from_primary_asr": "different model family and decoder from faster-whisper-small",
    "reference_text": reference,
    "transcript": transcript,
    "wer": wer,
    "critical_phrase_results": critical_results,
    "critical_phrase_pass": critical_pass,
    "material_phrase_results": material_results,
    "material_phrase_pass": material_pass,
    "independent_audio_acceptance": independent_acceptance,
    "human_listening": False,
    "release_authorized": False,
    "publication_attempted": False,
}
(EVIDENCE / "wav2vec2-independent-asr.json").write_text(
    json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
)
(EVIDENCE / "MODEL_CARD.md").write_text(readme, encoding="utf-8")
print(json.dumps(manifest, ensure_ascii=False))
