# ISSUES

Entries record newly discovered requests or changes.

Read @AGENTS.md (Workflow section), @POLICY.md, and relevant stack guides before implementing changes.

Format: `- [ ] [B042] (P1) {I007} Title`

- `[ ]` open, `[-]` taken, `[!]` blocked, `[x]` closed.
- Blocked issues (`[!]`) must include a `Blocked:` line in the body.

## BugFixes

- [x] [B003] (P1) Install FFmpeg for real audio acceptance in hosted CI.
  Goal:
  Supply the audio decoder required by the canonical public gRPC tests.

  Evidence:
  - GitHub run `36073226020`, job `107878659991`, failed at commit `df25dd9ba5faebfef22399083a3a4579d8c562ce`.
  - The runner reported `[Errno 2] No such file or directory: 'ffmpeg'`.
  - The new F004 acceptance uses real decoding. The workflow installed only Python dependencies and Go tools.

  Requirements:
  - Install FFmpeg through the existing Ubuntu workflow before tests run.
  - Preserve real decoding, configured coverage, and all public acceptance cases.

  Validation:
  - Run `make ci` locally.
  - Verify the exact correction commit through GitHub CI.

  Resolution:
  - The workflow now installs FFmpeg before the canonical suite.
  - Local CI passed 266 Python tests, 100% configured coverage, and Go SDK tests.
  - Hosted run `36073692639` passed at correction commit `44640dc279033ab1cad3d68f1140b1604db73a1b`.
  - The source retains real decoding and every acceptance case.

- [x] [B002] (P1) Release the job manager lock before queued cancellation callbacks.
  Goal:
  Make queued cancellation return through the public gRPC API without a deadlock.

  Evidence:
  - A real queued future invoked its completion callback inside `Future.cancel()`.
  - The manager held its lock while the callback attempted to acquire that same lock.
  - The public `CancelTranscribeJob` call and active worker could not finish.
  - `/tmp/dictator-b002-cancel-before.log` contains the thread trace from the failed acceptance test.

  Requirements:
  - Transfer ownership of the queued future under the manager lock.
  - Invoke cancellation outside that lock.
  - Release queue capacity once and preserve terminal cancellation across repeat requests.

  Validation:
  - Cancel queued work through authenticated gRPC while another job occupies the worker.
  - Verify that the request returns and the active worker can finish.
  - Run `make ci`.

  Resolution:
  - The manager now removes the future under its lock and invokes cancellation outside the lock.
  - Public gRPC checks verify request completion, repeated cancellation, exact queue capacity, and active worker completion.
  - `make ci` passed 263 Python tests, 100% configured coverage, and Go SDK tests.
  - Evidence: `/tmp/dictator-b002-cancel-after.log` and `/tmp/dictator-f004-transcription-ci.log`.
  - The source change remains local. Release and production activation are separate.

- [x] [B001] (P0) The hosted diarization route must return valid gRPC results.
  Goal:
  A valid authenticated `DiarizeAudio` request reached
  `dictator.mprlab.com:443`.
  The hosted route returned HTTP 504 without a gRPC content type.
  The client received no typed gRPC status and no diarization artifact.
  The route must return a valid gRPC result for each documented RPC.
  The route stops after 30 seconds when it receives no upstream response headers.
  The repair returns `FAILED_PRECONDITION` and
  `dictator.grpc.diarization.job_required` for `DiarizeAudio`.
  Production rollout and production acceptance are separate operator work.
  They do not control delivery of this issue.
  `make ci` passed 252 tests with 100 percent coverage.

  Requirements:
  - Identify the service, route, or upstream deadline that produced HTTP 504.
  - Return a typed gRPC status when a synchronous request cannot complete.
  - Keep `SubmitDiarizeAudioJob`, `GetDiarizeAudioJob`, and
    `CancelDiarizeAudioJob` available through the hosted route.
  - Make the hosted job path complete without a plain HTTP response.
  - Preserve artifact identity and final job state across each status query.
  - Do not increase a timeout as the primary repair.

  Deliverables:
  - Repair the Dictator runtime or its declared hosted route contract.
  - Add a public-route regression for gRPC content type and typed status
    behavior.
  - Add an operator probe for separate production acceptance.

  Validation:
  - Confirm that `DiarizeAudio` returns `FAILED_PRECONDITION` and
    `dictator.grpc.diarization.job_required`.
  - Confirm that the client uses only the asynchronous diarization job RPCs.
  - Confirm that each status query preserves artifact identity and final state.
  - Run `make ci`.

## Improvements

- [x] [I008] (P1) Adopt the permanent versionless selected manifest
  Goal:
  Use the permanent selected-manifest contract for the Dictator lifecycle.

  Requirements:
  - Remove `mprlab_resources.schema_version`.
  - Keep `owner`, `release`, and `resources` as the exact top-level fields.
  - Preserve the current resource topology and all independent version fields.
  - Keep local orchestration separate from the production lifecycle.

  Validation:
  - Run `make ci`.
  - Run gateway `plan-app-release` for the committed application.

- [ ] [I001] (P1) {P001} Build the Higgs TTS 3 qualification harness
  Goal:
  Produce repeatable evidence for the adoption contract from P001.

  Requirements:
  - Add `scripts/qualify_higgs_tts3.py` as the qualification entrypoint.
  - Add a versioned qualification manifest without private audio.
  - Read all revisions, hashes, hardware values, workloads, and limits from the P001 contract.
  - Use the same consented reference samples for Qwen3 and Higgs TTS 3.
  - Measure intelligibility, speaker similarity, duration accuracy, startup time, latency, real-time factor, memory, and failure rate.
  - Do a test of cloning, each approved language, code switching, long text, reference reuse, timeout, and cancellation.
  - Run a 100-request soak with the concurrency value from P001.
  - Run the approved Whisper, WhisperX, diarization, and Silero workloads during the resource test.
  - Do a test of the approved sidecar placement with gateway-supported container options.
  - Write machine-readable results and a readable qualification report.

  Deliverables:
  - Add the qualification entrypoint, manifest schema, automated tests, and usage document.
  - Record exact commands, revisions, hashes, hardware facts, measurements, and output hashes.
  - Record one result for each P001 acceptance limit.
  - Record `approved` or `rejected` as the final result.

  Validation:
  - Reproduce all recorded samples from the qualification manifest.
  - Confirm that each accepted file is a 24 kHz mono WAV file.
  - Confirm that the report contains no omitted result or undefined limit.
  - Confirm that an approved result meets every P001 limit.
  - Run the qualification harness tests.

- [ ] [I002] (P1) {I001} Replace Qwen3 with the Higgs TTS 3 sidecar
  Goal:
  Replace the Qwen3 API and runtime in one forward-only change.

  Requirements:
  - Start this issue only when I001 records `approved`.
  - Use the model, runtime, container, settings, limits, and placement from P001 and I001.
  - Reserve protobuf number `1` and the name `SYNTHESIS_ENGINE_QWEN3`.
  - Add `SYNTHESIS_ENGINE_HIGGS_TTS3` with protobuf number `3`.
  - Add `HIGGS_TTS3` with the internal value `higgs_tts3`.
  - Regenerate the checked-in Python and Go SDK files.
  - Route reference-audio synthesis to Higgs TTS 3.
  - Keep Russian preset-speaker synthesis on Silero.
  - Require `speaker_artifact_id` and `speaker_transcript_text` for Higgs voice cloning.
  - Implement `HiggsTTS3Backend` with the approved sidecar HTTP contract.
  - Apply the approved timeout, text, sampling, and inflight limits.
  - Propagate gRPC deadlines and job cancellation to the sidecar request.
  - Validate the sidecar identity, response status, error body, and WAV properties.
  - Map sidecar failures to documented Dictator error codes.
  - Exclude text, reference audio, data URLs, and tokens from normal logs.
  - Build the sidecar image from the approved immutable revisions.
  - Verify all model hashes before the sidecar becomes ready.
  - Add the sidecar to `docker-compose.yml` with its required health check.
  - Preserve current artifact, duration, chunk, progress, timeline, and Silero behavior.
  - Remove all Qwen3 code, configuration, dependencies, images, assets, tests, and documentation.
  - Remove Qwen3 and its FlashAttention package from `Dockerfile.gpu`.
  - Keep the GPU packages that the other Dictator services require.
  - Update the CLI, browser demo, examples, README, and client documentation.

  Deliverables:
  - Add the Higgs protobuf, domain, routing, backend, configuration, and generated SDK contracts.
  - Add the immutable sidecar image definition and model verification data.
  - Add the two-service local Compose contract and image probes.
  - Add contract, adapter, cancellation, failure, image, and workflow tests.
  - Remove all active Qwen3 surfaces from the source tree.

  Validation:
  - Run `make ci`.
  - Do a test of the adapter with a controlled local HTTP service.
  - Do a test of direct synthesis and asynchronous synthesis jobs.
  - Do a test of defaults, explicit engine values, and rejected protobuf value `1`.
  - Do a test of timeout, cancellation, invalid audio, model mismatch, and an unavailable sidecar.
  - Do a test of artifacts, duration limits, progress, timelines, Silero, and Whisper.
  - Complete one real GPU voice-clone request through Dictator and the sidecar.
  - Scan active files for Qwen3 identifiers, dependencies, model assets, and configuration.

- [ ] [I003] (P1) Migrate the current Dictator lifecycle to the selected manifest
  Goal:
  Replace the numbered production contract without a change to local orchestration.

  Requirements:
  - Keep `docker-compose.yml`, local scripts, `make up`, `make down`, and local tests.
  - Rewrite `.mprlab/deploy/resources.yml` for the permanent versionless selected-manifest contract.
  - Declare only the current Dictator image and its current production resources.
  - Preserve the public Dictator gRPC capability and Caddy route.
  - Bind private values through `.mprlab/deploy/.env` and typed private-value resources.
  - Delegate `make release`, `make publish`, and `make deploy` to the physical sibling gateway.
  - Remove `scripts/release.sh`, `scripts/publish-release.sh`, `scripts/deploy.sh`, and `scripts/release/`.
  - Replace their contract tests with gateway delegation tests.
  - Keep application source CI separate from gateway lifecycle validation.

  Deliverables:
  - Add the current versionless Dictator selected manifest.
  - Add canonical lifecycle delegation for one Dictator image.
  - Remove obsolete app-owned production lifecycle paths.
  - Preserve all app-owned local orchestration paths.

  Validation:
  - Run the gateway selected-manifest isolation check from the primary checkouts.
  - Confirm that the plan contains only Dictator-owned resources.
  - Confirm that the plan preserves the public gRPC route.
  - Run the local orchestration contract tests.
  - Run `make ci`.

- [ ] [I004] (P1) {I002,I003} Add Higgs TTS 3 to the selected-application lifecycle
  Goal:
  Add the approved two-image topology to the current production manifest.

  Requirements:
  - Use the placement and container options that I001 approved.
  - Declare immutable Dictator and Higgs TTS 3 image artifacts.
  - Declare both services, placements, GPU needs, volumes, ports, health checks, and dependency order.
  - Declare the private Higgs HTTP capability for Dictator.
  - Keep the existing public Dictator gRPC capability and Caddy route.
  - Add each required private value as a typed resource.
  - Seal both images in one application release definition.
  - Keep `docker-compose.yml` as the local orchestration contract.

  Deliverables:
  - Update `.mprlab/deploy/resources.yml` with the approved Higgs topology.
  - Add one release definition for both immutable images.
  - Add lifecycle tests for image identity, capability resolution, order, and health checks.

  Validation:
  - Run the gateway selected-manifest isolation check from the primary checkouts.
  - Confirm that the plan contains only Dictator-owned resources.
  - Confirm that the plan resolves the private Higgs capability.
  - Confirm that the plan preserves the public gRPC route.
  - Confirm that the release receipt fixture identifies both image digests.
  - Run `make ci`.

- [ ] [I005] (P1) {I004} Verify the Higgs TTS 3 candidate in a non-production environment
  Goal:
  Prove the replacement on the non-production host that P001 identifies.

  Requirements:
  - Deploy the exact candidate image digests through the selected-application lifecycle.
  - Record the host, GPU, driver, memory, storage, model, image, release, and gateway identities.
  - Do a test of authenticated upload, synthesis, job polling, download, duration, and timeline operations.
  - Do a test of Silero synthesis and all unchanged transcription services.
  - Run the I001 corpus and soak workload through the public non-production route.
  - Run the approved concurrent GPU workload.
  - Compare all measurements with the P001 limits.
  - File each reproducible contract failure as a separate BugFix issue.

  Deliverables:
  - Record the deployment receipt and exact runtime identities.
  - Record API, quality, performance, resource, and soak evidence.
  - Record `accepted` or `rejected` as the final result.

  Validation:
  - Confirm that the deployed digests match the release receipt.
  - Confirm that all authenticated API workflows pass.
  - Confirm that every P001 limit passes.
  - Confirm that the active containers contain no Qwen3 runtime or model asset.
  - Confirm that each found defect has a BugFix issue.

- [ ] [I006] (P1) {P002} Implement the bounded Qwen3 job migration
  Goal:
  Implement only the persisted-record action that P002 approves.

  Requirements:
  - Use the record selection, target state, retention rule, and storage path from P002.
  - Add a dry-run mode that changes no record.
  - Reject records outside the approved selection.
  - Preserve completed audio and timeline artifacts.
  - Write a receipt with counts, record identifiers, prior states, final states, and errors.
  - Make a repeated execution produce no additional record change.
  - Add fixture tests for each selected and rejected record state.

  Deliverables:
  - Add the bounded one-off migration command and its tests.
  - Add the dry-run report and receipt schema.
  - Document the exact execution and verification commands for I007.

  Validation:
  - Run the migration tests with production-shaped fixtures.
  - Confirm that dry-run output matches the selected fixture records.
  - Confirm that a second fixture run changes no record.
  - Run `make ci`.

- [!] [I007] (P1) {I005,I006,P002} Execute the production Higgs TTS 3 cutover
  Goal:
  Activate the accepted replacement through one authorized production operation.

  Requirements:
  - Use the cutover order, maintenance window, client gates, and recovery boundary from P002.
  - Confirm that every client gate from P002 is completed.
  - Release and publish the exact source revision that I005 accepted.
  - Verify both published image digests before deployment.
  - Run the I006 migration in dry-run mode.
  - Compare the dry-run receipt with the approved P002 selection.
  - Deploy through the selected-application gateway lifecycle.
  - Run the authenticated production acceptance workflow.
  - Execute the I006 migration only after runtime acceptance passes.
  - Remove the one-off migration command after a successful migration.
  - Record source, release, publication, deployment, image, model, gateway, and migration identities.

  Deliverables:
  - Record the sealed release and publication receipts.
  - Record production runtime, public API, and migration acceptance evidence.
  - Update release notes and durable operator documentation.
  - Remove the completed one-off migration path.

  Validation:
  - Confirm that production runs the accepted image and model identities.
  - Confirm that authenticated upload, synthesis, job, download, duration, and timeline operations pass.
  - Confirm that Silero and all transcription services pass.
  - Confirm that all client gates remain completed.
  - Confirm that the active runtime and source tree contain no Qwen3 path.
  - Confirm that the one-off migration command no longer exists.

  Blocked:
  - The production maintenance window, credentials, and deployment authorization are not recorded.

## Maintenance

## Features

- [-] [F005] Add Pocket TTS to Dictator for English, French, Spanish, and Russian
  Goal:
  Dictator clients with access to `VoiceService` can select Pocket TTS.
  Each language has a model and voice data for the same female narrator.
  Russian uses the slow Shtorm model.
  Clients can use this engine without TellTale, a voice sample, or an external speech service.

  Requirements:
  - Add one engine with the internal name `pocket_tts` to `dictator/synthesis/models.py`.
  - Use Pocket TTS only for requests with `synthesis_engine = SYNTHESIS_ENGINE_POCKET_TTS`.
  - Select the model and voice data from the language of the request.
  - If the client does not select an engine, keep the default engine selection.
  - Keep Qwen3 voice cloning and the Silero Russian presets available.
  - Keep the Higgs TTS 3 work in I002 independent of Pocket TTS.
  - Keep the changes in Dictator. Keep TellTale playback and production activation independent of this work.

  Deliverables:
  1. Prepare the four models and the narrator data.
     - Use the TellTale F041 catalog in `apps/mobile/src/pocket/catalog.json` as the initial reference.
     - Use the four F041 voice files from the Pocket TTS 4.0.1 export.
     - Supply the model catalog, voice files, and test passages as Dictator build inputs.
     - For `en`, select `kyutai/pocket-tts-without-voice-cloning` with `languages/english/model.safetensors`.
     - For `fr`, select the same repository with `languages/french/model.safetensors`.
     - For `es`, select the same repository with `languages/spanish/model.safetensors`.
     - For `ru`, select `ArtShtorm/Shtorm-PocketTTS-RU` v2 with `config_slow.yaml`, `model_slow.safetensors`, and `tokenizer.model`.
     - Record the source revision, file size, tokenizer, voice version, and license for each model and voice file.
     - Before you add files to the image, verify the rights for service operation and distribution.
     - Include the credits for Kyutai, ArtShtorm, Qwen3-TTS VoiceDesign, and the Russian stress dictionary.
     - Extend `scripts/prefetch_synthesis_models.py` and `Dockerfile.gpu` to install the files in `DICTATOR_MODEL_ROOT`.
     - Verify a clean build without a TellTale checkout, a private recording, or a local model cache.

  2. Extend the Speech v1 contract.
     - Start with a test for the new value in `SynthesisEngine`.
     - Add `SYNTHESIS_ENGINE_POCKET_TTS = 4` to a new revision of `voice.proto`. Keep value `3` for Higgs in I002.
     - Set `SCHEMA_COMMIT` in `scripts/generate_grpc_stubs.py` to the revision with the complete schema set.
     - Regenerate the Python bindings with `make proto`.
     - Add the narrator to `ListSynthesisVoices` for each language with `voice_id = "narrator"` and `requires_reference_audio = false`.
     - Set the default voice and native sample rate of 24 kHz for each Pocket TTS language.
     - Use the engine and language filters together.
     - For Pocket TTS, accept only `en`, `fr`, `es`, or `ru` as the base language in `language_code`.
     - Accept only one text source, `text` or `text_artifact_id`.
     - Accept plain text and an optional `preset_speaker` of `narrator`.
     - If the client supplies no preset, select `narrator` for the requested language.
     - Reject missing text, missing or unknown languages, unknown presets, SSML, reference audio, and speaker transcripts with `INVALID_ARGUMENT`.
     - Use the same rules for `SynthesizeSpeech` and `SubmitSynthesizeSpeechJob`.

  3. Connect the engine to Dictator.
     - Start with a Linux test of the F041 C++ engine and the four model and voice pairs.
     - Use a Python binding to the engine. Supply the engine as a build dependency with a declared version.
     - Add a Pocket TTS backend and session in `dictator/synthesis` with the `SynthesisBackend` and `SynthesisSession` interfaces.
     - Use one backend registry for `SpeechSynthesisService` and `dictator/runtime/service_runtime.py`.
     - For the first request in each language, load only the applicable model and voice data.
     - Set limits for models in memory, requests in progress, and text in each chunk.
     - Isolate the text, audio, and generator state of each request.
     - If a model is missing or damaged, give the language and cause in the error message.
     - Keep other languages and services available. Do not select a different engine after an error.

  4. Apply the F041 speech settings.
     - Prepare a copy of the input for Pocket TTS with `NFC` normalization in place of `clean()`.
     - Use the phrase and chunk rules in the TellTale F041 function `narrativeChunks` as the reference.
     - Keep paragraph boundaries and the initial text for the optional timeline.
     - For English and French, use seed `626`, commas, and `…` at phrase boundaries.
     - Keep `…` in the speech input. The `NFKC` operation in `clean()` changes this character to three periods.
     - For Spanish, use seed `626`, commas, and three periods `...`. Start each dialogue question in a new chunk.
     - For Russian, use seed `1`, eight decode steps, the local stress dictionary, and RuAccent.
     - For Russian, split a sentence that is too long for one chunk after its last clause.
     - Keep acute accents and `ё` from the input. Keep the initial word sequence in all four languages.
     - Keep the playback speed at `1×`. Do not add the Dictator pause of 0.18 seconds between Pocket TTS chunks.
     - Start each chunk at the same point in the random sequence as the F041 engine. The seeds alone do not give the F041 recording.
     - Apply one gain to the full recording. Do not use `dynaudnorm` for Pocket TTS.

  5. Complete the client and job workflow.
     - Use the Dictator artifact store and the default 24 kHz mono WAV format with `pcm_s16le`.
     - Keep the output format rules and the `max_duration_seconds` limit.
     - Give the measured duration, audio format, chunk count, and optional timeline for direct requests and jobs.
     - Keep the engine, language, progress, and job state in the job store.
     - If the client cancels a job or a direct request, stop synthesis.
     - At the gRPC deadline for a direct request, stop synthesis.
     - Remove incomplete output after an error or cancellation. Keep input text, audio, and credentials out of logs.
     - Add examples for voice selection, direct requests, and jobs to `docs/client-integration.md` and `README.md`.
     - Show how to use `SynthesisClient` with each language and how to retrieve the audio artifact.

  Validation:
  - Use `make proto-check` to verify the bindings. Use `make test TEST_PATTERN=test_pocket_tts.py` for the new unit tests.
  - Do a test of model selection, text preparation, voice discovery, incorrect requests, and the Qwen3 and Silero defaults.
  - Add authenticated gRPC tests in `tests/integration/test_grpc_transport_integration.py` for all four languages with direct text and text artifacts.
  - Verify that `ListSynthesisVoices` gives four Pocket TTS results without a language filter and one for each applicable filter.
  - Verify that incorrect requests stop before model access and job creation.
  - Compare direct results with job results. Verify the WAV header, sample count, duration limit, and timeline boundaries.
  - Do a test of cancellation before and during synthesis, deadlines, missing files, damaged voice data, and a service restart.
  - For requests that start at the same time, verify the isolation of voices, text, and audio.
  - With external network access off, generate each version of `The Blue Door` in the Linux image.
  - Compare each recording with the F041 sample for the same language. Listen for the same narrator and pace.
  - Verify the dialogue, names, and numbers. Compare the spoken words with the input for omissions, repetitions, and additions.
  - Listen to the Russian stress in `Ми́ла`, `А́нна`, and `огонько́в`.
  - Generate ten minutes of speech in each language. Verify the complete text and the audio at each chunk boundary.
  - Reject lost chunks, repetitions, and gaps that do not agree with the speech input.
  - Record the host configuration, model versions, load time, first chunk time, total time, peak memory, and failures.
  - Compare the ratio of audio duration to generation time for one request and multiple requests at the same time.
  - Record the results for each language and the commands necessary to do the tests again.

  Status (2026-12-22):
  - The branch `feature/F005-pocket-tts` contains the completed source change. It is not published or deployed.
  - The backend uses the `pocket-tts` 4.0.1 Python package instead of the F041 C++ engine.
  - The package reads the F041 narrator state without a change. Each model operates in its own process because the package is not thread-safe.
  - The four voice files are the F041 files. `dictator/synthesis/pocket/NOTICE.md` records the credits and licenses.
  - The text rules gave the same chunks as `narrativeChunks` for 6,000 random passages in four languages.
  - After a cancellation or a deadline, synthesis stops before the next chunk. This change also applies to Qwen3 and Silero.
  - The schema commit is on the branch. Use a merge commit for the pull request. A squash or a rebase removes the schema commit from history.
  - 312 Python tests passed with 100% configured coverage. `make proto-check` passed.
  - An independent review found eight defects. All of them are corrected.
  - A Linux container installed the models with no local cache. It then made each version of The Blue Door with no network access.
  - The client guide examples and the Pocket TTS image check passed in the same container.
  - Damaged files, missing files, cancellation, deadlines, and a stopped model process gave the specified results with the real models.
  - Each language gave 12 to 14 minutes of speech from one text. A speech recognizer found no lost or repeated words in 180 paragraphs.
  - The recognizer heard some different words in French (3.0%) and Russian (1.4%). Examples are `comprirent`, `étang gelé`, `Анна`, and `инея`.
  - A chunk limit from the F041 rules puts a pause in one French phrase, between `personne ne` and `vint`.
  - The user heard a grainy sound in the first recordings. Two differences from the F041 recordings were found and removed.
  - The `dynaudnorm` filter increased the volume in the middle of each recording by 10 to 12 dB. Pocket TTS does not use this filter now.
  - The F041 engine uses one more set of random values before the speech. Thus, the same seeds gave a different performance.
  - In the Linux container, each new recording of The Blue Door agrees with the F041 iOS recording. Only the volume is different.
  - The correlation of each pair is 0.9998 or more.
  - The user listened to the corrected recordings and confirmed that the grainy sound is gone.
  - The backend uses the GPU. The CPU of the GPU host was too slow for simultaneous requests.
  - The random values come from the CPU generator. A GPU generator gives different values for the same seed.
  - If a model does not load, the backend releases its idle models. They can hold the GPU memory that the next load needs.
  - Tests on `computercat` used the Dictator service from this branch in a temporary container with the running Dictator image.
  - Each recording of The Blue Door from the GPU agrees with the F041 iOS recording. The correlation of each pair is 0.9997 or more.
  - Four long texts at the same time gave 17.4 seconds of speech per second in total. Each request gave 4.4 to 4.6.
  - One short request, with the model load, took 7 to 8 seconds for 28 to 33 seconds of speech.
  - The first chunk took 4 to 5 seconds with the model load. With four loads at the same time, it took 6 to 8 seconds.
  - Four models used 3.6 GB of GPU memory and 6.4 GB of system memory. The long texts did not increase these values.
  - In a direct comparison, four requests on the CPU gave 2.3 to 2.4 in total. The F041 C++ engine on the CPU gave 2.3.
  - Cancellation, a deadline, damaged files, missing files, and a stopped model process gave the specified results on the GPU.
  - The long texts from the GPU had no new word errors. In 22 of 486 chunks, the audio was different from the macOS audio.
  - A second independent review found three problems in the GPU change. All of them are corrected.

  Status (2026-12-23):
  - The user heard a grainy sound in a new Russian Story. The deployed service still gave the approved Russian recording.
  - The user listened to a Russian sample with seed `1` and eight decode steps, and selected it. It replaces seed `611` and one step.
  - The other languages keep seed `626` and one decode step.
  - Thus, the Russian recording of The Blue Door is no longer the same as the F041 recording.
  - A speech recognizer found no lost or repeated phrases in 145 Russian chunks with the new values.
  - On a Mac CPU, the new values took 1.4 to 1.6 times as long for the two longer texts. The GPU time is not measured.

  Status (2026-12-24):
  - The user reported too many incorrect stresses in Russian narration, and approved the use of RuAccent.
  - The dictionary marks each word that has one possible stress. RuAccent marks homographs and unknown words from the sentence.
  - RuAccent replaces the F041 context rules. The stress before `-то`, `-либо`, and `-нибудь` has its own rule.
  - The comparison used 43 texts with stress that Kamu reviewed. They contain 13,079 words of two or more syllables without `ё`.
  - Words without a stress mark decreased from 12.85% to 0.17%. Words with a different stress increased from 0.66% to 1.36%.
  - The reviewed texts came from RuAccent. Thus, some of the differences are errors in those texts, such as `по́няла`.
  - The small RuAccent dictionary gave the same result as the full dictionary, which uses approximately 1.3 GB more memory.
  - RuAccent can change `небо` to `нёбо`. Thus, the service uses only its stress and keeps the letters of the author.
  - The service gave no errors for 6,600 chunks with random characters. One chunk took 15 to 19 ms on a Mac CPU.
  - A Russian model process used 1.8 GB of system memory on the Mac.
  - Some stresses stay incorrect. One example is `полша́га` in place of `полшага́`. An acute accent in the input corrects them.
  - RuAccent 1.6.0 replaces 1.5.8.3 and the local corrections for homographs and double stress. Its model files are the same.
  - Each version gave the same stress in 879 chunks of the Kamu texts.
  - Each part of a compound has its own stress. An accent or `ё` in one part does not change the other parts.
  - The prefix `кое-` has no stress. The adverbs `по-моему`, `по-твоему`, and `по-своему` have a fixed stress.

  Remaining work:
  - Measure Pocket TTS on the GPU while the other Dictator models are in use.
  - Build the full GPU image and run `scripts/test-docker-image.sh`.
  - Listen to the corrected recordings for the narrator, the pace, and the Russian stress.

  Commands:
  - `make test TEST_PATTERN=test_pocket_tts.py`
  - `make test-integration INTEGRATION_TESTS=test_grpc_transport_integration`
  - `python scripts/pocket_tts_acceptance.py --output DIRECTORY --concurrent`
  - `python scripts/pocket_tts_acceptance.py --output DIRECTORY --concurrent --long`

- [x] [F004] (P1) Report exact processed input audio quantities.
  Goal:
  Supply native input measurements for LLM Proxy F070 through the current public gRPC contract.

  Requirements:
  - Measure decoded samples and their sample rate at the actual processing boundary.
  - Cover transcription, alignment, diarization, subtitles, and reference extraction.
  - Preserve exact quantities through results, durable jobs, Python clients, and the generated Go SDK.
  - Keep absent measurements distinct from measured zero values.
  - Do not infer input duration from word timestamps, artifact metadata, or selected output clips.
  - Keep charge policy, SDK publication, and production activation separate from this source change.

  Validation:
  - Exercise authenticated artifact upload and public gRPC operations with real audio and controlled models.
  - Verify exact quantities after storage restart and with word output disabled.
  - Verify absent usage for queued, failed, and canceled work without a completed measurement.
  - Run `make ci` and generated SDK serialization checks.

  Resolution:
  - All five input operations now retain exact decoded sample count and sample rate through the public API.
  - Direct responses, saved jobs, Python clients, and generated Go messages use one typed measurement contract.
  - Public gRPC checks verify resampling, output independence, both subtitle modes, language detection, restart, and corrupt retained records.
  - Unknown usage remains absent for queued, running, canceled, and failed jobs without a completed result.
  - Initial acceptance failed in all eleven added media route cases because native usage was absent.
  - Acceptance also exposed B002, which is resolved in the same local source.
  - Final `make ci` passed 266 Python tests, 100% configured coverage, and Go SDK tests.
  - The separate Go consumer verifies all nine response messages and the existing synthesis fields.
  - SDK version `v1.12.0` is declared. Publication and LLM Proxy acceptance remain separate work.
  - Evidence: `/tmp/dictator-f004-final-ci.log` and `/tmp/dictator-f004-media-acceptance.log`.
  - Source acceptance did not include release or production activation.
  - F002 subsequently published SDK v1.12.0 and verified the released consumer on September 25, 2026.

- [ ] [F003] (P1) Add qualified Bulgarian forced alignment for supplied transcripts.
  Goal:
  Align accepted Bulgarian audio against an exact supplied transcript through the public alignment API.
  Evidence (2026-09-23):
  - LLM Proxy operation `mop_d70826f8327790380bcbbf2dab6d31f2` maps to native job `4e4cd4a7b0b448fd898d04d2a4bc2d17`.
  - Its retained record contains `dictator.alignment.input.invalid_language` and `unsupported language: 'bg'`.
  - The native job failed before model loading. Audio quality and transcript correctness were not evaluated by alignment.
  - Deployed `SUPPORTED_ALIGNMENT_LANGUAGES` omits `bg`.
  - Installed WhisperX `DEFAULT_ALIGN_MODELS_TORCH` and `DEFAULT_ALIGN_MODELS_HF` both omit a Bulgarian model.
  - Adding the language identifier alone cannot supply a working model.
  Requirements:
  - Select and qualify an explicit Bulgarian alignment model and its character vocabulary.
  - Verify its license, artifact revision, tokenizer, audio requirements, and deployment dependencies before activation.
  - Define explicit language-to-model routing and model preparation for Bulgarian.
  - Add `bg` to public alignment discovery only after its model contract passes acceptance.
  - Preserve the exact supplied transcript and accepted audio bytes.
  - Produce ordered spoken words, observed timestamps, and aligned SRT through the existing result contract.
  - Reject unsupported languages before job admission with a typed validation error.
  - Preserve the failed operation and its native record as diagnostic evidence.
  Deliverables:
  - Qualified model configuration, runtime integration, public discovery, tests, and operator preparation instructions.
  Validation:
  - Exercise the public alignment API with licensed Bulgarian fixtures and exact source transcripts.
  - Prove Cyrillic handling, punctuation behavior, word order, timestamp coverage, and SRT output.
  - Prove unsupported-language rejection and explicit failure for absent model artifacts.
  - Use LLM Proxy for the Dictator route test.
  Cross-repository coordination:
  - LLM Proxy B258 owns capability validation and safe failure reporting at the gateway.
  - Creative Director I016 uses MediaOps for its ElevenLabs alignment test. F003 adds Bulgarian alignment to Dictator.
  Scope:
  - This is a new alignment language capability. Existing Bulgarian diarization does not provide forced alignment.
  - This issue record authorizes no new provider request, release, or deployment during diagnosis.


- [x] [F002] (P1) Publish the current Go SDK through the application lifecycle.
  Goal:
  Publish the current Dictator Go SDK through the canonical automated lifecycle.
  LLM Proxy F042 requires the released `preset_speaker` and `text_format` fields.

  Requirements:
  - Declare one `go_module` resource in `.mprlab/deploy/resources.yml` through the contract from merged gateway F011.
  - Use `sdk/go/dictatorspeechv1` as the source and `github.com/tyemirov/dictator/sdk/go/dictatorspeechv1` as the module path.
  - Select a new canonical semantic version for the current generated SDK.
  - Keep the SDK version independent of the application version.
  - Publish through the application lifecycle without manual tags, copied protobuf definitions, or unreleased dependencies.
  - Preserve the current application resources and local orchestration.
  - Keep gateway validation under gateway F011 and B540. Record the accepted gateway revision before publication.
  - Record the released SDK version and publication evidence for LLM Proxy F042.
  - Keep production publication subject to explicit operator authorization.

  Deliverables:
  - Add the resource declaration, lifecycle tests, and SDK publication documentation.
  - Record the automated publication receipt and a consumer verification result.

  Validation:
  - Verify the module path and the generated `preset_speaker` and `text_format` fields.
  - Verify initial publication, exact retry, unchanged-source reuse, and changed-source rejection through the public lifecycle.
  - Verify that the release receipt identifies the SDK source, version, tag, and commit.
  - Download the released module through the Go package manager and compile a consumer that uses both fields.
  - Run the applicable repository validation before publication.

  Implementation:
  - Declared `go-sdk` at `v1.11.0` with the required source and module path.
  - Preserved the existing application resources and local orchestration.
  - Added `make test-sdk-publication` for the SDK consumer and Gateway lifecycle tests.
  - Added Go SDK tests to `make ci`.
  - Added `make verify-released-sdk` for a separate consumer with a new Go module cache.
  - Added `docs/go-sdk-publication.md` with the publication procedure and required evidence.

  Validation evidence:
  - The new consumer test first failed because the manifest had no `go_module` resource.
  - The declared SDK consumer passed with both fields after protobuf serialization.
  - Gateway validated all five resource declarations through Ansible: 42 successful tasks, zero changes, and zero failures.
  - The Gateway module tests passed in 83.106 seconds through `make test-sdk-publication`.
  - These tests covered initial publication, exact retry, unchanged-source reuse, changed-source rejection, module identity, and release evidence.
  - `make ci` passed with 253 Python tests, 100% configured Python coverage, and the Go SDK tests.
  - CI used the declared gRPC generator `v1.5.1` through a repository-local tool directory.
  - The successful command was `GOPATH="$PWD/tools/go" GOMODCACHE="$(go env GOMODCACHE)" make ci`.
  - The initial CI failure used the installed generator `v1.6.2` and changed generated stubs.
  - Regeneration with `v1.5.1` restored the tracked SDK source.
  - The inspected Gateway HEAD was `7a215cd9cbcb066bbbb5afb75a5c6134bcc77e2f` with existing uncommitted changes.
  - This Gateway identity is inspection evidence. It is not an accepted publication revision.
  - The language checker found no issue in the changed prose. Existing README findings remain outside this change.
  - `make verify-released-sdk` failed with `unknown revision sdk/go/dictatorspeechv1/v1.11.0`.

  Resolution (2026-09-25):
  - Approved `make release` and `make publish` passed with installed Gateway v4.6.3 on synchronized `master`.
  - Application release v2.0.4 includes SDK v1.12.0 and the declared GPU image at `ghcr.io/tyemirov/dictator:2.0.4`.
  - Gateway published the SDK tag and verified its source files. It also verified the image and current container tag.
  - The release record is `.git/mprlab-lifecycle/releases/v2.0.4/receipt.json`.
  - Durable publication evidence is `.git/mprlab-lifecycle/deployment.json`. This publication does not deploy the service.
  - `make verify-released-sdk` passed with a fresh Go module cache and all nine input-usage response messages.
  - The consumer retained 32001 samples at 16000 Hz and verified the existing synthesis fields.
  - Release CI passed 266 Python tests, 100% configured coverage, and Go SDK checks.
  - Logs: `/tmp/dictator-f070-v463-release.log`, `/tmp/dictator-f070-v463-publish.log`, and `/tmp/dictator-f070-v112-released-sdk.log`.
  - The existing Governor findings remain unchanged. F003 is restored with its original patch.

- [ ] [F001] (P2) {I005,P003} Add explicit Higgs expressive speech controls
  Goal:
  Add the public control format that P003 defines.

  Requirements:
  - Add `SYNTHESIS_TEXT_FORMAT_HIGGS_CONTROL_TOKENS` to the protobuf contract.
  - Keep plain text as the default Higgs text format.
  - Reject Higgs control-token syntax in plain text.
  - Implement the exact grammar, token table, placement rules, and error codes from P003.
  - Implement the exact timeline rules from P003.
  - Update generated SDK files, examples, demo controls, and API documentation.

  Deliverables:
  - Add the explicit Higgs control-token format and parser.
  - Add the P003 token table for the approved model revision.
  - Add timeline-safe rendering for controlled text.
  - Add client examples for each supported control category.

  Validation:
  - Do a test of each P003 grammar rule and approved token value.
  - Do a test of each P003 invalid-input case and error code.
  - Do a test of each P003 timeline fixture.
  - Run the P003 listening corpus and confirm that all thresholds pass.
  - Run `make ci`.

## Planning

Planning issues do not authorize implementation.

- [ ] [P001] (P1) Approve the Higgs TTS 3 adoption contract
  Goal:
  Provide all fixed inputs for a reproducible Higgs TTS 3 qualification.

  Requirements:
  - Record the decision owner and source for each model, code, and data license conclusion.
  - Decide production hosting, image distribution, model distribution, attribution, and voice-cloning use.
  - Record the approved test host and its GPU, driver, CUDA, CPU, memory, and storage values.
  - Record the approved production placement and gateway-supported container options.
  - Pin the model, serving runtime, source, dependency, base image, and container revisions.
  - Record the SHA-256 value for each model and distributable artifact.
  - Define the sidecar HTTP request, response, health, identity, timeout, cancellation, and error contracts.
  - Define sampling, text, reference-audio, and global inflight limits.
  - Define the consented corpus, languages, workloads, sample count, and concurrency.
  - Define numeric limits for quality, latency, real-time factor, memory, startup, and failure rate.
  - Define the non-production host and its deployment authorization.
  - Select `approved` or `rejected` for qualification work.

  Deliverables:
  - Add `.mprlab/HIGGS_TTS3_ADOPTION.md` with all decisions and source evidence.
  - Add a machine-readable qualification contract without private audio or credentials.
  - Record each decision owner, decision date, source revision, and source location.

  Validation:
  - Confirm that every required field contains one value and no placeholder.
  - Confirm that every limit has a number, unit, sample size, and aggregation rule.
  - Confirm that every revision and model artifact has an immutable identity.
  - Confirm that the corpus records consent provenance without private audio.
  - Confirm that the selected topology uses current gateway container fields.

- [ ] [P002] (P1) {I005} Produce the production cutover plan
  Goal:
  Provide the owner-approved inputs for the production operation.

  Requirements:
  - Start this issue only when I005 records `accepted`.
  - Inventory each client that sends an explicit Qwen3 engine value.
  - Record one repository, owner, update issue, validation command, and completion gate for each client.
  - Inventory each persisted Qwen3 job state on the production target.
  - Decide the selected records, target state, retention rule, and storage path for one migration.
  - Define the migration dry run, receipt, stop condition, and verification commands.
  - Define the release revision, maintenance window, deployment owner, and credential owner.
  - Define predeployment, deployment, postdeployment, and recovery gates.
  - Define the exact authority that can approve production activation.

  Deliverables:
  - Add one cutover plan with the complete client inventory and operation order.
  - Add the approved one-off migration specification.
  - Record all owners, commands, gates, receipts, and stop conditions.

  Validation:
  - Confirm that each client has a completed update gate or no Qwen3 dependency.
  - Confirm that the migration specification selects a bounded record set.
  - Confirm that no step requires an unrecorded value or decision.
  - Confirm that each production action has an owner and evidence requirement.

- [ ] [P003] (P2) {I001} Define the Higgs expressive control contract
  Goal:
  Provide all fixed inputs for F001 without a change to the baseline replacement.

  Requirements:
  - Use the exact model revision that I001 approves.
  - List each supported control category, token, value, placement rule, and incompatible combination.
  - Define the plain-text rejection rule and each stable error code.
  - Define the timeline result for delivery, pause, sound, and written-cue controls.
  - Define the public grammar without hidden model tokens or undocumented behavior.
  - Define the listening corpus, evaluators, scoring method, and numeric acceptance limits.

  Deliverables:
  - Add one versioned control grammar and token table.
  - Add valid, invalid, and timeline fixtures for every grammar rule.
  - Add one listening-test specification with numeric limits.

  Validation:
  - Confirm that each grammar production has valid and invalid fixtures.
  - Confirm that each token maps to the approved model revision.
  - Confirm that each invalid case maps to one error code.
  - Confirm that each listening limit has a number, unit, sample size, and scoring rule.
