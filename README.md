# Dictator

## Archival-voice extraction and long-form voice-cloning

Two small, self-contained Python utilities:

| Script           | Purpose                                                                                                                                                                                                                                       |
|------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **`extract.py`** | Carve out the **clearest window** (default 20 s) from a noisy archival recording using Whisper ASR confidence + SNR heuristics, with a speaker-diarization model provided by `pyannote.audio`, then output a peak-normalised 24 kHz mono WAV. |
| **`main.py`**    | Feed that reference sample (or any WAV/MP3) plus its transcript to **Higgs TTS 3** and synthesise arbitrarily long speech from plain text – again to a peak-normalised 24 kHz mono WAV.                                                     |

---

## Prerequisites

You **must** run this project under **Python 3.11.8**, as some dependencies (such as pyannote.audio) don’t ship
wheels for newer interpreters. We recommend installing via **pyenv**:

```bash
# 1) Install pyenv (if needed)
curl https://pyenv.run | bash
# Add these to your shell startup (~/.bashrc or similar):
export PATH="$HOME/.pyenv/bin:$PATH"
eval "$(pyenv init --path)"
eval "$(pyenv init -)"

# 2) Install Python 3.11.8
pyenv install 3.11.8

# 3) Use 3.11.8 in this project directory
cd /path/to/dictator
pyenv local 3.11.8

# 4) Create & activate your venv
python3.11 -m venv .venv
source .venv/bin/activate

# 5) Install dependencies
pip install --upgrade pip
pip install -r requirements.txt
````

---

## Quick start (GPU)

Create a directory for the recording and generated files. The GPU image build
excludes this directory.

```bash
mkdir -p output
```

Save an English recording with at least 20 seconds of clear speech as
`output/recording.wav`. Set `HF_TOKEN` in your shell for the diarization model.
The account of this token must accept the conditions of [`pyannote/speaker-diarization-community-1`](https://huggingface.co/pyannote/speaker-diarization-community-1).
Extract a reference clip, then listen to it.

```bash
python extract.py --input output/recording.wav --output output/reference.wav
```

Replace the value of `--sample-text` with the exact words in the reference clip.
The separate text file contains the new passage to read.

`main.py` needs the Higgs model files and the server environment `/opt/higgs-venv` of the GPU image.
See [Higgs TTS 3](#higgs-tts-3).

```bash
printf '%s\n' 'A small boat crossed the lake just before sunset.' > output/passage.txt
python main.py \
       --sample output/reference.wav \
       --sample-text 'The words spoken in the reference clip.' \
       --text output/passage.txt \
       --output output/narration.wav \
       --length 3m
```

### GPU requirement

An NVIDIA GPU is required for supported Dictator operation. CPU deployment is not supported.

## Service Container

The repo includes a GPU-only containerized gRPC service runtime with the required system packages:

* Python 3.11.8
* FFmpeg
* `libsndfile`
* `espeak-ng`
* build tooling for Python wheels
* Python packages from `requirements.txt`
### Build GPU Image

```bash
docker build -f Dockerfile.gpu -t dictator:gpu .
```

### GPU Release Flow

Dictator owns one permanent versionless selected manifest at
`.mprlab/deploy/resources.yml`. It declares the GPU image, ComputerCat service,
retained model and artifact volumes, private runtime values, versioned
`dictator.grpc` capability, and the public `dictator.mprlab.com` route. The
application contains no production controller implementation.

The complete production lifecycle is:

```bash
make deploy
```

The target calls the installed `fwd` executable with the selected application root.
Set `FWD_EXECUTABLE` to select its absolute path.
FWD selects the version, runs Dictator CI, and builds the Linux AMD64 GPU image. It then pushes
the release tag, creates the GitHub Release, and publishes the image to GHCR. A release tag alone
does not prove that the image is published. FWD deploys the published image and verifies the
running container and the active route configuration.
A retry reuses a completed publication. If publication did not complete, a retry after a failure
runs CI and the image build again.
FWD requires a clean `master` checkout that is synchronized with `origin`.

`make release` stops after preparation. `make publish` stops after publication.

FWD reads `DEPLOY_SUDO_PASSWORD_TUTOSH`, `DICTATOR_GRPC_AUTH_TOKEN`, and `HF_TOKEN` only from the
ignored `.mprlab/deploy/.env`. Each lifecycle command requires all three assignments because
FWD validates the complete manifest before it starts work.

FWD does not send gRPC requests to the service. After a deployment, export
`DICTATOR_GRPC_AUTH_TOKEN` and run `make test-hosted-grpc-route` to check health, authentication,
and typed errors on the public route.

### Run with Compose

If you want Docker Compose to load service environment from a file, create a private local `.env` explicitly. Use `dictator.env.example` only to review variable names; its values are intentionally unusable and the file must never be copied or sourced.

```bash
install -m 0600 /dev/null .env
# edit .env and set DICTATOR_GRPC_AUTH_TOKEN
# leave HF_TOKEN as ${HF_TOKEN} so Compose reads it from your shell
export HF_TOKEN=...

docker compose up --build
```

The application itself does not read env files. It only reads process environment. `docker-compose.yml` uses Docker Compose interpolation, so `DICTATOR_GRPC_AUTH_TOKEN` can come from `.env` or your shell environment. Keep `HF_TOKEN=${HF_TOKEN}` in `.env` so the key exists there, but the actual Hugging Face token still comes from your shell environment. Compose fails fast if that exported `HF_TOKEN` is missing.

This requires a host GPU plus the NVIDIA Container Toolkit so Docker can pass the device through.

```bash
docker compose up --build dictator
```

Or with the convenience wrappers:

```bash
./scripts/up.sh
./scripts/down.sh
```

### Run the Published Dictator Image from GHCR

If you want to smoke-test the published GPU image instead of building from the checkout, use:

```bash
docker compose --profile ghcr-gpu up dictator-image
```

The published Dictator image currently lives at:

```text
ghcr.io/tyemirov/dictator:latest
```

To pin a specific release tag instead of `latest`, override `DICTATOR_IMAGE`:

```bash
DICTATOR_IMAGE=ghcr.io/tyemirov/dictator:1.2.3 \
docker compose --profile ghcr-gpu up dictator-image
```

The container starts the gRPC server with:

```bash
python serve.py --config /app/config.yml
```

For the current Python client contract, async job model, integration path, and best practices, see [docs/client-integration.md](docs/client-integration.md).

### Python client quick start

For most callers, the Python convenience clients are the right integration surface.

```python
import grpc
from pathlib import Path

from dictator.client import AlignmentClient

channel = grpc.insecure_channel("127.0.0.1:50051")
client = AlignmentClient(channel, metadata=(("x-dictator-token", "your-token"),))
result = client.align_file(
    Path("sample.wav"),
    transcript_file=Path("sample.txt"),
    language_code="en",
)
print(result.srt_artifact_id)
```

Use the blocking convenience methods by default. For explicit submit/get/wait job flows and endpoint-specific contract details, use [docs/client-integration.md](docs/client-integration.md).

### Speech v1 bindings

Dictator uses the Python bindings in `dictator/speech/v1/`.
[The generator](scripts/generate_grpc_stubs.py) pins the seven Speech v1 schemas to
the [schema commit](https://github.com/tyemirov/dictator/tree/2f45786665c30c039be084ce57df7136a6545625/proto/dictator/speech/v1).
It reads the schemas from local Git history into a temporary directory.
If a shallow clone lacks that commit, run `git fetch origin 2f45786665c30c039be084ce57df7136a6545625`.
Merge a branch that adds a schema commit with a merge commit. A squash or rebase removes the pinned commit from history.

Regenerate the Python files and verify the result with the pinned tools in `tools/proto-python`.

```bash
make proto
make proto-check
```

`make proto-check` reports missing, modified, and obsolete bindings without changing the source files.
Pull requests and `make ci` run this check. To adopt a new schema revision, update
`SCHEMA_COMMIT` and regenerate the bindings in the same change.

Dictator publishes the service image only. See the [Go SDK release history](docs/go-sdk-publication.md)
for the last published module.

The compose setup mounts persistent caches for Hugging Face, Whisper, and Torch models, plus `.dictator-artifacts` for generated service artifacts.

### Notes

* GPU is required. Supported deployment assumes an NVIDIA GPU and the NVIDIA Container Toolkit.
* `HF_TOKEN` is required in the container environment and should be exported in your shell before starting Dictator.
* Both `Dockerfile` and `Dockerfile.gpu` use multi-stage builds so build-only packages stay out of the final runtime image. The GPU image keeps `gcc` and `g++`, because the Higgs server compiles GPU code at its first start.
* `Dockerfile.gpu` installs the CUDA 12.8 Torch wheel set and is the supported runtime image.
* `Dockerfile.gpu` prefetches the Silero Russian `v5_6_ru` preset-speaker model into `/opt/models` during the image build, so the engine does not download it at the first start. The Silero package is verified with `DICTATOR_SILERO_RU_MODEL_SHA256` before it is loaded.
* `Dockerfile.gpu` also installs the four Pocket TTS models and narrator files in `/opt/models/pocket_tts`. [The catalog](dictator/synthesis/pocket/catalog.json) pins the source revision, size, and SHA-256 digest of each file. The Russian files include 500 MB of RuAccent data for word stress.
* Pocket TTS runs on the GPU in worker processes. Each worker holds the model of one language. Simultaneous requests in one language can use more than one worker. `DICTATOR_POCKET_TTS_MAX_WORKERS` (default `4`) limits the workers. A Russian worker uses approximately 1 GB more system memory than the other workers. If more languages than this limit are in use, the service loads a model again at each change of language.
* `Dockerfile.gpu` installs the Higgs TTS 3 server in a second Python environment, `/opt/higgs-venv`, from `requirements-higgs.txt`. The image does not contain the Higgs model.
* The published container package is `ghcr.io/tyemirov/dictator`.
* The GPU container still uses Python 3.11.8. The host provides the actual NVIDIA device through Docker; without that runtime integration, Dictator will not function correctly.

### Higgs TTS 3

Higgs TTS 3 is the only voice-clone engine. Its license permits personal experiments and creative works of the operator.
Read the [conditions of use](dictator/synthesis/higgs/NOTICE.md) before you install the model.
Give this credit with each published work: "This audio was created with Boson AI's Higgs Audio — https://www.boson.ai/higgs-audio"

Install the model before the first Higgs request. The command downloads 8.7 GB to the Hugging Face cache volume and verifies the files.
Then it starts the model server once to compile the GPU code. This start takes up to 6 minutes and needs free GPU memory.

```bash
docker compose run --rm dictator python scripts/prepare_higgs_model.py
```

If the model is missing or damaged, Higgs requests return a typed error. The other engines stay available.

Dictator starts the model server at the first Higgs request, which takes 78 s to 95 s. Use a synthesis job, because the public route ends a direct request that has no response after 30 s.
The server stays in memory until a different model needs its GPU memory.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DICTATOR_HIGGS_TTS3_SERVER` | `/opt/higgs-venv/bin/sgl-omni` | The server command |
| `DICTATOR_HIGGS_TTS3_DATA_ROOT` | `~/.cache/huggingface/dictator` | The model files and the compiled GPU code |
| `DICTATOR_HIGGS_TTS3_KV_CACHE_SIZE` | `512MiB` | The size of the model cache on the GPU. If you change it, also change the `higgs_tts3` memory requirement. |

### GPU Memory

All Dictator models share one GPU. Before a model loads, Dictator compares the free memory with the requirement of the model and a reserve.

* Only one model loads at a time. The requests wait in arrival order.
* If the memory is not sufficient, Dictator unloads the idle model with the oldest last use. This can be Higgs, a Pocket TTS worker, Whisper, WhisperX, or pyannote.
* An unloaded model loads again for its next request.
* Dictator does not stop a process that has an active request. A synthesis request keeps its process until the request ends.
* A transcription, alignment, or diarization request keeps its model only while the model does its work.
* Each Whisper, WhisperX, and pyannote model does the work of one request at a time. The other requests wait.
* Silero stays in memory until the service stops.
* A cancellation or a deadline ends the wait.
* The driver returns the memory of a stopped process with a delay. Dictator waits a maximum of 10 s for this memory.
* If the memory cannot become sufficient, the request fails with `dictator.runtime.gpu_memory_unavailable`.
* If a model has no measured requirement, its load fails with `dictator.runtime.gpu_memory_requirement_missing`.
* On a host without a GPU, these rules do not apply.

`MEASURED_REQUIREMENTS_MIB` in [`dictator/runtime/gpu_memory.py`](dictator/runtime/gpu_memory.py) contains the requirements.
To change a value for one host, set it in `config.yml`:

```yaml
execution:
  gpu_memory:
    reserve_mib: 512
    requirements_mib:
      pocket_tts: 1195
```

The model names are `higgs_tts3`, `pocket_tts`, `silero_ru`, `pyannote`, `whisper/<size>`, and `whisperx/<size>`.
The `whisperx` sizes are `base`, `large`, and `1b`. The language of the alignment sets the size.
The memory of WhisperX increases with the duration of the audio. Its requirements are for 5 minutes of audio.
Higgs keeps more memory after requests with different reference clips. Its requirement is the highest value that the production service used in repeated long requests.
`scripts/measure_gpu_memory.py` measures the requirements on a GPU host.

## Browser Voice Clone Demo

The repo includes a browser example that records a short voice sample, calls the Dictator gRPC API through a small local HTTP bridge, converts the browser recording to WAV, and downloads a WAV of a selected preset passage read back from the full recorded sample in the user's cloned voice.

Run the example after Dictator is already up:

```bash
python -m demo.voice_clone_web.app --host 127.0.0.1 --port 8080
```

Then open `http://127.0.0.1:8080` and record a voice sample. The browser does not hold the Dictator auth token; the backend bridge reads `DICTATOR_GRPC_AUTH_TOKEN` from its environment.

The page asks the user to read:

> I grew up near a busy street, so even now I sleep best with a little noise in the distance.
> My friends know I speak quickly when I am excited, slow down when I am serious, and laugh before I finish the punch line.
> On cold mornings I want strong coffee, warm light, and ten quiet minutes to think.
> If you know me well, you can hear the difference between my polite voice, my tired voice, and the one I use when I am truly delighted.

The browser page no longer chooses the Dictator gRPC target. The backend bridge owns that connection and, in Docker, always talks to the internal alias `dictator-grpc:50051`.
The demo uses Higgs TTS 3 only, so the full recorded sample plus its fixed transcript go directly into the voice-cloning request.

For a Dockerized test page using `ghttp` as the frontend and the existing Python HTTP bridge behind `/api`, provide a local TLS certificate and key and start:

```bash
TLS_CERT_HOST_PATH=/path/to/computercat-cert.pem \
TLS_KEY_HOST_PATH=/path/to/computercat-key.pem \
docker compose --profile voice-clone-demo up -d voice-clone-web voice-clone-bridge
```

Or use the wrapper:

```bash
./scripts/voice-clone-demo.sh \
  --tls-cert /path/to/computercat-cert.pem \
  --tls-key /path/to/computercat-key.pem
```

The wrapper is the easier path for the demo-only stack. It still supplies a harmless placeholder `HF_TOKEN` when you are only starting `voice-clone-web` + `voice-clone-bridge`, but the bridge now requires a real `DICTATOR_GRPC_AUTH_TOKEN` because it authenticates to Dictator on the browser's behalf.
It also falls back to the repo-root `.env` for `TLS_CERT_HOST_PATH` and `TLS_KEY_HOST_PATH`, so once those are set there you can run `./scripts/voice-clone-demo.sh` directly.
The bridge always connects to the internal Docker alias `dictator-grpc:50051`. The Dictator service profiles expose that shared alias, so the demo talks to one stable hostname whether you run `dictator` or `dictator-image`.
That means the demo-only wrapper expects a Dictator container to already be running in the same Compose project and network. If you want the wrapper to start Dictator too, use `--with-dictator`.

Stop it with:

```bash
./scripts/voice-clone-demo-down.sh
```

By default the demo stack publishes on port `8001`. The wrapper prints the public URL after startup as `https://computercat.tyemirov.net:8001/` unless you override the host or port with `--host` / `--port` or `VOICE_CLONE_DEMO_HOST` / `VOICE_CLONE_WEB_PORT`. The wrapper accepts the TLS files through `--tls-cert` / `--tls-key` or `TLS_CERT_HOST_PATH` / `TLS_KEY_HOST_PATH`.

If Dictator is also running through the GHCR GPU stack on the same machine, you can launch both together:

```bash
TLS_CERT_HOST_PATH=/path/to/computercat-cert.pem \
TLS_KEY_HOST_PATH=/path/to/computercat-key.pem \
docker compose --profile ghcr-gpu --profile voice-clone-demo up -d dictator-image voice-clone-web voice-clone-bridge
```

With the wrapper:

```bash
./scripts/voice-clone-demo.sh \
  --with-dictator \
  --tls-cert /path/to/computercat-cert.pem \
  --tls-key /path/to/computercat-key.pem
```

And stop both with:

```bash
./scripts/voice-clone-demo-down.sh --with-dictator
```

The `ghttp` service proxies `/api/clone` to the local bridge container, so the browser stays same-origin while the bridge connects to Dictator over the internal Docker hostname `dictator-grpc:50051`.

Example-specific notes live in [demo/voice_clone_web/README.md](./demo/voice_clone_web/README.md).

---

## Suggested local folder layout

```text
dictator/
├── assets/
│   ├── sources/
│   │   ├── voices/      # original long recordings
│   │   └── texts/       # .txt books / speeches / etc.
│   └── samples/         # reference clips cut by extract.py
├── output/              # final generated audio
├── extract.py
├── main.py
├── requirements.txt
└── README.md            # ← you are here
```

Feel free to change folders – the scripts just take full paths.

---

## `extract.py` usage

```text
usage: extract.py --input FILE --output FILE [options]

optional arguments
  --model {tiny,base,small,medium,large-v2,large-v3}
                        Whisper size (default: medium)
  --duration SECONDS    window length (default: 20)
  --min-confidence P    keep words whose P ≥ threshold (default: 0.80)
  --language CODE       Whisper language (e.g. 'en'); auto-detect if omitted
  --max-speech-rate R   discard windows faster than R words/s (default: 4)
  --min-centroid HZ     discard windows below this spectral centroid
                         (default: 500)
  --max-centroid HZ     discard windows above this spectral centroid
                         (default: 4000)
  --timeouts D T R      seconds for decode / transcribe / trim
  --force               overwrite existing output
```

**Algorithm**

1. FFmpeg → mono 16 kHz PCM
2. Whisper full-track transcription (progress heartbeat every 5 %)
3. Slide a fixed window; discard windows with spectral centroids outside
   `[MIN_CENTROID_HZ, MAX_CENTROID_HZ]`, then rank by
   *(word count × avg confidence × SNR × (1 + variation))*
4. FFmpeg lossless trim + peak-normalise to –1 dBFS, resample 24 kHz

Typical runtime on an RTX 3060 for a 30-minute 44 kHz FLAC is \~70 s.

---

## `main.py` usage

If the `--config` file refers to an environment variable, the variable must have a value. The repository `config.yml` refers to `DICTATOR_GRPC_AUTH_TOKEN`.

```text
usage: main.py --sample WAV/MP3 --sample-text TEXT --text TXT --output WAV [options]

  --sample-text TEXT    required transcript of the reference audio (maximum 30 s)

optional arguments
  --length 10s|3m|1.5h   cap final audio; stops on last full sentence
  --language CODE       TTS language code (default: en)
  --speech JSON        write JSON timeline with text/metadata
  --config YAML          file with the `execution.gpu_memory` section of this host
  --force                overwrite existing output
```

* Input text is **cleaned** (Unicode NFKC, whitespace collapsed).
* Voice cloning uses **Higgs TTS 3** only. See [its installation and conditions of use](#higgs-tts-3).
* Higgs TTS 3 uses the full speaker sample plus its transcript, and speaks complete sentences in chunks of at most 400 characters. Japanese, Korean, and Chinese chunks have at most 130 characters. This value was not measured.
* The gRPC synthesis service defaults `language_code=ru` requests with no explicit engine and no reference-speaker fields to **Silero `v5_6_ru`** at 24 kHz, using preset speaker `baya` unless `preset_speaker` is set to another discovered Silero speaker (`aidar`, `baya`, `kseniya`, `eugene`, or `xenia`); callers can discover Silero preset speakers with `ListSynthesisVoices`, request another positive output sample rate with `audio_format.sample_rate_hz`, and pass Silero-only SSML via `text_format=SYNTHESIS_TEXT_FORMAT_SSML` for `<break>`, `<prosody>`, `<p>`, and `<s>` controls.
* The gRPC synthesis service also has **Pocket TTS**. It has one female narrator for `en`, `fr`, `es`, and `ru`, and it needs no reference sample. A request must select it with `SYNTHESIS_ENGINE_POCKET_TTS`:

  ```python
  result = client.synthesize(
      text="Good evening. The door is open.",
      language_code="en",
      synthesis_engine=voice_pb2.SYNTHESIS_ENGINE_POCKET_TTS,
  )
  ```

  See the [client guide](docs/client-integration.md#pocket-tts) for voice selection, jobs, and audio retrieval.
* Synthesis stops when the next sentence would exceed `--length`.
* All chunks concatenated with FFmpeg, 24 kHz mono. Higgs TTS 3 and Pocket TTS output has one gain to –1 dBFS. Silero output has `dynaudnorm` before this gain.
* When `--speech` is provided, a JSON file is written containing:

  ```json
  {
    "textSegments": [{"start": 0.0, "end": 4.1, "content": "Once upon a time"}],
    "imageCues": [],
    "voices": [{"id": "sample", "label": "sample", "file": "voice.wav"}]
  }
  ```

---

## Tests

The unit suite is in `tests/`. Pull requests and pushes to `master` run it in GitHub Actions.

```bash
make test
make test TEST_PATTERN=test_pocket_tts.py
```

The integration suite is in `tests/integration/`. It contains the tests that use a running gRPC or HTTP server,
a Pocket TTS model process, or the Makefile lifecycle targets. The lifecycle test needs Go.
Select tests by module, class, or method name. Separate multiple names with spaces.

```bash
make test-integration INTEGRATION_TESTS=test_grpc_health_integration
make test-integration INTEGRATION_TESTS="test_grpc_transport_integration.GrpcTransportIntegrationTests.test_auth_is_required"
```

`make test-integration` without `INTEGRATION_TESTS` runs the complete integration suite.
`make coverage` runs both suites and requires 100% combined coverage. `make ci` runs `make proto-check` and `make coverage`.
FWD runs `make ci` during `make deploy`. For other work, use `make test` and selected integration tests.

---

## Dependencies

* **Python 3.11.8** (via pyenv; see “0 Prerequisites”)
* **FFmpeg** (with the `dynaudnorm` filter for Silero) – e.g. `sudo apt install ffmpeg`
* Python libraries in `requirements.txt`

    * Torch wheels matching your CUDA version (see the [PyTorch site](https://pytorch.org/get-started/locally/))
    * ffmpeg-python
    * soundfile
    * numpy
    * openai-whisper
    * pyannote.audio
    * transformers
    * pocket-tts

---

## License

This project is proprietary software. All rights reserved by Marco Polo Research Lab.

Whisper, pyannote, and Silero licenses apply to their respective models. Review Silero model licensing before commercial use.
Higgs TTS 3 has a non-commercial license with [conditions of use](dictator/synthesis/higgs/NOTICE.md).
The Pocket TTS models and narrator have their own [credits and licenses](dictator/synthesis/pocket/NOTICE.md).

See the [LICENSE](./LICENSE) file for details.
