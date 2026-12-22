#!/usr/bin/env python3
import hashlib
import json
import pathlib
import re
import subprocess
import unicodedata

P = pathlib.Path
SOURCE = P("source")
EVIDENCE = P("evidence-independent-asr")
EVIDENCE.mkdir(exist_ok=True)

EXPECTED_FINAL_SHA = "bde1f9606f293d72d1cfd735647e865ad073916752bf4bb791c7d2ffd0ae5338"
APPROVED_SCRIPT = (
    "التعب شائع، لكنه لا يثبت وحده وجود فقر الدم؛ وله أسباب كثيرة، وقد يكون فقر الدم الخفيف بلا أعراض. "
    "يبدأ التقييم عادة بتحليل الدم الشامل سي بي سي، وقراءة الهيموغلوبين وحجم كريات الدم، "
    "ثم يحدد الطبيب الفحوص التالية بحسب النتيجة والتاريخ الصحي. "
    "نقص الحديد سبب محتمل، لكنه ليس السبب الوحيد؛ فقد يرتبط فقر الدم بنزف، أو نقص فيتامينات، "
    "أو التهاب ومرض مزمن، أو اضطراب وراثي. لا تبدأ مكمل الحديد اعتمادا على التعب فقط. "
    "إذا استمر التعب، أو صاحبه ضيق نفس أو دوخة أو خفقان، اطلب تقييما طبيا لتحديد السبب بدل التخمين."
)


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def normalize(text):
    text = "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")
    text = text.lower().replace("ى", "ي").replace("ة", "ه")
    text = re.sub(r"\bc\s*b\s*c\b", "سي بي سي", text)
    return " ".join(re.sub(r"[^\u0621-\u064A0-9a-z ]", " ", text).split())


def wer(reference, hypothesis):
    a, b = normalize(reference).split(), normalize(hypothesis).split()
    previous = list(range(len(b) + 1))
    for i, left in enumerate(a, 1):
        current = [i]
        for j, right in enumerate(b, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (left != right)))
        previous = current
    return previous[-1] / max(1, len(a))


matches = list(SOURCE.rglob("YHS-ANEMIA-real-footage-candidate-20261221.mp4"))
assert len(matches) == 1, f"Expected one exact final MP4, found {len(matches)}"
final = matches[0]
assert sha(final) == EXPECTED_FINAL_SHA, "Exact final MP4 SHA mismatch"

decoded = EVIDENCE / "exact-final-audio-16k.wav"
subprocess.run([
    "ffmpeg", "-v", "error", "-y", "-i", str(final), "-vn", "-ac", "1",
    "-ar", "16000", "-c:a", "pcm_s16le", str(decoded)
], check=True)
subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(final), "-f", "null", "-"], check=True)

from faster_whisper import WhisperModel
from huggingface_hub import HfApi, snapshot_download

model_repo = "Systran/faster-whisper-large-v3"
model_revision = HfApi().model_info(model_repo).sha
model_path = snapshot_download(model_repo, revision=model_revision)
model = WhisperModel(model_path, device="cpu", compute_type="int8", local_files_only=True)
segments, info = model.transcribe(
    str(decoded), language="ar", beam_size=5, vad_filter=True, word_timestamps=True,
    condition_on_previous_text=True
)
rows = []
word_probabilities = []
for segment in segments:
    words = []
    for word in segment.words or []:
        words.append({"start": word.start, "end": word.end, "word": word.word, "probability": word.probability})
        if word.probability is not None:
            word_probabilities.append(float(word.probability))
    rows.append({"start": segment.start, "end": segment.end, "text": segment.text, "words": words})

transcript = " ".join(row["text"] for row in rows)
normalized = normalize(transcript)
normalized_wer = wer(APPROVED_SCRIPT, transcript)

# Exact clinically material concepts only. The sole equivalences are CBC's
# Latin/Arabic spelling and haemoglobin's two standard Arabic transliterations.
concepts = {
    "anaemia": ["فقر الدم"],
    "cbc": ["سي بي سي", "cbc"],
    "haemoglobin": ["الهيموغلوبين", "الهيموجلوبين"],
    "iron_deficiency": ["نقص الحديد"],
    "bleeding": ["بنزف", "نزف"],
    "vitamins": ["نقص فيتامينات", "نقص الفيتامينات"],
    "inflammation": ["التهاب"],
    "chronic_disease": ["مرض مزمن"],
    "inherited_disorder": ["اضطراب وراثي"],
    "do_not_self_start_iron": ["لا تبدا مكمل الحديد"],
    "medical_evaluation": ["تقييما طبيا", "تقييم طبي"],
}
concept_results = {
    key: any(normalize(variant) in normalized for variant in variants)
    for key, variants in concepts.items()
}
missing = [key for key, passed in concept_results.items() if not passed]
mean_probability = sum(word_probabilities) / len(word_probabilities) if word_probabilities else 0.0
low_probability_fraction = (
    sum(value < 0.5 for value in word_probabilities) / len(word_probabilities)
    if word_probabilities else 1.0
)
passed = normalized_wer <= 0.12 and not missing and mean_probability >= 0.75 and low_probability_fraction <= 0.10

result = {
    "asset": "BANK-202703-ANEMIA",
    "registry_row": 52,
    "fixed_planned_date_unchanged": "2027-03-06",
    "scope": "independent larger-model ASR re-QA of exact existing final MP4 only",
    "final_file": final.name,
    "final_sha256": sha(final),
    "final_bytes": final.stat().st_size,
    "full_decode": True,
    "decoded_pcm_sha256": sha(decoded),
    "recognizer": model_repo,
    "recognizer_revision": model_revision,
    "language": info.language,
    "language_probability": info.language_probability,
    "transcript": transcript,
    "segments": rows,
    "normalized_wer": normalized_wer,
    "wer_threshold": 0.12,
    "critical_concept_results": concept_results,
    "missing_critical_concepts": missing,
    "mean_word_probability": mean_probability,
    "low_probability_fraction": low_probability_fraction,
    "status": "LARGE_V3_ALL_CLINICAL_PASS" if passed else "HOLD_LARGE_V3_ALL_CLINICAL",
    "source_final_qa_artifact_id": 17460262992,
    "source_final_render_run_id": 50854019551,
    "mp4_mutated": False,
    "rerendered": False,
    "publication_attempted": False,
    "youtube_upload_attempted": False,
    "release_authorized": False,
}
(EVIDENCE / "independent-final-asr-qa.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(json.dumps({
    "status": result["status"], "final_sha256": result["final_sha256"],
    "normalized_wer": normalized_wer, "missing_critical_concepts": missing,
    "mean_word_probability": mean_probability,
    "low_probability_fraction": low_probability_fraction,
}, ensure_ascii=False))
if not passed:
    raise SystemExit(2)
