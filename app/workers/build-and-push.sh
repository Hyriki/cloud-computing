#!/usr/bin/env bash
# Build both worker images on your Mac and push them to ECR.
# Usage (from this folder):  ./build-and-push.sh v1
# Use a new tag (v2, v3, ...) for every rebuild: the ECR repositories use immutable tags.
set -euo pipefail

TAG="${1:-v1}"
PROJECT_ID="308413201516"
export AWS_REGION="ap-southeast-2"
REGISTRY="${PROJECT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"

cd "$(dirname "$0")"

echo "== Checking tools"
command -v docker >/dev/null || { echo "Docker not found: install Docker Desktop and open it."; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker Desktop is not running: open it and wait for 'Engine running'."; exit 1; }
command -v aws >/dev/null || { echo "AWS CLI not found: install AWSCLIV2.pkg."; exit 1; }

echo "== Checking AWS sign-in"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text 2>/dev/null) \
  || { echo "Not signed in: run  aws login --region ap-southeast-2"; exit 1; }
[ "$ACCOUNT" = "$PROJECT_ID" ] || { echo "Signed in to $ACCOUNT, expected $PROJECT_ID."; exit 1; }

echo "== Logging Docker in to ECR"
aws ecr get-login-password | docker login --username AWS --password-stdin "$REGISTRY"

for b in fargate lambda; do
  IMAGE="${REGISTRY}/image-worker-${b}:${TAG}"
  echo "== Building $IMAGE"
  docker build --platform linux/amd64 --provenance=false -f "${b}/Dockerfile" -t "$IMAGE" .
  echo "== Pushing $IMAGE"
  docker push "$IMAGE"
done

echo "== Done. Image digests (copy into your experiment notes):"
for b in fargate lambda; do
  printf '%s:%s  ' "image-worker-${b}" "$TAG"
  aws ecr describe-images --repository-name "image-worker-${b}" --image-ids imageTag="$TAG" \
    --query 'imageDetails[0].imageDigest' --output text
done
