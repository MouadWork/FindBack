# Matching evaluation

Measured on 2026-12-17. Machine: Windows 11, NVIDIA GeForce RTX 2060 with Max-Q Design, Ollama 0.40.23, model `qwen2.5:1.5b`, Python 3.13.2. The reports are in [`evaluation/matching/reports/`](../evaluation/matching/reports/).

## 1. What was compared

| Method | What it is | Where in the app |
|---|---|---|
| **Rule** | The deterministic comparison of public details (category, shared words, colour, campus area, date, detected objects). No AI. | "Compare details (no AI)", `GET /items/{id}/matches/simple` (architecture B1) |
| **AI list ranking** | The earlier M0 design: the whole candidate list goes to the model in one call, and it returns tiers and free-text reasons. | Removed from the app. Kept in `ai/tasks/match_rank.py` as the baseline of the evaluation tool. |
| **Hybrid** | The rule comparison picks at most 5 related candidates. The model then rates each pair on its own, from 0 to 10. Only pairs rated 5 or more are listed, and 8 or more count as "strong". | "Find possible matches", `POST /items/{id}/matches` (architecture H1) |

## 2. The data

Two synthetic case files, hand-written for this purpose. They contain no real users' data.

| File | Found posts | Lost posts with a match | Lost posts without a match | SHA-256 (start) |
|---|---|---|---|---|
| [`dev.json`](../evaluation/matching/dev.json) | 20 | 18 | 6 | `7c6a238eb8939414` |
| [`heldout.json`](../evaluation/matching/heldout.json) | 14 | 11 | 5 | `b7d2a28b95740723` |

- The **dev** set was used to design the hybrid and the verifier prompt.
- The **held-out** set was not used for any design decision. It was first run after the design was fixed, and is reported as is.
- Every lost post is a query against all the found posts in its file, passed newest first, as the app passes them.

## 3. Results

### Held-out set (16 queries, 11 with a match)

| Metric | Rule | AI list ranking | Hybrid |
|---|---|---|---|
| Recall@1 | 1.00 | 0.91 | **1.00** |
| Recall@3 | 1.00 | 0.91 | **1.00** |
| Precision@1 | 1.00 | 0.91 | **1.00** |
| MRR | 1.00 | 0.91 | **1.00** |
| Listed precision (listed results that are the match) | 0.37 | 0.15 | **0.92** |
| Listed recall (matches listed at all) | 1.00 | 0.91 | **1.00** |
| False-positive rate (wrong pairs listed / all wrong pairs) | 0.089 | 0.272 | **0.005** |
| False alarms (queries without a match that list something) | 100% | 100% | **20%** |
| Results per query | 1.88 | 4.25 | 0.75 |
| Latency per query, mean (median, max) | 0.3 ms | 3,717 ms (1,385; 14,293) | 257 ms (253; 502) |

### Dev set (24 queries, 18 with a match)

| Metric | Rule | AI list ranking | Hybrid |
|---|---|---|---|
| Recall@1 | 1.00 | 0.78 | 1.00 |
| MRR | 1.00 | 0.785 | 1.00 |
| Listed precision | 0.26 | 0.15 | 0.69 |
| False-positive rate | 0.113 | 0.199 | 0.017 |
| False alarms | 100% | 100% | 33% |
| Latency, mean | 0.4 ms | 2,686 ms | 354 ms |

**Repeatability:**
- The hybrid gave identical metrics in three dev runs and two held-out runs.
- The AI list ranking did not: its dev Recall@1 was 0.72 in one run and 0.78 in the others, even at temperature 0.

## 4. What the measurements show

- **Ranking was never the problem.** The rule comparison already puts the right post first on every query of both sets.
- **The problem was precision.**
  - The rule comparison lists every related post, so the owner of a lost item sees about two wrong posts per query.
  - It also always lists something when no match exists.
- **The earlier AI list ranking was worse than no AI on every measure:**
  - it missed true matches (Recall@1 0.91 held-out, 0.78 dev);
  - it listed the most wrong posts (FPR 0.27);
  - its answers took up to 14 s.
- **Why the list ranking failed:** with the small local model (1.5 billion parameters), asking for a whole ranked list with reasons is too much at once.
- **Prompt designs tried on the dev set:**

  | Prompt design | Result |
  |---|---|
  | "same object: yes, no or unsure", with a reason | "no" to all 68 pairs, true pairs included |
  | "same kind of object" plus a list of conflicts | Every pair marked as conflicting |
  | **One number from 0 to 10, with the rules that different wording and details missing from one post are not contradictions** | All 18 true pairs rated 8 or 10; 44 of 50 wrong pairs rated 0 |

  The third design is the one the hybrid uses.
- **The hybrid keeps the rule comparison's perfect recall and removes most wrong results:**
  - on the held-out set, listed precision rose from 0.37 to 0.92;
  - false alarms on queries without a match fell from 100% to 20%.
- **It is about 14 times faster than the list ranking**, because each call answers with a single number.

## 5. Safety properties (tested, not measured)

- **The AI cannot add an unrelated post.** It only rates candidates the rule comparison already relates.
- **No AI text reaches the user.** The explanation is the rule comparison's own list of agreeing and differing details. The AI contributes a number from 0 to 10, which the server checks for range.
- **Never a partial list.** If any rating fails, the request answers `503 matching_unavailable`, and the page says "The AI check is unavailable", with the no-AI comparison offered under its own label.
- **No AI call when nothing is related.** If the rule comparison relates no candidate, no AI is called and the answer is an empty list.
- **Only public fields are sent:**
  - title, category, colour, description, campus area, date, and detected object labels;
  - never names, user IDs, secret questions or photos.
- **Without cloud consent, only the server's own AI is asked** (owner decision Q7, option b).
- **The same checks with Ollama unreachable:** the hybrid answered nothing for all 16 held-out queries (16 failures, no result invented), taking about 2 s each. The rule method was unaffected.

## 6. Limits of this evaluation

- **Small and synthetic:** 40 queries in total, written by the developer, not by students. The posts are short and well formed, so real posts (typos, vague titles, mixed languages) will score lower. The figures show the methods relative to each other; they are not a forecast of real-world accuracy.
- **The data favours the rule comparison.** It may be easier for the rule method than real posts are; its perfect Recall@1 should not be read as "it always finds the match".
- **Only one local model was measured** (`qwen2.5:1.5b`). Gemini was not measured, because there is no key.
- **The thresholds (5 and 8 out of 10) are not tuned.** They were chosen from the scale's meaning ("at least as likely as not", "strong agreement") before the held-out run.
- **The hybrid's 20% held-out false alarms** were one wrong post shown on one of the five queries without a match (TL14 listed TF09).
- **Colour can sway the small model.** On the dev set, one found post ("Glasses in a black case") was rated likely against four unrelated black or dark objects. The extra results still came after the true match, which was first every time.
- **Arabic and French posts are not in the sets.**

**What would make these figures stronger:** a labelled set of real, consented lost-and-found pairs (see `pending_decisions.md`, B2). The tool is ready for it.

## 7. Reproducing

With Ollama running and `qwen2.5:1.5b` pulled (see `docs/local_setup.md`), from the repository root in PowerShell:

```powershell
$env:UV_CACHE_DIR = "D:\dev-tmp\findback-python\uv-cache"
python -m uv run --no-sync python -m findback_backend.tools.evaluate_matching `
    evaluation\matching\heldout.json --methods rule,ai,hybrid `
    --ollama-model qwen2.5:1.5b --out D:\dev-tmp\findback-python\heldout-report.json
```

Notes:
- `rule` alone needs no model.
- The tool talks only to a local Ollama: it refuses non-loopback addresses and Ollama cloud models, and builds no cloud provider.
- Each report records the case file's SHA-256, the model, the Python version, and every query's listing and latency.
