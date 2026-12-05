# Build from the workers/ folder:  docker build -f lambda/Dockerfile .
FROM public.ecr.aws/lambda/python:3.12

COPY requirements.txt ${LAMBDA_TASK_ROOT}/
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements.txt
COPY common/ ${LAMBDA_TASK_ROOT}/common/
COPY lambda/handler.py ${LAMBDA_TASK_ROOT}/
# Lambda runs the code as a non-root user, so it must be world-readable.
RUN chmod -R a+rX ${LAMBDA_TASK_ROOT}
CMD ["handler.handler"]
