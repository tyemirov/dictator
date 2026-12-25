# CHANGELOG

## [Unreleased]

### Features ✨
- Added Higgs TTS 3 voice cloning. A request selects it with `SYNTHESIS_ENGINE_HIGGS_TTS3`. Install the model with `scripts/prepare_higgs_model.py`. The reference recording has a maximum duration of 30 seconds. The speech has one gain and no `dynaudnorm`, because this filter made it grainy. The license of the model is non-commercial.
- Added control of the GPU memory. Dictator compares the free memory with the requirement of a model before a load, and unloads an idle model when a different model needs its memory. This applies to Higgs, Pocket TTS, Whisper, WhisperX, and pyannote.
- Added Pocket TTS with one female narrator for English, French, Spanish, and Russian. A request selects it with `SYNTHESIS_ENGINE_POCKET_TTS` and needs no reference sample.
- Added Silero Russian SSML synthesis support via `SYNTHESIS_TEXT_FORMAT_SSML`, including `<break>`, `<prosody>`, `<p>`, and `<s>` performance controls.

### Improvements ⚙️
- Removed Qwen3-TTS, its model, and the `flash-attn` and `sox` packages. A request with the engine value `1` returns `INVALID_ARGUMENT`. Requests without an engine use Higgs TTS 3 where they used Qwen3.
- Adopted the permanent versionless selected manifest and preserved the current Dictator resource topology.
- Changed the Russian Pocket TTS take and used eight decode steps for a smoother voice.
- Used RuAccent 1.6.0 to select the stress of Russian homographs and of words that the bundled dictionary does not contain.
- Changed the Silero Russian model from `v5_5_ru` to `v5_6_ru`, which adds emphasis and exclamations.
- Changed speaker diarization from the pyannote 2.1 pipeline to `speaker-diarization-community-1` with `pyannote.audio` 4.2. The account of `HF_TOKEN` must accept the conditions of this model. Dictator turns off the pyannote usage reports.
- Set `whisperx` to version 3.8.2. Later releases include the pause after a comma or a period in the time of the word.
- Split a long Russian sentence for Pocket TTS after a clause. The split no longer adds a period in the middle of a phrase.
- Preserved plain-text synthesis behavior while allowing Silero to auto-detect a `<speak>` root when `text_format` is unspecified.
- Moved the deployment manifest to the FWD `resources`, `artifacts`, and `targets` catalogs. `make deploy` runs release, publication, and deployment through the installed `fwd` command.
- Removed the release tag workflow and its reusable test job. FWD selects and creates release tags and runs `make ci`.

### Bug Fixes 🐛
- Increased the GPU memory requirement of Higgs TTS 3 from 13881 MiB to 14545 MiB. After long requests with different reference recordings, Higgs used more memory than its requirement.
- Added 0.5 seconds of silence to the end of the Higgs TTS 3 reference recording. After a recording with a short silence at its end, Higgs lost the first word of some chunks.
- Stopped synthesis with each engine after a cancellation, or after the deadline of a direct request. The service removes the incomplete output.
- Decreased the Silero chunk limit from 900 to 600 characters. Silero failed when a chunk gave more than 62.5 seconds of speech. The limit also applies to the spoken text of one SSML request.
- Changed synchronous diarization to return a typed job-required gRPC status before the hosted proxy deadline.

### Testing 🧪
- Ran the full unit suite with `make test` in GitHub Actions for every pull request and every push to `master`.
- Moved the integration tests to `tests/integration/` and added `make test-integration`. `make test` runs only unit tests, and `make ci` runs both suites with 100% combined coverage.
- Added coverage for Silero SSML routing, client request plumbing, and gRPC text-format mapping.
- Added release-contract coverage for the FWD lifecycle targets and the manifest image bindings.
- Added a hosted gRPC route probe and job-only diarization client coverage.

### Docs 📚
- Documented Silero SSML request usage in the README and client integration guide.
- Documented the canonical release, publish, and deploy lifecycle and the exact container tags produced by publication.
- Documented the job-only diarization contract and typed synchronous status.

## [v1.10.8] - 2026-06-26

### Features ✨
- Add new Silero RU speakers: aidar, kseniya, eugene, expanding preset options.
- Update Silero RU warmup speaker to the new default.
- Introduce AGENTS.md defining forward-only contract discipline.

### Improvements ⚙️
- Update gRPC synthesis service default behavior for Russian TTS to support all new Silero speakers.
- Enhance documentation with comprehensive maintenance recurring issues in ISSUES.md.
- Update Silero preset speaker options in gRPC synthesis service description and client integration docs.
- Improve README to reflect expanded Silero Russian TTS speaker list and default selection logic.

### Bug Fixes 🐛
- _No changes._

### Testing 🧪
- Expand expected Silero RU voices in gRPC discovery unit tests to include all new speakers.
- Update expected voice lists and default flags in gRPC unit tests accordingly.

### Docs 📚
- Add AGENTS.md to define forward-only contract discipline.
- Add detailed maintenance recurring issues to ISSUES.md.
- Update Silero Russian TTS preset speakers list in documentation.
- Revise client integration docs to list all supported Silero RU speakers.
- Adjust README and client integration examples to reflect new Silero speaker presets.

## [v1.10.7] - 2026-06-22

### Features ✨
- _No changes._

### Improvements ⚙️
- Warm up quantized accentor on CPU before moving Silero RU model to CUDA for consistent synthesis.
- Use consistent constants for Silero RU warmup parameters to improve reliability.
- Retry Silero RU synthesis twice in tests to reduce flakiness.

### Bug Fixes 🐛
- Fix passing torch instance to unpack quantized accentor before device move in Silero RU backend.

### Testing 🧪
- Add coverage for default speaker and sample rate fallback in Silero RU warm-up logic.
- Enhance Silero backend tests with profiling mode mock and error case coverage.
- Update Silero backend tests to cover warm-up logic and retry synthesis for stability.

### Docs 📚
- _No changes._

## [v1.10.6] - 2026-06-22

### Features ✨
- Add Ansible resource configuration for Dictator deployment.
- Add Silero Russian synthesis and optional GPU probe to test Docker image.
- Add coverage tests for unpacking quantized accentor edge cases and Silero model load order.

### Improvements ⚙️
- Unpack quantized accentor before moving Silero RU model to device to avoid mixing CUDA and CPU tensors.
- Enhance test-docker-image.sh to support running without GPU and require CUDA conditionally in probe.
- Add live Silero Russian synthesis roundtrip to Docker image blackbox probe.

### Bug Fixes 🐛
- Fix Silero RU model loading to properly unpack quantized accentor before device move.

### Testing 🧪
- Verify Silero model load order and unpacking behavior in unit tests.
- Add Silero RU roundtrip synthesis test in Docker image blackbox probe.

### Docs 📚
- Update test-docker-image.sh usage to document GPU requirements and new options.

## [v1.10.5] - 2026-05-30

### Features ✨
- _No changes._

### Improvements ⚙️
- Updated `speechbrain` dependency to version 1.0.3 for compatibility with pyannote.audio 3.4.

### Bug Fixes 🐛
- _No changes._

### Testing 🧪
- _No changes._

### Docs 📚
- _No changes._

## [v1.10.4] - 2026-05-23

### Features ✨
- Added Silero Russian SSML synthesis support via `SYNTHESIS_TEXT_FORMAT_SSML`, including `<break>`, `<prosody>`, `<p>`, and `<s>` performance controls.

### Improvements ⚙️
- Preserved plain-text synthesis behavior while allowing Silero to auto-detect a `<speak>` root when `text_format` is unspecified.

### Bug Fixes 🐛
- Fixed service logic to improve synthesis coverage.

### Testing 🧪
- Added coverage for Silero SSML routing, client request plumbing, and gRPC text-format mapping.

### Docs 📚
- Documented Silero SSML request usage in the README and client integration guide.

## [v1.10.3] - 2026-05-23

### Features ✨
- Added Silero Russian TTS backend with preset speakers and 24 kHz output as a new synthesis engine option.
- Introduced `list_synthesis_voices` API to discover available synthesis voices including Silero presets.
- Enabled gRPC synthesis service to default to Silero `v5_5_ru` for Russian language requests without explicit engine or reference speaker.

### Improvements ⚙️
- Prefetch Silero Russian `v5_5_ru` model during GPU Docker image build to avoid runtime downloads.
- Updated synthesis client to support `preset_speaker` parameter for voice selection.
- Enhanced synthesis runtime to initialize Silero backend alongside Qwen3.
- Updated documentation and README to reflect Silero model integration and licensing.
- Improved job handling to ensure empty speaker artifact IDs are handled gracefully.

### Bug Fixes 🐛
- _No changes._

### Testing 🧪
- Added and expanded unit tests for gRPC synthesis services and client job helpers covering new Silero integration.

### Docs 📚
- Updated client integration guide with Silero voice listing and usage instructions.
- Clarified licensing notes to include Silero model terms.

## [v1.10.2] - 2026-05-21

### Features ✨
- Add explicit synthesis audio format contract for speech synthesis requests and responses.
- Expose detailed audio metadata on artifact references including container, codec, sample rate, channel count, and bit depth.
- Preserve and return upload stream status details in the Go SDK for improved error handling.

### Improvements ⚙️
- Update deployment script for improved reliability.
- Enhanced Go SDK with helper functions to properly handle streaming upload statuses.

### Bug Fixes 🐛
- Handle unknown audio format enums gracefully in client code.
- Tolerate nonnumeric ffprobe metadata to prevent failures during media probing.

### Testing 🧪
- Improve test coverage for artifact store, client job helpers, gRPC services, runtime storage, and transport layers.
- Add unit tests for Go SDK upload helper methods to ensure proper status preservation.

### Docs 📚
- Update Go SDK README with new usage notes on streaming uploads.
- Add client integration documentation describing audio format contract and metadata exposure.

## [v1.10.1] - 2026-05-07

### Features ✨
- Added new release and deploy scripts with Makefile integration for streamlined operations.
- Introduced `make release` command to cut and verify SemVer releases from the master branch.
- Introduced `make deploy` command to verify and deploy the backend through mprlab-gateway.

### Improvements ⚙️
- Updated Makefile to include release and deploy targets with customizable arguments.
- Enhanced README with detailed explanations of the new release flow and Makefile contract.
- Integrated image digest verification in deploy script to ensure consistency between release tags and latest images.

### Bug Fixes 🐛
- _No changes._

### Testing 🧪
- `make ci` is now run automatically before deployment to ensure code quality.

### Docs 📚
- Expanded the README to cover new release and deployment processes using Makefile commands.
- Added usage and detailed information for the new release and deploy scripts.

## [v1.10.0] - 2026-05-02

### Features ✨
- Added handwritten Go `Client` helper for the Dictator Speech API to simplify artifact-first speech interactions.
- Introduced `TranscribeAudio` method that uploads audio and transcribes in a single call.

### Improvements ⚙️
- Default and customizable authentication metadata keys and upload chunk sizes for client configuration.
- Streamlined upload process with chunked content sending and metadata handling in the Go client.

### Bug Fixes 🐛
- _No changes._

### Testing 🧪
- Comprehensive unit tests covering artifact upload, transcription, authentication handling, and error scenarios for the new Go client helper.

### Docs 📚
- Updated Go client README with usage details of the new handwritten `Client` helper.

## [v1.9.4] - 2026-04-29

### Features ✨
- Added opt-in full synthesis probe for blackbox testing inside the Docker image.
- Introduced environment flag to enable full Qwen3 synthesis probe requiring GPU/RAM.

### Improvements ⚙️
- Enhanced Docker entrypoint health checking with improved logging and error reporting.
- Updated blackbox probe script to support optional full synthesis roundtrip.
- Modified test Docker script to include `--full-synthesis` option and pass related environment variable.

### Bug Fixes 🐛
- _No changes._

### Testing 🧪
- Added coverage for full synthesis testing via opt-in in Docker blackbox probe.

### Docs 📚
- Updated test-docker-image.sh usage information to document `--full-synthesis` option and probe behavior.

## [v1.9.3] - 2026-04-29

### Features ✨
- Add `--platform` option to test Docker images for multi-architecture support.

### Improvements ⚙️
- Enhance Docker build and run commands to support platform specification.
- Update smoke test scripts to run on specified platforms during deployment.

### Bug Fixes 🐛
- _No changes._

### Testing 🧪
- Test the Docker image blackbox probe across multiple platforms via new option.

### Docs 📚
- _No changes._

## [v1.9.2] - 2026-04-29

### Features ✨
- Refactor GPU image publishing to be performed locally for better Buildx cache reuse.
- Publish script now requires master branch, no open PRs, and HEAD with latest SemVer tag.

### Improvements ⚙️
- Enhanced verification in publish script to validate branch, PR state, and tag consistency.
- Simplified Makefile target `publish` replaces `publish-gpu-image` with improved defaults.
- Updated documentation to clarify new publishing workflow and requirements.

### Bug Fixes 🐛
- _No changes._

### Testing 🧪
- _No changes._

### Docs 📚
- Updated README to reflect new publishing process and usage examples with `make publish`.

## [v1.9.1] - 2026-04-29

### Features ✨
- _No changes._

### Improvements ⚙️
- Stabilize CI with fixed dependency versions and cache improvements.
- Add explicit installation of CPU-specific PyTorch packages in CI.
- Upgrade protobuf tool dependencies to specific versions for consistency.

### Bug Fixes 🐛
- _No changes._

### Testing 🧪
- Disable pip caching in CI to ensure fresh installs.
- Refine test workflow setup to improve stability and reliability.

### Docs 📚
- _No changes._

## [v1.9.0] - 2026-04-29

### Features ✨
- Added support for job cancellation across all relevant job types.
- Introduced job cancellation methods in client APIs for alignment, diarization, dictation, subtitles, synthesis, and reference sample jobs.
- Enhanced gRPC service definitions and SDKs to support job cancellation operations.

### Improvements ⚙️
- Improved job management with better tracking and cleanup of job futures in the local job manager.
- Updated Makefile to improve proto generation sync check logic.
- Cleaned up demo voice clone web audio recording lifecycle and UI handling.

### Bug Fixes 🐛
- Fixed audio recording playback issues in the demo web client related to audio URL management and media stream cleanup.

### Testing 🧪
- Added new tests for asynchronous job cancellation and client job helper coverage.
- Enhanced runtime storage coverage tests for job cancellation and updates.

### Docs 📚
- Updated client integration documentation to reflect job cancellation support.

## [v1.8.0] - 2026-03-23

### Features ✨
- Publish generated Go gRPC bindings for the authoritative `dictator.speech.v1` contract in `sdk/go/dictatorspeechv1`.

### Improvements ⚙️
- Move protobuf `go_package` ownership from a MediaOps-internal path to the Dictator-owned Go contract module.
- Extend `make proto` and CI to regenerate and verify both Python and Go gRPC artifacts from the checked-in proto sources.
- Pin `protoc` for deterministic Go stub generation across local and CI environments.

### Bug Fixes 🐛
- Remove the short-lived custom `GetReadiness` startup RPC before release and repair the post-merge proto generation / CI bootstrap regressions.

### Testing 🧪
- Add owner-side proto generation checks for the checked-in Python and Go contract artifacts.

### Docs 📚
- Document the Dictator-owned Go contract module, vendoring guidance, and pinned codegen bootstrap behavior in the README and client integration guide.

## [v1.7.0] - 2026-03-17

### Features ✨
- Adopt semantic Dictator config DSL with improved structure and strict validation
- Enhance config DSL parser with inline comment stripping
- Support inquiries bypassing inflight limiter for gRPC services

### Improvements ⚙️
- Optimize concurrency handling for powerful servers with increased default max workers and inflight limits
- Improve runtime resilience with retries on transient job file read errors
- Add safe artifact cleanup on synthesis failures
- Expand gRPC config DSL and validate unknown keys
- Restructure and rename `config.yml` keys for clarity and consistency

### Bug Fixes 🐛
- Ensure job data reading retries on race conditions to reduce read errors
- Fix gRPC services to correctly mark inquiry requests and avoid inflight limiter blocking

### Testing 🧪
- Achieve 100% coverage for resilience and concurrency-related changes
- Add extra coverage tests for gRPC config DSL and runtime resilience

### Docs 📚
- _No changes._

## [v1.6.0] - 2026-03-15

### Features ✨
- Added voice clone demo jobs with asynchronous job submission, progress tracking, and audio retrieval.
- Introduced a new voice clone web demo API supporting voice synthesis job management.
- Implemented a GPU-only container image with model prefetch and improved runtime toolchain.

### Improvements ⚙️
- Updated documentation to clarify NVIDIA GPU requirement and simplify GPU image usage.
- Improved demo voice clone web app for better job state handling and progress reporting.
- Enhanced container images with pre-baked Qwen3 voice cloning model and FlashAttention integration.

### Bug Fixes 🐛
- Fixed text cleanup in synthesis and corrected capped progress totals for job progress.
- Addressed audio artifact download issue in voice clone demo job flow.

### Testing 🧪
- Added extensive tests for client job helpers and voice clone web example.
- Increased runtime and service logic test coverage for synthesis and transport layers.

### Docs 📚
- Revised README and client integration docs to remove CPU fallback and emphasize GPU support.
- Updated demo usage instructions, environment setup, and deployment with Docker Compose.

## [v1.5.0] - 2026-03-15

### Features ✨
- Add universal async job APIs and comprehensive client support for alignment, dictation, subtitles, diarization, and voice reference samples.
- Introduce Python client `AlignmentClient` with async and sync job support plus poll-based waiting helper utilities.
- Provide detailed client integration documentation and examples for gRPC service usage and async job workflows.

### Improvements ⚙️
- Enhance async job coverage and fix regressions in async client job management.
- Add new configuration parameters for synthesis, alignment, transcription, diarization, subtitle, and reference extraction job workers and queues.
- Update CLI tools (`align.py`, `dictate.py`) to use new async job client APIs with timeout and polling controls.

### Bug Fixes 🐛
- Fix async client job regressions and CI test discovery import errors.
- Address async job coverage gaps to improve stability and reliability.

### Testing 🧪
- Add extensive tests for async client regressions, job coverage, async job endpoints, and runtime storage.
- Expand client alignment, CLI job polling config, and gRPC transport integration tests to cover new async client functionality.

### Docs 📚
- Document the client integration contract and usage patterns in `docs/client-integration.md`.
- Update README with Python client quick start and async job best practices.

## [v1.4.0]

### Features ✨
- Add asynchronous synthesis job APIs for background processing.
- Implement local persistent store for synthesis job statuses.
- Include gRPC methods to submit and query synthesis speech jobs by ID.

### Improvements ⚙️
- Guard synthesis job pending counter against start failures to maintain accurate state.
- Enhance synthesis job handling with detailed job state tracking and error reporting.

### Bug Fixes 🐛
- Reject synthesis job IDs that are invalid or contain unsupported characters.

### Testing 🧪
- Add unit tests for gRPC services and runtime storage coverage related to synthesis jobs and job status persistence.

### Docs 📚
- _No changes._

## [v1.3.0]

### Features ✨
- Refactor voice cloning system to use Qwen3-TTS exclusively.
- Browser voice clone demo updated to use Qwen3-TTS with full sample plus transcript.
- Default voice cloning model updated to `Qwen/Qwen3-TTS-12Hz-1.7B-Base` for higher quality.

### Improvements ⚙️
- GPU Docker image simplified: removed CosyVoice 3 and related dependencies; now installs `sox` and official `flash-attn` wheel for improved acceleration.
- Prefetches Qwen3 default voice cloning model during GPU image build for faster startup.
- Updated CLI to require `--sample-text` for voice cloning and default to Qwen3 engine.
- Simplified gRPC target parsing and channel creation in the web demo backend.
- Improved Dockerfiles to reduce unused packages and environment variables.
- Demo backend converts browser recordings to WAV and sends fixed transcripts to Qwen3 model.

### Bug Fixes 🐛
- Fixed Docker GPU image build by removing obsolete CosyVoice runtime install steps.
- Corrected Dockerfile package installation to include `sox` utility for audio processing.

### Testing 🧪
- _No changes._

### Docs 📚
- Updated README to reflect removal of CosyVoice 3, switch to Qwen3-TTS, and new default model.
- Refined browser demo README to explain updated voice cloning approach with Qwen3.
- Cleaned up CLI help text to remove obsolete engine options and clarify required parameters.

## [v1.2.0]

### Features ✨
- Add CosyVoice 3 synthesis engine with official zero-shot API support.
- Bake synthesis models for XTTS-v2, Qwen3-TTS, and CosyVoice 3 directly into the GPU Docker image.
- Extend CLI and web demo to support CosyVoice 3 synthesis engine selection.

### Improvements ⚙️
- Improve Qwen3 synthesis runtime performance and pack synthesis chunks by token budget.
- Require and integrate flash attention as a built-in requirement for Qwen fast attention.
- Prefetch XTTS-v2, Qwen3-TTS, and CosyVoice 3 model assets during GPU image build for faster startup.
- Refactor synthesis service runtime to cache and manage all backend engines, including CosyVoice 3.
- Update GPU Dockerfile to install and patch CosyVoice 3 runtime dependencies and submodules.

### Bug Fixes 🐛
- Fix regressions in Qwen and XTTS loader components.

### Testing 🧪
- Add new and update existing tests for synthesis service logic and CLI entry points to cover recent changes.

### Docs 📚
- Update README to document CosyVoice 3 engine support in CLI, Docker, and demos.
- Enhance demo voice clone web README and UI to include CosyVoice 3 engine option.
- Clarify Dockerfile.gpu usage notes with CosyVoice 3 integration details.
