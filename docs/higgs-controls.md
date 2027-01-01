# Higgs TTS 3 expressive controls, version 1

P003 defines the target syntax for F001. The [model catalog](../dictator/synthesis/higgs/catalog.json)
pins `bosonai/higgs-tts-3-4b` to `239f63fb7b02b1aa085f98d9efae5e35cc5523e8`.
The [Boson prompting guide at that revision](https://huggingface.co/bosonai/higgs-tts-3-4b/blob/239f63fb7b02b1aa085f98d9efae5e35cc5523e8/PROMPTING.md)
defines the 43 tokens and their roles. Dictator specifies the following boundary, conflict,
length and timeline rules. The [machine-readable contract](higgs-controls-v1.json) pairs each
token with a valid target, its expected timeline and an invalid target with one error code.

## Selection

Use `SYNTHESIS_TEXT_FORMAT_HIGGS_CONTROL_TOKENS` (value 3) in field 11 of
[`SynthesizeSpeechRequest`](../proto/dictator/speech/v1/voice.proto), or
`--text-format higgs_control_tokens` in the CLI. Both the immediate RPC and job submission
accept this format for Higgs TTS 3. It applies to the target string or text artifact.
The omitted and plain formats reject the reserved delimiters. A reference transcript
always uses plain text. All formats reject SSML for Higgs.

## Grammar

```text
target    = sentence { boundary sentence }
sentence  = { delivery } phrase { pause phrase }
delivery  = "<|" ( "emotion:" emotion | "style:" style | "prosody:" modulation ) "|>"
pause     = "<|prosody:pause|>" | "<|prosody:long_pause|>"
phrase    = one or more literal text spans or sounds, with at least one letter or number
sound     = "<|sfx:" effect "|>" written-cue
```

| Group | Family | Allowed values | Position |
| --- | --- | --- | --- |
| Emotion | `emotion` | `affection`, `amusement`, `anger`, `arousal`, `awe`, `bitterness`, `confusion`, `contemplation`, `contentment`, `determination`, `disgust`, `elation`, `enthusiasm`, `fear`, `helplessness`, `longing`, `pride`, `relief`, `sadness`, `shame`, `surprise` | Delivery |
| Style | `style` | `singing`, `shouting`, `whispering` | Delivery |
| Speed | `prosody` | `speed_very_slow`, `speed_slow`, `speed_fast`, `speed_very_fast` | Delivery |
| Pitch | `prosody` | `pitch_low`, `pitch_high` | Delivery |
| Expressiveness | `prosody` | `expressive_high`, `expressive_low` | Delivery |
| Pause | `prosody` | `pause`, `long_pause` | Between spoken phrases |
| Sound | `sfx` | `cough`, `laughter`, `crying`, `screaming`, `burping`, `humming`, `sigh`, `sniff`, `sneeze` | Immediately before a written cue |

1. Each tag uses literal ASCII delimiters. The family and value consist of lowercase ASCII letters and underscores. The colon separates them. The parser rejects unknown combinations, malformed delimiters, nested tags, whitespace in tags and hidden model tokens. It checks the remaining text for delimiters after Unicode NFKC normalization and removal of ASCII control characters. It preserves the original Unicode in the controlled reading.
2. Start a sentence at the beginning of a line or after `.`, `!`, `?` or `…` followed by whitespace or the next tag. Closing dialogue quotes and brackets can precede the boundary. In French dialogue, keep a space before the closing guillemet with the sentence, as in `« Léo ? »`. The characters `。`, `！` and `？` also end a sentence without a space. Blank lines are separators. Each sentence needs a letter or number.
3. Put zero or more adjacent delivery tags at the first nonspace position, immediately before the words, opening quotation mark or sound. Use at most one tag from each delivery group, in any order. Repeating the same value also conflicts. A new sentence starts with no delivery controls.
4. Put a pause between spoken phrases within one sentence. Use whitespace on at least one side of the token. A pause cannot precede the first words, follow the final words, span two sentences or touch another pause without intervening speech.
5. Put a sound at the start of a phrase, after whitespace or immediately after a pause. Attach a written sound cue beginning with a Unicode letter, as in `<|sfx:cough|>Ahem, listen.` The caller chooses a cue that matches the sound and language. The parser verifies attachment and spelling structure. It does not infer the meaning of the cue.

## Rendering and timeline

The server sends each controlled sentence separately. It collapses whitespace within a sentence
and removes tags when counting spoken characters. The maximum is 400 Unicode code points per chunk,
or 130 for Japanese, Korean and Chinese. Split at spaces. Balance an unbroken, unmarked word
across chunks when it exceeds the limit. Keep a sound together with its written cue and a pause
together with its adjacent words. Connected groups of those words stay together. Reject an oversized
group before queuing any work. Repeat the sentence's delivery stack on each resulting chunk.
A retry changes the seed and retains the same target, reference and budget.

A timeline item covers the actual audio of its chunk. It preserves the written words, punctuation
and cues with single spaces. Delivery tags, pauses and sound tags add no text or synthetic timeline
items. The model controls the duration of pauses and sound effects. The ordinary audio checks,
duration cap and inter-chunk silence still apply. A cap can omit whole chunks. Inline output and
the stored timeline artifact use the same clean text. See the [Python client example](client-integration.md#higgs-tts-3).

## Validation codes

Invalid requests return gRPC `INVALID_ARGUMENT` before model dispatch or job admission.
Read `x-dictator-error-code` from the trailers. The following suffixes have the prefix
`dictator.synthesis.higgs_tts3.` except where an entire code is given.

| Code | Cause |
| --- | --- |
| `control_format_unsupported` | A different engine received the Higgs format. |
| `control_token_unsupported` | A plain target or reference contains a reserved `<\|` or `\|>` delimiter. |
| `ssml_unsupported` | A Higgs request selects SSML or contains SSML elements. |
| `control_malformed` | The controlled target has invalid token syntax, including hidden delimiters after cleanup. |
| `control_unknown` | A syntactically valid family and value pair is absent from the table. |
| `control_conflict` | A sentence repeats a delivery group. |
| `control_placement` | A token lacks the required position, spoken phrase or attached cue. |
| `control_span_too_long` | An indivisible controlled phrase exceeds the language limit. |
| `dictator.grpc.voice.missing_text` | The target is empty or a resulting item lacks letters and numbers. |
| `dictator.grpc.voice.text_format_unsupported` | The wire format number is unknown. |

## Listening test

This is a qualification protocol. I001 qualified the plain engine. Its scores do not establish
the effect of controls. The [access decision](../.mprlab/HIGGS_TTS3_ADOPTION.md) also applies to
this evaluation. Use only references and evaluators authorized for that purpose.

1. Take the 43 valid fixtures named `family:value` in the JSON contract, in file order. For each,
   use the single `timeline` entry as the plain comparison. Use two distinct authorized English
   references of 10–25 seconds each with exact transcripts. Include one standard narrator cleared
   for adaptation and one consenting speaker. Hold the reference, engine revision, language, audio
   settings and initial seed 626 constant across each pair. Record the final seed and any refusal.
2. Produce 86 pairs (172 clips) with no duration cap. Present both clips of each pair in a
   randomized order to three independent English-speaking evaluators. Record the permutation.
   Give each listener the reference and the intended direction. Hide the treatment and the tags.
   Each listener selects which clip better conveys that direction. A tie scores zero. A pair
   succeeds when at least two of the three select the controlled clip.
3. Each listener also rates naturalness and similarity to the reference for each clip from 1 to 5.
   Use 1 for unintelligible or unrelated, 3 for understandable or partly similar, and 5 for
   natural or clearly the same voice. Keep the two measures separate. Flag spoken markup,
   missing words, invented phrases, repeated cues, clipping or a generation that fails.
4. For each pause pair measure the gap in milliseconds from the end of “stars” to the onset of
   “above” on each waveform. Subtract the plain gap from the controlled gap. Record both boundaries.

All of the following limits must pass. Keep the test record with the model revision, authorization
references, anonymized listener scores, decisions and timing measurements. Keep voice material private.

| Measure | Sample | Required result |
| --- | --- | --- |
| Emotion preference | 42 pairs | At least 34 successful pairs |
| Style preference | 6 pairs | At least 5 successful pairs |
| Speed, pitch and expressiveness preference | 16 pairs | At least 13 successful pairs |
| Pause preference and measured increase | 4 pairs | At least 3 successful pairs with at least 100 ms added in each |
| Sound preference | 18 pairs | At least 15 successful pairs |
| Every individual token | 2 pairs per token | At least 1 successful pair for each of 43 tokens |
| Naturalness | 258 controlled ratings | Arithmetic mean of at least 3.5 points out of 5 |
| Voice similarity | 258 controlled ratings | Arithmetic mean of at least 4.0 points out of 5 |
| Complete, clean audio | 172 clips | 0 failed generations and 0 clips with a defect flagged by at least 2 listeners |

### Run the offline comparison

[The P003 tool](../scripts/qualify_higgs_controls.py) prepares the assignments and scores the completed worksheets.
It works on local files. The actual 86-pair listening result remains pending.
The operator verifies the approvals, exact transcripts, generation records and evaluator independence.
The tool checks that the supplied records stay consistent through scoring.

1. Choose two new private directories, `CORPUS` and `PANEL`. Keep the files outside the repository.
   From the repository root, create the list of required inputs.

   ```sh
   python -m scripts.qualify_higgs_controls plan "$CORPUS" --evidence evaluation
   ```

   Use `--evidence simulation` for synthetic tests. The result carries that label.
2. In `run.json`, fill the two voice records with distinct speaker IDs, voice revisions, approval record IDs
   and exact English transcripts. Use `narrator` for the cleared standard voice and `speaker` for the consenting speaker.
   Supply `narrator.wav` and `speaker.wav` with the corresponding reference audio. Fill the three listener records
   with distinct anonymous evaluator IDs and approval IDs in folder order.
3. Check the approved generator and settings against `run.json`. Use the targets, references and exact formats in
   `takes.csv` for the [Higgs client](client-integration.md#higgs-tts-3). The format column uses the CLI values
   `plain_text` and `higgs_control_tokens`. Put the original recordings in `CORPUS`
   at the listed names. Use 24 kHz mono 16-bit PCM WAV for all audio.
   Enter each final seed. Record earlier refusals by seed and reason in order, for example `626 silence|627 token limit`.
   Leave `refusals` empty for a first-attempt success. Record any terminal failure in `failure`. It disqualifies the run.
4. Confirm that authorization is still current and prepare the private answer key and listener folders.

   ```sh
   python -m scripts.qualify_higgs_controls prepare "$CORPUS" "$PANEL"
   ```

   Give each approved listener only their own `listener-1`, `listener-2` or `listener-3` folder.
   Keep `key.json`, `pauses.csv` and the source directory private to the operator.
   For each row of `ratings.csv`, play the indicated reference and the trial's `-A.wav` and `-B.wav` clips.
   Enter `A`, `B` or `tie` under `preference`. Enter both scores for each side.
   Under defects, enter `none` or one or more of `spoken_markup`, `missing_words`, `invented_phrase`,
   `repeated_cue` and `clipping`. Separate multiple defects with `|`.
5. Return each completed worksheet to its original folder and retain all audio. In `pauses.csv`,
   enter both waveform boundaries as integer milliseconds from each clip's start.
   Verify the approvals again and run the check.

   ```sh
   python -m scripts.qualify_higgs_controls score "$CORPUS" "$PANEL" > "$PANEL/result.json"
   ```

The command checks each assignment and the actual audio bytes against the supplied corpus.
Exit status 0 means the complete panel met every numerical limit. Status 1 means at least one limit failed.
Status 2 means an input was invalid, missing or disqualified.
Keep the result, key, ballots, measurements and generation records together.
A simulation checks the procedure only. An evaluation gives no permission for customer access.
