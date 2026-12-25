#!/usr/bin/env bash

set -euo pipefail

usage() {
  cat <<'EOF'
Usage: scripts/test-docker-image.sh [options]

Build or reuse a Docker image and run the in-image blackbox probe.
The default probe verifies baked model assets, dependency imports, and gRPC
startup, and live Silero Russian and Pocket TTS synthesis roundtrips. The default
run requires Docker GPU access because Dictator is a GPU service. The Higgs
voice-clone request is opt-in because it needs the prepared model volume.

Options:
  --image IMAGE       Probe an existing image instead of building one
  --tag TAG           Local tag to use when building (default: dictator:blackbox)
  --platform PLATFORM Docker platform to build/run (default: linux/amd64)
  --higgs-volume NAME Also clone a voice with Higgs. NAME is the Docker volume that
                      scripts/prepare_higgs_model.py filled
  --no-gpu            Do not pass --gpus all or require CUDA in the probe
  --dockerfile PATH   Dockerfile to build (default: Dockerfile.gpu)
  --context PATH      Docker build context (default: repo root)
  -h, --help          Show this help
EOF
}

die() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || die "Required command not found: $1"
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
IMAGE_NAME=""
LOCAL_TAG="dictator:blackbox"
PLATFORM="${PLATFORM:-linux/amd64}"
HIGGS_VOLUME=""
USE_GPU=1
DOCKERFILE_PATH="Dockerfile.gpu"
BUILD_CONTEXT="${REPO_ROOT}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --image)
      shift
      [[ $# -gt 0 ]] || die "--image requires a value."
      IMAGE_NAME="$1"
      ;;
    --tag)
      shift
      [[ $# -gt 0 ]] || die "--tag requires a value."
      LOCAL_TAG="$1"
      ;;
    --platform)
      shift
      [[ $# -gt 0 ]] || die "--platform requires a value."
      PLATFORM="$1"
      ;;
    --higgs-volume)
      shift
      [[ $# -gt 0 ]] || die "--higgs-volume requires a value."
      HIGGS_VOLUME="$1"
      ;;
    --no-gpu)
      USE_GPU=0
      ;;
    --dockerfile)
      shift
      [[ $# -gt 0 ]] || die "--dockerfile requires a value."
      DOCKERFILE_PATH="$1"
      ;;
    --context)
      shift
      [[ $# -gt 0 ]] || die "--context requires a value."
      BUILD_CONTEXT="$1"
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      die "Unknown option: $1"
      ;;
  esac
  shift
done

require_cmd docker

cd "${REPO_ROOT}"

if [[ -z "${IMAGE_NAME}" ]]; then
  printf 'Building Docker image %s from %s for %s\n' "${LOCAL_TAG}" "${DOCKERFILE_PATH}" "${PLATFORM}"
  docker build --platform "${PLATFORM}" --file "${DOCKERFILE_PATH}" --tag "${LOCAL_TAG}" "${BUILD_CONTEXT}"
  IMAGE_NAME="${LOCAL_TAG}"
fi

printf 'Running blackbox probe inside %s for %s\n' "${IMAGE_NAME}" "${PLATFORM}"
docker_run=(
  docker run
  --rm
  --platform "${PLATFORM}"
)
if [[ "${USE_GPU}" -eq 1 ]]; then
  docker_run+=(--gpus all -e DICTATOR_DOCKER_PROBE_REQUIRE_CUDA=1)
fi
if [[ -n "${HIGGS_VOLUME}" ]]; then
  docker_run+=(
    -e DICTATOR_DOCKER_PROBE_FULL_SYNTHESIS=1
    --volume "${HIGGS_VOLUME}:/home/app/.cache/huggingface"
  )
fi
docker_run+=(
  --entrypoint python
  "${IMAGE_NAME}"
  /app/scripts/docker_image_blackbox_probe.py
)
"${docker_run[@]}"
