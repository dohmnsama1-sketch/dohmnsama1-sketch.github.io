from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import unicodedata

import numpy as np
import onnxruntime as ort
import soundfile as sf
from faster_whisper import WhisperModel
from huggingface_hub import repo_info, snapshot_download

ROOT = Path.cwd()
OUT = ROOT / "output"
EVIDENCE = ROOT / "evidence"
CACHE = ROOT / "model-cache"
for directory in (OUT, EVIDENCE, CACHE):
    directory.mkdir(exist_ok=True)

MODEL_REPO = "oddadmix/tiny-voca-arabic-v2.1"
SPACE_REPO = "oddadmix/voca-arabic"
ASR_REPO = "Systran/faster-whisper-small"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_failure(stage: str, exc: Exception) -> None:
    (EVIDENCE / "tiny-voca-bootstrap-failure.json").write_text(
        json.dumps(
            {
                "content_id": "BANK-202612-CO-HEATER",
                "status": "HOLD",
                "stage": stage,
                "error_type": type(exc).__name__,
                "error": str(exc),
                "release_authorized": False,
                "publication_attempted": False,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


stage = "resolve-revisions"
try:
    model_rev = repo_info(MODEL_REPO, repo_type="model").sha
    space_rev = repo_info(SPACE_REPO, repo_type="space").sha
    asr_rev = repo_info(ASR_REPO, repo_type="model").sha

    stage = "download-pinned-assets"
    model_dir = Path(
        snapshot_download(
            MODEL_REPO,
            repo_type="model",
            revision=model_rev,
            allow_patterns=["onnx/*", "README.md", "LICENSE", "config.json"],
            local_dir=CACHE / "tiny-voca-model",
        )
    )
    space_dir = Path(
        snapshot_download(
            SPACE_REPO,
            repo_type="space",
            revision=space_rev,
            allow_patterns=["tiny_voca_ar/**", "catt_tashkeel/**", "LICENSE", "requirements.txt"],
            local_dir=CACHE / "tiny-voca-space",
        )
    )
    asr_dir = Path(
        snapshot_download(ASR_REPO, revision=asr_rev, local_dir=CACHE / "asr")
    )

    model_card = (model_dir / "README.md").read_text(encoding="utf-8")
    license_text = (model_dir / "LICENSE").read_text(encoding="utf-8")
    if "Apache License" not in license_text or "Apache-2.0" not in model_card:
        raise RuntimeError("Pinned model license evidence does not establish Apache-2.0")
    if "All voices are synthetic" not in model_card:
        raise RuntimeError("Pinned model card lacks required synthetic-voice disclosure")

    stage = "load-front-end"
    sys.path.insert(0, str(space_dir))
    from tiny_voca_ar.numbers import expand_numbers
    from tiny_voca_ar.text import phonemize

    stage = "load-onnx"
    model_path = model_dir / "onnx" / "model.onnx"
    model_json = model_dir / "onnx" / "model.json"
    session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])

    # Safety-critical commands are isolated and explicitly vowelled. Each sentence
    # is rendered separately so one difficult imperative cannot contaminate timing.
    segments = [
        ("أُولُ أُكْسِيدِ الْكَرْبُونِ غَازٌ لَا لَوْنَ لَهُ وَلَا رَائِحَةَ.", "أول أكسيد الكربون غاز لا لون له ولا رائحة"),
        ("قَدْ يَتَجَمَّعُ عِنْدَ احْتِرَاقِ الْغَازِ أَوِ الْفَحْمِ أَوِ الْحَطَبِ فِي مَكَانٍ مُغْلَقٍ.", "قد يتجمع عند احتراق الغاز أو الفحم أو الحطب في مكان مغلق"),
        ("الصُّدَاعُ وَالدُّوَارُ وَالْغَثَيَانُ وَالِارْتِبَاكُ قَدْ تَكُونُ عَلَامَاتِ تَسَمُّمٍ.", "الصداع والدوار والغثيان والارتباك قد تكون علامات تسمم"),
        ("إِذَا ظَهَرَتْ هَذِهِ الْأَعْرَاضُ،", "إذا ظهرت هذه الأعراض"),
        ("اُخْرُجْ فَوْرًا.", "أخرج فورا"),
        ("اِذْهَبْ إِلَى الْهَوَاءِ الطَّلْقِ.", "اذهب إلى الهواء الطلق"),
        ("اِتَّصِلْ بِخِدْمَاتِ الطَّوَارِئِ.", "اتصل بخدمات الطوارئ"),
        ("اُطْلُبِ الْمُسَاعَدَةَ الطِّبِّيَّةَ.", "اطلب المساعدة الطبية"),
        ("لِلْوِقَايَةِ، لَا تَسْتَخْدِمِ الْفَحْمَ أَوْ فُرْنَ الْغَازِ لِلتَّدْفِئَةِ.", "للوقاية لا تستخدم الفحم أو فرن الغاز للتدفئة"),
        ("اِهْتَمَّ بِالتَّهْوِيَةِ وَالصِّيَانَةِ.", "اهتم بالتهوية والصيانة"),
        ("ثَبِّتْ كَاشِفَ أُولِ أُكْسِيدِ الْكَرْبُونِ قُرْبَ غُرَفِ النَّوْمِ.", "ثبت كاشف أول أكسيد الكربون قرب غرف النوم"),
    ]
    critical_phrases = [
        "أخرج فورا",
        "اذهب إلى الهواء الطلق",
        "اتصل بخدمات الطوارئ",
        "اطلب المساعدة الطبية",
    ]

    stage = "render"
    one = lambda value: np.array([value], dtype=np.float32)
    rendered: list[np.ndarray] = []
    phoneme_lengths: list[int] = []
    for tts_text, _ in segments:
        phones = phonemize(expand_numbers(tts_text))
        phoneme_lengths.append(len(phones.ids))
        audio, _ = session.run(
            None,
            {
                "tokens": np.array([phones.ids], dtype=np.int64),
                "stress": np.array([phones.stress], dtype=np.int64),
                "voice": np.array([5], dtype=np.int64),
                "speed": one(1.0),
                "pitch_shift": one(0.0),
                "pitch_range": one(1.0),
            },
        )
        data = np.asarray(audio[0], dtype=np.float32).reshape(-1)
        if data.size == 0 or not np.isfinite(data).all():
            raise RuntimeError("ONNX produced an invalid segment")
        peak = float(np.max(np.abs(data)))
        if peak > 0:
            data = data * (0.90 / peak)
        rendered.append(data)

    sample_rate = 24000
    pause = np.zeros(int(sample_rate * 0.30), dtype=np.float32)
    merged: list[np.ndarray] = []
    for index, data in enumerate(rendered):
        merged.append(data)
        if index != len(rendered) - 1:
            merged.append(pause)
    mono = np.concatenate(merged)
    out = OUT / "YHS_CO_HEATER_tiny_voca_arabic_v2_1_am6_v1.wav"
    sf.write(out, mono, sample_rate, subtype="PCM_16")

    stage = "independent-asr"
    asr = WhisperModel(str(asr_dir), device="cpu", compute_type="int8")
    asr_segments, _ = asr.transcribe(
        str(out), language="ar", beam_size=5, vad_filter=True, word_timestamps=True
    )
    asr_segments = list(asr_segments)
    transcript = " ".join(item.text.strip() for item in asr_segments).strip()
    words = [word for item in asr_segments for word in (item.words or [])]
    probabilities = [float(word.probability) for word in words if word.probability is not None]

    marks = dict.fromkeys(map(ord, "ًٌٍَُِّْـ"), None)

    def norm(value: str) -> str:
        value = unicodedata.normalize("NFKC", value).translate(marks)
        value = (
            value.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
            .replace("ؤ", "و").replace("ئ", "ي").replace("ى", "ي")
        )
        value = re.sub(r"[^\u0600-\u06FF0-9 ]+", " ", value)
        return " ".join(value.split())

    reference_text = " ".join(reference for _, reference in segments)
    reference_words = norm(reference_text).split()
    observed_words = norm(transcript).split()
    previous = list(range(len(observed_words) + 1))
    for i, left in enumerate(reference_words, 1):
        current = [i]
        for j, right in enumerate(observed_words, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (left != right)))
        previous = current
    wer = previous[-1] / max(1, len(reference_words))

    data, file_sr = sf.read(out, dtype="float32")
    duration = len(data) / float(file_sr)
    rms = float(np.sqrt(np.mean(data * data)))
    clipping = float(np.mean(np.abs(data) >= 0.999))
    silence = float(np.mean(np.abs(data) < 0.003))
    words_per_second = len(observed_words) / max(duration, 0.001)
    mean_probability = float(sum(probabilities) / max(1, len(probabilities)))
    low_confidence = float(sum(value < 0.65 for value in probabilities) / max(1, len(probabilities)))
    normalized_transcript = norm(transcript)
    critical_results = {phrase: norm(phrase) in normalized_transcript for phrase in critical_phrases}
    critical_pass = all(critical_results.values())
    signal_pass = (
        6 <= duration <= 60
        and rms >= 0.01
        and clipping <= 0.001
        and silence <= 0.45
        and 1.0 <= words_per_second <= 4.5
    )
    asr_pass = wer <= 0.15 and critical_pass and mean_probability >= 0.80 and low_confidence <= 0.10
    status = "AUDIO_QA_PASS" if signal_pass and asr_pass else "HOLD"

    manifest = {
        "content_id": "BANK-202612-CO-HEATER",
        "status": status,
        "release_authorized": False,
        "publication_attempted": False,
        "probe_iteration": 1,
        "distinct_from_circuit_broken_voice": "am6",
        "test_strategy": "use independently different Tiny Voca sm3 story-male voice while retaining the exact source-checked script and automated gates",
        "engine": "tiny-voca-arabic-v2.1 ONNX",
        "model_repo": MODEL_REPO,
        "model_revision": model_rev,
        "front_end_space": SPACE_REPO,
        "front_end_revision": space_rev,
        "model_license": "Apache-2.0",
        "voice_index": 5,
        "voice_name": "sm3",
        "voice_style": "story",
        "voice_gender": "male",
        "synthetic_audio_disclosure_required": True,
        "workflow_compatibility_filename_legacy": True,
        "asr_repo": ASR_REPO,
        "asr_revision": asr_rev,
        "model_sha256": sha256(model_path),
        "model_json_sha256": sha256(model_json),
        "model_card_sha256": sha256(model_dir / "README.md"),
        "license_sha256": sha256(model_dir / "LICENSE"),
        "asset": out.name,
        "sha256": sha256(out),
        "bytes": out.stat().st_size,
        "sample_rate": file_sr,
        "channels": 1,
        "duration_seconds": duration,
        "rms": rms,
        "clipping_fraction": clipping,
        "silence_fraction": silence,
        "words_per_second": words_per_second,
        "wer": wer,
        "critical_phrase_results": critical_results,
        "critical_phrase_pass": critical_pass,
        "mean_word_probability": mean_probability,
        "low_confidence_fraction": low_confidence,
        "reference_text": reference_text,
        "transcript": transcript,
        "signal_and_prosody_screen_pass": signal_pass,
        "automated_audio_acceptance": bool(signal_pass and asr_pass),
        "human_listening": False,
        "segment_count": len(segments),
        "phoneme_lengths": phoneme_lengths,
        "join_silence_ms": 300,
        "medical_sources": [
            "https://www.cdc.gov/carbon-monoxide/about/index.html",
            "https://www.moh.gov.sa/healthawareness/educationalcontent/publichealth/pages/heating-inside-house.aspx",
            "https://www.998.gov.sa/Ar/Documents/%D9%A2%D9%A3%D9%A1%D9%A1%D9%A1%D9%A4%D9%A3%D9%A6.pdf",
        ],
    }
    (EVIDENCE / "tiny-voca-arabic-v2.1-sm3-qa.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (EVIDENCE / "MODEL_CARD.md").write_text(model_card, encoding="utf-8")
    (EVIDENCE / "LICENSE").write_text(license_text, encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False))
except Exception as exc:
    write_failure(stage, exc)
    raise
