ARG PYTHON_IMAGE=python:3.13.11-slim-bookworm
FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --gid 10001 scbench \
    && useradd --uid 10001 --gid 10001 --create-home scbench \
    && install -d -o 10001 -g 10001 /var/lib/scbench-worker
WORKDIR /opt/scbench
COPY deploy/study/worker-requirements.txt /tmp/worker-requirements.txt
RUN python -m pip install --no-cache-dir --requirement /tmp/worker-requirements.txt
COPY pyproject.toml ./
COPY src ./src
RUN python -m pip install --no-cache-dir --no-deps .

USER 10001:10001
EXPOSE 7443
ENTRYPOINT ["scbench", "worker"]
CMD ["serve"]
