# syntax=docker/dockerfile:1.7
ARG BASE_IMAGE
ARG SOLVER_PAYLOAD_IMAGE
FROM ${SOLVER_PAYLOAD_IMAGE} AS solvers
FROM ${BASE_IMAGE}
ARG CREUSOT_SOURCE_SHA256
ARG CREUSOT_VERSION
ENV DEBIAN_FRONTEND=noninteractive OPAMYES=1 OPAMCONFIRMLEVEL=unsafe-yes
RUN apt-get update && apt-get install -y --no-install-recommends \
      opam bubblewrap libgmp-dev pkg-config unzip rsync ca-certificates && \
    rm -rf /var/lib/apt/lists/*
COPY --from=solvers /opt/scbench/solvers /opt/scbench/solvers
ENV PATH="/opt/scbench/solvers/bin:${PATH}"
RUN --mount=type=secret,id=creusot_source,required=true \
    test "${CREUSOT_VERSION}" = "0.16.0" && \
    printf '%s  %s\n' "${CREUSOT_SOURCE_SHA256}" /run/secrets/creusot_source | sha256sum --check --strict && \
    mkdir -p /opt/scbench/src/creusot && \
    tar --extract --gzip --file=/run/secrets/creusot_source --directory=/opt/scbench/src/creusot --no-same-owner
WORKDIR /opt/scbench/src/creusot
RUN rustup toolchain install nightly-2026-10-26 --profile minimal \
      --component rustc-dev --component llvm-tools --component rustfmt && \
    opam init --bare --disable-sandboxing --no-setup && \
    opam --cli=2.1 var --global in-creusot-ci=true && \
    ./INSTALL --external z3 --external cvc5
ENV PATH="/root/.local/bin:/root/.local/share/creusot/bin:/opt/scbench/solvers/bin:${PATH}"
LABEL org.scbench.tool="Creusot" org.scbench.tool.version="0.16.0"
RUN cargo creusot --version && why3 --version && why3find --version && cvc5 --version && z3 --version
