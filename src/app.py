"""
Lambda backend for the Transcribe + Translate web app.

Routes (HTTP API, payload format 2.0):
  POST /uploads                 -> presigned S3 PUT URL for the browser
  POST /transcriptions          -> starts an Amazon Transcribe batch job
  GET  /transcriptions/{jobName}-> polls job status; on completion returns
                                   the transcript and its translation

boto3 is provided by the Lambda Python runtime, so there are no extra
dependencies to package.
"""

import json
import os
import re
import uuid

import boto3

s3 = boto3.client("s3")
transcribe = boto3.client("transcribe")
translate = boto3.client("translate")

MEDIA_BUCKET = os.environ["MEDIA_BUCKET"]

# Amazon Translate accepts up to 10,000 bytes of UTF-8 text per call.
# Leave headroom and chunk anything larger.
MAX_TRANSLATE_BYTES = 9000

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "*",
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
    "Content-Type": "application/json",
}


def _response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": CORS_HEADERS,
        "body": json.dumps(body),
    }


def handler(event, context):
    method = event["requestContext"]["http"]["method"]
    path = event["requestContext"]["http"]["path"]

    try:
        if method == "POST" and path == "/uploads":
            return create_upload(event)
        if method == "POST" and path == "/transcriptions":
            return start_transcription(event)
        if method == "GET" and path.startswith("/transcriptions/"):
            return get_transcription(event)
        return _response(404, {"error": f"No route for {method} {path}"})
    except Exception as exc:  # noqa: BLE001 - surface errors to the client
        print(f"ERROR handling {method} {path}: {exc}")
        return _response(500, {"error": str(exc)})


def _parse_body(event):
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        import base64

        raw = base64.b64decode(raw).decode("utf-8")
    return json.loads(raw)


def create_upload(event):
    """Return a presigned URL the browser uses to PUT the audio file to S3."""
    body = _parse_body(event)
    filename = body.get("filename", "audio")
    content_type = body.get("contentType", "application/octet-stream")

    # Namespace each upload so filenames never collide.
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", filename)
    key = f"uploads/{uuid.uuid4()}/{safe_name}"

    upload_url = s3.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": MEDIA_BUCKET,
            "Key": key,
            "ContentType": content_type,
        },
        ExpiresIn=3600,
    )
    return _response(200, {"uploadUrl": upload_url, "key": key})


def start_transcription(event):
    """Kick off a batch Amazon Transcribe job against the uploaded object."""
    body = _parse_body(event)
    key = body.get("key")
    if not key:
        return _response(400, {"error": "Missing 'key'"})

    source_language = body.get("sourceLanguage", "en-US")
    job_name = f"tt-{uuid.uuid4()}"
    output_key = f"transcripts/{job_name}.json"

    transcribe.start_transcription_job(
        TranscriptionJobName=job_name,
        LanguageCode=source_language,
        Media={"MediaFileUri": f"s3://{MEDIA_BUCKET}/{key}"},
        OutputBucketName=MEDIA_BUCKET,
        OutputKey=output_key,
    )
    return _response(200, {"jobName": job_name, "sourceLanguage": source_language})


def get_transcription(event):
    """Poll the job. When COMPLETED, translate and return both texts."""
    job_name = event["pathParameters"]["jobName"]
    query = event.get("queryStringParameters") or {}
    target_language = query.get("targetLanguage", "es")

    result = transcribe.get_transcription_job(TranscriptionJobName=job_name)
    job = result["TranscriptionJob"]
    status = job["TranscriptionJobStatus"]

    if status == "FAILED":
        return _response(
            200,
            {"status": "FAILED", "reason": job.get("FailureReason", "Unknown")},
        )

    if status != "COMPLETED":
        # IN_PROGRESS or QUEUED
        return _response(200, {"status": status})

    transcript_text = _read_transcript(f"transcripts/{job_name}.json")

    # Derive the Translate source code from the Transcribe language
    # (e.g. "en-US" -> "en"); fall back to auto-detection.
    source_code = job.get("LanguageCode", "").split("-")[0] or "auto"
    translated_text = _translate(transcript_text, source_code, target_language)

    return _response(
        200,
        {
            "status": "COMPLETED",
            "transcript": transcript_text,
            "translatedText": translated_text,
            "sourceLanguage": job.get("LanguageCode"),
            "targetLanguage": target_language,
        },
    )


def _read_transcript(key):
    obj = s3.get_object(Bucket=MEDIA_BUCKET, Key=key)
    data = json.loads(obj["Body"].read())
    return data["results"]["transcripts"][0]["transcript"]


def _translate(text, source_code, target_code):
    if not text.strip():
        return ""

    translated_parts = []
    for chunk in _chunk_text(text, MAX_TRANSLATE_BYTES):
        resp = translate.translate_text(
            Text=chunk,
            SourceLanguageCode=source_code,
            TargetLanguageCode=target_code,
        )
        translated_parts.append(resp["TranslatedText"])
    return " ".join(translated_parts)


def _chunk_text(text, max_bytes):
    """Split text into <= max_bytes UTF-8 chunks, preferring sentence breaks."""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    chunks = []
    current = ""

    for sentence in sentences:
        candidate = f"{current} {sentence}".strip()
        if current and len(candidate.encode("utf-8")) > max_bytes:
            chunks.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        chunks.append(current)

    # Hard-split any single chunk that is still too large.
    final_chunks = []
    for chunk in chunks:
        encoded = chunk.encode("utf-8")
        if len(encoded) <= max_bytes:
            final_chunks.append(chunk)
        else:
            for i in range(0, len(encoded), max_bytes):
                final_chunks.append(
                    encoded[i : i + max_bytes].decode("utf-8", "ignore")
                )
    return final_chunks
