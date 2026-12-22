# syntax=docker/dockerfile:1.7
ARG BASE_IMAGE
ARG SOLVER_PAYLOAD_IMAGE
FROM ${SOLVER_PAYLOAD_IMAGE} AS solvers
FROM ${BASE_IMAGE} AS build
ARG CREUSOT_SOURCE_SHA256
ARG CREUSOT_VERSION
ARG RUST_NIGHTLY_MANIFEST_SHA256=30a8f28734cd228b77408dd728e623979ab7fca40cb6e49bcdb0b081f1314f64
ARG OPAM_REPOSITORY_SHA256=19c6875b1b784109726b46baa848e8547b4d680fedeeb2586704f498f3478d5c
# The base image records this snapshot in debian.sources. Use it directly so
# package resolution cannot drift after the image definition is frozen.
ARG DEBIAN_SNAPSHOT=20251208T000000Z
ARG LIBFLINT_DEV_VERSION=3.1.3-2
ENV DEBIAN_FRONTEND=noninteractive OPAMYES=1 OPAMCONFIRMLEVEL=unsafe-yes
RUN sed -i \
      -e "s|http://deb.debian.org/debian-security|http://snapshot.debian.org/archive/debian-security/${DEBIAN_SNAPSHOT}|" \
      -e "s|http://deb.debian.org/debian|http://snapshot.debian.org/archive/debian/${DEBIAN_SNAPSHOT}|" \
      /etc/apt/sources.list.d/debian.sources && \
    printf 'Acquire::Check-Valid-Until "false";\n' > /etc/apt/apt.conf.d/99snapshot && \
    apt-get update && apt-get install -y --no-install-recommends \
      opam bubblewrap libgmp-dev "libflint-dev=${LIBFLINT_DEV_VERSION}" \
      pkg-config unzip rsync ca-certificates && \
    rm -rf /var/lib/apt/lists/*
COPY --from=solvers /opt/scbench/solvers /opt/scbench/solvers
ENV PATH="/opt/scbench/solvers/bin:${PATH}"
RUN --mount=type=secret,id=creusot_source,required=true \
    --mount=type=secret,id=rust_nightly_manifest,required=true \
    --mount=type=secret,id=opam_repository,required=true \
    test "${CREUSOT_VERSION}" = "0.16.0" && \
    printf '%s  %s\n' "${CREUSOT_SOURCE_SHA256}" /run/secrets/creusot_source | sha256sum --check --strict && \
    printf '%s  %s\n' "${RUST_NIGHTLY_MANIFEST_SHA256}" /run/secrets/rust_nightly_manifest | sha256sum --check --strict && \
    printf '%s  %s\n' "${OPAM_REPOSITORY_SHA256}" /run/secrets/opam_repository | sha256sum --check --strict && \
    mkdir -p /opt/scbench/src/creusot /opt/scbench/build/opam-repository && \
    tar --extract --gzip --file=/run/secrets/creusot_source \
      --directory=/opt/scbench/src/creusot --strip-components=1 --no-same-owner && \
    tar --extract --gzip --file=/run/secrets/opam_repository \
      --directory=/opt/scbench/build/opam-repository --strip-components=1 --no-same-owner && \
    rustup toolchain install nightly-2026-10-26 --profile minimal \
      --component rustc-dev --component llvm-tools --component rustfmt && \
    cp /run/secrets/rust_nightly_manifest \
      /usr/local/rustup/toolchains/nightly-2026-10-26-aarch64-unknown-linux-gnu/lib/rustlib/multirust-channel-manifest.toml && \
    opam init --bare --disable-sandboxing --no-setup default /opt/scbench/build/opam-repository && \
    opam --cli=2.1 var --global in-creusot-ci=true && \
    cd /opt/scbench/src/creusot && ./INSTALL --external z3 --external cvc5
ENV PATH="/root/.local/bin:/root/.local/share/creusot/bin:/opt/scbench/solvers/bin:${PATH}"
RUN rm -rf \
      /opt/scbench/build \
      /opt/scbench/src/creusot/target \
      /root/.cache \
      /root/.opam \
      /usr/local/cargo/.global-cache \
      /var/cache/apt/* \
      /var/log/apt/* \
      /var/log/dpkg.log && \
    find /root/.local/share/creusot -type d \
      \( -path '*/.opam-switch/build' -o -path '*/.opam-switch/sources' \) \
      -prune -exec rm -rf '{}' + && \
    find /root/.local /usr/local/cargo -type d -name .git \
      -prune -exec rm -rf '{}' + && \
    find /root/.local -type f \
      \( -name '*.changes' -o -name '*.cmt' -o -name '*.cmti' \) -delete && \
    find /bin /etc /home /lib /opt /root /sbin /srv /tmp /usr /var \
      -xdev -exec touch -h --date='@0' '{}' +

# Copy the normalized runtime closure into one deterministic root filesystem
# layer. Build with --timestamp 0 so OCI config and empty RUN layers are stable.
FROM scratch
COPY --from=build / /
ENV RUSTUP_HOME=/usr/local/rustup \
    CARGO_HOME=/usr/local/cargo \
    PATH="/root/.local/bin:/root/.local/share/creusot/bin:/opt/scbench/solvers/bin:/usr/local/cargo/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
WORKDIR /opt/scbench/src/creusot
LABEL org.scbench.tool="Creusot" org.scbench.tool.version="0.16.0"
RUN test -x /usr/local/cargo/bin/cargo-creusot && \
    why3 --version && why3find --version && cvc5 --version && z3 --version
