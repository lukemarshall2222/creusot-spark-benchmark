# syntax=docker/dockerfile:1.7
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG SOLVER_PAYLOAD_SHA256
RUN --mount=type=secret,id=solver_payload,required=true \
    test -n "${SOLVER_PAYLOAD_SHA256}" && \
    printf '%s  %s\n' "${SOLVER_PAYLOAD_SHA256}" /run/secrets/solver_payload | sha256sum --check --strict && \
    tar --extract --gzip --file=/run/secrets/solver_payload --directory=/ --no-same-owner --no-same-permissions && \
    test -x /opt/scbench/solvers/bin/cvc5 && test -x /opt/scbench/solvers/bin/z3
ENV PATH="/opt/scbench/solvers/bin:${PATH}"
RUN cvc5 --version && z3 --version
