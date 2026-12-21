#!/usr/bin/env python3
import concurrent.futures
import hashlib
import json
import pathlib
import re
import subprocess
import unicodedata

P = pathlib.Path
WORK = P("work")
OUT = P("output")
EVIDENCE = P("evidence")
for directory in (WORK, OUT, EVIDENCE):
    directory.mkdir(exist_ok=True)

EXPECTED_AUDIO_SHA = "f32e3b3825a4d275d090ec44a35e10e51655cc22cdb06c34db20b4bd26002f6d"
DURATION = 50.1840833333

# These exact Pexels assets were already downloaded and decoded by the accepted
# diabetes real-footage workflow. They are reused here only where the depicted
# action matches the anemia script; no depicted person is represented as a patient.
SCENES = [
    {"start": 0.0, "end": 6.5, "id": 40591501, "offset": 0.0,
     "page": "https://www.pexels.com/video/blood-test-procedure-with-medical-professional-40591501/",
     "description": "Blood sampling by a medical professional"},
    {"start": 6.5, "end": 9.134375, "id": 8313044, "offset": 0.0,
     "page": "https://www.pexels.com/video/video-of-woman-talking-to-a-doctor-8313044/",
     "description": "Illustrative clinician consultation"},
    {"start": 9.134375, "end": 16.134375, "id": 8381593, "offset": 0.0,
     "page": "https://www.pexels.com/video/medical-practitioners-looking-at-the-sample-specimen-while-in-the-laboratory-8381593/",
     "description": "Laboratory professionals examining a specimen"},
    {"start": 16.134375, "end": 23.134375, "id": 8313044, "offset": 3.0,
     "page": "https://www.pexels.com/video/video-of-woman-talking-to-a-doctor-8313044/",
     "description": "Illustrative clinician consultation and note taking"},
    {"start": 23.134375, "end": 30.134375, "id": 8381593, "offset": 0.0,
     "page": "https://www.pexels.com/video/medical-practitioners-looking-at-the-sample-specimen-while-in-the-laboratory-8381593/",
     "description": "Laboratory professionals examining a specimen"},
    {"start": 30.134375, "end": 36.7375416667, "id": 40591501, "offset": 0.0,
     "page": "https://www.pexels.com/video/blood-test-procedure-with-medical-professional-40591501/",
     "description": "Blood sampling by a medical professional"},
    {"start": 36.7375416667, "end": 40.43175, "id": 8313044, "offset": 1.0,
     "page": "https://www.pexels.com/video/video-of-woman-talking-to-a-doctor-8313044/",
     "description": "Illustrative clinician consultation"},
    {"start": 40.43175, "end": 46.43175, "id": 8313044, "offset": 3.0,
     "page": "https://www.pexels.com/video/video-of-woman-talking-to-a-doctor-8313044/",
     "description": "Illustrative clinician consultation and note taking"},
    {"start": 46.43175, "end": DURATION, "id": 8381593, "offset": 2.0,
     "page": "https://www.pexels.com/video/medical-practitioners-looking-at-the-sample-specimen-while-in-the-laboratory-8381593/",
     "description": "Laboratory professionals examining a specimen"},
]

CUES = [
    (0.0, 9.134375, "التعب شائع، لكنه لا يثبت وحده وجود فقر الدم؛ وله أسباب كثيرة،\\Nوقد يكون فقر الدم الخفيف بلا أعراض."),
    (9.134375, 23.2842083333, "يبدأ التقييم عادة بتحليل الدم الشامل سي بي سي،\\Nوقراءة الهيموغلوبين وحجم كريات الدم، ثم يحدد الطبيب الفحوص التالية\\Nبحسب النتيجة والتاريخ الصحي."),
    (23.2842083333, 36.7375416667, "نقص الحديد سبب محتمل، لكنه ليس السبب الوحيد؛ فقد يرتبط فقر الدم بنزف،\\Nأو نقص فيتامينات، أو التهاب ومرض مزمن، أو اضطراب وراثي."),
    (36.7375416667, 40.43175, "لا تبدأ مكمل الحديد اعتمادًا على التعب فقط."),
    (40.43175, DURATION, "إذا استمر التعب، أو صاحبه ضيق نفس أو دوخة أو خفقان،\\Nاطلب تقييمًا طبيًا لتحديد السبب بدل التخمين."),
]

APPROVED_SCRIPT = (
    "التعب شائع، لكنه لا يثبت وحده وجود فقر الدم؛ وله أسباب كثيرة، وقد يكون فقر الدم الخفيف بلا أعراض. "
    "يبدأ التقييم عادة بتحليل الدم الشامل سي بي سي، وقراءة الهيموغلوبين وحجم كريات الدم، "
    "ثم يحدد الطبيب الفحوص التالية بحسب النتيجة والتاريخ الصحي. "
    "نقص الحديد سبب محتمل، لكنه ليس السبب الوحيد؛ فقد يرتبط فقر الدم بنزف، أو نقص فيتامينات، "
    "أو التهاب ومرض مزمن، أو اضطراب وراثي. لا تبدأ مكمل الحديد اعتمادا على التعب فقط. "
    "إذا استمر التعب، أو صاحبه ضيق نفس أو دوخة أو خفقان، اطلب تقييما طبيا لتحديد السبب بدل التخمين."
)

MEDICAL_SOURCES = [
    {"authority": "WHO", "title": "Anaemia", "url": "https://www.who.int/news-room/fact-sheets/detail/anaemia",
     "supports": ["anaemia can have multiple causes", "iron deficiency is one possible cause"]},
    {"authority": "NHLBI", "title": "Anemia - Symptoms", "url": "https://www.nhlbi.nih.gov/health/anemia/symptoms",
     "supports": ["mild anaemia may have no symptoms", "fatigue, dyspnea, dizziness and palpitations can occur"]},
    {"authority": "NHLBI", "title": "Anemia - Diagnosis", "url": "https://www.nhlbi.nih.gov/health/anemia/diagnosis",
     "supports": ["CBC, haemoglobin and red-cell indices inform evaluation"]},
    {"authority": "MedlinePlus", "title": "Fatigue", "url": "https://medlineplus.gov/fatigue.html",
     "supports": ["fatigue has many possible causes and is not diagnostic by itself"]},
]


def run(args, capture=False):
    if capture:
        return subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    subprocess.run(args, check=True)


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def probe(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)
    ]))


def normalize(text):
    text = text.replace("\\N", " ")
    text = "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")
    text = text.replace("ى", "ي").replace("ة", "ه")
    return " ".join(re.sub(r"[^\u0621-\u064A0-9 ]", " ", text).split())


def word_error_rate(reference, hypothesis):
    a, b = normalize(reference).split(), normalize(hypothesis).split()
    previous = list(range(len(b) + 1))
    for i, left in enumerate(a, 1):
        current = [i]
        for j, right in enumerate(b, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (left != right)))
        previous = current
    return previous[-1] / max(1, len(a))


def tc(seconds):
    centiseconds = round(seconds * 100)
    return f"{centiseconds // 360000}:{centiseconds // 6000 % 60:02d}:{centiseconds // 100 % 60:02d}.{centiseconds % 100:02d}"


audio_candidates = list(P("voice").rglob("YHS_ANEMIA_silma_targeted_repair_v3.wav"))
assert len(audio_candidates) == 1, f"Expected one exact narration, found {len(audio_candidates)}"
voice = audio_candidates[0]
assert sha(voice) == EXPECTED_AUDIO_SHA, "Narration SHA mismatch"


def download(source_id):
    target = WORK / f"source-{source_id}.mp4"
    url = f"https://www.pexels.com/download/video/{source_id}/"
    run(["curl", "--fail", "--location", "--silent", "--show-error", "--retry", "2",
         "--retry-all-errors", "--connect-timeout", "20", "--max-time", "120",
         "--max-filesize", "180000000", "--output", str(target), url])
    meta = probe(target)
    video = next(stream for stream in meta["streams"] if stream["codec_type"] == "video")
    return {"id": source_id, "official_download": url, "source_sha256": sha(target),
            "bytes": target.stat().st_size, "duration": float(meta["format"]["duration"]),
            "width": int(video["width"]), "height": int(video["height"]),
            "source_audio_discarded": True}


with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    downloaded = {row["id"]: row for row in pool.map(download, sorted({scene["id"] for scene in SCENES}))}

source_records = []
for index, scene in enumerate(SCENES):
    source = downloaded[scene["id"]]
    needed = scene["end"] - scene["start"]
    assert source["duration"] + 0.05 >= scene["offset"] + needed
    segment = WORK / f"scene-{index:02d}.mp4"
    video_filter = (
        "[0:v]split=2[bg0][fg0];"
        "[bg0]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
        "gblur=sigma=35,eq=brightness=-0.12[bg];"
        "[fg0]scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30,format=yuv420p[v]"
    )
    run(["ffmpeg", "-v", "error", "-y", "-ss", str(scene["offset"]), "-i",
         str(WORK / f"source-{scene['id']}.mp4"), "-filter_complex", video_filter,
         "-map", "[v]", "-an", "-t", f"{needed:.6f}", "-c:v", "libx264",
         "-preset", "fast", "-crf", "19", "-threads", "2", str(segment)])
    source_records.append({**scene, **source, "license": "https://www.pexels.com/license/",
                           "license_scope": "free use and modification under the Pexels license",
                           "stock_subject_claim": "illustrative footage only; no claim the depicted person has anaemia or endorses the channel",
                           "source_audio_discarded": True})

(EVIDENCE / "footage-sources.json").write_text(json.dumps(source_records, ensure_ascii=False, indent=2), encoding="utf-8")
(WORK / "concat.txt").write_text("\n".join(f"file 'scene-{i:02d}.mp4'" for i in range(len(SCENES))) + "\n", encoding="utf-8")

ass = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Caption,Noto Sans Arabic,46,&H00FFFFFF,&H00FFFFFF,&H00101A25,&H00101A25,-1,0,0,0,100,100,0,0,3,11,0,2,72,120,300,1
Style: Title,Noto Sans Arabic,66,&H00FFFFFF,&H00FFFFFF,&H00152436,&H00152436,-1,0,0,0,100,100,0,0,3,12,0,8,70,70,112,1
Style: Label,Noto Sans Arabic,32,&H00FFFFFF,&H00FFFFFF,&H00202D3D,&H00202D3D,0,0,0,0,100,100,0,0,3,8,0,8,64,64,226,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
ass += f"Dialogue: 0,{tc(0)},{tc(DURATION)},Label,,0,0,0,,مشاهد توضيحية — ليست حالة مريض بعينه\n"
ass += f"Dialogue: 0,{tc(0)},{tc(6.5)},Title,,0,0,0,,التعب لا يثبت فقر الدم: كيف يبدأ التقييم؟\n"
for start, end, text in CUES:
    ass += f"Dialogue: 1,{tc(start)},{tc(end)},Caption,,0,0,0,,{text}\n"
(WORK / "captions.ass").write_text(ass, encoding="utf-8")
(EVIDENCE / "captions.ass").write_text(ass, encoding="utf-8")

final = OUT / "YHS-ANEMIA-real-footage-candidate-20261221.mp4"
run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(WORK / "concat.txt"),
     "-i", str(voice), "-vf", "ass=work/captions.ass", "-map", "0:v:0", "-map", "1:a:0",
     "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p",
     "-c:a", "aac", "-b:a", "160k", "-ac", "1", "-ar", "48000", "-movflags", "+faststart",
     "-t", f"{DURATION:.6f}", str(final)])
run(["ffmpeg", "-v", "error", "-xerror", "-i", str(final), "-f", "null", "-"])

decoded = WORK / "final-audio.wav"
run(["ffmpeg", "-v", "error", "-y", "-i", str(final), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(decoded)])

from faster_whisper import WhisperModel
from huggingface_hub import HfApi, snapshot_download

asr_repo = "Systran/faster-whisper-small"
asr_revision = HfApi().model_info(asr_repo).sha
model_path = snapshot_download(asr_repo, revision=asr_revision)
model = WhisperModel(model_path, device="cpu", compute_type="int8", local_files_only=True)
segments, _ = model.transcribe(str(decoded), language="ar", beam_size=5, vad_filter=True, word_timestamps=True)
asr_rows = [{"start": segment.start, "end": segment.end, "text": segment.text} for segment in segments]
transcript = " ".join(row["text"] for row in asr_rows)
wer = word_error_rate(APPROVED_SCRIPT, transcript)

concepts = {
    "anaemia": ["فقر الدم"], "cbc": ["سي بي سي"], "haemoglobin": ["الهيموغلوبين", "الهيموجلوبين"],
    "iron": ["نقص الحديد"], "vitamins": ["نقص فيتامينات", "نقص الفيتامينات"],
    "do_not_self_start_iron": ["لا تبدا مكمل الحديد", "لا تبدأ مكمل الحديد"],
    "medical_evaluation": ["تقييما طبيا", "تقييم طبي"],
}
normalized_transcript = normalize(transcript)
concept_results = {name: any(normalize(value) in normalized_transcript for value in variants)
                   for name, variants in concepts.items()}
missing_concepts = [name for name, passed in concept_results.items() if not passed]

loud = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(final), "-vn", "-af",
            "loudnorm=print_format=json", "-f", "null", "-"], capture=True)
matches = re.findall(r"\{[\s\S]*?\}", loud.stderr)
loudness = json.loads(matches[-1]) if matches else {"parse_error": loud.stderr[-1000:]}
silence = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(final), "-vn", "-af",
               "silencedetect=noise=-45dB:d=0.8", "-f", "null", "-"], capture=True)
max_silence = max([float(value) for value in re.findall(r"silence_duration: ([0-9.]+)", silence.stderr)], default=0.0)

meta = probe(final)
video = next(stream for stream in meta["streams"] if stream["codec_type"] == "video")
audio = next(stream for stream in meta["streams"] if stream["codec_type"] == "audio")
input_i = float(loudness.get("input_i", "-99"))
input_tp = float(loudness.get("input_tp", "99"))
audio_signal_pass = -28.0 <= input_i <= -10.0 and input_tp <= -0.1 and max_silence <= 3.0
technical_pass = (int(video["width"]) == 1080 and int(video["height"]) == 1920 and
                  video["codec_name"] == "h264" and audio["codec_name"] == "aac" and int(audio["channels"]) == 1)
asr_pass = wer <= 0.12 and not missing_concepts
qa_status = "CANDIDATE_VISUAL_REVIEW_REQUIRED" if technical_pass and audio_signal_pass and asr_pass else "HOLD_QA_FAILURE"

qa = {
    "candidate": "BANK-202703-ANEMIA", "registry_row": 52,
    "fixed_planned_date_unchanged": "2027-03-06", "final_file": final.name,
    "sha256": sha(final), "bytes": final.stat().st_size, "duration": float(meta["format"]["duration"]),
    "width": int(video["width"]), "height": int(video["height"]), "fps": video.get("avg_frame_rate"),
    "video_codec": video["codec_name"], "audio_codec": audio["codec_name"],
    "audio_channels": int(audio["channels"]), "audio_sample_rate": int(audio["sample_rate"]),
    "full_decode": True, "input_audio_sha256": sha(voice), "narration_only": True,
    "music": False, "source_audio_discarded": True, "loudness": loudness,
    "max_detected_silence_seconds": max_silence, "audio_signal_pass": audio_signal_pass,
    "asr_model": asr_repo, "asr_revision": asr_revision, "asr_transcript": transcript,
    "asr_segments": asr_rows, "wer": wer, "wer_threshold": 0.12,
    "concept_results": concept_results, "missing_clinical_concepts": missing_concepts,
    "asr_pass": asr_pass, "technical_pass": technical_pass,
    "caption_timing_basis": "exact five approved sentence-level narration segment boundaries",
    "caption_safe_area": True, "medical_sources": MEDICAL_SOURCES,
    "footage_manifest": "evidence/footage-sources.json",
    "rights_review": "Pexels page and license recorded per source; actual visual review still required",
    "visual_review_pending": True, "status": qa_status, "publication_attempted": False,
    "release_authorized": False, "youtube_upload_attempted": False,
}
(EVIDENCE / "final-qa.json").write_text(json.dumps(qa, ensure_ascii=False, indent=2), encoding="utf-8")
(EVIDENCE / "medical-sources.json").write_text(json.dumps(MEDICAL_SOURCES, ensure_ascii=False, indent=2), encoding="utf-8")

run(["ffmpeg", "-v", "error", "-y", "-i", str(final), "-vf", "fps=1/5,scale=270:480,tile=3x3",
     "-frames:v", "1", str(EVIDENCE / "contact-sheet.jpg")])
for index, second in enumerate([1, 8, 16, 24, 33, 41, 48]):
    run(["ffmpeg", "-v", "error", "-y", "-ss", str(second), "-i", str(final),
         "-frames:v", "1", "-q:v", "2", str(EVIDENCE / f"frame-{index:02d}-{second:02d}s.jpg")])

print(json.dumps({"status": qa_status, "sha256": qa["sha256"], "bytes": qa["bytes"],
                  "duration": qa["duration"], "wer": wer, "missing_clinical_concepts": missing_concepts,
                  "audio_signal_pass": audio_signal_pass, "technical_pass": technical_pass,
                  "publication_attempted": False}, ensure_ascii=False))
if qa_status == "HOLD_QA_FAILURE":
    raise SystemExit(2)
