# Higgs TTS 3 Adoption

This document records the P001 license decision for Higgs TTS 3 in Dictator.

## Decision

- Result: `approved` for F006.
- Decision owner: the Dictator repository owner.
- Decision date: 2026-12-24.
- License: Boson Higgs TTS 3 Research and Non-Commercial License, last updated 2026-07-08.
- Model: `bosonai/higgs-tts-3-4b`, revision `239f63fb7b02b1aa085f98d9efae5e35cc5523e8`.
- A commercial license is not necessary for the uses in this document.

## Approved Uses

| Use | License section | Condition |
| --- | --- | --- |
| Personal experiments of the owner | Section II, Non-Commercial Purpose | None in addition to the use restrictions |
| Creative works of the owner | Section II-A, Creator Use Grant | Give credit to Boson with each published work |

Use this credit text: "This audio was created with Boson AI's Higgs Audio — https://www.boson.ai/higgs-audio"

## Limits

- The license does not permit service operation for other persons. Section II-A(c) requires a commercial license for this use.
- Keep Higgs out of each LLM Proxy or MediaOps offering that other persons can use.
- Section IV(b) requires explicit consent for each cloned voice of a real person. Keep a record of the consent.
- Section IV(b) does not permit the use of Higgs audio to train a different speech model.
- Keep the model files out of the container image. Store them in the model cache volume.
- If a use is not in the table, make a new license decision before that use.

## Sources

- License: https://huggingface.co/bosonai/higgs-tts-3-4b/blob/main/LICENSE
- Model card: https://huggingface.co/bosonai/higgs-tts-3-4b
