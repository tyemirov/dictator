# Voice clone demo

This example serves a small browser UI that records a short voice sample, sends it to a running Dictator gRPC service, converts the browser recording to WAV, synthesizes one of several preset passages from the full recorded sample, and returns the resulting WAV file to the browser.

## Run it

Start Dictator first, then run:

```bash
python -m demo.voice_clone_web.app --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080` in a browser with microphone access.

For the Dockerized demo stack, serve the page over HTTPS so microphone access also works on non-localhost hosts. The repository wrapper does that with `ghttp` plus a local TLS certificate and key:

```bash
./scripts/voice-clone-demo.sh --tls-cert /path/to/computercat-cert.pem --tls-key /path/to/computercat-key.pem
```

## Expected inputs

- No browser-side auth token is required. The backend bridge reads `DICTATOR_GRPC_AUTH_TOKEN` from its environment.

The browser does not choose the Dictator gRPC target. In Docker, the backend bridge talks to the internal alias `dictator-grpc:50051`, which is provided by the active Dictator service profile.

Read this passage as if you were telling a bedtime story to someone you love. Keep it under 30 seconds.

> At the edge of the forest stood a little house with a blue door. Every evening, an old woman left a bowl of milk on the step. One night, someone knocked. “Who’s there?” she asked. A tiny voice answered, “It’s me! I’ve come to return your bowl.”

It then asks Dictator to read back one of three preset passages in the user's voice: Genesis, the opening of Alice's Adventures in Wonderland, or Robert Frost's "Stopping by Woods on a Snowy Evening." The page uses Higgs TTS 3 only. Read its [conditions of use](../../dictator/synthesis/higgs/NOTICE.md) first.

The backend converts the browser recording to WAV, uploads the full sample, and sends the fixed sample transcript to Higgs TTS 3 so the demo follows the model’s intended `reference audio + reference transcript` contract.

Choose a **Reading style** before generating the reading. **Natural** uses plain text.
**Warm** adds affection, **Wonder** adds awe, **Whisper** uses a whispered delivery and
**Slow** reduces the pace. Each choice applies to every sentence of the selected passage.
Change the style to try the same recording again. The preview and the sample transcript
keep their original words. The bridge accepts the named styles and sends the corresponding
[Higgs controls](../../docs/higgs-controls.md) only in the target text.
