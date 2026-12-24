# Pocket TTS Credits And Licenses

[The catalog](catalog.json) records the source revision, size, SHA-256 digest, and license of each file.

| Material | Source | License |
| --- | --- | --- |
| English, French, and Spanish models and tokenizers | [Kyutai Pocket TTS without voice cloning](https://huggingface.co/kyutai/pocket-tts-without-voice-cloning) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Russian v2 slow model, configuration, and tokenizer | [ArtShtorm Shtorm-PocketTTS-RU](https://huggingface.co/ArtShtorm/Shtorm-PocketTTS-RU) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Synthetic reference for the narrator | Made with [Qwen3-TTS VoiceDesign](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign) | Apache 2.0 for the model |
| Russian stress dictionary in `voices/ru.bin` | [russian-stress-marker](https://github.com/zdarsch/russian-stress-marker/tree/1cd1a1555f01bbbaeebb2d4fd15fe5e9d52c9a37) | [MIT](RussianStress-LICENSE) |
| RuAccent dictionaries and neural networks in `stress/` | [ruaccent/accentuator](https://huggingface.co/ruaccent/accentuator) | MIT |
| `ruaccent` 1.5.8.3 Python package | [RuAccent](https://github.com/Den4ikAI/ruaccent) | Apache 2.0 |
| `pocket-tts` 4.0.1 Python package | [Kyutai Pocket TTS](https://github.com/kyutai-labs/pocket-tts) | MIT |

## Changes

The model, configuration, tokenizer, and RuAccent files are not modified.
Marco Polo Research Lab made the four files in `voices/` for TellTale F041 with the Pocket TTS 4.0.1 export.
Each file contains the attention state of the narrator, the token vocabulary, tensor offsets, and constant time embeddings for one model.
Dictator reads the narrator state from each file, and the stress dictionary from the Russian file.

## Narrator

All four files use one 4.545-second synthetic female sample from the TellTale F041 trials of *The Blue Door*.
The TellTale F041 records identify no recorded person and no separate license for the generated sample.
