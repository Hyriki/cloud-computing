# app – stage-one prototype (image pipeline)

> The graded mini-project is now **CourseVault** ([Hyriki/course-vault](https://github.com/Hyriki/course-vault)).
> This pipeline is the prototype it grew from and is still used for the seminar demo.

An image uploaded to S3 is processed by **two interchangeable backends**, ECS Fargate and AWS Lambda,
that share the same Python core. This lets the team compare the two compute models on identical work
(start-up latency, throughput, cost, failure handling).

```
               ┌── prefix fargate/ ──► SQS fargate-jobs (DLQ fargate-dlq) ──► ECS Fargate task ──┐
S3 input ──────┤                                                                                  ├──► S3 output
 (private)     └── prefix lambda/  ──► SQS lambda-jobs  (DLQ lambda-dlq)  ──► Lambda function ───┘   results/<job>.json
                                                                                    both ──► CloudWatch Logs
```

Each job: validate the image (real JPEG/PNG, ≤ 10 MB, ≤ 25 MP) → make a 256 px thumbnail and a ≤ 1600 px resized copy →
write both to the output bucket → write a JSON **manifest** (the "commit") → delete the SQS message.
Bad input is rejected with a reason, re-uploads of the same key are detected as duplicates, and repeated failures land in a DLQ.

## Layout

| Path | What it is |
| --- | --- |
| `workers/common/processor.py` | Shared core: validation, resizing, manifest commit |
| `workers/fargate/` | Long-polling SQS worker + Dockerfile for ECS Fargate |
| `workers/lambda/` | SQS-triggered handler + Dockerfile for Lambda (container image) |
| `workers/tests/` | Local tests with `moto`, no AWS needed |
| `workers/build-and-push.sh` | Build both images on a Mac and push to ECR (method in use) |
| `workers/buildspec.yml` | Same build in AWS CodeBuild (for when the CodeBuild quota is granted) |
| `demo/seminar_demo.py` | Demo driver: burst uploads, Fargate vs Lambda race, poison test, live report |
| `demo/RUNBOOK.md` | Minute-by-minute script for the live seminar demo |
| `docs/console-setup.md` | Full AWS console setup guide, step by step, with the reasons |
| `docs/workflow/` | LaTeX source of `WORKFLOW.pdf` |
| `WORKFLOW.pdf` | **Detailed team workflow**: develop → test → build → deploy → run experiments → demo → clean up |

## Quick start

```bash
cd app/workers
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt "moto[s3,sqs]==5.2.4" pytest
python -m pytest -q tests          # runs locally, no AWS account needed
```

Deploying to AWS: follow `docs/console-setup.md` (about 1.5–2 h the first time), then build the images with
`./build-and-push.sh v1` from `app/workers/`. Use a new tag (`v2`, `v3`, …) for every rebuild: the ECR repositories are immutable.

## Things to know

- Everything runs in the selected Region **ap-southeast-2 (Sydney)**.
- Upload keys follow `<backend>/<experiment-id>/<file>`, e.g. `fargate/pilot-01/img-0001.jpg`. Never overwrite a key: the key is the job identity.
- Cost: the Fargate service is the only thing that costs real money while idle. Scale it to 0 between sessions (see `WORKFLOW.pdf`, step 7).
- Sudden `AccessDenied` on things that worked before: check spend status in AWS Settings → Billing.

## Status

Built: both backends, shared core, tests, Fargate autoscaling from 0–5 tasks on queue depth, seminar dashboard and demo driver.
Not yet built (proposal stages 4–5): visibility-timeout extension and ECS task protection, the benchmark CLI, Terraform.
