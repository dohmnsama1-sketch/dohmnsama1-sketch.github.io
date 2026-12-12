#!/usr/bin/env python3
import concurrent.futures, hashlib, json, os, pathlib, re, subprocess, unicodedata

P = pathlib.Path
WORK = P("work")
OUT = P("output")
EVIDENCE = P("evidence")
for p in (WORK, OUT, EVIDENCE):
    p.mkdir(exist_ok=True)

EXPECTED_AUDIO_SHA = "af8cf770208724f686542cf27d4f3649db98723816e098d1f8c7681a35bf7d2a"
DURATION = 45.57575

SCENES = [
    {"start": 0.0, "end": 7.0, "id": 40591501, "offset": 0.0,
     "page": "https://www.pexels.com/video/blood-test-procedure-with-medical-professional-40591501/",
     "description": "Blood sampling by a medical professional"},
    {"start": 7.0, "end": 14.0, "id": 8313044, "offset": 0.0,
     "page": "https://www.pexels.com/video/video-of-woman-talking-to-a-doctor-8313044/",
     "description": "Illustrative clinician consultation"},
    {"start": 14.0, "end": 21.5, "id": 8381593, "offset": 0.0,
     "page": "https://www.pexels.com/video/medical-practitioners-looking-at-the-sample-specimen-while-in-the-laboratory-8381593/",
     "description": "Laboratory professionals examining a specimen"},
    {"start": 21.5, "end": 30.7365833333, "id": 7580009, "offset": 0.0,
     "page": "https://www.pexels.com/video/doctor-checking-the-sugar-level-of-a-female-7580009/",
     "description": "Clinician checking a glucose reading"},
    {"start": 30.7365833333, "end": 38.09775, "id": 7580017, "offset": 1.0,
     "page": "https://www.pexels.com/video/getting-sugar-tested-7580017/",
     "description": "Illustrative glucose testing demonstration"},
    {"start": 38.09775, "end": DURATION, "id": 8313044, "offset": 3.0,
     "page": "https://www.pexels.com/video/video-of-woman-talking-to-a-doctor-8313044/",
     "description": "Illustrative clinician consultation and note taking"},
]

CUES = [
    (0.0, 9.9715, "قد يوجد السكري من النوع الثاني أو مرحلة ما قبل السكري\\Nمن دون أعراض واضحة. لذلك شعورك بأنك بخير لا يستبعدهما."),
    (9.9715, 30.7365833333, "للبالغين الذين لا توجد لديهم أسباب أخرى للفحص،\\Nتوصي معايير الجمعية الأمريكية للسكري لعام ٢٠٢٦\\Nببدء الفحص من عمر ٣٥ عامًا. وقد يبدأ أبكر مع زيادة الوزن\\Nأو السمنة ووجود عوامل خطر أخرى."),
    (30.7365833333, 38.09775, "قد يشمل الفحص سكر الصيام، وتحليل السكر التراكمي،\\Nأو اختبار تحمل سكر الغلوكوز."),
    (38.09775, 45.57575, "قراءة منزلية واحدة لا تثبت التشخيص.\\Nاسأل مختصك الصحي إن كان الفحص مناسبًا لك."),
]

APPROVED_SCRIPT = (
    "قد يوجد السكري من النوع الثاني أو مرحلة ما قبل السكري من دون أعراض واضحة. "
    "لذلك شعورك بأنك بخير لا يستبعدهما. "
    "للبالغين الذين لا توجد لديهم أسباب أخرى للفحص، توصي معايير الجمعية الأمريكية للسكري "
    "لعام ألفين وستة وعشرين ببدء الفحص من عمر خمسة وثلاثين عاما. "
    "وقد يبدأ أبكر مع زيادة الوزن أو السمنة ووجود عوامل خطر أخرى. "
    "قد يشمل الفحص سكر الصيام، وتحليل السكر التراكمي، أو اختبار تحمل سكر الغلوكوز. "
    "قراءة منزلية واحدة لا تثبت التشخيص. اسأل مختصك الصحي إن كان الفحص مناسبا لك."
)

MEDICAL_SOURCES = [
    {
        "authority": "American Diabetes Association",
        "title": "Standards of Care in Diabetes—2026, Section 2",
        "url": "https://diabetesjournals.org/care/article/49/Supplement_1/S27/163959/2-Diagnosis-and-Classification-of-Diabetes",
        "supports": ["asymptomatic screening", "age 35", "earlier risk-based testing", "FPG/A1C/OGTT"],
    },
    {
        "authority": "NIDDK",
        "title": "Diabetes & Prediabetes Tests",
        "url": "https://www.niddk.nih.gov/health-information/diabetes/overview/tests-diagnosis",
        "supports": ["laboratory diagnosis", "home glucose meter cannot diagnose diabetes"],
    },
]


def run(args, capture=False):
    if capture:
        return subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    subprocess.run(args, check=True)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def probe(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)
    ]))


def normalize(text):
    text = text.replace("\\N", " ")
    text = "".join(
        c for c in unicodedata.normalize("NFD", text)
        if unicodedata.category(c) != "Mn"
    )
    text = text.replace("ى", "ي").replace("ة", "ه")
    return " ".join(re.sub(r"[^\u0621-\u064A0-9 ]", " ", text).split())


def word_error_rate(reference, hypothesis):
    a, b = normalize(reference).split(), normalize(hypothesis).split()
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1] / max(1, len(a))


def tc(seconds):
    cs = round(seconds * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


audio_candidates = list(P("voice").rglob("YHS_DIABETES_SCREENING_silma_sentence_v2.wav"))
assert len(audio_candidates) == 1, f"Expected one exact narration, found {len(audio_candidates)}"
voice = audio_candidates[0]
assert sha(voice) == EXPECTED_AUDIO_SHA, "Narration SHA mismatch"

unique_ids = sorted({s["id"] for s in SCENES})


def download(source_id):
    target = WORK / f"source-{source_id}.mp4"
    url = f"https://www.pexels.com/download/video/{source_id}/"
    run([
        "curl", "--fail", "--location", "--silent", "--show-error",
        "--retry", "2", "--retry-all-errors", "--connect-timeout", "20",
        "--max-time", "120", "--max-filesize", "180000000",
        "--output", str(target), url,
    ])
    meta = probe(target)
    stream = next(s for s in meta["streams"] if s["codec_type"] == "video")
    return {
        "id": source_id,
        "official_download": url,
        "source_sha256": sha(target),
        "bytes": target.stat().st_size,
        "duration": float(meta["format"]["duration"]),
        "width": int(stream["width"]),
        "height": int(stream["height"]),
        "source_audio_discarded": True,
    }


with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    downloaded = {rec["id"]: rec for rec in pool.map(download, unique_ids)}

source_records = []
for index, scene in enumerate(SCENES):
    source = downloaded[scene["id"]]
    needed = scene["end"] - scene["start"]
    assert source["duration"] + 0.05 >= scene["offset"] + needed, (
        f"Source {scene['id']} is too short for offset {scene['offset']} and duration {needed}"
    )
    segment = WORK / f"scene-{index:02d}.mp4"
    source_path = WORK / f"source-{scene['id']}.mp4"
    video_filter = (
        "[0:v]split=2[bg0][fg0];"
        "[bg0]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,gblur=sigma=35,eq=brightness=-0.12[bg];"
        "[fg0]scale=1080:1920:force_original_aspect_ratio=decrease:"
        "force_divisible_by=2[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30,format=yuv420p[v]"
    )
    run([
        "ffmpeg", "-v", "error", "-y", "-ss", str(scene["offset"]),
        "-i", str(source_path), "-filter_complex", video_filter, "-map", "[v]",
        "-an", "-t", f"{needed:.6f}", "-c:v", "libx264", "-preset", "fast",
        "-crf", "19", "-threads", "2", str(segment),
    ])
    source_records.append({
        **scene,
        **source,
        "license": "https://www.pexels.com/license/",
        "license_scope": "free use and modification; attribution not required under Pexels license",
        "stock_subject_claim": "illustrative footage only; no claim the depicted person has diabetes or endorses the channel",
        "source_audio_discarded": True,
    })

(EVIDENCE / "footage-sources.json").write_text(
    json.dumps(source_records, ensure_ascii=False, indent=2), encoding="utf-8"
)

concat = WORK / "concat.txt"
concat.write_text(
    "\n".join(f"file 'scene-{i:02d}.mp4'" for i in range(len(SCENES))) + "\n",
    encoding="utf-8",
)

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
ass += f"Dialogue: 0,{tc(0)},{tc(7.0)},Title,,0,0,0,,قد لا تشعر بالسكري: لماذا الفحص مهم؟\n"
for start, end, text in CUES:
    ass += f"Dialogue: 1,{tc(start)},{tc(end)},Caption,,0,0,0,,{text}\n"
(WORK / "captions.ass").write_text(ass, encoding="utf-8")
(EVIDENCE / "captions.ass").write_text(ass, encoding="utf-8")

final = OUT / "YHS-DIABETES-SCREENING-real-footage-candidate-20261212.mp4"
run([
    "ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0",
    "-i", str(concat), "-i", str(voice), "-vf", "ass=work/captions.ass",
    "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "fast",
    "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
    "-ac", "1", "-ar", "48000", "-movflags", "+faststart", "-t", f"{DURATION:.6f}",
    str(final),
])
run(["ffmpeg", "-v", "error", "-xerror", "-i", str(final), "-f", "null", "-"])

decoded = WORK / "final-audio.wav"
run([
    "ffmpeg", "-v", "error", "-y", "-i", str(final), "-vn", "-ac", "1",
    "-ar", "16000", "-c:a", "pcm_s16le", str(decoded),
])

from faster_whisper import WhisperModel
from huggingface_hub import HfApi, snapshot_download

asr_repo = "Systran/faster-whisper-small"
asr_revision = HfApi().model_info(asr_repo).sha
model_path = snapshot_download(asr_repo, revision=asr_revision)
model = WhisperModel(model_path, device="cpu", compute_type="int8", local_files_only=True)
segments, _ = model.transcribe(
    str(decoded), language="ar", beam_size=5, vad_filter=True, word_timestamps=True
)
asr_rows = [{"start": s.start, "end": s.end, "text": s.text} for s in segments]
transcript = " ".join(row["text"] for row in asr_rows)
wer = word_error_rate(APPROVED_SCRIPT, transcript)

concepts = {
    "type2": ["النوع الثاني"],
    "prediabetes": ["ما قبل السكري"],
    "age35": ["خمسه وثلاثين", "خمسة وثلاثين", "35 عاما", "35 عام", "35"],
    "fasting_glucose": ["سكر الصيام"],
    "a1c": ["السكر التراكمي"],
    "glucose_tolerance": ["تحمل سكر", "تحمل السكر", "تحمل جلوكوز", "تحمل الغلوكوز"],
    "home_reading_not_diagnosis": ["قراءه منزليه", "قراءة منزلية"],
    "diagnosis": ["التشخيص"],
}
normalized_transcript = normalize(transcript)
concept_results = {
    name: any(normalize(v) in normalized_transcript for v in variants)
    for name, variants in concepts.items()
}
missing_concepts = [name for name, passed in concept_results.items() if not passed]

loud = run([
    "ffmpeg", "-hide_banner", "-nostats", "-i", str(final), "-vn",
    "-af", "loudnorm=print_format=json", "-f", "null", "-"
], capture=True)
match = re.findall(r"\{[\s\S]*?\}", loud.stderr)
loudness = json.loads(match[-1]) if match else {"parse_error": loud.stderr[-1000:]}

silence = run([
    "ffmpeg", "-hide_banner", "-nostats", "-i", str(final), "-vn",
    "-af", "silencedetect=noise=-45dB:d=0.8", "-f", "null", "-"
], capture=True)
silence_durations = [float(x) for x in re.findall(r"silence_duration: ([0-9.]+)", silence.stderr)]
max_silence = max(silence_durations, default=0.0)

meta = probe(final)
vstream = next(s for s in meta["streams"] if s["codec_type"] == "video")
astream = next(s for s in meta["streams"] if s["codec_type"] == "audio")
input_i = float(loudness.get("input_i", "-99"))
input_tp = float(loudness.get("input_tp", "99"))
audio_signal_pass = -28.0 <= input_i <= -10.0 and input_tp <= -0.1 and max_silence <= 3.0
technical_pass = (
    int(vstream["width"]) == 1080
    and int(vstream["height"]) == 1920
    and vstream["codec_name"] == "h264"
    and astream["codec_name"] == "aac"
    and int(astream["channels"]) == 1
)
asr_pass = wer <= 0.18 and not missing_concepts

qa_status = "CANDIDATE_VISUAL_REVIEW_REQUIRED" if technical_pass and audio_signal_pass and asr_pass else "HOLD_QA_FAILURE"

qa = {
    "candidate": "BANK-202611-DIABETES-DAY",
    "registry_row": 45,
    "fixed_planned_date_unchanged": "2026-11-14",
    "final_file": final.name,
    "sha256": sha(final),
    "bytes": final.stat().st_size,
    "duration": float(meta["format"]["duration"]),
    "width": int(vstream["width"]),
    "height": int(vstream["height"]),
    "fps": vstream.get("avg_frame_rate"),
    "video_codec": vstream["codec_name"],
    "audio_codec": astream["codec_name"],
    "audio_channels": int(astream["channels"]),
    "audio_sample_rate": int(astream["sample_rate"]),
    "full_decode": True,
    "input_audio_sha256": sha(voice),
    "narration_only": True,
    "music": False,
    "source_audio_discarded": True,
    "loudness": loudness,
    "max_detected_silence_seconds": max_silence,
    "audio_signal_pass": audio_signal_pass,
    "asr_model": asr_repo,
    "asr_revision": asr_revision,
    "asr_transcript": transcript,
    "asr_segments": asr_rows,
    "wer": wer,
    "concept_results": concept_results,
    "missing_clinical_concepts": missing_concepts,
    "asr_pass": asr_pass,
    "technical_pass": technical_pass,
    "caption_timing_basis": "exact four approved sentence-level narration segment boundaries",
    "caption_safe_area": True,
    "medical_sources": MEDICAL_SOURCES,
    "footage_manifest": "evidence/footage-sources.json",
    "rights_review": "Pexels page and license recorded per source; actual visual review still required",
    "visual_review_pending": True,
    "status": qa_status,
    "publication_attempted": False,
    "release_authorized": False,
    "youtube_upload_attempted": False,
}
(EVIDENCE / "final-qa.json").write_text(
    json.dumps(qa, ensure_ascii=False, indent=2), encoding="utf-8"
)
(EVIDENCE / "medical-sources.json").write_text(
    json.dumps(MEDICAL_SOURCES, ensure_ascii=False, indent=2), encoding="utf-8"
)

run([
    "ffmpeg", "-v", "error", "-y", "-i", str(final),
    "-vf", "fps=1/5,scale=270:480,tile=3x3", "-frames:v", "1",
    str(EVIDENCE / "contact-sheet.jpg"),
])
for idx, second in enumerate([1, 8, 16, 24, 33, 41]):
    run([
        "ffmpeg", "-v", "error", "-y", "-ss", str(second), "-i", str(final),
        "-frames:v", "1", "-q:v", "2", str(EVIDENCE / f"frame-{idx:02d}-{second:02d}s.jpg"),
    ])

print(json.dumps({
    "status": qa_status,
    "sha256": qa["sha256"],
    "bytes": qa["bytes"],
    "duration": qa["duration"],
    "wer": wer,
    "missing_clinical_concepts": missing_concepts,
    "audio_signal_pass": audio_signal_pass,
    "technical_pass": technical_pass,
    "publication_attempted": False,
}, ensure_ascii=False))
if qa_status == "HOLD_QA_FAILURE":
    raise SystemExit(2)
