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

CONTENT_ID = "BANK-202611-DIABETES-DAY"
INPUT_FILENAME = "YHS_DIABETES_SCREENING_silma_sentence_v2.wav"
INPUT_SHA256 = "af8cf770208724f686542cf27d4f3649db98723816e098d1f8c7681a35bf7d2a"
MODEL_REPO = "jonatasgrosman/wav2vec2-large-xlsr-53-arabic"
REFERENCE = "قد يوجد السكري من النوع الثاني أو مرحلة ما قبل السكري من دون أعراض واضحة. لذلك شعورك بأنك بخير لا يستبعدهما. للبالغين الذين لا توجد لديهم أسباب أخرى للفحص، توصي معايير الجمعية الأمريكية للسكري لعام ألفين وستة وعشرين ببدء الفحص من عمر خمسة وثلاثين عاما. وقد يبدأ أبكر مع زيادة الوزن أو السمنة ووجود عوامل خطر أخرى. قد يشمل الفحص سكر الصيام، وتحليل السكر التراكمي، أو اختبار تحمل سكر الغلوكوز. قراءة منزلية واحدة لا تثبت التشخيص. اسأل مختصك الصحي إن كان الفحص مناسبا لك."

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

def has_any(text: str, alternatives: list[str]) -> bool:
    return any(norm(item) in text for item in alternatives)

source = INPUT / INPUT_FILENAME
if not source.is_file():
    raise RuntimeError(f"Missing exact input WAV: {INPUT_FILENAME}")
if sha256(source) != INPUT_SHA256:
    raise RuntimeError("Input WAV SHA256 mismatch; refusing verification of ambiguous bytes")

model_revision = repo_info(MODEL_REPO, repo_type="model").sha
model_dir = Path(snapshot_download(
    MODEL_REPO,
    repo_type="model",
    revision=model_revision,
    local_dir=CACHE / "wav2vec2-arabic",
))
readme_path = model_dir / "README.md"
readme = readme_path.read_text(encoding="utf-8")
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

processor = AutoProcessor.from_pretrained(model_dir, local_files_only=True)
model = AutoModelForCTC.from_pretrained(model_dir, local_files_only=True)
model.eval()
inputs = processor(audio, sampling_rate=16000, return_tensors="pt", padding=True)
with torch.inference_mode():
    logits = model(**inputs).logits
predicted_ids = torch.argmax(logits, dim=-1)
transcript = processor.batch_decode(predicted_ids)[0].strip()
normalized = norm(transcript)

concepts = {
    "type2_or_prediabetes_without_symptoms": has_any(normalized, [
        "السكري من النوع الثاني او مرحلة ما قبل السكري من دون اعراض",
        "السكري من النوع الثاني ومرحلة ما قبل السكري من دون اعراض",
    ]),
    "screening_from_age_35": has_any(normalized, [
        "من عمر خمسة وثلاثين عاما",
        "من عمر 35 عاما",
        "عمر خمسة وثلاثين عاما",
        "عمر 35 عاما",
    ]),
    "fasting_glucose": has_any(normalized, ["سكر الصيام", "السكر الصيامي"]),
    "hba1c": has_any(normalized, ["السكر التراكمي", "سكر تراكمي"]),
    "glucose_tolerance_test": (
        has_any(normalized, ["اختبار تحمل", "فحص تحمل"])
        and has_any(normalized, ["الغلوكوز", "الغلكوز", "الجلوكوز", "سكر الغلوكوز", "سكر الغلكوز"])
    ),
    "single_home_reading_not_diagnostic": (
        has_any(normalized, ["قراءة منزلية واحدة", "قراءة واحدة منزلية"])
        and has_any(normalized, ["لا تثبت التشخيص", "لا تثبت تشخيص", "لا تشخص"])
    ),
}
wer = word_error_rate(REFERENCE, transcript)
concept_pass = all(concepts.values())
independent_acceptance = bool(wer <= 0.25 and concept_pass)
manifest = {
    "content_id": CONTENT_ID,
    "status": "INDEPENDENT_ASR_PASS" if independent_acceptance else "HOLD",
    "input_wav": source.name,
    "input_sha256": sha256(source),
    "input_bytes": source.stat().st_size,
    "input_artifact_id": 16598324826,
    "input_workflow_run_id": 48931358198,
    "input_audio_signal_screen": "PASS_RETAINED_FROM_HASH_BOUND_SILMA_V2_QA",
    "model_repo": MODEL_REPO,
    "model_revision": model_revision,
    "model_license": "Apache-2.0",
    "model_card_sha256": sha256(readme_path),
    "asr_architecture": "Wav2Vec2 XLSR-53 CTC",
    "independent_from_primary_asr": "different model family and decoder from faster-whisper",
    "reference_text": REFERENCE,
    "transcript": transcript,
    "wer": wer,
    "clinically_material_concepts": concepts,
    "clinically_material_concepts_pass": concept_pass,
    "independent_audio_acceptance": independent_acceptance,
    "human_listening": False,
    "release_authorized": False,
    "publication_attempted": False,
}
(EVIDENCE / "health-diabetes-screening-wav2vec2-asr.json").write_text(
    json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
)
(EVIDENCE / "MODEL_CARD.md").write_text(readme, encoding="utf-8")
print(json.dumps(manifest, ensure_ascii=False))
