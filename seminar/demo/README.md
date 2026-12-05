# Demo seminar: S3 -> SQS -> ECS Fargate -> S3

Day la ban demo nho cho seminar AWS Fargate. Worker doc thong bao upload anh tu SQS, lay anh goc trong S3, tao thumbnail va anh thu nho, sau do ghi ket qua vao bucket output. Chua co Lambda, autoscaling, hay benchmark; nhung phan do thuoc mini-project sau khi demo Fargate chay on dinh.

## 0. Chuan bi

Co the lam trong AWS Management Console va CloudShell tren trinh duyet; khong can cai Docker/AWS CLI tren may ca nhan. Can quyen tao S3, SQS, ECR, ECS, IAM role, CloudWatch Logs, VPC security group. CloudShell cung cap phien CLI da dang nhap. Kiem tra `aws sts get-caller-identity` trong CloudShell truoc khi lam.

Selected Region cua project nay la **Asia Pacific (Sydney), `ap-southeast-2`**. Xac nhan tai AWS Settings > View all projects > Overview > Additional Info > Region. Moi tai nguyen Regional trong huong dan nay phai o Region do. Project dang o Free; xem AWS Settings > Billing de theo doi chi phi. ECS, ECR, S3, SQS va CloudWatch co the phat sinh chi phi. Khong de task chay qua dem neu chi can demo.

Dat cac ten sau cho toan bo huong dan (thay `<id-rieng>` bang mot hau to duy nhat):

| Tai nguyen | Ten goi y |
| --- | --- |
| Input S3 bucket | `seminar-fargate-input-<id-rieng>` |
| Output S3 bucket | `seminar-fargate-output-<id-rieng>` |
| Main SQS queue | `seminar-fargate-jobs` |
| DLQ | `seminar-fargate-dlq` |
| ECR repository | `seminar-fargate-worker` |
| ECS cluster | `seminar-fargate` |
| ECS service | `image-worker` |
| CloudWatch log group | `/ecs/seminar-fargate-worker` |

S3 bucket name phai duy nhat toan cuc. De **Block all public access** va encryption mac dinh bat. Dung hai bucket rieng de output khong tao vong lap event.

## 1. Tao SQS queues

Trong AWS Management Console, chon dung selected Region > SQS > Create queue:

1. Tao Standard queue `seminar-fargate-dlq`.
2. Tao Standard queue `seminar-fargate-jobs`: Visibility timeout 5 minutes, Receive message wait time 20 seconds. Bat Dead-letter queue, chon DLQ tren, `Maximum receives = 5`.
3. Ghi lai main queue URL va ARN. Ghi lai AWS project ID tu ket qua `aws sts get-caller-identity`.

S3 can duoc phep gui notification vao main queue. Trong main queue > Access policy > Edit, them statement duoi day vao `Statement` (giu lai policy hien co neu co), thay bucket ARN, queue ARN, project ID:

```json
{
  "Sid": "AllowS3NotificationFromInputBucket",
  "Effect": "Allow",
  "Principal": {"Service": "s3.amazonaws.com"},
  "Action": "sqs:SendMessage",
  "Resource": "<main-queue-arn>",
  "Condition": {
    "ArnEquals": {"aws:SourceArn": "arn:aws:s3:::seminar-fargate-input-<id-rieng>"},
    "StringEquals": {"aws:SourceAccount": "<project-id>"}
  }
}
```

## 2. Tao S3 buckets va event

Trong S3 > Create bucket, tao input va output bucket tai selected Region. De bucket private.

Trong input bucket > Properties > Event notifications > Create event notification:

- Name: `new-image`
- Prefix: `incoming/`
- Event type: `All object create events`
- Destination: `SQS queue` > `seminar-fargate-jobs`

Upload anh vao `incoming/<ten-duy-nhat>.jpg` hoac `.png`. Dung key moi cho moi job; khong ghi de file cu, vi demo dung key lam dinh danh job.

## 3. Tao ECR image

Trong ECR > Private repositories > Create repository, tao `seminar-fargate-worker`. De repository private. Nen bat basic image scanning va immutability cho tag phien ban. Lay repository URI trong trang chi tiet ECR.

Trong AWS Console, mo CloudShell o `ap-southeast-2`. O may ca nhan, tai [source.zip](./source.zip), sau do trong CloudShell chon **Actions > Upload file** va chon `source.zip`. AWS huong dan cach upload file va build Docker image trong CloudShell. Neu `docker --version` khong chay duoc, thu khoi dong lai CloudShell.

Trong CloudShell, thay `YOUR_PROJECT_ID` bang chuoi 12 chu so trong ket qua `aws sts get-caller-identity`:

```bash
export AWS_REGION="ap-southeast-2"
export PROJECT_ID="YOUR_PROJECT_ID"
export ECR_URI="${PROJECT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/seminar-fargate-worker"
mkdir -p ~/seminar-fargate-worker
unzip ~/source.zip -d ~/seminar-fargate-worker
cd ~/seminar-fargate-worker
docker --version
docker build --platform linux/amd64 -t seminar-fargate-worker:v1 .
aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "${PROJECT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"
docker tag seminar-fargate-worker:v1 "${ECR_URI}:v1"
docker push "${ECR_URI}:v1"
```

Ghi lai image URI va digest cua image.

## 4. Tao hai IAM role cho ECS task

Trong IAM > Roles, tao **execution role** cho ECS task (`ecs-tasks.amazonaws.com`) va gan AWS managed policy `AmazonECSTaskExecutionRolePolicy`. Role nay de ECS keo image tu ECR va ghi CloudWatch Logs.

Tao **task role** rieng, cung trust principal `ecs-tasks.amazonaws.com`. Gan custom permission policy voi cac quyen:

- `sqs:ReceiveMessage`, `sqs:DeleteMessage` tren ARN cua main queue.
- `s3:GetObject` tren `arn:aws:s3:::seminar-fargate-input-<id-rieng>/incoming/*`.
- `s3:PutObject` tren `arn:aws:s3:::seminar-fargate-output-<id-rieng>/results/*`.
- `s3:PutObject` tren `arn:aws:s3:::seminar-fargate-output-<id-rieng>/attempts/*`.

Worker dung S3 conditional `PutObject` de mot job chi co mot manifest cam ket. Khong gan AdministratorAccess hay access key vao container. Khong tao IAM role cho team member; hai role nay chi danh cho service.

Mau permission policy de dan vao IAM > Create policy > JSON (thay `<project-id>`, `<id-rieng>`):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ReadAndAcknowledgeJobs",
      "Effect": "Allow",
      "Action": ["sqs:ReceiveMessage", "sqs:DeleteMessage"],
      "Resource": "arn:aws:sqs:ap-southeast-2:<project-id>:seminar-fargate-jobs"
    },
    {
      "Sid": "ReadInputs",
      "Effect": "Allow",
      "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::seminar-fargate-input-<id-rieng>/incoming/*"
    },
    {
      "Sid": "WriteManifests",
      "Effect": "Allow",
      "Action": "s3:PutObject",
      "Resource": "arn:aws:s3:::seminar-fargate-output-<id-rieng>/results/*"
    },
    {
      "Sid": "WriteAttemptOutputs",
      "Effect": "Allow",
      "Action": "s3:PutObject",
      "Resource": "arn:aws:s3:::seminar-fargate-output-<id-rieng>/attempts/*"
    }
  ]
}
```

## 5. Tao log group

CloudWatch > Logs > Log groups > Create log group: `/ecs/seminar-fargate-worker`. Dat retention 7 days cho demo.

## 6. Tao ECS task va service

Trong ECS > Clusters > Create cluster, tao `seminar-fargate`, co the dung default VPC. Trong Task definitions > Create new task definition:

- Family: `seminar-fargate-worker`
- Infrastructure: AWS Fargate; Linux / x86-64
- CPU: 0.5 vCPU; Memory: 1 GiB
- Task execution role: execution role o buoc 4
- Task role: task role o buoc 4
- Container image: image URI `:v1` tu ECR; container essential
- Khong khai bao port mapping, vi day la queue worker
- Environment variables: `INPUT_BUCKET`, `OUTPUT_BUCKET`, `QUEUE_URL` voi gia tri that
- Logging: `awslogs`, log group `/ecs/seminar-fargate-worker`, selected Region, stream prefix `worker`

Tao service trong cluster: Fargate, task definition tren, desired tasks `1`, service name `image-worker`. Chon public subnet cua default VPC co route ra Internet, `Assign public IP = ENABLED`. Security group khong co inbound rule; outbound cho phep truy cap AWS APIs. Khong tao load balancer. Public IPv4 co the tinh phi; phuong an private subnet voi VPC endpoints/NAT phuc tap va co the ton hon cho demo ngan.

Cho task den trang thai `RUNNING`, xem ECS service Events va CloudWatch Logs. Log dau tien phai co `worker_started`.

## 7. Kiem tra demo

1. Trong S3 input bucket, Upload mot JPEG/PNG nho vao key `incoming/demo-001.jpg`.
2. Mo SQS main queue va xem so message cho xu ly. Neu worker nhanh, queue co the ve 0 truoc khi ban thay.
3. Mo CloudWatch log stream. Tim dong `succeeded` va `job` ID.
4. Mo output bucket: `results/<job-id>.json` la manifest. Trong JSON co duong dan `thumbnail_key` va `resized_key`; mo hai object do de xem anh.
5. Upload anh thu hai voi key moi de lap lai. Co the upload file `.txt` vao `incoming/` de demo `rejected` (khong duoc xu ly thanh anh).

Neu khong chay: `ECS Events` cho biet loi launch/image/network; log group cho biet loi worker; main queue/DLQ cho biet job dang doi hay bi retry. Neu event notification khong tao duoc, kiem tra queue access policy va Region. Neu `AccessDenied`, kiem tra task role va bucket prefix. Neu truoc do thao tac duoc nhung dot ngot `Access Denied`, xem spend status trong AWS Settings > Billing va spend limit (neu Paid).

## 8. Trinh bay va don dep

Kich ban seminar: cho xem ECR image -> task definition -> ECS task `RUNNING` -> upload anh -> SQS -> CloudWatch log -> output S3. Ghi san video va chup anh man hinh cua mot lan chay thanh cong, de van demo duoc khi mang lop hoc yeu.

Sau buoi demo, neu khong can giu live system, vao ECS service > Update > Desired tasks `0`, cho task dung. Neu co autoscaling thi giam/tat minimum capacity truoc; demo nay chua bat autoscaling. Khi khong can nua, xoa service, cluster, ECR image/repository, queues, log group, va lam rong/xoa hai S3 buckets. Luu lai anh va log can dung cho bao cao truoc khi xoa. Neu can giu demo cho buoi sau, giu tai nguyen nhung de desired tasks bang 0 khi khong su dung.

## Tai lieu AWS

- ECS Fargate getting started: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/getting-started-fargate.html
- S3 event notifications: https://docs.aws.amazon.com/AmazonS3/latest/userguide/enable-event-notifications.html
- S3 -> SQS queue policy: https://docs.aws.amazon.com/AmazonS3/latest/userguide/grant-destinations-permissions-to-s3.html
- ECS task execution role: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task_execution_IAM_role.html
- ECS task IAM role: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-iam-roles.html
- Build Docker image trong CloudShell: https://docs.aws.amazon.com/cloudshell/latest/userguide/tutorial-docker-cli.html
- Upload ZIP vao CloudShell: https://docs.aws.amazon.com/cloudshell/latest/userguide/multiple-files-upload-download.html
