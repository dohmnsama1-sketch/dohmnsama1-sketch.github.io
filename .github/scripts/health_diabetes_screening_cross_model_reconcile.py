from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import unicodedata

ROOT = Path.cwd()
INPUT = ROOT / "input" / "health-diabetes-screening-wav2vec2-asr.json"
OUT = ROOT / "evidence"
OUT.mkdir(exist_ok=True)

INPUT_JSON_SHA256 = "9ba2c5256b3a77bcbd2cf3ad758ff29e348331ea81ee2ccf36b990ad07ee401a"
AUDIO_SHA256 = "af8cf770208724f686542cf27d4f3649db98723816e098d1f8c7681a35bf7d2a"
PRIMARY_TRANSCRIPT = "وقد يوجد السكري من النوع الثاني أو مرحلة ما قبل السكري من دون أعراض واضحة. لذلك شعورك بأنك بخير لا يستبعدهما. للبالغين الذين لا توجد لديهم أسباب أخرى للفحص توصي معاير الجمعية الأمريكية لسكري لعام 2026 ببدء الفحص من عمر 35 عاما. وقد يبدأ أبكر مع زيادة الوزن أو السمنة ووجود عوامل خطر أخرى. قد يشمل الفحص سكر الصيام وتحليل السكر التراكمي أو اختبار تحمل سكر الغلكوز. قراءة منزلية واحدة لا تثبت التشخيص. اسأل مختصك الصحي إن كان الفحص مناسبا لك."
PRIMARY_WER = 0.14285714285714285

def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def norm(value: str) -> str:
    value = unicodedata.normalize("NFD", value)
    value = "".join(ch for ch in value if unicodedata.category(ch) != "Mn")
    value = unicodedata.normalize("NFKC", value)
    value = (value.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
                  .replace("ؤ", "و").replace("ئ", "ي").replace("ى", "ي"))
    value = re.sub(r"[^\u0600-\u06FF0-9 ]+", " ", value)
    return " ".join(value.split())

def token_prefix(text: str, prefix: str) -> bool:
    return any(token.startswith(prefix) for token in text.split())

def concepts(transcript: str) -> dict[str, bool]:
    text = norm(transcript)
    tokens = set(text.split())
    return {
        "type2_or_prediabetes_without_symptoms": all(
            token in tokens for token in ["النوع", "الثاني", "مرحلة", "قبل", "اعراض"]
        ) and ("سكري" in tokens or "السكري" in tokens),
        "screening_from_age_35": (
            "عمر" in tokens
            and ("35" in tokens or ("خمسة" in tokens and "ثلاثين" in tokens))
            and token_prefix(text, "الفحص")
        ),
        "fasting_glucose": "الصيام" in tokens and ("سكر" in tokens or "السكر" in tokens),
        "hba1c": ("سكر" in tokens or "السكر" in tokens) and token_prefix(text, "التراكم"),
        "glucose_tolerance_test": (
            ("اختبار" in tokens or "فحص" in tokens)
            and token_prefix(text, "تحمل")
            and any(token_prefix(text, prefix) for prefix in ["الغلوكوز", "الغلكوز", "الجلوكوز"])
        ),
        "single_home_reading_not_diagnostic": all(
            token in tokens for token in ["قراءة", "منزلية", "واحدة", "لا", "التشخيص"]
        ),
    }

if not INPUT.is_file() or sha256(INPUT) != INPUT_JSON_SHA256:
    raise RuntimeError("Exact independent-ASR evidence JSON is missing or changed")

secondary = json.loads(INPUT.read_text(encoding="utf-8"))
if secondary.get("input_sha256") != AUDIO_SHA256:
    raise RuntimeError("Independent ASR evidence refers to different audio bytes")
if secondary.get("model_repo") != "jonatasgrosman/wav2vec2-large-xlsr-53-arabic":
    raise RuntimeError("Unexpected independent ASR model")
if secondary.get("wer", 1.0) > 0.25 or PRIMARY_WER > 0.25:
    raise RuntimeError("One or both ASR transcripts exceed the fixed WER ceiling")

primary_results = concepts(PRIMARY_TRANSCRIPT)
secondary_results = concepts(secondary["transcript"])
combined = {key: primary_results[key] and secondary_results[key] for key in primary_results}
passed = all(combined.values())

manifest = {
    "content_id": "BANK-202611-DIABETES-DAY",
    "status": "CROSS_MODEL_ASR_PASS" if passed else "HOLD",
    "audio_sha256": AUDIO_SHA256,
    "audio_artifact_id": 16598324826,
    "silma_run_id": 48931358198,
    "primary_asr": {
        "engine": "faster-whisper",
        "wer": PRIMARY_WER,
        "transcript": PRIMARY_TRANSCRIPT,
        "concept_results": primary_results,
    },
    "independent_asr": {
        "engine": "Wav2Vec2 XLSR-53 CTC",
        "model_repo": secondary["model_repo"],
        "model_revision": secondary["model_revision"],
        "model_license": secondary["model_license"],
        "run_id": 48958614444,
        "artifact_id": 16609912714,
        "evidence_json_sha256": INPUT_JSON_SHA256,
        "wer": secondary["wer"],
        "transcript": secondary["transcript"],
        "concept_results": secondary_results,
    },
    "required_in_both_transcripts": combined,
    "clinically_material_cross_model_pass": passed,
    "evaluation_note": "Deterministic Arabic diacritic removal and concept-token matching; no audio regeneration and no inference retry.",
    "human_listening": False,
    "release_authorized": False,
    "publication_attempted": False,
}
(OUT / "health-diabetes-screening-cross-model-asr.json").write_text(
    json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(json.dumps(manifest, ensure_ascii=False))
