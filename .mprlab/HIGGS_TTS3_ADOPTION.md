# Higgs TTS 3 Adoption

This document records the P001 personal-use decision and the P004 customer-access decision.

## Decision

- Result: `approved` for F006.
- Decision owner: the Dictator repository owner.
- Decision date: 2026-12-24.
- License: Boson Higgs TTS 3 Research and Non-Commercial License, last updated 2026-07-08.
- Model: `bosonai/higgs-tts-3-4b`, revision `239f63fb7b02b1aa085f98d9efae5e35cc5523e8`.
- The two approved uses below are within the personal and creator grants.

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

## P004 customer access decision

On 2027-01-01 the review of the [I001 revision's license](https://huggingface.co/bosonai/higgs-tts-3-4b/blob/239f63fb7b02b1aa085f98d9efae5e35cc5523e8/LICENSE)
found no written product approval or separate Boson agreement in the repository evidence.
P001 remains in force. The repository owner must record written approval for each change of scope.
This record grants no additional access.

| Application | Fixed recordings offered free or for payment | Individual generation for a customer, free or paid |
| --- | --- | --- |
| Kamu | Closed for standard voices and clones. Review each publication channel under the creator grant. | Closed for standard voices and clones, including subscribers and previews. Obtain a written commercial license. |
| TellTale | Closed for standard voices and clones. Review each publication channel under the creator grant. | Closed for standard voices and clones, including private stories and previews. Obtain a written commercial license. |

### Conditions for either application

- Under Sections II-A(a–b) and the definitions of Digital Creator and Creator Content, an individual or entity can publish a finished audiobook on its own channel and earn revenue, including subscriptions. Verify that the publisher controls the channel and the audience receives only the finished work. Document that determination and the owner's written decision for the named app and channel. For uses outside that grant, obtain a separate written agreement from Boson. Speak the P001 credit in each work or show it prominently beside that work. Preserve notices and provenance. The credit confers no endorsement.
- Sections II-A(c) and III require a separate written commercial license from Boson to make synthesis available through an app, API or hosted service. This includes generation for a single reader with no charge. Record the agreement reference, contracting entity, products, permitted operations, voice types, free and paid scope, territory, term and any required credits before approval. Verify these against the signed terms. The Section III exception for limited internal evaluation excludes production, customer access and revenue. P001 remains narrower.
- Under Section IV(b), verify the rights to the recording, voice, transcript and story before submitting any reference. A catalog voice needs rights for adaptation and the intended distribution, including rights from the source provider. For every real speaker, retain explicit, verifiable consent to the specific cloning and uses. Keep the speaker, scope, date, signed or valid electronic evidence and withdrawal status in the approved private system. An upload, a paid account or a preset name cannot establish consent. Use a clear synthetic-audio disclosure where required by law or where listeners could be misled. Preserve provenance and keep the audio out of non-Boson model training.

### Enforcement by the callers

LLM Proxy and MediaOps must keep Higgs unavailable to customer tenants of both products.
Creative Director must exclude it from customer selection, synthesis, regeneration and publication.
Apply the same restriction to background jobs, cached recordings and previews.
An application entitlement can restrict an approved use further. It cannot expand these grants.
Reassess each product and use when written evidence changes or expires.

## Sources

- [Boson license at the approved revision](https://huggingface.co/bosonai/higgs-tts-3-4b/blob/239f63fb7b02b1aa085f98d9efae5e35cc5523e8/LICENSE)
- [Model card at the approved revision](https://huggingface.co/bosonai/higgs-tts-3-4b/tree/239f63fb7b02b1aa085f98d9efae5e35cc5523e8)
