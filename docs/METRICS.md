# Metrics

One row per milestone. Every later week is compared with the W1 baseline. From W2, the **bold** row is the current reference.
Cost = input/output tokens × model price.

| Stage | Date | Questions | Avg time (s) | Avg sources | Avg input tokens | Avg output tokens | Est. cost / question (USD) | Truncated | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Baseline (W1) | 2026-12-12 | 5 | 10.77 | 14.8 | 6,244 | 1,550 | $0.0014 | 0 / 5 | All calls on claude-haiku-5-5, thinking off (D2), source list by code (D3); write call only |
| W2 graph, plan as written | 2026-12-21 | 5 | 23.83 | 20.0 | 33,743 | 7,034 | $0.0069 | 25 calls / 5 runs | S2.1–S2.5b limits; researchers cut 20/21, analyst 5/5, writer 0/5; all calls counted |
| **W2 graph (D4)** | 2026-12-21 | 5 | **22.81** | **19.0** | **31,976** | **6,589** | **$0.0065** | **0** | Researchers ≤8 one-sentence bullets, 1 URL each, 1200 tokens; analyst ≤12 points, 2500 tokens (D4); all calls counted |

## Baseline (W1): per question

Questions: `evals/baseline_questions.txt`. Pipeline: S1.5 as written (3 queries → Tavily, 5 results each → one write call, `max_tokens=2500`), with thinking off (`llm_thinking=False`, D2) and a code-written `## Sources` list at the end of each report (D3). Words count the report body only, not the list. Cited = distinct `[n]` used in the body.

| # | Question | Run | Time (s) | Sources | Cited | Input tokens | Output tokens | stop_reason | Words | Est. cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | How do mRNA vaccines work? | `1725bcf9` | 8.94 | 15 | 11 | 6,254 | 1,068 | end_turn | 461 | $0.00116 |
| 2 | Mid-size Indian company: on-premise → cloud in 2027? | `dbe015d7` | 11.75 | 14 | 13 | 6,541 | 1,748 | end_turn | 756 | $0.00153 |
| 3 | Solid-state vs lithium-ion batteries for EVs | `efe4e491` | 11.35 | 15 | 14 | 7,019 | 1,841 | end_turn | 741 | $0.00162 |
| 4 | Global temperature rise 1900–2025 and causes | `634f1cd1` | 8.04 | 15 | 9 | 5,851 | 1,268 | end_turn | 542 | $0.00122 |
| 5 | Remote work and productivity: the evidence | `a8508ef1` | 13.79 | 15 | 14 | 5,555 | 1,826 | end_turn | 822 | $0.00147 |
| | **Average** | | **10.77** | **14.8** | **12.2** | **6,244** | **1,550** | 0 of 5 cut off | **664** | **$0.00140** (total $0.0070) |

### How the numbers were measured

- **Model:** every call ran on `claude-haiku-5-5` (`.env` sets both `MODEL_SMART` and `MODEL_FAST` to Haiku). The plan's default writer is Sonnet 5.5; at $2/$10 per 1M the same runs would cost about $0.028 each (~20×).
- **Prices:** Haiku 5.5 at $0.10 input / $0.50 output per 1M tokens (prompts ≤100K), as of 2026-11-03. Check the Anthropic pricing page before reusing.
- **Undercount:** tokens and cost cover the **write call only**. The query-planning call (`complete_structured`) is not in the stats, so real cost is slightly higher. Fixed when cost tracking moves into the gateway (W5).
- **Time:** wall-clock time of `baseline()` (plan + search + write), one question at a time.
- **Tavily:** 3 searches per question (15 credits in total), not priced here.
- **Output is about 55% of cost** even though it is about 20% of tokens (output tokens cost 5× as much as input on Haiku). Report length is the main cost lever, not format.

### Why thinking is off (evidence for D2)

A first baseline ran with Haiku's default thinking on. Over the same 5 questions it averaged **15.2 s, 2,474 output tokens and $0.0019 per question, with 4 of 5 reports cut off** at `max_tokens=2500` (e.g. the cloud question stopped at its compliance section). Visible text came out at 0.24 words/token against 0.42 with thinking off, so about **43% of the output budget went to hidden thinking**. A one-off check on the same prompt measured 680 thinking tokens of 2,500 (cut off) with thinking on, against 1,613 tokens and a finished report with it off. Turning thinking off made the baseline 28% faster, 26% cheaper, and left no report cut off. Those runs were then deleted, so this one baseline is the only reference.

### What the baseline still gets wrong (later weeks must beat this)

- **Citations are only partly checkable:** since D3 each report lists its `[n]` URLs, but the source text the writer saw isn't saved, and pages change, so nobody can confirm that `[n]` said what the sentence claims at run time. W3 adds the source registry and fact-checking.
- **Source quality varies:** vendor blogs and aggregator sites appear next to IPCC, NOAA, Nature and NBER material. The baseline has no ranking or filtering of sources.
- **Quality without thinking is unmeasured:** the reports read well, but the effect of thinking off on accuracy needs the W4 evals.
- **Little headroom on long answers:** the longest report (Q3) used 1,841 of 2,500 tokens (74%); in the earlier thinking-off run Q2 used 2,084 (83%), so a more complex question could still be cut off.
- **Duplicate sources slip through:** dedupe is by exact URL, so the same page under another locale or host counts twice: Q3 [2]/[5] (Lectron `fr-ca`/`en-ca`), Q5 [2]/[10] (imbeacon with and without `www`), Q4 [3]/[4] (two Copernicus temperature pages). Duplicates make weak claims look doubly supported.
- **Uncited sources:** on average 12.2 of 14.8 sources are cited; Q4 uses only 9 of 15.
- **No retries:** none of the 5 runs failed, but a single API error would have ended a run (W2).

## W2 graph: per question

Pipeline: planner → researcher × N (parallel) → analyst → writer (T2.1–T2.3), with retries, the concurrency cap and fallback (T2.4–T2.5); all on `claude-haiku-5-5` (`.env`), thinking off. Tokens and cost now cover **every** LLM call (gateway usage tally, D5); details per run in `runs/<id>.json`. Cut off = calls that ended with `stop_reason=max_tokens`.

**Pass A: the plan's limits as written** (researcher 5–10 bullets + URL each, `max_tokens=800`; analyst 1500; writer 3000).

| # | Question | Run | Time (s) | Subtasks | Sources | Cited | Input tokens | Output tokens | Cut off | Words | Est. cost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | mRNA vaccines | `889d0649` | 21.36 | 4 | 20 | 19 | 32,527 | 6,501 | researcher 3/4, analyst | 673 | $0.0065 |
| 2 | Indian company → cloud 2027 | `c9601f09` | 27.47 | 4 | 20 | 16 | 34,425 | 7,366 | researcher 4/4, analyst | 985 | $0.0071 |
| 3 | Solid-state vs Li-ion | `7c0856ab` | 25.48 | 5 | 23 | 22 | 40,059 | 7,841 | researcher 5/5, analyst | 716 | $0.0079 |
| 4 | Temperature rise 1900–2025 | `408f489b` | 22.64 | 4 | 20 | 20 | 31,840 | 6,848 | researcher 4/4, analyst | 705 | $0.0066 |
| 5 | Remote work productivity | `51fb087a` | 22.18 | 4 | 17 | 15 | 29,865 | 6,614 | researcher 4/4, analyst | 693 | $0.0063 |
| | **Average** | | **23.83** | 4.2 | **20.0** | **18.4** | **33,743** | **7,034** | 25 calls (20/21 researchers, 5/5 analyst) | **754** | **$0.0069** |

**Pass B: D4 limits** (researcher ≤8 one-sentence bullets, one URL each, `max_tokens=1200`; analyst ≤12 points + disagreements, `max_tokens=2500`).

| # | Question | Run | Time (s) | Subtasks | Sources | Cited | Input tokens | Output tokens | Cut off | Words | Est. cost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | mRNA vaccines | `5fc2e89d` | 19.02 | 4 | 20 | 19 | 31,380 | 5,621 | 0 | 528 | $0.0059 |
| 2 | Indian company → cloud 2027 | `8e73e6d2` | 23.77 | 4 | 20 | 18 | 33,934 | 6,899 | 0 | 716 | $0.0068 |
| 3 | Solid-state vs Li-ion | `7b6cfd28` | 21.23 | 4 | 19 | 18 | 32,768 | 6,276 | 0 | 585 | $0.0064 |
| 4 | Temperature rise 1900–2025 | `1e484b99` | 23.66 | 4 | 20 | 17 | 32,114 | 6,691 | 0 | 697 | $0.0066 |
| 5 | Remote work productivity | `39c2c6d9` | 26.38 | 4 | 16 | 16 | 29,685 | 7,460 | 0 | 934 | $0.0067 |
| | **Average** | | **22.81** | 4.0 | **19.0** | **17.6** | **31,976** | **6,589** | **0** | **692** | **$0.0065** |

### Where the tokens go (Pass B, average per run)

| Agent | Calls | Input tokens | Output tokens | Est. cost | Share of cost |
| --- | --- | --- | --- | --- | --- |
| planner | 1 | 590 | 413 | $0.0003 | 4% |
| researcher | 4 | 9,580 | 3,046 (762 per call) | $0.0025 | 38% |
| analyst | 1 | 11,684 | 1,474 | $0.0019 | 29% |
| writer | 1 | 10,122 | 1,656 | $0.0018 | 28% |

The analyst and writer each read all sources in full (about 10–12K input tokens each), so input is half the cost. W5's compression and caching target this.

### Graph vs baseline (W2 graph D4 against Baseline W1)

| | Baseline (W1) | W2 graph (D4) | Change |
| --- | --- | --- | --- |
| Time | 10.77 s | 22.81 s | **2.1× slower** |
| Cost per question | $0.0014 | $0.0065 | **4.6×** (the baseline counted its write call only; its query call adds under $0.0001) |
| LLM calls | 2 | 7 | |
| Sources found | 14.8 | 19.0 | +28% |
| Distinct sources cited | 12.2 | 17.6 | **+44%** |
| Report length | 664 words | 692 words | about the same |
| Cut off | 0 / 5 | 0 / 5 | |
| Failed subtasks | – | 0 / 20 | |
| Hedges / disagreements named (rough count) | 1.4 per report | 3.2 per report | more explicit about uncertainty |
| Sentences without `[n]` (rough count) | 20% | 15% | slightly better cited |

The last two rows are rough automatic counts (keyword matches and sentence splits), not quality scores; W4's evals measure quality properly.

**Pass A against Pass B:** the plan's limits cut off 25 calls in 5 runs; D4's cut off none, and cost slightly less ($0.0065 against $0.0069), because a cut-off still bills the full limit. Researchers now average 762 output tokens per call, so 1,200 leaves about a third spare. Analysts used 1,212–1,776 (Pass B): the old 1,500 would still have cut 1 of the 5 runs, and two more came within 20 tokens of it.

## Doubtful claims (W1 baseline)

T1.5 asks only to note doubtful claims. Three were checked by hand against their sources to see what kinds of error the baseline makes; the rest are noted, not checked. Large-scale checking is automated later (W3 verifier, W4 evals).

**Checked (3):** 1 OK, 1 bad source, 1 misquoted.

| Report | Claim | Result | Finding | Fixed by |
| --- | --- | --- | --- | --- |
| Q3 `efe4e491` | "250 to 900 Wh/kg" [1] | Bad source | Writer quoted Redway accurately ("potentially ranging from 250 to 900"); Redway is a battery seller and gives no evidence for 900. The report's own best real result is 450 Wh/kg [15]. | Source ranking/filtering (a verifier would mark it "supported") |
| Q3 `efe4e491` | Mercedes/Factorial "450 Wh/kg, 33% smaller, 40% lighter" [15] | OK | Quoted accurately from Laserax, hedge kept ("reportedly"). Primary source not checked. | n/a |
| Q3 `efe4e491` | "solid-state at 250–800 Wh/kg [15], and another cites bulk … 250–500 [15]" | Misquoted | Laserax gives thin-film 300–800 and bulk 250–500. The writer merged them into a range the source doesn't give, and presented one source as two ("one … another"). | W3 claim verifier |

**Noted, not checked:**

- Q1 `1725bcf9`: LNPs "allow the mRNA to fuse with cell membranes" [3][1] (uptake is mainly by endocytosis); proteasome fragments loaded onto "MHC class I and class II" [2][7] (MHC II uses a different route).
- Q2 `dbe015d7`: DPDP "full compliance by May 13, 2027" [7][8] (date from vendor blogs); migration cost ₹20–50 lakh [1] against "₹1.5–6 lakh one-time" [5], not reconciled.
- Q3 `efe4e491`: "charge 5 times more than lithium-ion over their lifecycle" [4] (unclear wording); lithium-ion "500–5,500 cycles" [13]; "20 minutes to twelve hours" against "80% in 10–15 minutes" (mixes home and fast charging).
- Q4 `634f1cd1`: NOAA, Berkeley Earth and Met Office figures cited to a fact-check site and a YouTube video [1][2]; the question asks 1900–2025, but the report mixes "1925–2025" and "since the late nineteenth century".
- Q5 `a8508ef1`: "Stanford study led by Barrero, Bloom and Davis … about 10% lower" [13][15] (attribution); "2026 meta-analysis of 3,574 estimates from 82 studies" [6][9] (secondhand blogs only).
