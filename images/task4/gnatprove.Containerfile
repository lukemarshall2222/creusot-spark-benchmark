# syntax=docker/dockerfile:1.7
ARG BASE_IMAGE
ARG SOLVER_PAYLOAD_IMAGE
FROM ${SOLVER_PAYLOAD_IMAGE} AS solvers
FROM ${BASE_IMAGE}
ARG GNATPROVE_ARCHIVE_SHA256
ARG GNATPROVE_VERSION
RUN --mount=type=secret,id=gnatprove_archive,required=true \
    test "${GNATPROVE_VERSION}" = "16.2.0" && \
    printf '%s  %s\n' "${GNATPROVE_ARCHIVE_SHA256}" /run/secrets/gnatprove_archive | sha256sum --check --strict && \
    mkdir -p /opt/scbench/gnatprove && \
    tar --extract --gzip --file=/run/secrets/gnatprove_archive --directory=/opt/scbench/gnatprove --strip-components=1 --no-same-owner && \
    test -x /opt/scbench/gnatprove/bin/gnatprove
COPY --from=solvers /opt/scbench/solvers /opt/scbench/solvers
ENV PATH="/opt/scbench/gnatprove/bin:/opt/scbench/solvers/bin:${PATH}"
LABEL org.scbench.tool="GNATprove" org.scbench.tool.version="16.2.0"
RUN gnatprove --version && cvc5 --version && z3 --version
