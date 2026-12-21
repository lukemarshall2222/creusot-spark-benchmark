#!/usr/bin/env python3
"""Validate, build, publish, and lock the pinned verifier images.

No archive path is added to an OCI build context. Podman receives verified
inputs only as build secrets, and a build stops before Podman if any input is
missing or has the wrong digest.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from scbench.imagebuild import (  # noqa: E402
    ImageManifestError,
    build_lock,
    load_release_manifest,
    require_materialized_release,
    verify_local_inputs,
    verify_solver_payload_archive,
    write_build_lock,
)


def _inputs(values: list[str]) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for value in values:
        if "=" not in value:
            raise ImageManifestError("--input values must use INPUT_ID=PATH")
        input_id, raw_path = value.split("=", 1)
        if not input_id or not raw_path or input_id in result:
            raise ImageManifestError(f"invalid or duplicate build input {value!r}")
        result[input_id] = Path(raw_path)
    return result


def _run(argv: list[str], *, capture: bool = False) -> bytes:
    try:
        completed = subprocess.run(
            argv,
            check=True,
            capture_output=capture,
        )
    except FileNotFoundError as error:
        raise ImageManifestError(f"required executable {argv[0]!r} is unavailable") from error
    except subprocess.CalledProcessError as error:
        raise ImageManifestError(
            f"external image command {argv[0]!r} failed with status {error.returncode}"
        ) from error
    return completed.stdout if capture else b""


def _secret(input_id: str, inputs: dict[str, Path]) -> str:
    return f"id={input_id},src={inputs[input_id]}"


def _build_manifest(
    *,
    local_name: str,
    containerfile: Path,
    platforms: tuple[str, ...],
    secrets: tuple[str, ...],
    build_args: dict[str, str],
) -> None:
    argv = [
        "podman",
        "build",
        "--pull=never",
        "--network=default",
        "--platform",
        ",".join(platforms),
        "--manifest",
        local_name,
        "--file",
        str(containerfile),
    ]
    for secret in secrets:
        argv.extend(("--secret", secret))
    for name, value in sorted(build_args.items()):
        argv.extend(("--build-arg", f"{name}={value}"))
    argv.append(str(ROOT))
    _run(argv)


def _publish(local_name: str, destination: str) -> bytes:
    _run(["podman", "manifest", "push", "--all", local_name, f"docker://{destination}"])
    return _run(["skopeo", "inspect", "--raw", f"docker://{destination}"], capture=True)


def command_validate(args: argparse.Namespace) -> None:
    manifest = load_release_manifest(args.manifest)
    require_materialized_release(manifest, scored=args.scored)
    print(f"validated {manifest.release_id}")


def command_build(args: argparse.Namespace) -> None:
    if shutil.which("podman") is None:
        raise ImageManifestError("Podman is required to build pinned images")
    if shutil.which("skopeo") is None:
        raise ImageManifestError("Skopeo is required to record raw OCI descriptor digests")
    manifest = load_release_manifest(args.manifest)
    require_materialized_release(manifest, scored=args.scored)
    inputs = verify_local_inputs(manifest, _inputs(args.input))
    verify_solver_payload_archive(manifest, inputs[manifest.solver_payload.archive.input_id])

    safe_release = manifest.release_id.replace("/", "-")
    local_prefix = f"localhost/scbench-{safe_release}"
    remote_prefix = args.registry_prefix.rstrip("/")
    payload_local = f"{local_prefix}-solver-payload"
    _build_manifest(
        local_name=payload_local,
        containerfile=ROOT / "images/solver-payload/Containerfile",
        platforms=manifest.platforms,
        secrets=(_secret(manifest.solver_payload.archive.input_id, inputs),),
        build_args={
            "PAYLOAD_BUILDER_IMAGE": manifest.solver_payload.builder_image,
            "SOLVER_PAYLOAD_SHA256": manifest.solver_payload.archive.sha256,
        },
    )
    _publish(payload_local, f"{remote_prefix}/solver-payload:{safe_release}")

    gnat_local = f"{local_prefix}-gnatprove"
    _build_manifest(
        local_name=gnat_local,
        containerfile=ROOT / "images/gnatprove/Containerfile",
        platforms=manifest.platforms,
        secrets=(
            _secret(manifest.gnatprove.spark_distribution.input_id, inputs),
            _secret(manifest.gnatprove.libadalang_build.input_id, inputs),
        ),
        build_args={
            "BASE_IMAGE": manifest.gnatprove.base_image,
            "SOLVER_PAYLOAD_IMAGE": payload_local,
            "SPARK_VERSION": manifest.gnatprove.spark_version,
            "SPARK_ARCHIVE_SHA256": manifest.gnatprove.spark_distribution.sha256,
            "LIBADALANG_VERSION": manifest.gnatprove.libadalang_version,
            "LIBADALANG_ARCHIVE_SHA256": manifest.gnatprove.libadalang_build.sha256,
        },
    )
    gnat_raw = _publish(gnat_local, f"{remote_prefix}/gnatprove:{safe_release}")

    creusot_local = f"{local_prefix}-creusot"
    _build_manifest(
        local_name=creusot_local,
        containerfile=ROOT / "images/creusot/Containerfile",
        platforms=manifest.platforms,
        secrets=(
            _secret(manifest.creusot.creusot_source.input_id, inputs),
            _secret(manifest.creusot.resolved_extraction_driver.input_id, inputs),
        ),
        build_args={
            "BASE_IMAGE": manifest.creusot.base_image,
            "SOLVER_PAYLOAD_IMAGE": payload_local,
            "CREUSOT_VERSION": manifest.creusot.creusot_version,
            "CREUSOT_SOURCE_SHA256": manifest.creusot.creusot_source.sha256,
            "OPAM_VERSION": manifest.creusot.opam_version,
            "OPAM_REPOSITORY_URL": manifest.creusot.opam_repository_url,
            "OPAM_REPOSITORY_COMMIT": manifest.creusot.opam_repository_commit,
            "OCAML_VERSION": manifest.creusot.ocaml_version,
            "WHY3_VERSION": manifest.creusot.why3_version,
            "WHY3FIND_VERSION": manifest.creusot.why3find_version,
            "RUST_TOOLCHAIN": manifest.creusot.rust_toolchain,
            "RESOLVED_DRIVER_SHA256": manifest.creusot.resolved_extraction_driver.sha256,
        },
    )
    creusot_raw = _publish(creusot_local, f"{remote_prefix}/creusot:{safe_release}")

    documents = {
        "gnatprove": {platform: gnat_raw for platform in manifest.platforms},
        "creusot": {platform: creusot_raw for platform in manifest.platforms},
    }
    lock = build_lock(manifest, documents)
    write_build_lock(lock, args.output)
    print(json.dumps({"release_id": manifest.release_id, "lock": str(args.output)}))


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    subcommands = result.add_subparsers(dest="command", required=True)
    validate = subcommands.add_parser("validate")
    validate.add_argument("--manifest", type=Path, required=True)
    validate.add_argument("--scored", action="store_true")
    validate.set_defaults(handler=command_validate)

    build = subcommands.add_parser("build")
    build.add_argument("--manifest", type=Path, required=True)
    build.add_argument("--registry-prefix", required=True)
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--input", action="append", default=[], metavar="INPUT_ID=PATH")
    build.add_argument("--scored", action="store_true")
    build.set_defaults(handler=command_build)
    return result


def main() -> int:
    args = parser().parse_args()
    try:
        args.handler(args)
    except ImageManifestError as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
