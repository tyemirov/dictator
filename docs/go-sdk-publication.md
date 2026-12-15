# Go SDK release history

Dictator retired Go SDK generation, publication, and consumer verification.
The application lifecycle publishes the GPU service image.
For current client development, see the [Speech v1 bindings](../README.md#speech-v1-bindings).

## September 25, 2026

F002 published SDK `v1.12.0` with Dictator `v2.0.4` through Gateway `v4.6.3`.
The module path was `github.com/tyemirov/dictator/sdk/go/dictatorspeechv1`.
The [release source](https://github.com/tyemirov/dictator/tree/cac7442c81a52142d769338b949f3b72363433dc/sdk/go/dictatorspeechv1)
had the tag `sdk/go/dictatorspeechv1/v1.12.0`.
The same release published `ghcr.io/tyemirov/dictator:2.0.4`.

Release CI passed 266 Python tests, 100% configured coverage, and the Go SDK checks.
A separate consumer downloaded the released module into a fresh cache and compiled successfully.
All nine responses retained 32001 samples at 16000 Hz for LLM Proxy F070.
The synthesis fields `preset_speaker` and `text_format` also passed the checks for F042.
