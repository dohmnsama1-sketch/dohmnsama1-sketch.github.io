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


ROOT = Path.cwd()
OUT = ROOT / "output"
EVIDENCE = ROOT / "evidence"
CACHE = ROOT / "model-cache"
WORK = ROOT / "work"
INPUTS = ROOT / "inputs"
for directory in (OUT, EVIDENCE, CACHE, WORK):
    directory.mkdir(exist_ok=True)

APPROVED = (
    "هل ستصوم رمضان وأنت تستخدم دواء للسكري؟ لا تغير جرعة الدواء أو توقيتها بنفسك. "
    "فالصيام قد يسبب هبوط السكر أو ارتفاعه أو الجفاف، ويختلف الخطر حسب نوع السكري والعلاج والمضاعفات. "
    "راجع فريقك الصحي قبل رمضان بستة إلى ثمانية أسابيع لتقييم قدرتك على الصيام، ووضع خطة شخصية للدواء وقياس السكر، ومعرفة متى يجب قطع الصيام. "
    "قياس السكر أثناء النهار لا يفسد الصيام بحسب وزارة الصحة السعودية. "
    "إذا شعرت بأعراض هبوط أو ارتفاع السكر أو مرض حاد، افحص السكر واتبع خطتك الطبية، ولا تواصل الصيام على حساب سلامتك."
)
EXPECTED_SCRIPT_SHA = "4ee08df2713510f72d0006a8c964e56d355c4f26ca4b77a14af53cfdfed493a0"
if hashlib.sha256(APPROVED.encode()).hexdigest() != EXPECTED_SCRIPT_SHA:
    raise RuntimeError("Approved script SHA drift")

SOURCE_ARTIFACT = 16473741420
SOURCE_WAV_SHA = "b4756c3d6fa9ebd45b8bf56d44aeddf9d318787c03f74267eee567824674a4a5"
SOURCE_ZIP_SHA = "aac0fc9c8d80830ccb179966d187752e9aeb111bdf255d5f2d748e6a283dd434"
source_dir = INPUTS / str(SOURCE_ARTIFACT)
source_manifest_path = source_dir / "evidence/silma-qa.json"
source_manifest = json.loads(source_manifest_path.read_text())
source_wav = source_dir / "output" / source_manifest["asset"]
if hashlib.sha256(source_wav.read_bytes()).hexdigest() != SOURCE_WAV_SHA:
    raise RuntimeError("Passing-segment source hash mismatch")
source_audio, source_rate = sf.read(source_wav, dtype="float32")
if source_audio.ndim == 2:
    source_audio = source_audio.mean(axis=1)
if source_rate != 24000 or len(source_manifest["caption_cues"]) != 7:
    raise RuntimeError("Unexpected passing-segment source structure")

marks = dict.fromkeys(map(ord, "ًٌٍَُِّْـ"), None)


def norm(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).translate(marks)
    value = value.replace("إ", "ا").replace("أ", "ا").replace("آ", "ا")
    value = value.replace("ى", "ي").replace("ة", "ه")
    return " ".join(re.sub(r"[^\u0600-\u06FF0-9 ]+", " ", value).split())


def wer(reference: str, observed: str) -> float:
    left, right = norm(reference).split(), norm(observed).split()
    previous = list(range(len(right) + 1))
    for i, word_left in enumerate(left, 1):
        current = [i]
        for j, word_right in enumerate(right, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (word_left != word_right)))
        previous = current
    return previous[-1] / max(1, len(left))


asr_repo = "Systran/faster-whisper-small"
asr_revision = model_info(asr_repo).sha
asr_dir = CACHE / "asr"
snapshot_download(asr_repo, revision=asr_revision, local_dir=asr_dir)
asr = WhisperModel(str(asr_dir), device="cpu", compute_type="int8")


def transcribe(path: Path, words: bool = False):
    segments, _ = asr.transcribe(str(path), language="ar", beam_size=5, vad_filter=True, word_timestamps=words)
    rows = list(segments)
    transcript = " ".join(row.text.strip() for row in rows).strip()
    tokens = [token for row in rows for token in (row.words or [])]
    return transcript, tokens


# Pin and patch the same audited SILMA implementation used by the known-good health pipeline.
SILMA_REV = os.environ["SILMA_MODEL_REV"]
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
snapshot_download("silma-ai/silma-tts", revision=SILMA_REV, allow_patterns=["model.pt", "vocab.txt", "config.yaml"], local_dir=silma_dir)
vocos_revision = model_info("charactr/vocos-mel-24khz").sha
snapshot_download("charactr/vocos-mel-24khz", revision=vocos_revision, allow_patterns=["config.yaml", "pytorch_model.bin"], local_dir=vocos_dir)

from silma_tts.api import SilmaTTS

reference_voice = ROOT / "silma-tts/src/silma_tts/infer/ref_audio_samples/silma-ref-voice-commercial.wav"
if not reference_voice.is_file():
    raise RuntimeError("Pinned commercial reference voice missing")
reference_text, _ = transcribe(reference_voice)
if not reference_text:
    raise RuntimeError("Reference voice transcription empty")

tts = SilmaTTS(
    ckpt_file=str(silma_dir / "model.pt"),
    vocab_file=str(silma_dir / "vocab.txt"),
    vocoder_local_path=str(vocos_dir),
    device="cpu",
    enable_normalizer=False,
    force_tashkeel=False,
)


def render_variant(label: str, parts: list[str], seed: int) -> dict:
    rendered = []
    for part_index, spoken in enumerate(parts):
        path = WORK / f"{label}-{seed}-{part_index}.wav"
        _, rate, _ = tts.infer(
            ref_file=str(reference_voice),
            ref_text=reference_text,
            gen_text=spoken,
            file_wave=str(path),
            seed=seed + part_index,
            speed=1.0,
            normalize_numbers=False,
            force_tashkeel=False,
        )
        audio, actual_rate = sf.read(path, dtype="float32")
        if audio.ndim == 2:
            audio = audio.mean(axis=1)
        if actual_rate != rate or actual_rate != source_rate or audio.size == 0 or not np.isfinite(audio).all():
            raise RuntimeError(f"Invalid repair segment {label}/{seed}/{part_index}")
        rendered.append(audio)
        if part_index != len(parts) - 1:
            rendered.append(np.zeros(round(source_rate * 0.07), dtype=np.float32))
    combined = np.concatenate(rendered)
    path = WORK / f"{label}-{seed}-candidate.wav"
    sf.write(path, combined, source_rate, subtype="PCM_16")
    transcript, _ = transcribe(path)
    return {"path": path, "audio": combined, "transcript": transcript}


def select_repair(label: str, reference: str, critical: str, variants: list[list[str]], seed_base: int) -> dict:
    candidates = []
    for offset, parts in enumerate(variants):
        item = render_variant(label, parts, seed_base + offset * 17)
        item["wer"] = wer(reference, item["transcript"])
        item["critical_pass"] = norm(critical) in norm(item["transcript"])
        item["spoken_parts"] = parts
        candidates.append(item)
    passing = [item for item in candidates if item["critical_pass"]]
    # Short isolated imperatives can be under-transcribed by Whisper.  Preserve the
    # best bounded candidate and let the unchanged exact-final ASR/critical-phrase
    # gate decide after the phrase is restored to its full sentence context.
    chosen = min(passing or candidates, key=lambda item: item["wer"])
    return {
        "label": label,
        "reference": reference,
        "critical": critical,
        "selected_transcript": chosen["transcript"],
        "selected_wer": chosen["wer"],
        "selected_spoken_parts": chosen["spoken_parts"],
        "isolated_critical_pass": chosen["critical_pass"],
        "selected_audio": chosen["audio"],
        "all_candidates": [
            {"transcript": item["transcript"], "wer": item["wer"], "critical_pass": item["critical_pass"], "spoken_parts": item["spoken_parts"]}
            for item in candidates
        ],
    }


stop_repair = select_repair(
    "stop-fast",
    "ومعرفة متى يجب قطع الصيام.",
    "متى يجب قطع الصيام",
    [
        ["وَمَعْرِفَةُ مَتَى يَجِبُ قَطْعُ الصِّيَامِ."],
        ["ومعرفة، متى يجب قطع الصيام."],
        ["ومعرفة.", "متى يجب قطع الصيام."],
        ["وَمَعْرِفَةُ.", "مَتَى يَجِبُ قَطْعُ الصِّيَامِ."],
    ],
    202612111,
)
imperative_repair = select_repair(
    "check-follow",
    "افحص السكر واتبع خطتك الطبية.",
    "افحص السكر واتبع خطتك الطبية",
    [
        ["اِفْحَصِ السُّكَّرَ وَاتَّبِعْ خُطَّتَكَ الطِّبِّيَّةَ."],
        ["افحص السكر، واتبع خطتك الطبية."],
        ["افحص السكر.", "واتبع خطتك الطبية."],
        ["اِفْحَصِ السُّكَّرَ.", "وَاتَّبِعْ خُطَّتَكَ الطِّبِّيَّةَ."],
    ],
    202612211,
)


def cue_audio(index: int) -> np.ndarray:
    cue = source_manifest["caption_cues"][index]
    start = round(float(cue["start"]) * source_rate)
    end = round(float(cue["end"]) * source_rate)
    return source_audio[start:end].copy()


def prefix_before(index: int, marker: str) -> tuple[np.ndarray, dict]:
    cue = source_manifest["caption_cues"][index]
    audio = cue_audio(index)
    path = WORK / f"source-cue-{index}.wav"
    sf.write(path, audio, source_rate, subtype="PCM_16")
    transcript, tokens = transcribe(path, words=True)
    marker_norm = norm(marker)
    starts = []
    for token in tokens:
        token_norm = norm(token.word)
        if token_norm and (token_norm.startswith(marker_norm) or marker_norm.startswith(token_norm)):
            starts.append(float(token.start))
    if not starts:
        raise RuntimeError(f"Could not locate repair boundary {marker} in source cue {index}: {transcript}")
    cut_seconds = starts[0]
    cut_samples = max(1, min(len(audio), round(cut_seconds * source_rate)))
    return audio[:cut_samples], {"cue_index": index, "marker": marker, "source_transcript": transcript, "cut_seconds": cut_seconds}


review_prefix, review_boundary = prefix_before(3, "ومعرفة")
symptom_prefix, symptom_boundary = prefix_before(5, "افحص")

top_level = [
    (cue_audio(0), source_manifest["caption_cues"][0]["text"]),
    (cue_audio(1), source_manifest["caption_cues"][1]["text"]),
    (cue_audio(2), source_manifest["caption_cues"][2]["text"]),
    (np.concatenate([review_prefix, np.zeros(round(source_rate * 0.08), dtype=np.float32), stop_repair["selected_audio"]]), source_manifest["caption_cues"][3]["text"]),
    (cue_audio(4), source_manifest["caption_cues"][4]["text"]),
    (np.concatenate([symptom_prefix, np.zeros(round(source_rate * 0.08), dtype=np.float32), imperative_repair["selected_audio"]]), source_manifest["caption_cues"][5]["text"]),
    (cue_audio(6), source_manifest["caption_cues"][6]["text"]),
]

parts = []
caption_cues = []
cursor = 0.0
for index, (audio, caption) in enumerate(top_level):
    start = cursor
    end = start + len(audio) / source_rate
    caption_cues.append({"start": start, "end": end, "text": caption})
    parts.append(audio)
    cursor = end
    if index != len(top_level) - 1:
        pause = np.zeros(round(source_rate * 0.18), dtype=np.float32)
        parts.append(pause)
        cursor += len(pause) / source_rate

combined = np.concatenate(parts)
peak = float(np.max(np.abs(combined)))
if peak > 0.98:
    combined *= 0.98 / peak
output = OUT / "YHS-RAMADAN-DIABETES-20261211-silma-v3-segment-repair.wav"
sf.write(output, combined, source_rate, subtype="PCM_16")
final_transcript, tokens = transcribe(output, words=True)
final_wer = wer(APPROVED, final_transcript)
critical_phrases = [
    "لا تغير جرعة الدواء",
    "قبل رمضان بستة إلى ثمانية أسابيع",
    "قياس السكر أثناء النهار",
    "لا يفسد الصيام",
    "متى يجب قطع الصيام",
    "افحص السكر واتبع خطتك الطبية",
    "لا تواصل الصيام على حساب سلامتك",
]
failed_critical = [phrase for phrase in critical_phrases if norm(phrase) not in norm(final_transcript)]
probabilities = [float(token.probability) for token in tokens if token.probability is not None]
duration = len(combined) / source_rate
rms = float(np.sqrt(np.mean(combined * combined)))
clipping = float(np.mean(np.abs(combined) >= 0.999))
silence = float(np.mean(np.abs(combined) < 0.003))
words_per_second = len(norm(final_transcript).split()) / max(0.001, duration)
mean_probability = float(sum(probabilities) / max(1, len(probabilities)))
low_confidence_fraction = float(sum(value < 0.65 for value in probabilities) / max(1, len(probabilities)))
signal_pass = 15 <= duration <= 60 and rms >= 0.01 and clipping <= 0.001 and silence <= 0.50 and 1.0 <= words_per_second <= 4.5
asr_pass = final_wer <= 0.12 and not failed_critical and mean_probability >= 0.78 and low_confidence_fraction <= 0.12
status = "AUDIO_QA_PASS" if signal_pass and asr_pass else "HOLD_AUDIO"

manifest = {
    "content_id": "BANK-202702-RAMADAN-DIABETES",
    "planned_date": "2027-02-06",
    "script_sha256": EXPECTED_SCRIPT_SHA,
    "status": status,
    "release_authorized": False,
    "publication_attempted": False,
    "asset": output.name,
    "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
    "duration_seconds": duration,
    "sample_rate": source_rate,
    "rms": rms,
    "clipping_fraction": clipping,
    "silence_fraction": silence,
    "words_per_second": words_per_second,
    "wer": final_wer,
    "mean_word_probability": mean_probability,
    "low_confidence_fraction": low_confidence_fraction,
    "critical_phrases": critical_phrases,
    "failed_critical_phrases": failed_critical,
    "reference_text": APPROVED,
    "transcript": final_transcript,
    "caption_cues": caption_cues,
    "signal_and_prosody_screen_pass": signal_pass,
    "automated_audio_acceptance_pass": asr_pass,
    "human_listening": False,
    "repair_strategy": "hash-verified passing-segment reuse plus bounded phrase-only SILMA candidate selection and independent exact-final ASR",
    "source_artifact_id": SOURCE_ARTIFACT,
    "source_artifact_zip_sha256": SOURCE_ZIP_SHA,
    "source_wav_sha256": SOURCE_WAV_SHA,
    "review_boundary": review_boundary,
    "symptom_boundary": symptom_boundary,
    "stop_repair": {key: value for key, value in stop_repair.items() if key != "selected_audio"},
    "imperative_repair": {key: value for key, value in imperative_repair.items() if key != "selected_audio"},
    "silma_code_commit": os.environ["SILMA_CODE_COMMIT"],
    "silma_model_revision": SILMA_REV,
    "vocos_revision": vocos_revision,
    "asr_revision": asr_revision,
}
manifest_json = json.dumps(manifest, ensure_ascii=False, indent=2)
(EVIDENCE / "silma-v3-segment-repair-qa.json").write_text(manifest_json)
(EVIDENCE / "silma-qa.json").write_text(manifest_json)
print(json.dumps(manifest, ensure_ascii=False))
if status != "AUDIO_QA_PASS":
    raise RuntimeError("Segment-repaired narration did not pass exact automated audio QA")
