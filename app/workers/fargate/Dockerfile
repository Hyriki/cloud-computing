# Build from the workers/ folder:  docker build -f fargate/Dockerfile .
# Same image as Docker Hub's python:3.12-slim, pulled from ECR Public to avoid
# Docker Hub's anonymous pull limits on shared build machines.
FROM public.ecr.aws/docker/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY common/ common/
COPY fargate/worker.py .
# Make the code readable by the non-root user, whatever the permissions on the build machine were.
RUN chmod -R a+rX /app && useradd --create-home worker
USER worker
CMD ["python", "worker.py"]
