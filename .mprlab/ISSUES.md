# ISSUES

[repo:LLMProxy]: https://github.com/tyemirov/llm-proxy
[repo:MediaOps]: https://github.com/MarcoPoloResearchLab/MediaOps
[repo:CreativeDirector]: https://github.com/MarcoPoloResearchLab/CreativeDirector

Entries record newly discovered requests or changes.

Read @AGENTS.md (Workflow section), @POLICY.md, and relevant stack guides before implementing changes.

Format: `- [ ] [B042] (P1) {I007} Title`

- `[ ]` open, `[-]` taken, `[!]` blocked, `[x]` closed.
- Blocked issues (`[!]`) must include a `Blocked:` line in the body.

## BugFixes

- [x] [B005] (P1) {I009} Correct the GPU memory requirement of Higgs
  Goal:
  The memory requirement of Higgs is not less than the memory that Higgs uses in production.

  Requirements:
  - Measure the memory of the deployed service during repeated long requests with different reference clips.
  - Set the `higgs_tts3` requirement to the highest measured value.

  Cause:
  - The previous requirement, 13881 MiB, came from one request in a new process. The server stays in memory and keeps more memory after requests with different reference clips.
  - On 2026-12-25, the deployed service used 14545 MiB after four long requests. This is 152 MiB more than the previous requirement and the 512 MiB reserve together. No request failed.
  - In a second series of 10 long requests, the memory increased to 14098 MiB during the first two requests. It did not increase after them.

  Validation:
  - The unit test failed before the change and passed after it. Higgs now unloads an idle model when less than 15057 MiB is free.
  - The new requirement operates in production only after the next release.

- [x] [B004] (P1) Keep the first word of each Higgs chunk
  Goal:
  Higgs speech contains the first word of each chunk for each valid reference recording.

  Requirements:
  - Add 0.5 s of silence to the end of the reference audio that Dictator sends to the Higgs server.
  - Keep the 30 s limit for the recording that the client uploads.

  Cause:
  - Higgs can start its speech in the middle of a sound when the reference ends immediately after its last word. Dictator and `sglang-omni` do not remove audio from the start of a chunk.
  - On 2026-12-25, two narrator voices read an English story of 10 chunks with candidate image 2 on `computercat`. Both references had approximately 0.2 s of silence at the end.

  | Added silence of 0.5 s | Chunks with an abrupt start | Chunks without the word "But" |
  | --- | --- | --- |
  | None | 11 of 20 | 5 of 20 |
  | Before the speech | 7 of 20 | 3 of 20 |
  | After the speech | 0 of 20 | 0 of 20 |
  | Before and after the speech | 0 of 20 | 0 of 20 |

  Validation:
  - The unit test of the session failed before the change and passed after it. It reads the reference that the server receives.
  - The tests of the Higgs engine and the Higgs server passed.
  - The GPU readings used recordings that already contained the silence. I012 checks the new image with a recording that does not contain it. Other languages are not tested.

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

- [x] [I001] (P1) Qualify Higgs TTS 3 on the Dictator GPU
  Goal:
  Show if Higgs TTS 3 operates correctly on the `computercat` GPU before Dictator gets a new engine.
  Record the memory, speed, and quality values that I009 and F006 use.

  Context:
  - The candidate is `bosonai/higgs-tts-3-4b` at revision `239f63fb7b02b1aa085f98d9efae5e35cc5523e8`.
  - This model was the latest Higgs speech model with public weights on 2026-12-24.
  - Boson released Higgs TTS 3.1 on 2026-12-02. It is a hosted API, and no public weights were found.
  - The model file `model.safetensors` has 9,309,834,930 bytes.
  - Its SHA-256 value is `2f7965264c360b38180885006944aa16bd1de20f4e6cff79f6473bfcf8ae3d5a`.
  - The candidate server is `sglang-omni` 0.3.0. It requires Python 3.11 or 3.12 and `torch` 2.14.1.
  - Dictator uses `torch` 2.8.0. Thus, the server needs a separate Python environment.
  - `computercat` has one NVIDIA RTX 3090 with 24,576 MiB of memory and driver 580.196.07.
  - Boson confirms operation with 40 GB of GPU memory. Boson reports operation with 24 GB, but did not verify it.
  - The Dictator container has 64 MiB of shared memory. The `sglang-omni` guide starts its container with 32 GB.
  - The `fwd` manifest has no field for shared memory.

  Progress:
  - On 2026-12-24, the GPU test finished. `.mprlab/HIGGS_TTS3_QUALIFICATION.md` contains the report.
  - Higgs operates with 64 MiB of shared memory and releases all its GPU memory after a stop.
  - The 100 sequential requests gave no memory error. Five clips had a silence defect or reached the token limit.
  - The audio pairs are in `_scratch/I001/listen.html` on the computer of the owner.

  Resolution:
  - Result: `approved`. On 2026-12-24, the owner listened to the audio pairs and selected Higgs as the better engine.
  - The owner also decided to retire Qwen3. I011 removes it.

  Requirements:
  - Add `scripts/qualify_higgs_tts3.py` as the only entry point.
  - Use a temporary container on `computercat` with the limits of the deployed Dictator container.
  - Get authorization from the operator before each test on `computercat`.
  - Start `sgl-omni serve` from a separate Python environment on a loopback port.
  - Pin the package versions, the model revision, and the model hash.
  - Find the smallest memory limit that gives correct speech for one request at a time.
  - Measure the time to start the server and the time to stop it.
  - Measure the GPU memory before the start, at the peak, and after the stop.
  - Measure the same values for the current Qwen3 model.
  - Measure latency and real-time factor for short text and long text.
  - Compare Qwen3 and Higgs with the same reference audio and the same text.
  - Use only reference audio with recorded consent.
  - Do a test of English, French, Spanish, Russian, and Bulgarian.
  - Do a test of cancellation during speech generation.
  - Find the text length that keeps one chunk below the `max_new_tokens` limit.

  Deliverables:
  - Add the script and a report with the commands, versions, hashes, and measurements.
  - Add audio pairs for a listening test.
  - Record `approved` or `rejected` as the result.

  Validation:
  - Confirm that the server starts with 64 MiB of shared memory, or record the exact failure.
  - Confirm that the GPU memory returns to its initial value after the server stops.
  - Confirm that 100 sequential requests finish without a memory error.
  - Confirm that each result is a 24 kHz mono WAV file with the complete text.
  - Confirm that the user listened to the audio pairs and accepted the quality.

- [x] [I009] (P1) Control GPU memory for Higgs and the other Dictator models
  Goal:
  Let Dictator stop an idle Higgs process when a different model needs its GPU memory.
  F006 requires this change.

  Context:
  - `computercat` has 24,576 MiB of GPU memory. In I001, Higgs used a maximum of 13,792 MiB to 15,553 MiB.
  - Thus, 9 GB to 10.5 GB stays available for all other models.
  - Four Pocket TTS models used 3.6 GB in F005. The memory of Silero, Whisper, WhisperX, and pyannote is not measured.
  - Whisper keeps one model for each requested size, up to `large-v3`. WhisperX keeps one model for each language.
  - These models stay in memory until the service stops. Only Pocket TTS can release a model.
  - No component compares the free GPU memory with the needs of a new model.
  - Each job type has its own worker. Thus, different models can load at the same time.
  - The end of a model process releases all its GPU memory. Higgs released its memory in 0.7 s in I001.
  - I011 removes Qwen3. Thus, this issue does not move Qwen3 into a process or change between two voice-clone engines.

  Progress:
  - On 2026-12-24, the coordinator, its configuration, its tests, and the `README.md` rules were complete in the source.
  - An independent review found defects in the release of memory and in the end of the program. They are corrected.
  - The memory table contains a measured value for each model.
  - `scripts/measure_gpu_memory.py` measures each model. It must run on `computercat` with authorization from the operator.
  - The operator authorized the test on 2026-12-24. At 23:02 PST, during `whisperx/1b` with 5 minutes of audio, the GPU stopped (`Xid 79`, then `Xid 154`: node reboot required).
  - The cause of the stop is not known. The values below are from before the stop.
  - With 10 minutes of audio, in MiB: `higgs_tts3` 13522, `pocket_tts` 1195, `silero_ru` 406, `whisper/tiny` 348, `whisper/base` 566, `whisper/small` 1716, `whisper/medium` 4690, `whisper/large-v2` 9782, `whisper/large-v3` 9784, `whisper/turbo` 5258.
  - With 1 minute and 5 minutes of audio, in MiB: `whisperx/base` 1530 and 6050, `whisperx/large` 2734 and 8754. `whisperx/1b` used 5378 with 1 minute.
  - The memory of WhisperX increases with the duration of the audio, because Dictator aligns the complete audio as one segment. The table contains the values for 5 minutes.
  - After a power-off, the operator authorized a second `whisperx/1b` test. It passed on 2026-12-25 with a maximum of 77 C and 301 W, and the kernel log contained no GPU error.
  - With 5 minutes of audio, `whisperx/1b` used 11398 MiB. With 1, 5, and 10 minutes of audio, `pyannote` used 11878, 10848, and 11104 MiB. These two models had a memory limit of 12492 MiB, to protect production.
  - The measurements showed a defect. Whisper, WhisperX, and pyannote kept their memory until the service stopped. After one `pyannote` request, 12698 MiB could become free, and Higgs requires 13456 MiB with the reserve. Thus, voice cloning failed until a restart.
  - On 2026-12-25, the owner decided that Dictator can unload these models when they are idle. The change is complete in the source.
  - An independent review found defects in the release of memory after a failure and in the count of simultaneous requests. They are corrected. Each Whisper, WhisperX, and pyannote model now does the work of one request at a time.
  - The unit tests, the gRPC integration tests, and the test on the GPU pass. After a `pyannote` request, a voice clone passed without a restart. I005 contains the results.

  Requirements:
  - Measure the GPU memory of Silero, WhisperX, pyannote, and each Whisper size on `computercat`.
  - Add `GpuMemoryCoordinator` in `dictator/runtime/gpu_memory.py`. Make `SpeechExecutionRuntime` its owner.
  - Give each model a measured memory requirement in the configuration.
  - Before each model load, compare the free GPU memory with the requirement and a fixed reserve.
  - Permit only one model load at a time.
  - If the memory is not sufficient, unload the idle model with the oldest last use.
  - Confirm that the memory is free before the next model load.
  - Never stop a model process that has an active request.
  - Keep one lease for a complete synthesis request.
  - If all these model processes are active, put the new request in a queue. Serve the queue in arrival order.
  - Stop the queue wait after a cancellation or a deadline.
  - If the memory cannot become sufficient, return `dictator.runtime.gpu_memory_unavailable`.
  - Keep Silero, Whisper, WhisperX, and pyannote in the main process. The coordinator unloads Whisper, WhisperX, and pyannote when they are idle and a different model needs the memory (owner decision, 2026-12-25). Silero stays in memory.
  - Keep Higgs in memory until a different model needs the space. Its start takes 78 s to 95 s.
  - Write the model name, load time, free memory, and stop reason to the log.
  - Keep the current behavior on a host without a GPU.

  Deliverables:
  - Add the coordinator, its configuration, and the memory table.
  - Add unit tests with a controlled memory reader and controlled model processes.
  - Document the memory rules and the configuration in `README.md`.

  Validation:
  - Confirm that an idle process stops when a different model needs its memory.
  - Confirm that an active request finishes before its process stops.
  - Confirm that requests in the queue start in arrival order, and that a canceled request leaves the queue.
  - Confirm that a stopped model process gives a typed error and that the next request starts a new process.
  - Confirm that Pocket TTS, Silero, and the transcription tests pass without changes to their expected results.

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

- [x] [I005] (P1) {F006,I011} Verify the Higgs candidate image on `computercat`
  Goal:
  Show that Higgs and the other Dictator services operate correctly on the same GPU after the removal of Qwen3.

  Progress:
  - Result on 2026-12-25: `accepted`. The operator authorized a stop of the production service from 00:30 to 01:38 PST, with an interval of 4 minutes in operation.
  - Image `sha256:cb2a90bb79540df2e89ab977002b74abe854cd836c3c215c9e2178cbcf4eb074`, 23.5 GB. GPU: NVIDIA GeForce RTX 3090, driver 580.196.07, 24124 MiB free before the test.
  - 22 cycles sent Higgs, Pocket TTS, Silero, `large-v3` transcription, alignment, and diarization requests at the same time. All 132 requests passed, and Higgs stopped and started again 22 times.
  - The start of Higgs took 55 s to 79 s. A voice clone took 64 s to 92 s with this start, and approximately 7 s without it.
  - `large-v3` transcribed each of the 22 voice clones without a word error.
  - The GPU memory after a cycle stayed at 7.2 GB to 8.3 GB. The memory of the main process returned to approximately 3 GB. Thus, the memory did not increase.
  - The maximum values were 23594 MiB, 80 C, and 323 W. The kernel log contained no GPU error.
  - With four permitted requests, other requests got `RESOURCE_EXHAUSTED` while a request waited for a model. The test client sent them again each second, and all passed.
  - `scripts/test-docker-image.sh` passed with this image, including the Higgs request.
  - After the test, the production service answered its health check and could use the GPU.
  - The 30 s reference limit, the change of the volume filter, and the new Higgs memory requirement are newer than this image. The limit and the filter change passed a separate test on the same GPU.

  Requirements:
  - Use a temporary container with the candidate image on `computercat`.
  - Get authorization from the operator for the test time. The host also operates the production service.
  - Record the image digest, model revision, GPU, driver, and free memory.
  - Send Higgs, Pocket TTS, Silero, transcription, alignment, and diarization requests at the same time.
  - Use Whisper `large-v3` with the other models to cause a stop and a new start of Higgs. Do this 20 times.
  - Compare the results with the values from I001 and I009.
  - File each reproducible failure as a separate BugFix issue.

  Deliverables:
  - Record the quality, latency, Higgs start time, memory, and failure results.
  - Record `accepted` or `rejected` as the result.

  Validation:
  - Confirm that no request fails because of GPU memory.
  - Confirm that each request in the queue finishes or gives a typed error before its deadline.
  - Confirm that the memory use does not increase during 100 mixed requests.
  - Confirm that the production service operates correctly after the test.

- [ ] [I010] (P1) {I012} Compare deployed Higgs audio with the I001 Qwen3 audio
  Goal:
  Let the owner confirm the quality of the deployed Higgs engine.
  The deployed service does not contain Qwen3. Thus, use the Qwen3 recordings from I001.

  Requirements:
  - Start this issue only after I012 closes.
  - Use the public gRPC API of the deployed service for all new audio.
  - Use the I001 reference audio, transcripts, and passages.
  - Keep `_scratch/I001/out` until this issue closes. It contains the Qwen3 recordings.
  - Add dialogue, numbers, names, and one narration of ten minutes with Higgs only.
  - Make the audio pairs equal in loudness and hide the engine names.
  - Measure latency, real-time factor, duration, retries, and word errors for each Higgs recording.

  Deliverables:
  - Add one comparison page with the audio pairs and the text.
  - Record the preference of the owner and the measured values.

  Validation:
  - Confirm that each Higgs recording came from the deployed image.
  - Confirm that the owner completed the listening test.

- [x] [I011] (P1) {F006} Remove Qwen3 from Dictator
  Goal:
  Higgs TTS 3 is the only voice-clone engine. Dictator contains no Qwen3 code, model, or dependency.

  Context:
  - On 2026-12-24, the owner selected Higgs and decided to retire Qwen3.
  - F006 and this issue go into the same release. No released image contains the two engines.
  - LLM Proxy and MediaOps select Qwen3 by its protobuf value. Their voice-clone requests fail until they select Higgs.
  - The owner confirmed that no other person uses voice cloning through LLM Proxy.
  - The `qwen-tts` package fixes `transformers` at 4.57.3. RuAccent, WhisperX, and pyannote also use `transformers`.
  - The Qwen3 model uses 4.3 GB of the image.

  Progress:
  - On 2026-12-24, the removal was complete in the source.
  - The schema revision for LLM Proxy I391 is `2f45786665c30c039be084ce57df7136a6545625`. It is on `master` since the merge of pull request 93 on 2026-12-25.
  - The search for `qwen` also finds the reserved name in the generated binding, and the `qwen-vl-utils` package that `sglang-omni` requires.
  - The candidate image is 23.5 GB. The production image `26.1225.10119` is 16.2 GB. The Higgs server environment adds 12.7 GB.

  Requirements:
  - Remove `SYNTHESIS_ENGINE_QWEN3` from a new revision of `voice.proto`. Reserve the value `1` and the name.
  - Do not send a request with the value `1` to Higgs. Return `INVALID_ARGUMENT`.
  - If a request has no engine, use Higgs in each case that uses Qwen3 now. Keep Silero as the Russian default without reference audio.
  - Remove the Qwen3 backend, session, prompt cache, configuration, environment variables, and tests.
  - Remove `qwen-tts` and `flash-attn` from the requirements, and `sox` if no other component uses it.
  - Add direct requirements for `transformers==4.57.3` and each other package that `qwen-tts` supplied to Dictator code.
  - Remove the Qwen3 model from `scripts/prefetch_synthesis_models.py`, `Dockerfile.gpu`, and the image probe.
  - Move `main.py`, the browser demo, `README.md`, and `docs/client-integration.md` to Higgs.
  - Set `SCHEMA_COMMIT` to the new revision and record it for LLM Proxy I391. Dictator does not publish a Go SDK.
  - Keep the Qwen3-TTS VoiceDesign credit in the Pocket TTS notice. It describes the source of the narrator voice.

  Deliverables:
  - Add one change with the contract, code, image, and document updates.
  - Record the difference in image size.

  Validation:
  - Confirm that a search for `qwen` finds only the notice, the issue history, the changelog, and the qualification files.
  - Confirm that a request with the value `1` returns `INVALID_ARGUMENT`.
  - Do a test of the default engine for each combination of language and reference audio.
  - Confirm that the Russian stress tests, WhisperX alignment, and diarization give the same results as before.

- [-] [I012] (P1) {B004,I005,I391@LLMProxy} Release and deploy Higgs in Dictator and LLM Proxy
  Goal:
  The production services use Higgs for voice cloning.

  Requirements:
  - Get authorization from the owner before each release, publish, and deploy operation.
  - Install the verified Higgs model files in the model cache volume on `computercat` before the deployment.
  - Confirm that the NVIDIA device list on `computercat` has no missing files. An old list stopped the service on 2026-12-24.
  - Build the image from the current source. The source is newer than the image that I005 accepted. Run `scripts/test-docker-image.sh` with the new image and one voice clone with a 30 s clip before the publication.
  - With the same image, let a narrator voice from B004 read its story from the original recording. Confirm that no chunk loses its first word.
  - Measure the GPU memory of the clone with the 30 s clip. B004 adds 0.5 s to the reference that the memory requirement used.
  - Release and publish that image.
  - Release and publish the LLM Proxy version from I391.
  - Before the LLM Proxy deployment, finish or cancel each `qwen3-tts` operation. LLM Proxy does not start while one is in its queue or operates.
  - Stop LLM Proxy and make a backup of its database. The previous version cannot use the database after the migration.
  - Deploy Dictator, and then deploy LLM Proxy immediately. Voice-clone requests fail between the two operations.
  - If the Dictator deployment fails, deploy the last image that contains Qwen3. This is `26.1225.10119` or a later version.
  - If the owner restores that image, also restore the previous LLM Proxy version and its database backup.

  Progress (2026-12-25):
  - Dictator `26.1225.211107` is in production on `computercat`. It is commit `28e0e86d95cd2f012c8eea5afc35196493b93384` and image `sha256:714bdf07c99741789d5d5b95bc32b35e8ab25b95d57b3b5996534da0f9f049bc`.
  - The first deployment stopped during the image build because the disk of the build computer was full. It published nothing.
  - The Higgs model files are in the production volume and passed the check of `verify_model_files`. The service can use the GPU.
  - The owner started the deployment before the image checks. Thus, the voice checks used the deployed service. `scripts/test-docker-image.sh` did not run with this image.
  - Three narrator voices read the B004 story from their original recordings, and one passage used a 30 s clip. A transcription of each chunk contained its opening words in 36 of 36 chunks. No chunk had an abrupt start.
  - One narrator recording, M4-grandfather, ends with 1.2 s of silence. The added silence did not remove words from its 10 chunks.
  - The first Higgs start took 117 s, and the next start took 56 s.
  - Higgs used more memory than its requirement. B005 contains the correction, which is not in this release.
  - LLM Proxy `v1.12.47`, commit `d7cb953d4a00ea8d3b640476bd21ed7fbbf5b1ce`, is published. Its public health check gives 200.
  - The owner decided not to make a backup of the LLM Proxy database. The requests have no value, and the migration keeps the tenants and their configuration.
  - Transcription with Whisper `large-v3` operates. The checks of Silero, Pocket TTS, alignment, diarization, LLM Proxy voice cloning, and TellTale are open.

  Deliverables:
  - Record the versions, the image digest, and the deployment results.

  Validation:
  - Confirm that a voice-clone request through the public gRPC API gives Higgs audio.
  - Confirm that a voice-clone request through LLM Proxy with a voice from before the migration gives Higgs audio.
  - Confirm that Silero, Pocket TTS, transcription, alignment, and diarization operate.
  - Confirm that TellTale narration through LLM Proxy operates.

- [ ] [I013] (P2) {I392@LLMProxy,I109@MediaOps,I019@CreativeDirector} Remove Silero from Dictator and keep Pocket TTS
  Goal:
  Dictator has two speech engines. Higgs TTS 3 clones voices, and Pocket TTS supplies the built-in narrator.
  Dictator contains no Silero speech code, model, or configuration.

  Decision (2026-12-25):
  - The owner decided to remove Silero and to keep Pocket TTS.
  - Higgs can do the work of Silero for the creative works of the owner.
  - Higgs cannot replace Pocket TTS. TellTale narrates with Pocket TTS for other persons, and P001 keeps Higgs out of such services.

  Context:
  - On 2026-12-25, the production artifact store contained timelines of 16 Higgs, 7 Pocket TTS, and 3 Qwen3 recordings. It contained none of Silero.
  - Silero is the default engine for a Russian request with no engine and no reference audio.
  - Only Silero accepts SSML, stress marks with `+`, and more than one preset voice.
  - LLM Proxy offers the model `silero-ru`. It is the default Dictator speech model there.
  - MediaOps sends requests to Silero with the model name `silero_ru`.
  - Creative Director writes the file `performance/silero.ssml` for each narration. No project was found that makes audio from this file.
  - TellTale selects `pocket-tts` by name. Thus, this change does not affect it.
  - The package `silero-vad` in `requirements-higgs.txt` finds speech in audio. It is not the Silero speech engine and stays.

  Execution:
  1. LLM Proxy I392: Remove `silero-ru` and move each saved default that selects it.
  2. MediaOps I109: Remove `silero_ru` and its preset voices.
  3. Creative Director I019: Remove the Silero SSML file from narration preparation.
  4. Release and deploy LLM Proxy and MediaOps after the owner authorizes each operation. The Dictator release must come after them, because their Silero requests fail with it.
  5. I013: Remove Silero from Dictator and record the schema revision.
  6. Release and deploy Dictator after the owner authorizes each operation.
  7. LLM Proxy I393: Use the new schema revision. It can start when step 5 records the revision.
  - Steps 1 to 3 do not depend on each other.
  - Record the state of each step in this issue.

  Requirements:
  - Remove `SYNTHESIS_ENGINE_SILERO_RU` from a new revision of `voice.proto`. Reserve the value `2` and the name.
  - Remove `SYNTHESIS_TEXT_FORMAT_SSML` from the same revision. Reserve the value `2` and the name. Keep the `text_format` field, because F001 adds a value to it.
  - Return `INVALID_ARGUMENT` for a request with one of the removed values. Do not send it to a different engine.
  - Use Higgs for each request with no engine, in all languages. Without reference audio, the request gets the current Higgs error for a missing `speaker_artifact_id`.
  - Do not select Pocket TTS as a default. A request must name it, as F005 specifies.
  - Reject SSML in the text of Higgs and Pocket TTS requests, as now.
  - Remove the Silero voices from `ListSynthesisVoices`. Keep the four Pocket TTS narrators.
  - Remove the Silero backend, session, SSML code, stress-mark code, audio format, and `DICTATOR_SILERO_RU_*` variables.
  - Remove the `dynaudnorm` filter. Only Silero output uses it.
  - Remove Silero from the GPU memory requirements, `scripts/measure_gpu_memory.py`, `scripts/prefetch_synthesis_models.py`, `Dockerfile.gpu`, and the image probe.
  - Set `SCHEMA_COMMIT` to the new revision and record it for the client issues. Use a merge commit for the pull request.
  - Update `README.md`, `docs/client-integration.md`, and the changelog.

  Deliverables:
  - Add one change with the contract, code, image, test, and document updates.
  - Record the schema revision in this issue.

  Validation:
  - Use `make proto-check` to verify the bindings.
  - Do a test of the default engine for each combination of language and reference audio.
  - Do a gRPC test of the two removed values, for a direct request and for a job. Confirm `INVALID_ARGUMENT` and that no job starts.
  - Do a gRPC test of `ListSynthesisVoices` without a filter and with the Russian filter.
  - Confirm that the Pocket TTS and Higgs unit tests and their gRPC integration tests pass.
  - Search for `silero` in the repository. Confirm that it finds only the issue history, the changelog, `silero-vad`, and the reserved name in the generated binding.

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
  - Keep the Higgs TTS 3 work in F006 independent of Pocket TTS.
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
     - Add `SYNTHESIS_ENGINE_POCKET_TTS = 4` to a new revision of `voice.proto`. Keep value `3` for Higgs in F006.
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

- [-] [F007] (P1) {P001,I001,I009,F006,I011,I005,B004,B005,I391@LLMProxy,I012,I010,I087@MediaOps} Umbrella: replace Qwen3 with Higgs TTS 3
  Goal:
  Track all work that is necessary to finish the change from Qwen3 to Higgs in Dictator and its clients.
  This issue contains no implementation. Each step has its own issue.

  Decisions (2026-12-24):
  - The owner selected Higgs after the I001 listening test and decided to retire Qwen3.
  - The owner uses Higgs only for personal experiments and creative work. P001 records the license limits.
  - No other person uses voice cloning through LLM Proxy. Thus, the removal of Qwen3 has no effect on other persons.

  Execution:
  1. P001: Decide the license. Complete.
  2. I001: Qualify Higgs on the `computercat` GPU. Complete, with the result `approved`.
  3. I009: Control GPU memory.
  4. F006: Add Higgs as the voice-clone engine.
  5. I011: Remove Qwen3 in the same release.
  6. I005: Verify the candidate image with all Dictator models.
  7. LLM Proxy I391: Replace `qwen3-tts` with Higgs. It can start when I011 records the schema revision, in parallel with I005.
  8. I012: Release and deploy Dictator and LLM Proxy after the owner authorizes each operation.
  9. I010: Compare the deployed Higgs audio with the I001 Qwen3 audio.
  10. MediaOps I087: Move the Dictator calls of MediaOps to LLM Proxy.
  - MediaOps I087 does not block I012. MediaOps voice cloning stops at I012 and starts again when I087 closes.
  - LLM Proxy F072, B258, and F042 are prerequisites of MediaOps I087.
  - P003 and F001 add expressive controls. They are not necessary to close this issue.

  Progress:
  - On 2026-12-24, steps 3, 4, and 5 were complete in the source. Their GPU measurements and image checks are open.
  - The GPU of `computercat` stopped during the tests on 2026-12-24 and recovered after a power-off. The memory measurements and a real voice clone passed. I009 and F006 contain the results.
  - On 2026-12-25, I005 gave the result `accepted`. Pull request 93 merged the source into `master`. Steps 3 to 6 are complete.
  - On 2026-12-25, LLM Proxy pull request 418 merged I391 into its `master` as `d7cb953d4a00ea8d3b640476bd21ed7fbbf5b1ce`. Step 7 is complete.
  - On 2026-12-25, a side test with candidate image 2 and the `master` source lost the opening word "But" in 5 of 20 chunks of two long readings. B004 contains the cause and the correction.
  - On 2026-12-25, pull request 94 merged B004. Dictator `26.1225.211107` with Higgs is in production, and LLM Proxy `v1.12.47` is published. I012 contains the results and the open checks.

  Deliverables:
  - Keep the state of each step current in this issue.

  Validation:
  - Confirm that each dependency is closed.
  - Confirm that voice cloning operates through LLM Proxy and MediaOps for the owner.

- [x] [F006] (P1) {P001,I001,I009} Add Higgs TTS 3 as a speech engine
  Goal:
  Clients can select Higgs TTS 3 for voice cloning. Silero and Pocket TTS do not change.
  I011 removes Qwen3 and changes the default engine in the same release. Do not add code for changes between Qwen3 and Higgs.

  Progress:
  - On 2026-12-24, the contract, model process, preparation script, backend, configuration, and documents were complete in the source.
  - The unit tests and the gRPC integration tests pass with a controlled model server.
  - The GPU image build passes. In this image, the preparation script installs the model and starts the server in 3 minutes and 48 seconds.
  - On 2026-12-24, a real voice-clone request through gRPC passed. The first request took 70 s, and 64 s of this time was the model start.
  - With a 1 GiB `kv_cache_bytes`, Higgs used 13522 MiB and could not load after Whisper `large-v3` (261 MiB missing). With 512 MiB, it used 12944 MiB and spoke 139 s of audio beside `large-v3`. The default is now 512 MiB.
  - The GPU memory increases with the reference clip. One short passage used 12650 MiB with a 14 s clip, 14554 MiB with 56 s, and 18056 MiB with 84 s. These values include 265 MiB of the main process.
  - The 512 MiB cache contains 3639 tokens for the clip and the speech. Thus, the server refused a long passage with a 70 s clip and each passage with a 99 s clip.
  - Dictator now accepts a maximum of 30 s and returns `dictator.synthesis.higgs_tts3.reference_audio_too_long` for longer clips. With a 30 s clip and 143 s of speech, Higgs used 13881 MiB. This is its new memory requirement.
  - With this requirement, Higgs and Whisper `large-v3` do not stay in memory together. Dictator unloads one of them.
  - On 2026-12-25, the owner preferred a Higgs recording without `dynaudnorm`. Higgs speech now has one gain. In two passages of 139 s and 143 s, the volume of the chunks changed by a maximum of 1 dB.

  Requirements:
  1. Extend the Speech v1 contract.
     - Add `SYNTHESIS_ENGINE_HIGGS_TTS3 = 3` to a new revision of `voice.proto`. Value `3` is reserved for Higgs.
     - Keep values `1`, `2`, and `4` without changes.
     - Set `SCHEMA_COMMIT` in `scripts/generate_grpc_stubs.py` to that revision.
     - Regenerate the Python bindings with `make proto`.
     - Add `HIGGS_TTS3 = "higgs_tts3"` to `SynthesisEngine`.
     - In this issue, use Higgs only for requests with `synthesis_engine = SYNTHESIS_ENGINE_HIGGS_TTS3`.
     - Require `speaker_artifact_id` and `speaker_transcript_text`.
     - Accept only the languages in the model card of the pinned revision. They include the 11 Qwen3 languages and Bulgarian.
     - Reject SSML, `preset_speaker`, and Higgs control tokens with `INVALID_ARGUMENT`. F001 adds the control tokens.
     - Use the same rules for `SynthesizeSpeech` and `SubmitSynthesizeSpeechJob`.

  2. Add the model process.
     - Install `sglang-omni` in a second Python environment in `Dockerfile.gpu`. Keep the Dictator environment without changes.
     - Add the compiler, the CUDA paths, and the library links from the I001 report.
     - Compile the GPU code before the first client request. The first start took 226 s to 353 s in I001.
     - Start `sgl-omni serve` as a child process of Dictator on a loopback port.
     - Use the server options from I001. Do a test of `kv_cache_bytes` to make the cache size constant when other models use the GPU.
     - Get a lease from the I009 coordinator before the start.
     - Accept requests only after the server is ready and gives the correct model name.
     - Stop the complete process group. Remove all its child processes.
     - Do not use a second container. Dictator cannot stop a different container to release its memory.

  3. Install the model files.
     - Add a preparation script for the pinned revision. Store the files in the model cache volume.
     - Verify the SHA-256 value of the model before the server starts.
     - Do not download the model during a client request.
     - Keep the model out of the container image, as P001 specifies.
     - If the model is missing or damaged, return a typed error and keep the other engines available.

  4. Add `HiggsTTS3Backend` and its session.
     - Put the code in `dictator/synthesis/higgs`. Register the backend in `build_synthesis_backends`.
     - Use the `SynthesisBackend` and `SynthesisSession` interfaces.
     - Send one `POST /v1/audio/speech` request for each chunk.
     - Send `input`, `ref_audio`, `ref_text`, `response_format`, `seed`, and the sampling values.
     - Send the reference audio as a data URL. Do not give the server access to artifact files.
     - Keep each chunk at or below 400 characters. In I001, longer chunks lost text.
     - Use the temperature 1.0 and `top_k` 50. In I001, the temperature 0.8 frequently caused long silence.
     - Refuse a chunk that reaches the `max_new_tokens` limit or has more than 2 s of silence.
     - Then use a new seed, with a maximum of four attempts for each chunk.
     - If all attempts fail, return an error. Do not return incomplete speech.
     - Verify that each response is a 24 kHz mono 16-bit WAV file.
     - Close the server request after a cancellation or a deadline.
     - Keep text, transcripts, and reference audio out of the logs.

  Deliverables:
  - Add the contract, model process, preparation script, backend, and configuration.
  - Add unit tests and gRPC integration tests with a controlled HTTP server.
  - Add Higgs to the CLI, the browser demo, `README.md`, and `docs/client-integration.md`.
  - Add the license notice and the credit text from `.mprlab/HIGGS_TTS3_ADOPTION.md`.

  Validation:
  - Confirm that requests without an engine use the same engines as before.
  - Confirm that Silero and Pocket TTS tests pass without changes to their expected results.
  - Do a test of each rejected input and its error code.
  - Do a test of cancellation, a deadline, a stopped server, invalid audio, and a missing model.
  - Confirm that an idle Higgs process stops when a different model needs memory, and that Higgs can start again.
  - Complete one real voice-clone request on a GPU through the gRPC API.
  - Build the GPU image, run `scripts/test-docker-image.sh`, and record the increase in image size.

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
*do not implement yet*

- [x] [P001] (P1) Decide the license for Higgs TTS 3 use.
  Goal:
  Record if Dictator can operate Higgs TTS 3, and under which conditions.

  Resolution:
  - On 2026-12-24, the owner limited the use to personal experiments and personal creative works.
  - A commercial license is not necessary for these uses. F006 is approved.
  - `.mprlab/HIGGS_TTS3_ADOPTION.md` records the uses, the credit text, the limits, and the sources.
  - Higgs stays out of each offering that other persons can use.
  - The model files stay out of the container image.

- [ ] [P003] (P2) {I001} Define the Higgs expressive control contract
  Goal:
  Provide all fixed inputs for F001 without a change to the F006 baseline.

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
- [ ] [P004] Record the license conditions for Higgs TTS 3 in Kamu and TellTale.
  Goal:
  P001 gives approval only for the personal work of the owner. Kamu and TellTale need a decision about customer access.

  Requirements:
  - Compare P001 with the license for the model in I001.
  - Examine the supply of recorded stories to customers.
  - Examine the generation of audio for one customer at a time.
  - Include free access, paid access, standard voices and voice clones.
  - Identify the necessary written agreements, credits and records of speaker consent.
  - Keep the access limits in P001 until the owner receives written approval for a change.

  Deliverables:
  - Record the decision, scope, source, date and necessary conditions for each application in `.mprlab/HIGGS_TTS3_ADOPTION.md`.
  - Give LLM Proxy and Creative Director the access conditions for each application.

  Validation:
  - Compare each decision with the applicable license text and written agreements.
  - Make sure that customer access to Higgs is possible only with approval.
