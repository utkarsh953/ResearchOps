# Metrics

One row per milestone. Every later week is compared with the W1 baseline.
Cost = input/output tokens × model price.

| Stage | Date | Questions | Avg time (s) | Avg sources | Avg input tokens | Avg output tokens | Est. cost / question (USD) | Truncated | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Baseline (W1) | 2026-12-12 | 5 | 10.77 | 14.8 | 6,244 | 1,550 | $0.0014 | 0 / 5 | All calls on claude-haiku-5-5, thinking off (D2), source list by code (D3); write call only |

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
