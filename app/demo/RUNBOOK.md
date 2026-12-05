# Seminar demo runbook: Fargate autoscaling + Fargate vs Lambda race

About 12 minutes of live demo inside the 30-minute seminar. Everything runs in **ap-southeast-2 (Sydney)**.

## What is set up in AWS

| Piece | Name | What it does |
| --- | --- | --- |
| ECS service | `cloudproj` / `fargate-worker` | Fargate worker, **0–5 tasks**, starts at 0 (costs nothing when idle) |
| Scale-out alarm | `cloudproj-fargate-backlog-high` | Jobs waiting ≥ 1 → 1 task; ≥ 10 → 3 tasks; ≥ 30 → 5 tasks |
| Scale-in alarm | `cloudproj-fargate-queue-empty` | Queue empty (waiting + in flight) for 3 min → 0 tasks |
| Lambda | `cloudproj-image-lambda` | Same processing code, SQS trigger, **max concurrency 5** (fair vs 5 Fargate tasks) |
| Dashboard | `cloudproj-seminar` | Queue depth, workers running, jobs/min, DLQs, alarm state, latest jobs |
| Container Insights | on for cluster `cloudproj` | Gives the "Fargate tasks running" graph. Turn off after the seminar (small cost) |

Dashboard: CloudWatch console → Dashboards → `cloudproj-seminar` (set the refresh to 10 s, time range 30 min).

## One-time setup in CloudShell (do it during rehearsal)

1. Console → Region **Asia Pacific (Sydney)** → open CloudShell.
2. Actions → Upload file → `app/demo/seminar_demo.py`.
3. `pip install --user pillow`

CloudShell keeps files in your home folder between sessions; Pillow may need reinstalling if CloudShell was reset.

## Reference numbers from the test run (30 Nov, 40 images each, cold start)

| Backend | Done | Makespan | p50 upload→result | Avg work per image |
| --- | --- | --- | --- | --- |
| Fargate (from 0 tasks) | 40/40 | ~215 s | ~205 s | ~370 ms |
| Lambda (max 5) | 40/40 | ~19 s | ~1 s | ~310 ms |

Fargate's time is almost all **waiting to start**: ~1–2 min for the SQS metric + alarm, ~1–2 min to pull the image and start the tasks. Once running, 5 tasks finished 40 images in seconds. That is the lesson, not a bug.

## Day of the seminar

**20–30 min before** (SQS metrics go quiet on idle queues and can take up to ~15 min to come back, which would delay scaling on stage):

```bash
python3 seminar_demo.py burst --backend fargate --count 5
```

Check on the dashboard that it scaled up and back to 0. Leave the dashboard tab open.

**Live script (~12 min)**

| Time | Do | Say |
| --- | --- | --- |
| 0:00 | Show architecture slide, then the dashboard: 0 tasks, flat graphs | "Right now this costs nothing. No servers, no containers running." |
| 1:00 | `python3 seminar_demo.py race --count 100` | "Same 100 photos to Fargate and to Lambda, same code, same parallelism (5)." |
| 1:30 | Point at Lambda: concurrency jumps, its queue drains in ~30 s | "Lambda starts in milliseconds." |
| 2:00 | Point at Fargate queue: 100 waiting, alarm goes red, desired tasks → 5 | "Fargate reacts to the queue: the alarm asks ECS for 5 tasks." |
| 3:30 | ECS console → service → Tasks: 5 tasks PROVISIONING → RUNNING | "Each task is its own micro-VM. Fargate pulls our image from ECR and starts it." |
| 4:30 | **Resilience:** select 1 running task → Stop | "I just killed a worker mid-job." |
| 5:00 | Service events: ECS starts a replacement; DLQ stays 0 | "The job it held goes back to the queue after the visibility timeout and another task does it. Nothing lost." |
| 6:00 | `python3 seminar_demo.py report <run-id>` | Read the table: makespan, p50, avg work |
| 7:00 | `python3 seminar_demo.py poison --backend fargate`, then `report <id> --watch` | "Bad input is rejected with a reason, not retried forever." |
| 8:00 | Dashboard: queue empty, alarm `queue-empty` fires, tasks → 0 | "Work is done, so it scales back to zero by itself." |
| 9:00 | Optional warm round: `warm on` (do it at 6:00 so the task is up by now), then `race --count 100`, then `warm off` | "With one task already warm, Fargate keeps up with Lambda." |
| 10:00 | Wrap-up slide: when to pick which | see below |

**When to pick which (wrap-up slide)**

- **Lambda:** spiky, short jobs (< 15 min), instant start, pay per ms, no images > 10 GB.
- **Fargate:** long-running or steady work, jobs > 15 min, bigger CPU/RAM, any container/runtime, long-lived connections. Accept 1–2 min scale-from-zero, or keep a warm minimum.
- Same container code ran on both here; the decision is about the workload shape, not the code.

**Backup:** record a full run (screen recording of the dashboard + CloudShell) during rehearsal. If the classroom network fails, play the recording.

## Troubleshooting

- Fargate doesn't scale after 3+ min: queue metrics are still waking up. Keep talking, it will come. Next time pre-warm earlier.
- Tasks stuck in PROVISIONING / STOPPED: ECS → service → Events and the stopped task's "Stopped reason".
- Lambda results missing: CloudWatch Logs `/aws/lambda/cloudproj-image-lambda`, and the `lambda-dlq` queue.
- Sudden `AccessDenied` on things that worked: check spend status in AWS Settings → Billing.

## After the seminar (cost)

1. `python3 seminar_demo.py warm off` (if you used warm).
2. ECS → cluster `cloudproj` → Update cluster → turn **Container Insights off**.
3. Optional: delete the test images under `fargate/<run-id>/` and `lambda/<run-id>/` in both buckets.

With min = 0, idle cost is close to zero (S3 storage, alarms, dashboard: well under $1/month on top of the free tier).
