# Pinned-container end-to-end tests

Task 29 is an opt-in, fail-closed suite. It never substitutes the fake adapter, an
in-memory store, a mutable image tag, or emulated hardware for study infrastructure.
Every test has the `containers`, `postgres`, and `linux_host` markers.

## Required environment

Set all of these variables together. Setting only a subset is treated as a test
setup error. When none are set, collection skips the whole suite with one exact,
consolidated reason that lists every missing prerequisite.

| Variable | Meaning |
| --- | --- |
| `SCBENCH_POSTGRES18_DSN` | DSN for an empty, explicitly disposable PostgreSQL 18+ database. The suite creates and drops the `results_store` and `operations` schemas. |
| `SCBENCH_RELEASE_MANIFEST` | Path to an approved, fully materialized image release manifest. |
| `SCBENCH_GNATPROVE_IMAGE` | Exact GNATprove `name@sha256:...` platform-image reference. |
| `SCBENCH_CREUSOT_IMAGE` | Exact Creusot `name@sha256:...` platform-image reference. |
| `SCBENCH_GNATPROVE_FIXTURE_ROOT` | Read-only root of the pinned GNATprove fixture tasks. |
| `SCBENCH_CREUSOT_FIXTURE_ROOT` | Read-only root of the pinned Creusot fixture tasks. |
| `SCBENCH_E2E_SCENARIO` | Path to the non-secret Task 29 command/fixture descriptor described below. |
| `SCBENCH_E2E_HARDWARE_CLASS` | Path to the approved hardware-class JSON object. Every declared attribute must equal the measured Linux host attribute. |

`SCBENCH_CONTAINER_PLATFORM` is optional and defaults to `linux/amd64`.

Do not put credentials, DSNs, image digests, or proprietary fixture contents in
this directory. CI supplies them out of band.

## Scenario descriptor

The descriptor has `schema_version: "scbench-task29-e2e-v1"`, `minimum_mutations`
(an integer of at least one), and `tracks` entries for `1`, `2`, `3`, `4`, and
`7`. Each track entry contains a relative fixture directory for both tools and
commands for `normal`, `sweep`, `control`, `mutation`, `change_request`,
`performance`, and `reproduction`. Commands are JSON arrays, never shell text.
The mutation value is a list of command arrays whose length must be at least
`minimum_mutations`.

The `negative` object contains `forged_proof`, with `build_command`,
`prove_command`, and the relative proving-output directory, plus
`uncataloged_justification`, with a command that emits
`.scbench/uncataloged-justification.json`. This keeps release-sensitive command
syntax and fixture names outside the test code while all execution still occurs
inside the exact pinned images with networking disabled.

The suite verifies the approved release, image digest references, Podman service,
shared Solver executable and runtime-closure bytes in both images, PostgreSQL
version and emptiness, fixture shape, descriptor shape, and exact scored-host
attributes before the first test runs.
