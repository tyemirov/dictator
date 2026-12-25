# Higgs TTS 3 Qualification

This report records the I001 test of Higgs TTS 3 on the `computercat` GPU.

## Result

- Technical result: Higgs TTS 3 operates on the RTX 3090 with the conditions in this report.
- Final result: `approved`. On 2026-12-24, the owner listened to the audio pairs and selected Higgs as the better engine.
- The owner also decided to retire Qwen3. I011 tracks its removal.
- Date of the test: 2026-12-24.

## Versions

| Item | Value |
| --- | --- |
| Model | `bosonai/higgs-tts-3-4b`, revision `239f63fb7b02b1aa085f98d9efae5e35cc5523e8` |
| SHA-256 of `model.safetensors` | `2f7965264c360b38180885006944aa16bd1de20f4e6cff79f6473bfcf8ae3d5a` (verified) |
| Server | `sglang-omni` 0.3.0, `torch` 2.14.1+cu130, Python 3.11.8 |
| GPU | NVIDIA RTX 3090, 24,576 MiB, driver 580.196.07 |
| Base image | `ghcr.io/tyemirov/dictator:26.1224.202002` |
| Shared memory | 64 MiB |

## Setup That the Dictator Image Does Not Have

The server did not start until each of these items was present:

1. Install `gcc` and `g++`. The server compiles GPU code at its first start.
2. Set `CUDA_HOME` to `site-packages/nvidia/cu13` in the server environment. Add its `bin` directory to `PATH`.
3. In that directory, add the links `lib/libcudart.so` to `libcudart.so.13` and `lib64` to `lib`.
4. Make `libcuda.so.1` available in the `ldconfig` cache.

The test also used `flashinfer-jit-cache` and `flashinfer-jit-cache-sm80` 0.7.4+cu130.
The server environment uses 12 GB of disk space. The model uses 8.7 GB.

## Commands

```text
python scripts/qualify_higgs_tts3.py reference --output /work/out
python scripts/qualify_higgs_tts3.py higgs --output /work/out --server-option=--mem-fraction-static --server-option=0.45 --server-option=--tts_engine.engine.max_running_requests --server-option=1 --server-option=--tts_engine.engine.cuda_graph_max_bs --server-option=1
python scripts/qualify_higgs_tts3.py qwen3 --output /work/out
python scripts/qualify_higgs_tts3.py score --output /work/out
```

I011 removed the `qwen3` step from the script. The command above is a record of the test.

The test container had no network. It got the GPU devices and driver files directly.
The NVIDIA container runtime could not start a new container on that date, because its device list was out of date.

## Memory and Process Time

The memory values are for the complete GPU, less the use before the start.

| Measurement | Higgs, limit 0.45 | Qwen3 |
| --- | --- | --- |
| Memory after the start | 12,643 MiB | 4,438 MiB |
| Peak memory | 15,553 MiB | 6,002 MiB |
| Start time | 78 s to 95 s | 54 s |
| Stop time and memory release | 0.7 s | Not measured |

- The first start in a new container took 226 s and 353 s, because the server compiled GPU code.
- After each stop, the GPU memory returned to its initial value.

| Memory limit | Result with chunks of at most 400 characters | Peak |
| --- | --- | --- |
| 0.40 | Operates | 14,534 MiB |
| 0.37 | Operates. The cache holds 5,760 tokens. | 13,792 MiB |
| 0.34 | Rejects requests. The cache holds 735 tokens. | Not applicable |
| 0.31 | Does not start | Not applicable |

The GPU had no other load in this second table. The limit is a fraction, so other GPU use can change the cache size.
The server also has the `kv_cache_bytes` option, which sets a constant size. This test did not use it.

## Speed and Complete Text

Real-time factor is the generation time divided by the audio time. A smaller value is faster.
Whisper `medium` made the transcripts for the word error rate.

| Passage | Higgs factor | Qwen3 factor | Higgs word errors | Qwen3 word errors |
| --- | --- | --- | --- | --- |
| English, short | 0.357 | 2.717 | 0.0% | 0.0% |
| English, long | 0.406 | 1.710 | 0.3% | 1.4% |
| French, short | 0.428 | 1.910 | 0.0% | 0.0% |
| French, long | 0.431 | 1.534 | 1.9% | 1.9% |
| Spanish, short | 0.438 | 1.426 | 0.0% | 0.0% |
| Spanish, long | 0.435 | 1.459 | 1.1% | 1.4% |
| Russian, short | 0.487 | 1.374 | 0.0% | 5.7% |
| Russian, long | 0.436 | 1.469 | 0.0% | 0.4% |
| Bulgarian, short | 0.324 | Not supported | 5.1% | Not supported |

Other work operated on the host during the test. It can have an effect on the speed values.

## Defects

Higgs can stay in silence after a sentence until it reaches the token limit.

| Condition | Clips with a defect |
| --- | --- |
| Temperature 0.8, three difficult chunks with 6 seeds each | 10 of 18. The silence was 2.2 s in one clip and 11.9 s to 32.6 s in nine clips. |
| Temperature 1.0, the same chunks and seeds | 2 of 18. The silence was 2.1 s and 2.7 s. |
| Temperature 1.0, 100 sequential requests of at most 200 characters | 5 of 100 |
| Temperature 1.0, 18 long-passage chunks with different seeds | 2 of 18 |

- The 100 requests gave no memory error and no server error.
- Boson recommends the temperature 0.8. Use 1.0 with `top_k` 50. The server uses `top_p` 0.8 as its default.
- Refuse audio that has more than 2 s of silence or reaches the token limit. Then use a new seed.
- Set the token limit to 4 for each character, with a minimum of 200.

Long chunks lose text. Each length had 6 seeds:

| Characters | Word error rate |
| --- | --- |
| 94, 131, and 257 | 0% |
| 358 | 0% to 1.6% |
| 512 | 1.1% to 18.3% |
| 893 | 61.0% to 81.1% |

The 512-character clips had no long silence. Thus, the silence check does not find lost text. Keep each chunk at or below 400 characters.

## Cancellation

The client closed a request after 1 s. The next request finished in 7.6 s with correct status.

## Values for Other Issues

- I009: At the limit 0.45, Higgs needs 15,600 MiB. Qwen3 needs 6,100 MiB.
- F006: Use one request at a time and chunks of at most 400 characters.
- F006: Use the sampling values and defect checks in this report.
