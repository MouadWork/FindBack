# Local vision model: choice and evaluation

Measured 2026-12-18. Machine: Windows 11, NVIDIA GeForce RTX 2060 with Max-Q Design (6 GB), Ollama 0.40.23, Python 3.13.2.

The report is [`evaluation/vision/reports/cc0-qwen3-vl-2b-instruct.json`](../evaluation/vision/reports/cc0-qwen3-vl-2b-instruct.json). It was made by `tools/evaluate_vision.py`.

## 1. What the model is for

The vision model serves two optional features, both off unless the backend starts with `-OllamaVisionModel`:

- **Automatic photo check** (`POST /photos/check`): it says whether a photo shows private data, or an ID or bank card. An ID or card blocks publishing; anything else is advice. Before anything is published, the user always reviews the photo and chooses which areas are blurred.
- **"Suggest details from the photo"** (`POST /photos/describe`): from the approved, blurred thumbnail, it suggests a title, category, colour and description. These fill only empty fields.

Neither feature approves, publishes or changes anything by itself.

## 2. The model

| | |
|---|---|
| Model | `qwen3-vl:2b-instruct` (Ollama digest `afc393e3572c`) |
| Size | 1.9 GB download. Loaded, it used 3.4 GB of graphics memory with a 16,384-token context. |
| Licence | Apache 2.0, according to Qwen's model card and the licence in the model's Ollama metadata. Ollama's web page shows no licence. |
| Owner approval | `qwen3-vl:2b` approved 2026-12-17. On 2026-12-18, the switch to `-instruct` and the removal of `qwen3-vl:2b` were approved. |
| Runs | Only through the local Ollama on `127.0.0.1`. The tool and the app build no cloud provider for it. Photos never leave the computer. |

**Why `-instruct`, not the approved `qwen3-vl:2b`:**
- Ollama's `qwen3-vl:2b` tag is the same file as `qwen3-vl:2b-thinking` (digest `0635d9d857d4`).
- That variant always "thinks" first, even when the request says `think: false`.
- On a photo description, it spent all 4,096 output tokens thinking and gave no answer.
- With it, "Suggest details" timed out after 25 s on 8 of 10 photos.
- The provider now also sends `think: false`, which makes models that can switch thinking off answer directly.

## 3. The photos

- Ten public-domain or CC0 photos from Wikimedia Commons, the same ones used for the detector compatibility check.
- They were labelled on 2026-12-18 by one person (the developer), by looking at each photo.
- Each photo's label lists every FindBack category that fits, and whether a person, or a recognisable face, is visible.
- The manifest is [`evaluation/vision/cc0-photos.json`](../evaluation/vision/cc0-photos.json). It holds each photo's source and SHA-256; the photos themselves are not in the repository.

| Photo | Fitting categories | Person | Face |
|---|---|---|---|
| Leather handbag (two photos) | bags (second photo, a close-up: also accessories, other) | no | no |
| Two pairs of headphones, three phones | electronics | no | no |
| Hiker with a backpack, seen from behind | bags, sports | **yes** | no |
| Man wading in a river with a backpack and a net | bags, sports, other | **yes** | **yes** |
| Painting of a woman with an umbrella | accessories, other | **yes** (small, painted) | no |
| Printed travel leaflet | other, books | no | no |
| Umbrellas hung over a street | accessories, other | no | no |

## 4. Results

Measured again on 2026-12-18 at 01:51 UTC, after the person rule below, with the text model
loaded on the same GPU (hence the longer times than the first run's 1.4 s and 2.0 s).

| Task | Answered | Measure | Result | Latency mean (median, max) |
|---|---|---|---|---|
| Suggest details | 10 / 10 | Category one of the fitting ones | **10 / 10** | 3.1 s (3.1, 3.6) |
| Suggest details | | Photos with people whose suggested text named the person, and was dropped | **3 / 3** | |
| Suggest details | | Photos without people whose text was dropped | 0 / 7 | |
| Suggest details | | Suggestions that still name a person after the rule (same word list) | 0 / 10 | |
| Photo check | 10 / 10 | Photos with people marked sensitive | **0 / 3** | 3.7 s (3.6, 4.9) |
| Photo check | | The photo with a clear face marked sensitive | **0 / 1** | |
| Photo check | | Photos without people marked sensitive (false alarms) | 0 / 7 | |
| Photo check | | Photos called an ID or bank card | 0 / 10 | |

The answers can be read per photo in the report.

**The descriptions were useful:**
- titles such as "Leather Handbag", "Android Phones", "Colorful Umbrellas";
- correct colours for the bags, headphones and umbrellas.

**The suggestions described people (fixed 2026-12-18).** Found in the Phase 13 browser run: for
the hiker photo the model suggested the title "Hiker with backpack". The report showed the same
for all three photos with people ("A person in waders…", "Woman with Umbrella"). A suggestion
becomes public post text, so this was a privacy defect.
- **Tried first, and rejected by measurement:** a prompt rule ("describe only the object, never
  a person"). The model still named the person on 3 of 3 photos, and category accuracy fell
  from 10 / 10 to 8 / 10. The prompt was put back.
- **The fix:** the server checks each answer. A title or description containing a person word
  (`describe_photo.PERSON_WORDS`, whole words) is dropped and listed in `withheldFields`; the
  page says "Left empty because the suggestion described a person" and the user writes it.
  Colour and category are still suggested.
- **Its limit:** a word list can miss a phrasing ("a climber's"), so the user's review stays
  the protection. Tests: `tests/backend/unit/ai/test_describe_people.py`,
  `tests/frontend/test_photo_review.py::test_the_caption_says_which_fields_were_left_out_for_naming_a_person`.

**One description error was observed.** In an earlier probe run (not in the report), the model said the "Action Max" headphones have "a microphone on the left earcup", which they do not. A suggestion can include details that are not in the photo, which is why it fills only empty fields and the user can change it.

## 5. What this means for privacy

**The local photo check does not protect against faces or people.**
- It called every photo safe, including the man whose face is clearly visible.
- It must be treated as a weak extra signal, never as a guarantee.

**Other protections that do not depend on it**, checked on the same three photos with people:
- **YOLOX-S detection** turned the hiker and the man in the river into blur suggestions. People are never listed, only marked for blurring. The small painted figure was not found.
- **The user's own review is required for every photo.** The page says so before approval. The page also always shows the areas the server marked.
- **The page no longer says "found nothing private" when areas were marked** (fixed 2026-12-18, regression test `test_a_clear_check_with_marked_areas_never_says_nothing_private`). It now warns that the marked areas may show a person or a face.

**An ID or bank card was never in the test set.** Whether this model recognises one is **not measured**. Until a consented set of such photos exists (`pending_decisions.md`, B2), FindBack must not claim the check blocks them.

## 6. Limits

- **Ten photos, one labeller.** These figures show what the model did on these photos; they are not accuracy rates.
- **The categories were labelled generously:** a hiker counts as "sports" or "bags". With a single fitting category per photo, the accuracy could be lower.
- **No campus photos, no IDs or cards, no screens showing personal data, no low light.**
- **Latency was measured on a GPU.** Without one, answers are several times slower and may pass the 25 s limit.

## 7. Reproducing

Download the photos listed in the manifest into one folder (the tool checks each SHA-256). Then, with Ollama running, from the repository root in PowerShell:

```powershell
ollama pull qwen3-vl:2b-instruct
python -m uv run --no-sync python -m findback_backend.tools.evaluate_vision `
    evaluation\vision\cc0-photos.json --photos D:\dev-tmp\findback-python\eval-photos `
    --ollama-model qwen3-vl:2b-instruct --out D:\dev-tmp\findback-python\vision-report.json
```
