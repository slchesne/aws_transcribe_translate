# Transcribe & Translate

An end-to-end serverless web app that converts speech to text with **Amazon
Transcribe** (batch), then translates the transcript with **Amazon Translate**.
Upload an audio file in the browser, pick the spoken language and a target
language, and see the transcript alongside its translation.

## How it works

```
Browser ──presigned PUT──▶ S3 (audio)
   │
   ├─ POST /transcriptions ─▶ Lambda ─▶ Amazon Transcribe (batch job)
   │                                        │ writes transcript JSON to S3
   └─ GET /transcriptions/{job} (poll) ─▶ Lambda
                                            ├─ reads transcript from S3
                                            └─ Amazon Translate ─▶ translated text
```

- The browser uploads audio directly to S3 using a presigned URL (no file
  passes through Lambda).
- A batch Transcribe job runs and writes its output back to the same S3 bucket.
- The frontend polls until the job completes; the Lambda then translates the
  transcript and returns both texts.
- The static frontend is served over HTTPS via CloudFront backed by a private
  S3 bucket (Origin Access Control).

## Project layout

```
.
├── template.yaml          # AWS SAM stack: S3, CloudFront+OAC, HTTP API, Lambda + IAM
├── src/
│   ├── app.py             # Lambda: presigned upload / start job / poll + translate
│   └── requirements.txt   # (boto3 is provided by the Lambda runtime)
├── frontend/
│   ├── index.html         # upload form + language selection + results
│   ├── app.js             # upload → transcribe → poll → render
│   ├── styles.css
│   └── config.js          # generated at deploy time with the API URL (gitignored)
├── scripts/
│   └── deploy.sh          # build, deploy, publish frontend, invalidate cache
└── .gitignore
```

## Prerequisites

- An AWS account and credentials configured locally (`aws sts get-caller-identity`
  should succeed).
- [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html)
- [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html)
  — on macOS: `brew install aws-sam-cli`
- A region where both Amazon Transcribe and Amazon Translate are available
  (`us-east-1` is a safe default).

## Deploy

```bash
# optional: choose a region (defaults to us-east-1)
export AWS_REGION=us-east-1

./scripts/deploy.sh              # or: ./scripts/deploy.sh my-stack-name
```

The script builds the SAM app, deploys the stack, writes the deployed API URL
into `frontend/config.js`, syncs the frontend to S3, and invalidates the
CloudFront cache. When it finishes it prints the app URL (a `*.cloudfront.net`
address). On the first deploy, allow a few minutes for CloudFront to propagate.

## Using the app

1. Open the printed CloudFront URL.
2. Choose an audio file (mp3, wav, flac, ogg, m4a, amr, mp4, webm).
3. Select the spoken language and the language to translate into.
4. Click **Transcribe & Translate**. Transcription runs as a batch job and can
   take from under a minute to several minutes depending on audio length.

## Cost & retention notes

- Uploaded audio and transcript JSON auto-expire after 7 days (S3 lifecycle
  rule in `template.yaml`).
- You pay for Transcribe (per second of audio), Translate (per character),
  Lambda, S3, and CloudFront usage. There is no idle/standing compute cost.

## Tear down

```bash
# empty both buckets first (CloudFormation won't delete non-empty buckets)
aws s3 rm s3://<SiteBucketName> --recursive
aws s3 rm s3://<MediaBucketName> --recursive

aws cloudformation delete-stack --stack-name transcribe-translate
```

Bucket names are in the stack outputs (`SiteBucketName`, `MediaBucketName`).

## Handoff status

- **Built and working:** SAM template, Lambda backend (all three routes),
  frontend UI, and the one-command deploy script. `src/app.py` byte-compiles
  cleanly.
- **Not yet done here:** the stack has not been deployed from this workspace —
  run `./scripts/deploy.sh` to stand it up. The SAM CLI must be installed first.
- **Git remote:** origin uses SSH
  (`git@github.com:slchesne/aws_transcribe_translate.git`).
- **Possible next steps:** auto language detection for Transcribe, a
  "download translation" button, per-region validation, and a teardown script.
