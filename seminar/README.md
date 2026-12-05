# seminar – AWS Fargate seminar material

The seminar explains **AWS Fargate** (serverless containers on ECS) using our own image-processing pipeline as the
running example, and ends with a live demo: Fargate scaling from zero next to Lambda on the same workload.

## Contents

| Path | What it is |
| --- | --- |
| `handouts/1 - System Pipeline.pdf` | How the system works end to end: life of one job, data layout, failure handling, what we measure |
| `handouts/2 - Setup Guide.pdf` | Build order for every AWS resource (SQS, S3, ECR, IAM, logs, Fargate, Lambda), smoke tests, cleanup |
| `handouts/3 - AWS Components and Rationale.pdf` | Each AWS service used and why it was chosen, with a summary table |
| `latex/` | LaTeX source of the three handouts (`seminar.sty` is the shared style) |
| `demo/` | Minimal Fargate-only demo (S3 → SQS → ECS Fargate → S3), step-by-step guide in Vietnamese |
| `workflow/` | LaTeX source of `WORKFLOW.pdf` |
| `WORKFLOW.pdf` | **Detailed seminar workflow**: prepare → rehearse → present → live demo → clean up |

The slide deck is in `../spec/presentation/AWS_Fargate_updated.pptx` (final copy: `../spec/deliverables/Seminar-AWS-Fargate.pptx`).
The full live demo (autoscaling and the Fargate vs Lambda race) uses the mini-project: see `../app/demo/RUNBOOK.md`.

## Key messages of the seminar

- Fargate runs your container without servers to manage; each task is its own micro-VM.
- Scaling from zero takes 1–2 minutes (metric + alarm, then image pull and start). Lambda starts in milliseconds.
- Once running, Fargate keeps up; with one warm task it matches Lambda.
- Pick by workload shape: Lambda for short, spiky jobs (< 15 min); Fargate for long-running or steady work, larger CPU/RAM, any runtime.

## Rebuilding the handouts

The handouts use `fontspec`, so compile with LuaLaTeX:

```bash
cd seminar/latex
latexmk -lualatex 01-system-pipeline.tex 02-setup-guide.tex 03-aws-components.tex
```

Copy the new PDFs to `handouts/` and to `../spec/deliverables/` (named `Seminar-1-…`, `Seminar-2-…`, `Seminar-3-…`).
