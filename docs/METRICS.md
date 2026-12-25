# Metrics

One row per milestone. Every later week is compared with the W1 baseline. From W2, the **bold** row is the current reference.
Cost = input/output tokens × model price.

| Stage | Date | Questions | Avg time (s) | Avg sources | Avg input tokens | Avg output tokens | Est. cost / question (USD) | Truncated | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Baseline (W1) | 2026-12-12 | 5 | 10.77 | 14.8 | 6,244 | 1,550 | $0.0014 | 0 / 5 | All calls on claude-haiku-5-5, thinking off (D2), source list by code (D3); write call only |
| W2 graph, plan as written | 2026-12-21 | 5 | 23.83 | 20.0 | 33,743 | 7,034 | $0.0069 | 25 calls / 5 runs | S2.1–S2.5b limits; researchers cut 20/21, analyst 5/5, writer 0/5; all calls counted |
| W2 graph (D4) | 2026-12-21 | 5 | 22.81 | 19.0 | 31,976 | 6,589 | $0.0065 | 0 | Researchers ≤8 one-sentence bullets, 1 URL each, 1200 tokens; analyst ≤12 points, 2500 tokens (D4); all calls counted |
| **W3 fact-check** | 2026-12-25 | 5 | **100.37** | **19.6** | **769,256** | **18,309** | **$0.0861** | **0** | **+ claim extraction, per-claim verify against snippets (D9), revise once, Verification table. Unsupported claims 23.8% before revision → 19.8% after (pooled); verifier = 91% of cost** |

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

## W3 fact-check: per question

Pipeline: the W2 graph, then extract claims → verify each claim (parallel) → revise once if any claim is not supported → extract + verify again → finalize (T3.2–T3.5). Everything on `claude-haiku-5-5`, thinking off. The verifier sees the **search snippets only**, not full pages (D9). Details per run in `runs/<id>.json` (`verify_rounds`) and `runs/<id>.log`.

**Unsupported rate** = (contradicted + not_found) ÷ claims checked in that round. "Before" is the first verify round. "After" is the second, run on the claims extracted again from the **revised** report, so it is a rate per report, not the same claims twice. No claim was ever labelled `contradicted`; every unsupported claim is `not_found`. Unchecked = claims the extractor found beyond `MAX_CLAIMS` = 40 in the final report (D10); the report says so above its table.

| # | Question | Run | Time (s) | Sources | Claims (r1) | Unsupported before | Claims (r2) | Unsupported after | Change | Unchecked (r1 → r2) | Calls | Input tokens | Output tokens | Est. cost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | mRNA vaccines | `aa6e3cbf` | 82.56 | 20 | 29 | 10 (34.5%) | 33 | 12 (36.4%) | +1.9 pts | 0 → 0 | 72 | 631,398 | 14,611 | $0.0704 |
| 2 | Indian company → cloud 2027 | `cec19ce5` | 98.46 | 20 | 33 | 4 (12.1%) | 34 | 4 (11.8%) | −0.3 pts | 0 → 0 | 77 | 774,498 | 18,106 | $0.0865 |
| 3 | Solid-state vs Li-ion | `08172c7c` | 111.40 | 19 | 40 | 7 (17.5%) | 40 | 5 (12.5%) | −5.0 pts | 8 → 5 | 90 | 820,200 | 20,134 | $0.0921 |
| 4 | Temperature rise 1900–2025 | `bd9fa348` | 117.99 | 20 | 40 | 15 (37.5%) | 40 | 12 (30.0%) | −7.5 pts | 4 → 2 | 90 | 930,770 | 21,044 | $0.1036 |
| 5 | Remote work productivity | `beae0d41` | 91.45 | 19 | 30 | 5 (16.7%) | 35 | 3 (8.6%) | −8.1 pts | 0 → 0 | 75 | 689,412 | 17,652 | $0.0778 |
| | **Average** | | **100.37** | **19.6** | **34.4** | **23.7%** | **36.4** | **19.9%** | **−3.8 pts** | 2.4 → 1.4 | **80.8** | **769,256** | **18,309** | **$0.0861** (total $0.43) |

Pooled over all claims: **41 of 172 unsupported before (23.8%), 36 of 182 after (19.8%)**. Every run revised exactly once (`MAX_REVISIONS` = 1), no call was cut off, and no subtask failed.

### Where the tokens go (average per run)

| Agent | Calls | Input tokens | Output tokens | Est. cost | Share of cost |
| --- | --- | --- | --- | --- | --- |
| planner | 1 | 590 | 413 | $0.0003 | 0.3% |
| researcher | 4 | 9,416 | 3,154 | $0.0025 | 2.9% |
| analyst | 1 | 11,871 | 1,364 | $0.0019 | 2.2% |
| writer (write + revise) | 2 | 12,318 | 3,446 | $0.0030 | 3.5% |
| verifier (2 extract + ~71 verify) | 73 | 735,060 | 9,932 | $0.0785 | **91.2%** |

Each verify call carries the whole evidence pack (23–28K characters, about 10K tokens) for **one** claim, so the verifier's input is about 96% of all input tokens. The two verify rounds take 48–73 s of each run (about 58% of the time). Both are what W5's prompt caching (the pack is identical for every claim) and W6's verdict cache target.

### W3 against W2

| | W2 graph (D4) | W3 fact-check | Change |
| --- | --- | --- | --- |
| Time | 22.81 s | 100.37 s | **4.4× slower** |
| Cost per question | $0.0065 | $0.0861 | **13×** |
| LLM calls | 7 | 80.8 | |
| Claims checked | none | 34–36 per report | every report now ends with a Verification table |
| Unsupported claims in the final report | unknown | 19.8% (pooled) | now measured |

### What the numbers mean

- **Revision helps, but only a little:** −3.8 points on average, 4 of 5 questions better. One revise pass softens or drops some problem claims, but it doesn't add evidence, and the revised report brings new claims of its own.
- **Q1 got slightly worse after revision, and the reviser caused it.** It turned problem claims into attributions ("Source [16] states that…", "Sources [8][16][18] are public-health or explainer pieces"). The extractor then counted these as separate claims: claims about the sources went from 6 to 13 (a rough count by text pattern), and 7 of the 13 came back `not_found`. A claim *about* a source isn't something a passage states. Without these claims, Q1 goes 34.8% → 25.0%. The earlier run `8a5c0dd0` showed the same kind of claim (its c40).
- **Fake quotes are common, and code caught them:** 19 of 172 claims in round 1 (14 of 182 in round 2) were labelled `supported` by the model, but the quote wasn't in the chunk it named, so code downgraded them to `not_found`. That's 46% of all unsupported verdicts in round 1. Without the code check (T3.4), the reported rate would have been about 13% instead of 24%. **Caveat:** the rejected quote isn't saved, so we can't yet tell a made-up quote from a near-miss, such as a different dash, degree sign or curly quote (`quote_is_real` only normalises case and spaces). Q4 has the most rejections (7), and it is the question full of figures like "1.44 ± 0.09 °C". Since these runs, `runs/<id>.log` records each rejected quote next to the full text of the chunk it named (`rejected quote:` lines), so the next run can answer this.
- **The verifier is strict and not fully consistent:** with the same snippets, "mRNA is degraded within a few days" was supported by S16#2 ("broken down within hours to days"), while "vaccine mRNA is broken down … over a period of days", citing the same source, came back `not_found`. Haiku tends to answer `not_found` when the claim's wording differs from the snippet.
- **Rates vary a lot between runs of the same question:** Q1 was 7.5% (3 of 40) in `8a5c0dd0` the day before and 34.5% here, with different Tavily results. One run per question is a rough signal; W4's eval set runs more questions and scores them automatically.
- **The claim cap matters for long reports:** Q3 (48 then 45 claims) and Q4 (44 then 42) went over 40. Their final reports say 5 and 2 claims were not checked (D10).
- **Reliability:** 9 connection errors in about 350 verify calls, all recovered by the gateway's retries. No verify call failed for good, so D8's fallback never triggered.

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
