# Pinned verifier images

These definitions build three OCI artifacts:

1. an immutable shared Solver payload;
2. a GNATprove image containing a locally supplied SPARK distribution and Libadalang build;
3. a Creusot image built through opam and Creusot's `INSTALL`, with pinned Why3, Why3find, Rust, and the name-resolved extraction rustc driver.

No SPARK archive, license, credential, or Solver binary belongs in Git. `images/build.py` verifies every local archive before Podman starts and passes archives through build-secret mounts, never through the build context or an image layer.

## Materialize a release

Copy `release-manifest.template.json` outside the template name, replace every placeholder, set `approval_status` to `approved` after review, and use immutable base-image references. A scored build rejects templates, placeholders, mutable base tags, abbreviated opam repository commits, missing archives, and hash mismatches.

```text
python images/build.py validate --manifest /path/to/release.json --scored
python images/build.py build \
  --manifest /path/to/release.json \
  --registry-prefix registry.example/scbench \
  --output /path/to/release-lock.json \
  --input solver_payload=/secure/solver-payload.tar \
  --input spark_distribution=/secure/spark-distribution.tar \
  --input libadalang_build=/secure/libadalang-build.tar \
  --input creusot_source=/secure/creusot-source.tar \
  --input resolved_extraction_driver=/secure/resolved-driver.tar \
  --scored
```

Podman and Skopeo must already be authenticated to the target registry. The script does not accept registry credentials on its command line. An `approved-source` pin still must be downloaded to a local file before the build; the recorded HTTPS URL documents provenance while the mandatory SHA-256 authenticates the supplied bytes.

The output lock records the raw multi-architecture index digest, each selected platform-manifest digest, and the expected executable/runtime-closure identities used to populate Experiment Configuration. The platform manifest is the execution identity. The index digest only records how the platform manifest was selected.

## Shared Solver payload contract

The Solver archive uses container-root paths, for example `opt/scbench/solvers/bin/cvc5`. Every executable and runtime-closure file declared in the release manifest must be a regular archive member with the recorded hash. Links, devices, absolute paths, traversal paths, omitted files, and non-executable Solver entries are rejected. The same payload image is copied into both verifier images.

## Fixture capture

`scbench.adapters.capture` executes all scenarios from a checked `FixtureSuite` in an immutable `name@sha256:digest` image with networking disabled. A capability passes only when its scenario succeeds and its result artifact explicitly affirms the matching probe. Runtime-closure probes must cover every shared Solver and must include Colibri. Golden bundles redact configured secrets and sensitive environment values before hashing and publication.

Real fixture capture and `pytest -m containers` require the approved release manifest, both published image references, Podman, and the proprietary SPARK archive used to build the GNATprove image. The tests state the exact missing prerequisite when they skip.
