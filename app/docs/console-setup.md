# AWS console setup: Fargate and Lambda image pipelines

This guide builds both processing paths from the proposal (report chapter 4) by hand in the AWS Management Console, plus AWS CodeBuild for the two Docker builds. Do the steps in order: later steps need ARNs and URLs from earlier ones.

```
               ┌── prefix fargate/ ──► SQS fargate-jobs (DLQ fargate-dlq) ──► ECS Fargate task ──┐
S3 input ──────┤                                                                                  ├──► S3 output  <backend>/results/<job>.json
 (private)     └── prefix lambda/  ──► SQS lambda-jobs  (DLQ lambda-dlq)  ──► Lambda function ───┘            <backend>/attempts/<job>/<attempt>/…
                                                                                    both ──► CloudWatch Logs
```

The code lives in `app/workers/`. Both backends run the same `common/processor.py`, so validation, resizing and the manifest commit are identical; only the entry point differs (`fargate/worker.py` is a long-polling loop, `lambda/handler.py` is an SQS-triggered handler). Run `python -m pytest -q tests` inside `app/workers/` to test locally without AWS.

Budget about 1.5–2 hours the first time. Keep a text file open to paste IDs into as you go (the "Notes" boxes below).

---

## 0. Before you start

**0.1 Region.** Every resource goes in the selected Region, **Asia Pacific (Sydney) `ap-southeast-2`**. Confirm it in AWS Settings > View all projects > Overview > Additional Info > Region, and check the Region selector at the top right of the console on *every* page before you click Create. *Why:* the project can only create resources in that Region, and S3 → SQS notifications and Lambda → ECR images must be in the same Region anyway.

**0.2 Project ID and plan.** Your project ID is the 12-digit account ID in the account menu at the top right of the console (yours: `308413201516`). Check FREE or PAID in AWS Settings > Billing. If a service in this guide says it is unavailable, check the supported-services list for your plan (linked in `CLAUDE.md`).

**0.3 Cost guard.** In the Billing and Cost Management console > Budgets > Create budget, use the *Zero spend* or a small *Monthly cost* template with your email. *Why:* a budget only **alerts**; it does not stop anything. What actually costs money here is the Fargate task while it runs (billed per second) and its public IPv4 address. Lambda, SQS, S3 and logs at this volume cost close to nothing. Stopping the Fargate service when you're not using it (section 9) is the real cost control. On the paid plan, also check spend limits in AWS Settings > Billing.

**0.4 Names.** Pick one short unique suffix (for example your initials plus 4 digits, `hk2610`) and use these names everywhere:

| Resource | Name |
| --- | --- |
| Input bucket | `cloudproj-input-<suffix>` |
| Output bucket | `cloudproj-output-<suffix>` |
| Queues | `fargate-jobs`, `fargate-dlq`, `lambda-jobs`, `lambda-dlq` |
| ECR repositories | `image-worker-fargate`, `image-worker-lambda` |
| IAM roles | `cloudproj-ecs-execution`, `cloudproj-fargate-task`, `cloudproj-lambda` |
| Log groups | `/ecs/cloudproj-fargate`, `/aws/lambda/cloudproj-image-lambda` |
| ECS cluster / service | `cloudproj` / `fargate-worker` |
| Lambda function | `cloudproj-image-lambda` |

**Tag** every resource you create with `Project = cloud-image-proc` (most Create pages have a *Tags* section). *Why:* the proposal requires it, and later you can filter Cost Explorer and Resource Groups by this tag to find leftovers and attribute cost per path.

> Notes: project ID = ____________   suffix = ________

---

## 1. SQS queues (4 queues)

*Why queues:* S3 events arrive in bursts. A queue absorbs the burst, lets workers pull at their own pace, and retries a message if a worker crashes before deleting it. A **dead-letter queue (DLQ)** catches messages that keep failing, so one bad job can't loop forever.

SQS > Create queue, type **Standard** for all four.

1. `fargate-dlq` – defaults. Set *Message retention period* to **14 days** (the maximum, so failed jobs wait for you to inspect them).
2. `lambda-dlq` – same as above.
3. `fargate-jobs`:
   - Visibility timeout **5 minutes** (matches the worker's `VISIBILITY_TIMEOUT=300`).
   - Receive message wait time **20 seconds** (long polling: fewer empty receives, lower cost).
   - Dead-letter queue: **Enabled**, choose `fargate-dlq`, *Maximum receives* **5**.
4. `lambda-jobs`:
   - Visibility timeout **6 minutes**. *Why 6:* AWS recommends at least 6× the Lambda timeout (60 s). Otherwise a message can become visible again while Lambda is still retrying it, and it gets processed twice.
   - Receive message wait time 20 seconds, Dead-letter queue `lambda-dlq`, Maximum receives **5**.

Leave encryption at the default (SSE-SQS). *Why:* S3 can publish to SSE-SQS queues. A queue encrypted with the AWS-managed `aws/sqs` KMS key would silently reject S3 events.

**Access policy (both job queues).** S3 needs permission to send messages. Open `fargate-jobs` > *Access policy* > Edit. Keep the existing owner statement and add this one inside `"Statement": [ … ]` (fill in the queue ARN, bucket name and project ID):

```json
{
  "Sid": "AllowS3FromInputBucket",
  "Effect": "Allow",
  "Principal": { "Service": "s3.amazonaws.com" },
  "Action": "sqs:SendMessage",
  "Resource": "arn:aws:sqs:ap-southeast-2:<project-id>:fargate-jobs",
  "Condition": {
    "ArnEquals":    { "aws:SourceArn": "arn:aws:s3:::cloudproj-input-<suffix>" },
    "StringEquals": { "aws:SourceAccount": "<project-id>" }
  }
}
```

Repeat for `lambda-jobs` with its own ARN. *Why both conditions:* without them, any bucket in any account could push messages into your queue (the "confused deputy" problem).

> Notes: fargate-jobs URL = ____________   lambda-jobs ARN = ____________

---

## 2. S3 buckets and event notifications

**2.1 Create both buckets.** S3 > Create bucket, Region ap-southeast-2, type General purpose:
- `cloudproj-input-<suffix>` and `cloudproj-output-<suffix>`.
- Keep **Block all public access** ON, Object Ownership *ACLs disabled*, default encryption SSE-S3.

*Why two buckets:* the workers write outputs. If outputs went to the input bucket they could trigger new events, an infinite loop that costs money.

**2.2 Two notifications on the input bucket.** Input bucket > Properties > Event notifications > Create event notification:

| Name | Prefix | Event types | Destination |
| --- | --- | --- | --- |
| `to-fargate` | `fargate/` | All object create events | SQS queue `fargate-jobs` |
| `to-lambda` | `lambda/` | All object create events | SQS queue `lambda-jobs` |

*Why separate prefixes:* S3 rejects overlapping rules for the same event type, and the separate paths mean the two backends never compete for the same message. That keeps the comparison clean.

If saving fails with *Unable to validate the following destination configurations*, the queue access policy from step 1 is wrong (usually a typo in the bucket name or queue ARN). Saving also sends one `s3:TestEvent` message to each queue; the workers recognise and ignore it.

**Key convention for uploads:** `<backend>/<experiment-id>/<file>`, for example `fargate/pilot-01/img-0001.jpg`. The worker records the middle part as `experiment_id` in the manifest (or `adhoc` if missing). Never overwrite an existing key; the key *is* the job identity.

---

## 3. Container images (ECR + CodeBuild)

*Why containers for Lambda too:* Pillow has native code. A Lambda **container image** lets both paths use the same pinned `requirements.txt` and the same `common/` code, with no zip-and-layer juggling. That's the "same processing library" requirement F3.

**3.1 Create two private repositories.** ECR > Private registry > Repositories > Create repository: `image-worker-fargate` and `image-worker-lambda`. Set *Image tag mutability* to **Immutable** (so tag `v1` always means the exact image you measured). In the repository settings, turn on **Scan on push** (basic scanning).

> **Current method (Oct 2026):** CloudShell isn't available on this project, and the CodeBuild quota increase (*Concurrently running builds for Linux/Small environment*, applied value 0) was **denied**. So the images are built on a Mac with Docker Desktop and AWS CLI v2: run `aws login --region ap-southeast-2`, then `./build-and-push.sh v1` inside `app/workers/`. The CodeBuild instructions below remain for when the quota is granted.

CloudShell isn't available on this project, so the images are built by **AWS CodeBuild**: a managed build machine that reads the source zip from S3, runs `app/workers/buildspec.yml`, and pushes both images to ECR. *Why this is good for the report:* the build is defined in a file in the repository and runs in a clean environment, so it's reproducible. That's better than a hand-run build on a laptop. At this size it fits in CodeBuild's free build minutes on the smallest machine, but check your plan if the service is refused.

**3.2 Put the source in S3.** Create a third private bucket `cloudproj-build-<suffix>` (same settings as section 2, no event notifications). Upload `workers-source.zip` from the project folder to its root. *Why a separate bucket:* anything uploaded under `fargate/` or `lambda/` in the input bucket would start a job.

**3.3 Create the build project.** CodeBuild > Build projects > Create build project:
- Name `cloudproj-image-build`. Tag `Project = cloud-image-proc`.
- **Source:** provider *Amazon S3*, bucket `cloudproj-build-<suffix>`, object key `workers-source.zip`.
- **Environment:**
  - Provisioning *On-demand*, environment image *Managed image*.
  - Compute **EC2**, not *Lambda*: Lambda compute can't run Docker.
  - Operating system *Amazon Linux*, runtime *Standard*, image the latest `aws/codebuild/amazonlinux-x86_64-standard:…`. Environment type *Linux EC2*.
  - Open *Additional configuration*. Turn on **Privileged** ("Enable this flag if you want to build Docker images"); the build fails without it. Compute **3 GB memory, 2 vCPUs** (the smallest). Timeout 30 minutes.
  - Service role: *New service role*, keep the suggested name (`codebuild-cloudproj-image-build-service-role`).
- **Buildspec:** *Use a buildspec file* (it reads `buildspec.yml` from the zip root).
- **Artifacts:** No artifacts. The output is the images in ECR.
- **Logs:** CloudWatch logs on, group name `/aws/codebuild/cloudproj-image-build`. Afterwards, set that log group's retention to 1 week in CloudWatch.

**3.4 Let the build role push to ECR.** The new service role can read S3 and write logs, but not push images. IAM > Roles > `codebuild-cloudproj-image-build-service-role` > Add permissions > Create inline policy > JSON:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Sid": "EcrLogin", "Effect": "Allow",
      "Action": "ecr:GetAuthorizationToken", "Resource": "*" },
    { "Sid": "PushWorkerImages", "Effect": "Allow",
      "Action": ["ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload",
                 "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage",
                 "ecr:BatchGetImage", "ecr:DescribeImages"],
      "Resource": ["arn:aws:ecr:ap-southeast-2:308413201516:repository/image-worker-fargate",
                   "arn:aws:ecr:ap-southeast-2:308413201516:repository/image-worker-lambda"] }
  ]
}
```

*Why `Resource: "*"` on the first statement:* `GetAuthorizationToken` is the registry login and has no per-repository form. Everything else is limited to the two repositories.

**3.5 Run the build.** Open the project > **Start build** and watch the *Build logs* tab. It takes about 3–6 minutes. Success ends with `Phase complete: POST_BUILD State: SUCCEEDED` and two `sha256:…` digests. Copy those digests into your notes; the experiment records need them. Both images should now appear in ECR with tag `v1`.

**Rebuilding later** (after a code change): upload the new zip with the same key, then use **Start build with overrides** > Environment variables > `IMAGE_TAG = v2`. *Why:* the tags are immutable, so pushing `v1` a second time fails with `ImageTagAlreadyExistsException`. Then point the task definition and the Lambda function at `:v2`.

| Build error | Fix |
| --- | --- |
| `Cannot connect to the Docker daemon` | Privileged mode is off. Edit the project > Environment > enable it. |
| `AccessDenied … ecr:…` / `no basic auth credentials` | The inline policy from 3.4 is missing, or a repository name doesn't match. |
| `name unknown: The repository … does not exist` | Create both ECR repositories (3.1) first, in ap-southeast-2. |
| `CLIENT_ERROR … NoSuchKey` in DOWNLOAD_SOURCE | Bucket or object key in the Source section is wrong. |
| `YAML_FILE_ERROR` | `buildspec.yml` isn't at the zip root. Use the provided zip as it is; don't re-zip the parent folder. |

Notes on the build:
- `--platform linux/amd64` pins x86-64 on both paths, as the proposal requires.
- `--provenance=false` keeps a plain image manifest, because **Lambda rejects** attestation manifests ("image manifest … not supported"). The buildspec automatically retries without the flag on Docker versions that don't know it.
- The Fargate base image is pulled from ECR Public (`public.ecr.aws/docker/library/python`), not Docker Hub, which rate-limits shared build machines.

> Notes: fargate image URI = ____________  digest = ______   lambda image URI = ____________  digest = ______

---

## 4. IAM roles (3 service roles)

*Why three roles:* least privilege. Each one can touch only its own queue and prefixes, so a bug in the Lambda path can't overwrite Fargate results, and vice versa. These are **service roles**, not access for team members. Never put access keys in a container.

IAM > Roles > Create role > *AWS service*.

**4.1 `cloudproj-ecs-execution`.** Use case *Elastic Container Service* > **Elastic Container Service Task**. Attach the AWS managed policy `AmazonECSTaskExecutionRolePolicy`. *Why:* ECS itself uses this role to pull the image from ECR and ship logs. Your code never sees it.

**4.2 `cloudproj-fargate-task`.** Same use case (ECS Task), attach no managed policy. After creating it, open the role > Add permissions > **Create inline policy** > JSON:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Sid": "Jobs", "Effect": "Allow",
      "Action": ["sqs:ReceiveMessage", "sqs:DeleteMessage"],
      "Resource": "arn:aws:sqs:ap-southeast-2:<project-id>:fargate-jobs" },
    { "Sid": "ReadInput", "Effect": "Allow", "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::cloudproj-input-<suffix>/fargate/*" },
    { "Sid": "WriteOutput", "Effect": "Allow", "Action": "s3:PutObject",
      "Resource": ["arn:aws:s3:::cloudproj-output-<suffix>/fargate/results/*",
                   "arn:aws:s3:::cloudproj-output-<suffix>/fargate/attempts/*"] }
  ]
}
```

*Why this role is separate from 4.1:* the task role is what *your code* runs as. Separating them means ECS's pull and log permissions never leak into the application.

**4.3 `cloudproj-lambda`.** Use case **Lambda**, attach no managed policy, then add this inline policy:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Sid": "Jobs", "Effect": "Allow",
      "Action": ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"],
      "Resource": "arn:aws:sqs:ap-southeast-2:<project-id>:lambda-jobs" },
    { "Sid": "ReadInput", "Effect": "Allow", "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::cloudproj-input-<suffix>/lambda/*" },
    { "Sid": "WriteOutput", "Effect": "Allow", "Action": "s3:PutObject",
      "Resource": ["arn:aws:s3:::cloudproj-output-<suffix>/lambda/results/*",
                   "arn:aws:s3:::cloudproj-output-<suffix>/lambda/attempts/*"] },
    { "Sid": "Logs", "Effect": "Allow",
      "Action": ["logs:CreateLogStream", "logs:PutLogEvents"],
      "Resource": "arn:aws:logs:ap-southeast-2:<project-id>:log-group:/aws/lambda/cloudproj-image-lambda:*" }
  ]
}
```

*Alternative:* the managed policy `AWSLambdaSQSQueueExecutionRole` would also work, but it allows every queue (`Resource: *`). The inline policy is tighter, and that's worth mentioning in the report's security section.

*Why no `s3:ListBucket`:* without it, a missing input object returns AccessDenied rather than NotFound, so that message retries and ends up in the DLQ. That's acceptable here; inputs are never deleted mid-run.

---

## 5. CloudWatch log groups

CloudWatch > Logs > Log groups > Create log group, retention **1 week**:
- `/ecs/cloudproj-fargate`
- `/aws/lambda/cloudproj-image-lambda`

*Why create them yourself:* the default retention is *Never expire*, which slowly costs money and goes against the proposal's 7-day rule. Creating the Lambda group first also means its role needs no `logs:CreateLogGroup` permission.

---

## 6. Fargate path

**6.1 Cluster.** ECS > Clusters > Create cluster, name `cloudproj`, infrastructure **AWS Fargate (serverless)** only. Leave *Container Insights* off for now. *Why:* it costs extra, and you only need it for the scaling experiment, where the proposal already counts its cost.

**6.2 Task definition.** ECS > Task definitions > Create new task definition:
- Family `cloudproj-fargate-worker`. Launch type **AWS Fargate**. OS/Architecture **Linux/X86_64**.
- CPU **0.5 vCPU**, Memory **1 GB** (the proposal's pilot setting).
- Task role `cloudproj-fargate-task`. Task execution role `cloudproj-ecs-execution`.
- Container: name `worker`, image URI `…/image-worker-fargate:v1`, Essential **Yes**.
- **No port mappings.** *Why:* it's a queue consumer and nobody connects to it. Delete the default port 80 row if the console adds one.
- Environment variables:

  | Key | Value |
  | --- | --- |
  | `BACKEND` | `fargate` |
  | `INPUT_BUCKET` | `cloudproj-input-<suffix>` |
  | `OUTPUT_BUCKET` | `cloudproj-output-<suffix>` |
  | `QUEUE_URL` | the `fargate-jobs` URL (https://sqs.ap-southeast-2.amazonaws.com/…) |
  | `VISIBILITY_TIMEOUT` | `300` |

- Logging: *Use log collection* → Amazon CloudWatch. Edit the options to `awslogs-group = /ecs/cloudproj-fargate`, `awslogs-region = ap-southeast-2`, `awslogs-stream-prefix = worker`. Untick *awslogs-create-group*.

**6.3 Service.** Cluster `cloudproj` > Services > Create:
- Compute: **Launch type** → FARGATE, platform version LATEST.
- Application type **Service**, family `cloudproj-fargate-worker` revision 1, service name `fargate-worker`, desired tasks **1**.
- Networking: default VPC, keep only **public** subnets, *Create a new security group* `cloudproj-worker-sg` with **no inbound rules** (delete the default HTTP rule), keep the default outbound "all traffic". **Public IP: ON**.
- Load balancing: **none**. Service auto scaling: **off** (that's the later scaling experiment).

*Why public subnet + public IP:* the task must reach ECR, S3, SQS and CloudWatch. The alternatives are a NAT gateway (billed every hour, more than the whole project) or several VPC endpoints. The public IP costs a small hourly fee, which goes in the cost model. No inbound rules means nothing can connect to the task.

Wait until the task shows **RUNNING**, then open its *Logs* tab. You should see `"status": "worker_started"`.

> If it fails: open the service's **Events** tab and the stopped task's *Stopped reason*. `CannotPullContainerError` means it has no route to ECR (check public IP and subnet) or the execution role is wrong. `ResourceInitializationError … logs` means the log group name is wrong.

---

## 7. Lambda path

**7.1 Function.** Lambda > Create function > **Container image**:
- Name `cloudproj-image-lambda`. Image: *Browse images* → `image-worker-lambda`, tag `v1`. Architecture **x86_64**.
- Permissions: *Use an existing role* → `cloudproj-lambda`.

The console adds a repository policy to `image-worker-lambda` so Lambda can pull the image. If it reports it can't do that, add a repository policy in ECR allowing principal `lambda.amazonaws.com` the actions `ecr:BatchGetImage` and `ecr:GetDownloadUrlForLayer`.

**7.2 Configuration.** Configuration > General configuration > Edit: Memory **1024 MB**, Timeout **1 min**, ephemeral storage 512 MB. Then Configuration > Environment variables: `BACKEND=lambda`, `INPUT_BUCKET`, `OUTPUT_BUCKET` (no queue URL; Lambda receives the messages for you). Then Configuration > Monitoring and operations tools > Logging configuration: confirm the log group is `/aws/lambda/cloudproj-image-lambda`.

*Why 1024 MB:* Lambda gives CPU in proportion to memory, so this setting is also your CPU choice. Disclose that in the report, because it isn't the same as Fargate's 0.5 vCPU.

**7.3 Trigger (event source mapping).** Add trigger > **SQS** > `lambda-jobs`:
- Batch size **1**, batch window **0**. *Why:* one image per invocation, matching Fargate's one image per loop.
- **Report batch item failures: ON**. *Why:* the handler returns only the failed message IDs, so successes in a batch are never re-run.
- **Maximum concurrency: 2**. That's the lowest value the setting accepts.

> **Fairness decision for you:** the baseline then compares 1 Fargate task against up to 2 Lambda executions. You can either (a) report it as-is, (b) run the Fargate baseline with desired tasks = 2, or (c) set the function's *reserved concurrency* to 1. Option (c) causes throttles, which make SQS retries and DLQ moves more likely, and new accounts often can't reserve concurrency at all. I recommend (b) for the head-to-head run, with 1 vs 1 kept as a separate "minimum capacity" observation.

---

## 8. Smoke tests

Use any small JPEG or PNG (a phone photo is fine; check it isn't private).

1. **Success, both paths.** In the input bucket, *Create folder* `fargate/smoke/` and upload `img-001.jpg` there. Do the same under `lambda/smoke/`.
2. **Watch it move.** In SQS the "Messages available" count goes up briefly. Workers are fast, so it may already be 0 when you look. In CloudWatch Logs, find `"status": "succeeded"` in `/ecs/cloudproj-fargate` and `/aws/lambda/cloudproj-image-lambda`, and note the `job` value.
3. **Check outputs.** In the output bucket, open `fargate/results/<job>.json` and `lambda/results/<job>.json`. They should contain `uploaded_at`, `started_at`, `committed_at`, `processing_ms`, dimensions and byte counts, and point at `thumbnail.jpg` (256 px edge) and `resized.jpg` (≤ 1600 px) under `…/attempts/`. Download both images and look at them.
4. **Rejection.** Upload a `.txt` file renamed to `bad.jpg` under each prefix. The manifest should show `"status": "rejected", "reason": "image cannot be decoded"`. The message is deleted (rejections are terminal).
5. **Duplicate.** Upload the *same file to the same key* again (`fargate/smoke/img-001.jpg`). This is the one deliberate exception to the no-overwrite rule. S3 sends a new event for the same key, so it gets the same job ID. The log should say `"status": "duplicate"`, and `results/<job>.json` is left unchanged. That's requirement F7.

Take **screenshots** of steps 2–4 now. They're your backup for the seminar if the classroom network fails.

### Troubleshooting

| Symptom | Where to look / cause |
| --- | --- |
| Queue count stays > 0, no logs | Fargate: task not RUNNING (service Events). Lambda: trigger disabled or not added. |
| Logs show `AccessDenied` | Role policy: the bucket name or prefix doesn't match the key you uploaded (`fargate/…` vs `lambda/…`). |
| `unexpected bucket or key` | A file went to the wrong prefix, or the env vars hold the wrong bucket. The message retries 5× and then moves to the DLQ. |
| Messages piling up in a DLQ | Read a message there (*Poll for messages*); the job's log line has the stack trace. |
| Lambda "image manifest … not supported" | Rebuild with `--provenance=false` and push a **new** tag (`v2`; tags are immutable), then update the function's image. |
| Everything worked, now sudden Access Denied | Check spend status in AWS Settings > Billing and spend limits (paid plan). |

---

## 9. Pausing and cleanup

**Between sessions (keeps everything):**
- ECS > `fargate-worker` > Update service > Desired tasks **0**. This stops the only resource that bills by time. If you later enable auto scaling, set its *minimum* to 0 first, otherwise it starts the task again.
- Lambda costs nothing while idle. To make sure test uploads don't get processed, disable the SQS trigger (Configuration > Triggers > Edit > uncheck *Activate trigger*).
- Before the next session, set desired tasks back to 1 (or 2) and re-enable the trigger.

**After the final demo (save logs, screenshots and manifests first):** delete in this order:
1. ECS service, then the cluster.
2. Lambda function.
3. ECR images and repositories.
4. SQS queues.
5. Log groups.
6. Empty both buckets, then delete them.
7. IAM roles and the security group.

Use the `Project = cloud-image-proc` tag in Resource Groups > Tag Editor to check nothing is left.

---

## What changed from `seminar/demo/`

`seminar/demo/` stays as the minimal Fargate-only walkthrough. This setup replaces it for the project. The differences:
- Two backends, each with its own prefix, queue and DLQ.
- Shared `common/` code.
- Richer manifests with timestamps (the latency equations need them).
- Graceful SIGTERM handling in the Fargate worker.
- Lambda partial-batch failure reporting.
- Pinned dependency versions.

Not yet built (proposal stages 4–5, needed before the experiments):
- Visibility-timeout extension during long jobs, and ECS task protection. Both matter once auto scaling is on.
- The upload/status/benchmark CLI.
- Terraform, so this console setup can be reproduced from the repository.
