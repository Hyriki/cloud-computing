# CourseVault: building plan

A personal archive of my HCMUT Moodle courses (lms.hcmut.edu.vn). It scans every course I am enrolled in,
downloads every file and folder the lecturers upload, and keeps the full history: which files are new,
which were replaced, and which old versions disappeared from Moodle. All compute runs on **AWS Fargate**.

Status: plan only, nothing built yet. Written 7 Dec 2026. Final package due **12 Dec 2026**.

---

## 1. Go / no-go gates (do these first, today)

| # | Gate | Why | If it fails |
|---|------|-----|-------------|
| G1 | **Get a Moodle web-service token** through the mobile-app SSO launch (section 4.1) and call `core_webservice_get_site_info` with it. | The whole crawler depends on it. HCMUT logs in through CAS, so the normal `login/token.php` will not work. | Fall back to Playwright scraping with a saved browser session (slower, more fragile, but works). |
| G2 | **Ask the lecturer** whether switching the mini-project from the image pipeline to CourseVault is OK, given the proposal already submitted. | The proposal report describes the Fargate vs Lambda image comparison. | Keep the image pipeline as the graded project; CourseVault becomes a bonus. |
| G3 | **Check the school rules** for the LMS (automated access, keeping copies of course material). | Materials belong to the lecturers; the LMS may forbid bots. | Limit to personal use, low request rate, private bucket, no sharing (section 8). |

Decide by **end of Tue 8 Dec**. If G1 has no working path by then, stop and keep the existing project.

---

## 2. Architecture

```
                 EventBridge Scheduler (every 6 h)        "Scan now" button
                              │                                 │
                              ▼                                 ▼
                    ┌───────────────────┐  ecs:RunTask   ┌──────────────────────┐
  Secrets Manager ─►│  Crawler task     │◄───────────────│  Web app service     │◄── ALB ◄── you (browser)
  (Moodle token)    │  (Fargate, 1-off) │                │  FastAPI, Fargate,   │    (optional CloudFront
                    └────────┬──────────┘                │  1–2 tasks, autoscale│     in front for HTTPS)
          Moodle WS API ◄────┤ compare with DynamoDB     └──────┬───────────────┘
                             │ new / changed files              │ reads
                             ▼                                  ▼
                    SQS download-jobs (+ DLQ)            DynamoDB  (courses, files, versions, scans)
                             │                                  ▲
                             ▼                                  │ writes
                    ┌───────────────────┐                       │
                    │ Downloader service│───────────────────────┘
                    │ Fargate, 0–5 tasks│──► S3 archive bucket (private, versioning ON)
                    │ scales on queue   │──► SNS topic ──► email "3 new files in Cloud Computing"
                    └───────────────────┘
          All tasks ──► CloudWatch Logs (JSON) ──► dashboard + alarms (DLQ > 0, crawler failed, token expired)
```

Why this uses Fargate properly (the seminar story):

| Fargate feature | Where it shows |
|---|---|
| Long-running **service behind an ALB**, health checks, rolling deploys | Web app |
| **Service autoscaling 0→N on a custom metric** (SQS depth) | Downloader: first full backfill bursts to 5 tasks, then back to 0 |
| **Scheduled / one-off tasks** (`RunTask` from EventBridge Scheduler and from the app) | Crawler |
| **Graceful shutdown** on SIGTERM, task protection during a download | Downloader (already in `worker.py`) |
| Separate **task roles** per service (least privilege), **secrets injected** from Secrets Manager | All three |
| **Ephemeral storage** for big files (lecture videos, zips up to 200 GB configurable) | Downloader |
| No servers, no NAT: public subnets, no inbound rules on workers | Network |

---

## 2b. Fargate-first version (decided 7 Dec)

Every piece of compute runs on ECS Fargate. Lambda is used only as a measured baseline in the evaluation, never in the app.

| Fargate capability | CourseVault component that needs it |
|---|---|
| Service behind ALB, health checks, rolling deploy with circuit breaker | **Web app** (1-2 tasks, autoscale on request count) |
| Scheduled and on-demand `RunTask` | **Crawler** (EventBridge Scheduler every 6 h, plus "Scan now") |
| Service autoscaling 0-N on SQS depth, **Fargate Spot** capacity provider | **Downloader** (cheap, interruptible, SIGTERM-safe: SQS redelivers) |
| **Large ephemeral storage (up to 200 GiB)**, long jobs, big container image | **Media processor**: ffmpeg on "_Video" lectures: 480p copy, thumbnails, audio track; PDF text extraction for search |
| Headless Chrome in a container | **Session keeper** task (Playwright) that renews the Moodle token, replacing the manual helper (stretch: needs the CAS password in Secrets Manager, so opt-in) |
| Per-task IAM roles, secrets injection, ECS Exec for debugging | All tasks |
| Graviton (ARM64) tasks, Container Insights, FireLens log routing sidecar | Cost and observability chapter |

Pipeline: crawler -> SQS `download-jobs` -> downloader (Spot) -> S3 -> SQS `process-jobs` -> media processor -> S3 + DynamoDB -> web app.

Evaluation angle: "Why each part is on Fargate", with experiments: Spot vs on-demand cost, ARM vs x86 cost/speed, scale 0->N on backfill, a long video job that Lambda cannot finish (15 min / 10 GB limits) measured once as the baseline.

---

## 3. Components and how they map to the existing repo

| Component | New or reused | Source in repo today | Target path |
|---|---|---|---|
| Moodle client (WS calls, file URLs, rate limit) | **New** | — | `app/coursevault/common/moodle.py` |
| Crawler (list courses → sections → modules → files, diff, enqueue) | **New** | — | `app/coursevault/crawler/` |
| Downloader worker (SQS loop, SIGTERM, delete-after-commit) | **Reuse** loop | `app/workers/fargate/worker.py` | `app/coursevault/downloader/worker.py` |
| Commit / idempotency logic (manifest after all writes, conditional create, duplicate detection) | **Reuse** pattern | `app/workers/common/processor.py` | `app/coursevault/common/archive.py` (DynamoDB conditional put instead of S3 manifest) |
| Structured logging `log_event()` | **Reuse** as is | `processor.py` | `app/coursevault/common/log.py` |
| Web app (course tree, file history, "new this week", search, presigned downloads, Scan now) | **New** | — | `app/coursevault/web/` |
| Tests with `moto` (S3, SQS, DynamoDB) + recorded Moodle responses | **Extend** | `app/workers/tests/` | `app/coursevault/tests/` |
| Image build + push | **Reuse/extend** to 3 images | `app/workers/build-and-push.sh` | same script, `coursevault-{web,crawler,downloader}` repos |
| Queue + DLQ + queue-depth autoscaling | **Reuse** setup | `app/docs/console-setup.md` §1, §6 | Terraform (below) |
| Infrastructure as code | **New** | — | `infra/terraform/` |
| CI/CD | **New** | `buildspec.yml` (CodeBuild quota not granted) | `.github/workflows/deploy.yml` (GitHub Actions + OIDC role) |
| Image pipeline + Lambda comparison | **Keep** | `app/workers/` | Unchanged; cited in report as stage 1 / prior work |

### Data model (DynamoDB, on-demand)

- `cv-files` — PK `COURSE#<courseid>`, SK `FILE#<cmid>#<filepath><filename>`; attributes: name, section, module type, size, `timemodified`, current `sha256`, current S3 version id, `first_seen`, `last_seen`, `status` (present / removed from Moodle).
- `cv-versions` — PK `FILE#<courseid>#<cmid>#<path>`, SK `<timemodified>#<sha256>`; S3 key + version id, size, downloaded_at. Conditional put on SK = the idempotent commit (a duplicate SQS delivery writes nothing new).
- `cv-scans` — PK `SCAN#<date>`, one item per crawler run: courses seen, files new/changed/removed, duration, outcome.

### S3 layout (bucket `coursevault-archive-<id>`, versioning on, public access blocked)

`courses/<courseid>-<short-name>/<section>/<module-name>/<filename>` — S3 versioning keeps every replaced copy; DynamoDB `cv-versions` gives the readable history.

---

## 4. How each part works

### 4.1 Getting the Moodle token (gate G1)
1. In a browser already signed in to lms.hcmut.edu.vn (CAS), open
   `https://lms.hcmut.edu.vn/admin/tool/mobile/launch.php?service=moodle_mobile_app&passport=<random>&urlscheme=moodlemobile`
2. Moodle redirects to `moodlemobile://token=<base64>`. Copy it (browser devtools → Network, or a small Playwright helper `tools/get_token.py`).
3. Decode base64 → `<sitehash>:::<token>[:::<privatetoken>]`. Keep `<token>`.
4. Test: `GET /webservice/rest/server.php?wstoken=<token>&wsfunction=core_webservice_get_site_info&moodlewsrestformat=json`.
5. Store in Secrets Manager `coursevault/moodle` as `{"token": "...", "userid": ...}`. Never commit it.
The crawler raises an alarm when the token stops working; re-run steps 1–5 to rotate.

### 4.2 Crawler (Fargate one-off task, ~1–3 min per run)
- `core_webservice_get_site_info` → user id
- `core_enrol_get_users_courses` → my courses
- per course `core_course_get_contents` → sections → modules → `contents[]` (files of resources and folders, with `fileurl`, `filesize`, `timemodified`, `mimetype`)
- optional: `mod_assign_get_assignments` intro attachments, `mod_forum` announcements attachments (stretch)
- Compare each file with `cv-files`: new key → `NEW`; different `timemodified` or size → `CHANGED`; in table but not in Moodle → mark `removed` (keep archived copy).
- Send one SQS message per NEW/CHANGED file. Write a `cv-scans` item. Rate limit ~2 requests/s, User-Agent naming the project.

### 4.3 Downloader (Fargate service, 0–5 tasks)
- Long-poll SQS (existing loop). Download `fileurl?token=…` streaming to ephemeral disk, compute sha256.
- Same sha256 as current version → just update `last_seen` (no new version).
- Otherwise `PutObject` to S3 (versioned), conditional put in `cv-versions`, update `cv-files`, then delete the message.
- Permanent errors (404, file too large over a set cap) → record and ack; transient → let SQS retry; 5 receives → DLQ.
- After each scan's batch: SNS email summary (crawler publishes "N files queued"; downloader publishes per-course "new file" events, or a digest — pick digest to avoid spam).

### 4.4 Web app (Fargate service behind ALB)
- FastAPI + Jinja templates (server-rendered, no frontend build step). Pages: Courses, Course tree, File history (all versions, diff dates), What's new (last 7 days), Search by name, Scan status.
- Downloads through short-lived S3 presigned URLs.
- **Scan now** button → `ecs:RunTask` of the crawler task definition.
- Access: it is a personal archive, so the ALB security group allows only team IPs, plus an app login (password hash in Secrets Manager). HTTPS: put CloudFront in front of the ALB (default `*.cloudfront.net` certificate, no domain needed) if time allows.
- `/healthz` for ALB health checks; autoscaling 1–2 tasks on ALB request count (load-test with `hey` for the report).

### 4.5 Infra, CI/CD, monitoring
- **Terraform** in `infra/terraform/`: VPC reuse (default VPC, public subnets), ECR ×3, ECS cluster, 2 services + 1 task def, ALB, SQS+DLQ, S3, DynamoDB ×3, Secrets Manager, SNS, EventBridge Scheduler, IAM roles, log groups (14-day retention), dashboard, alarms, budget alert. `terraform destroy` = cleanup.
- **GitHub Actions** `deploy.yml`: on push to `main` → pytest → build 3 images (tag = git sha) → push ECR → update task definitions → `ecs update-service` (rolling, circuit breaker with rollback on). AWS access through an OIDC role, no keys in GitHub.
- **CloudWatch dashboard**: queue depth, running tasks per service, ALB requests/latency/5xx, files archived per scan, crawler duration. **Alarms** → SNS: DLQ > 0, crawler failed, token invalid, budget.

---

## 5. Day-by-day schedule to 12 Dec

Must-have items are **bold**; the rest is stretch.

| Day | Goal | Tasks | Done when |
|---|---|---|---|
| **Mon 7 Dec** | Gates | **G1 token test**, **G2 message to lecturer**, G3 rules check. Create `app/coursevault/` skeleton, Terraform skeleton. Record 3–5 real Moodle JSON responses (redacted) as test fixtures. | `site_info` works with the token; fixtures saved |
| **Tue 8 Dec** | Core logic, local | **Moodle client + crawler diff**, **downloader with DynamoDB commit**, moto tests for new / changed / duplicate / removed / 404. Web app skeleton reading DynamoDB. | `pytest` green; crawler runs from laptop against real Moodle and fills a local/dev table. **Go/no-go decision.** |
| **Wed 9 Dec** | On AWS | **Terraform apply**: ECR, ECS, S3, SQS, DynamoDB, secrets, roles. **Deploy crawler + downloader**, scheduled every 6 h, queue-depth autoscaling 0–5. **First full backfill** (record timings: this is your burst experiment). | All my courses archived in S3; tasks scaled 0→5→0 |
| **Thu 10 Dec** | User-facing | **Web app + ALB**, Scan now, file history. **SNS digest email**. **GitHub Actions deploy**. **Dashboard + alarms**. CloudFront HTTPS (stretch). | Push to `main` deploys; email received for a test change |
| **Fri 11 Dec** | Evidence + writing | **Experiments** (section 7), **report chapters**, **slides**, **record demo video** (keep a backup recording). | Draft package complete |
| **Sat 12 Dec** | Submit | Buffer for fixes, final read-through, rebuild PDFs into `spec/deliverables/`, **scale to 0 / destroy** after recording. **Submit.** | Submitted |

---

## 6. Task split

Team size not confirmed yet. Default split for **3 people**:

| Person | Owns | Also |
|---|---|---|
| **A — Moodle + crawler** | Token flow (G1), `moodle.py`, crawler, diff logic, fixtures, scheduled task | Writes report "Requirements" + "Implementation: crawler" |
| **B — Infra + workers** | Terraform, downloader service, autoscaling, IAM, GitHub Actions, dashboard/alarms, cost tracking, cleanup | Writes "Architecture" + "Evaluation" (runs experiments) |
| **C — Web + delivery** | FastAPI web app, ALB, SNS email, CloudFront | Slides, demo video, report intro/conclusion, lecturer contact (G2) |

- **2 people:** A takes crawler + web app; B takes infra + downloader + CI/CD + experiments. Split writing by the chapters you built.
- **Solo:** drop CloudFront, forum/assignment attachments and the web search page; use console + `build-and-push.sh` if Terraform/CI slips (say so in the report).

---

## 7. Experiments for the evaluation chapter

1. **Backfill burst**: first full archive (all courses). Measure files, GB, total time and queue drain time with max tasks = 1 vs 5. Shows Fargate scale-out on queue depth.
2. **Incremental scan**: scheduled run with no changes vs after a known change. Measure crawler duration and how quickly the new file appears (detect → archived → email).
3. **Reliability**: inject a bad URL (DLQ), kill a downloader task mid-download (SQS redelivery, no duplicate version), duplicate message (conditional put holds).
4. **Web autoscaling**: `hey` load test on the ALB, show 1 → 2 tasks and latency.
5. **Cost**: Cost Explorer for the week + per-scan estimate (task-seconds × Fargate price). Compare with "same thing on a t3.small running 24/7".
6. (Optional) Reuse the existing Fargate vs Lambda image results as a short section: why the downloader is on Fargate (large files, long downloads, ephemeral storage) and where Lambda would have been fine.

---

## 8. Risks

| Risk | Likelihood | Response |
|---|---|---|
| Token cannot be obtained or the web service is disabled for students | Medium | Gate G1; fallback Playwright scraping of course pages with a saved session cookie in Secrets Manager |
| Token expires mid-week | Low–medium | Alarm "token invalid"; 5-minute manual rotation (4.1) |
| School policy forbids automated access / copying | Unknown | Gate G3. Only my own enrolled courses, ≤2 req/s, run every 6 h, private bucket, no sharing, delete on request |
| Lecturer does not accept the topic change | Medium | Gate G2; keep the image project as the graded one |
| Deadline (5 days) | High | Must-have vs stretch split; backup demo recording on Fri |
| Cost overrun | Low | AWS Budget alert at $20; downloader scales to 0; one web task; no NAT, no RDS; `terraform destroy` after submission |
| Large lecture videos fill disk or cost bandwidth | Medium | Size cap (e.g. 500 MB) configurable; record skipped files as "too large" |
| GitHub OIDC / IAM restricted in the AWS project | Low–medium | Fall back to `build-and-push.sh` + `aws ecs update-service` from the Mac |
| Credentials leak | Low | Token and app password only in Secrets Manager; `.gitignore`; redact fixtures |

### Rough cost (Sydney, to be checked against the AWS pricing page)
ALB ≈ $0.60/day + public IPv4 addresses; web task (0.25 vCPU, 0.5 GB) ≈ $0.35/day; crawler a few task-minutes per day; downloader only while draining; S3 / DynamoDB / SQS / SNS cents. **≈ $1.5–2.5/day while running, ≈ $10–15 for the week.**

---

## 9. Demo script (6–7 min, matches the video)

1. (0:30) Problem: lecturers replace and delete slides; I lose old versions. CourseVault keeps a history.
2. (1:00) Architecture slide (section 2), pointing at each Fargate feature.
3. (1:00) Web app: courses → one course tree → a file with 2 versions → "What's new".
4. (1:30) Live: press **Scan now** → crawler task appears in ECS console → messages in SQS → downloader tasks scale up → new file in the app → email arrives.
5. (1:00) Dashboard: backfill burst graph (queue depth vs running tasks) and incremental scan.
6. (0:45) Reliability: DLQ alarm from the injected bad file; killed task, no duplicate version.
7. (0:45) Deploy: push a small UI change → GitHub Actions → rolling deploy, zero downtime. Cost slide. Close.

Backup: pre-recorded run of steps 4–7 in case the live scan is slow.

---

## 10. Mapping to the deliverables

| Deliverable | What changes |
|---|---|
| Report `spec/report/` ch. 1 Introduction | New motivation (course archive); the image pipeline becomes the stage-1 prototype |
| ch. 2 Seminar | Unchanged |
| ch. 3 Requirements | Rewrite functional requirements F1–F8 for CourseVault (scan, detect, archive, version, notify, browse) |
| ch. 4 Architecture | New diagram (section 2) + Fargate feature table |
| ch. 5 Implementation | Crawler, downloader, web, Terraform, CI/CD |
| ch. 6 Evaluation | Experiments 1–6 with measured numbers only |
| ch. 7 Schedule | Replace with section 5 and actual contributions |
| ch. 8 Conclusion | Results, limits (SSO token, policy), future work |
| Slides | Reuse seminar deck style; add 8–10 project slides following the demo script |
| Source code | `app/coursevault/`, `infra/terraform/`, `.github/workflows/` |
| Video | Demo script above |
| Seminar handouts | No change needed; optionally cite CourseVault as a real Fargate example |
