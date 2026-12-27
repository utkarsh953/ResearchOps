# Decisions

One entry per week (at least). Newest at the bottom.

## Template

### D<n> — <title> (W<week>, <date>)

- **Context:** what problem forced a choice
- **Options:** what was considered
- **Choice:** what we picked
- **Trade-off:** what we gave up
- **Measured result:** the number that shows it worked (or didn't)

---

### D1: Week 1 baseline is a fixed workflow, measured on Haiku, cut-offs recorded and not fixed (W1, 2026-12-12)

- **Context:** every later week needs one fixed reference point for quality, time and cost. The first baseline run came back cut off (`stop_reason=max_tokens`).
- **Options:** (a) keep S1.5 exactly (`max_tokens=2500`) and record the cut-offs; (b) raise `max_tokens` so the reports are complete; (c) measure on the plan's default writer model (Sonnet 5.5) instead of Haiku.
- **Choice:** (a), on Haiku 5.5 for all calls. The workflow is fixed in code (queries → parallel search → one write call), with no agent loop.
- **Trade-off:** the baseline reports are incomplete, and Haiku is weaker than Sonnet at writing, so the baseline is easier to beat on quality. In return it is honest (unchanged plan code), cheap (about $0.002 per question) and easy to repeat. Raising `max_tokens` would have hidden a real weakness that later weeks should fix properly.
- **Measured result:** 5 questions: 15.2 s, 14.6 sources, 6,974 input / 2,474 output tokens and about $0.0019 per question on average; **4 of 5 cut off**. A follow-up experiment measured Haiku's hidden thinking at 27% of a 2,500-token budget (680 tokens). With thinking disabled the same report finished in 1,613 tokens. The estimated thinking share in the baseline was 27–45% (the re-run later put it at about 43%), so thinking plus longer answers together caused the cut-offs. **Superseded in part by D2:** thinking is now off by default. The baseline was re-run, and those runs replaced these as the only "Baseline (W1)" in METRICS.md. These numbers survive there under "Why thinking is off".

### D2: Turn model thinking off by default in the gateway (W1, 2026-12-12), a deviation from S1.1 and S1.4

- **Context:** Haiku 5.5 and Sonnet 5.5 think by default, and thinking tokens count toward `max_tokens`. Measured: 680 thinking tokens (27%) on one 2,500-token writing call. The plan's later limits are tight (W3 verifier: `max_tokens=400` per claim, structured, so a cut-off raises), and they were only tested with fakes (Verification report: real calls not run). With thinking on, claims could fail verification because of the budget, not the evidence.
- **Options:** (a) leave the default and decide in W5 with evals; (b) raise every `max_tokens` in the plan; (c) one gateway setting, `llm_thinking` (default off), with the right off switch per model; (d) lower effort instead of turning thinking off.
- **Choice:** (c). `config.llm_thinking=False`; `gateway.thinking_for(model)` sends `{"type":"disabled"}` to Haiku 5.5 and `{"type":"between_tools"}` to Sonnet 5.5 (Sonnet 5.5 rejects `disabled` with a 400). An unknown model gets nothing (its default) rather than a guessed value that could cause a 400. Agents don't change.
- **Trade-off:** reasoning-heavy calls (verify, judge, analyse) might be less accurate without thinking. We can't measure that until the W4 evals; then test turning thinking back on for the W5 cascade (`verify_hard`) and the judge. Two plan snippets (S1.1, S1.4) now differ from PLAN.md, so later gateway snippets (S2.4, S5.2b) must keep passing `thinking=thinking_for(model)`, including in `stream()` (W6).
- **Measured result:** same experiment, thinking disabled: 1,613 output tokens, 0 thinking, `end_turn` (against 2,500, cut off). Full baseline re-run, same 5 questions, thinking off against on: **0 of 5 cut off (was 4 of 5)**, 10.9 s (was 15.2 s, −28%), 1,599 output tokens (was 2,474), 673 visible words (was 601), $0.0014 per question (was $0.0019, −26%). Visible text rose from 0.24 to 0.42 words/token, so about 43% of the old output budget was thinking. The reports read at least as well (e.g. the cloud report now includes its compliance section); quality is to be confirmed with W4 evals. See METRICS.md "Baseline (W1)".


### D3: Code appends the numbered source list to every report (W1, 2026-12-12), a deviation from S1.5

- **Context:** the baseline reports cite `[n]` but none of the 5 re-run reports listed what `[n]` points to. The S1.5 prompt never asks for a list, and the old thinking-on runs only added one by chance. `baseline()` returned only the text, so the `[n]` → URL mapping was lost and the claims could not be checked against their sources.
- **Options:** (a) code appends a "## Sources" section built from the same `sources` list the writer was given; (b) save the sources in a separate file; (c) ask the model to write the list.
- **Choice:** (a). `sources_section()` in `pipeline/baseline.py` adds `[n] title (url)` lines, numbered as `format_sources()` numbered them, so `[n]` always matches. The writer prompt gains one sentence telling it not to write its own list, to avoid a second, URL-less heading. The list is stored once, in `runs/<id>.md`; `runs/<id>.json` stays stats only.
- **Trade-off:** the list shows every source the writer was given, including ones it didn't cite. The extra prompt sentence is a small change to the S1.5 prompt. W3's source registry (S3.1) replaces this with proper per-claim sources.
- **Measured result:** baseline re-run with D3: all 5 reports end with one `## Sources` list (14–15 entries each), no `[n]` points outside it, and no report wrote its own list. Output was 1,550 tokens on average (1,599 before), 0 of 5 cut off, $0.0014 per question, so the list cost nothing. These runs replaced the pre-D3 ones as the only Baseline (W1) in METRICS.md.

### D4: Researcher and analyst prompts and token limits made to agree (W2, 2026-12-21), a deviation from S2.3 and S2.5b

- **Context:** the plan's limits were only tested with fakes. In the first real graph run, all 4 researchers stopped at `max_tokens=800`. The 5-question Pass A (plan as written) cut off **25 calls in 5 runs**: 20 of 21 researchers and 5 of 5 analysts (at 1,500). So the analyst read cut-off summaries, and the writer always got a cut-off analysis. The cause, from the saved summaries: "5–10 bullets, cite the source URL" fits about 200 words in 800 tokens, because long URLs (30–50 tokens, often 2–3 per bullet) took about half the budget.
- **Options:** (a) strictly 5 bullets; (b) raise `max_tokens` only; (c) make the prompt and the limit agree; (d) cite `[n]` instead of URLs.
- **Choice:** (c), for both agents. Researcher: "at most 8 bullet points, one sentence each … cite the one most relevant source URL", `max_tokens` 800 → 1,200 (`RESEARCHER_MAX_TOKENS`). Analyst: added "Be concise: at most 12 key points, one or two sentences each, then list where sources disagree", `max_tokens` 1,500 → 2,500 (`ANALYST_MAX_TOKENS`). Rejected: (a) throws away facts for a tiny saving; (b) leaves summaries long-winded; (d) breaks the analyst, which renumbers sources across researchers by URL.
- **Trade-off:** one URL per bullet hides a second source that also supports the bullet (the SourceRegistry still holds every source). Two plan snippets now differ from PLAN.md; the constants carry the plan's original values in comments.
- **Measured result (Pass B, same 5 questions):** **0 cut-offs** (Pass A: 25). Researchers wrote 7–8 complete bullets each, averaging 762 output tokens per call (about a third spare); analysts 1,212–1,776 (the old 1,500 would still have cut 1 of 5). Cost slightly down ($0.0065 against $0.0069 per question) and time 22.8 s against 23.8 s. See METRICS.md "W2 graph".

### D5: Run observability: usage tally, step log, findings saved (W2, 2026-12-19 to 21), not in the plan

- **Context:** the graph makes 6–8 LLM calls per run, and the W1 stats counted only one. Cut-offs (D4) were invisible: S2.3 and S2.5b never look at `stop_reason`. Requested by the user (W1: "proper logging at each step"; T2.3: record token totals).
- **Options:** (a) wait for W4 tracing (Langfuse) and W5 cost tracking; (b) small built-in observability now.
- **Choice:** (b). `LLMGateway.usage`: one entry per successful call (agent, task, the model that answered, tokens, ms, stop). `runs/<id>.json` adds totals, a per-agent breakdown, a `cut_offs` list and each finding's question, error and summary. `researchops ask -v` logs each graph step (from the `@node` wrapper) and each LLM call on stderr; cut-offs, retries, fallbacks and an opening circuit are WARNINGs, shown even without `-v`. Logs carry sizes, never prompts or keys (tested).
- **Trade-off:** overlaps with W4/W5, which replace the tally (prices, budgets, traces). It adds a few lines to plan snippets (gateway, `@node`, agents).
- **Measured result:** it found D4: without it, 25 cut-off calls would have passed as normal answers. The tally also showed where the cost goes (METRICS.md: researchers 38%, analyst 29%, writer 28%).

### D6: When is multi-agent worth its extra tokens? (W2, 2026-12-21), the T2.6 question

- **Context:** the W2 graph (planner → parallel researchers → analyst → writer) against the W1 baseline (one search step → one write call), same 5 questions, both on Haiku 5.5 with thinking off.
- **Measured:** the graph costs **4.6×** ($0.0065 against $0.0014 per question) and takes **2.1×** as long (22.8 s against 10.8 s), with 7 LLM calls instead of 2. In return it found 28% more sources and **cited 44% more distinct sources** (17.6 against 12.2) in reports of about the same length (692 against 664 words), named uncertainty and disagreements more often (rough count 3.2 against 1.4 per report), and had fewer uncited sentences (rough count 15% against 20%). Quality itself is unmeasured until the W4 evals.
- **Where the extra tokens go:** half the cost is input, because the analyst and writer each re-read every source in full (10–12K tokens each). The parallel researchers are 38% of the cost but don't add much time (one step of about 5 s).
- **Answer, for now:** multi-agent is worth it when a question has **several distinct angles** that a single search step covers unevenly (Q2 cloud decision, Q3 comparison, Q5 conflicting evidence), when **gaps and disagreements must be visible** (failed subtasks reach the analyst as gaps; the analyst's only job is merging and flagging conflicts), and as the **structure the later weeks need** (per-subtask findings, one source registry for the W3 verifier). It's **not** worth it for a simple, single-angle question where one search finds everything (Q1 mRNA cited 19 of 20 sources either way), or when latency matters more than coverage (2.1× slower).
- **Cost in context:** $0.0065 per question on Haiku is negligible; at the plan's default Sonnet 5.5 prices ($2/$10 per 1M) the same run would be about **$0.13** (baseline about $0.03). At that price the input re-reading (W5 compression, caching) becomes the first thing to optimise.
- **Not decided here:** routing simple questions to a single-pass path. That would change the architecture, so it stays out unless the plan adds it; W5's evals can test whether it's needed.

### D7: Circuit breaker kept at the plan's values; it rarely opens in CLI mode (W2, 2026-12-21)

- **Context:** S2.6 opens a model's circuit after 5 failed calls (each failed call = 4 attempts) for 30 s. One CLI run makes only about 3 calls whose primary is the smart model (planner, analyst, writer), and the CLI creates a new gateway (new breakers) per run.
- **Choice:** keep 5 failures / 30 s. Added: the gateway skips a model it already tried (`[haiku, haiku]` from this project's `.env` is tried once, not twice), logs fallbacks and an opening circuit as WARNINGs, and returns the model that actually answered.
- **Trade-off:** in CLI mode a failing model still costs each call its full retries (up to about 7 s of waiting) before the fallback; "fail fast" only happens after 5 failed calls in the same gateway. A lower threshold would open on short blips.
- **Measured result:** tested only with mocks (fake clock walk; primary 529 ×4 → fallback answers; open circuit sends 0 requests). It pays off in W7, where one worker shares one gateway across many runs. With this project's `.env` (Haiku for every task) there is no real fallback model; set `MODEL_FAST` to another model to get one.

### D8: A failed verify call marks only that claim `not_found` (W3, 2026-12-22), not in S3.4

- **Context:** the verify node checks up to 40 claims in parallel with `asyncio.gather`. S3.4 doesn't say what happens when one call fails (an API error after retries and fallback, or a cut-off structured output). With a plain `gather`, one failure out of 40 raises and the whole run is lost.
- **Options:** (a) as in S3.4: let it raise; (b) `gather(return_exceptions=True)` and skip the claim; (c) catch per claim, log a WARNING, mark the claim `not_found`.
- **Choice:** (c). It works like a failed researcher (graceful degradation): the run continues, the verification table still has a row for every claim, and the WARNING names the claim.
- **Trade-off:** a true claim whose call failed looks unsupported, so the reviser (T3.5) may soften or remove it. That's the safe direction: a report never keeps an unchecked claim as if it were checked. Rejected: (a) a 1-in-40 blip costs the whole run; (b) a claim without a verdict breaks the rule "every final claim has a verdict".
- **Measured result:** tested with fakes (claim 2 of 3 fails → `supported`, `not_found`, `supported`, in claim order). T3.6, 5 real runs: about 350 verify calls, 9 connection errors, all recovered by the gateway's retries; the fallback never triggered.

### D9: In W3 the verifier checks claims against search snippets; full pages wait for W5 (W3, 2026-12-25)

- **Context:** S2.3 has a Week 3 `_enrich` step that replaces the short Tavily snippet with the full page text (via the T3.1 safe fetch) for the top sources of each subtask. It isn't wired in yet (`Deps.fetch` is `None`), so the writer and the verifier both see only the snippets: about 1,100 characters per source, 23,282 characters for 20 sources in run `8a5c0dd0`.
- **Options:** (a) turn `_enrich` on now; (b) keep snippets in W3 and turn it on in W5 with prompt caching and `fit_to_budget`.
- **Choice:** (b). The evidence pack goes with every verify call (40 claims × up to 2 rounds). With 8 full pages at 12,000 characters each, the pack grows to about 110K characters (about 28K tokens), which comes to about 2.3M input tokens and roughly $0.25 a run without caching, against $0.09 with snippets. W5 caches the pack (identical for every claim) and trims it to a budget, which makes full pages affordable.
- **Trade-off:** "supported" in W3 means "the search snippet says it". A claim that's true on the full page, but whose evidence the snippet cut off, comes back `not_found` and may be softened by the reviser. The writer saw the same snippets, so writer and verifier at least work from the same text.
- **Measured result (T3.6, snippets):** packs of 23–28K characters, $0.0861 per run, of which the verifier is $0.0785 (91%); unsupported claims 23.8% before revision → 19.8% after, and every unsupported verdict was `not_found` (never `contradicted`). W5 repeats this with full pages: how many fewer `not_found`, at what cost.

### D10: Say when the claim cap leaves claims unchecked (W3, 2026-12-25), not in S3.2/S3.5

- **Context:** `extract_claims` keeps the first `MAX_CLAIMS` (40) claims. In run `8a5c0dd0` the model found 43 claims, then 42 in the revised draft. The extra claims stayed in the report with no verdict and no table row, and nothing said so. That breaks "every final claim has a verdict" without anyone noticing, and makes the measured unsupported rate look slightly better than it is.
- **Options:** (a) as in the plan: cut silently; (b) raise `MAX_CLAIMS` (more verify calls, more cost); (c) keep the cap and report the cut.
- **Choice:** (c). A new state field, `claims_unchecked`, is set by each extract round, so after a revise it counts the revised report. Its extract call logs a WARNING. The Verification section's summary line adds "N more claims in the report were not checked (limit 40)", and `runs/<id>.json` records the count. The line sits above the table, so the report still ends with the table (T3.5).
- **Trade-off:** one more state field. The unchecked claims still aren't checked: the report only says so. Which claims get cut depends on the order the model lists them in.
- **Measured result (T3.6):** 2 of 5 questions went over the cap: Q3 had 48 claims, then 45 after revision; Q4 had 44, then 42. The final reports say 5 and 2 claims were not checked. Without the note, these 7 claims would have looked checked.

### D11: JSON logs by connecting the standard `logging` calls to structlog, in a second file (W4, 2026-12-26), extending S4.1 and S4.1b

- **Context:** S4.1 sets up structlog, which prints JSON to stdout. All our code (about 40 log calls since W2) logs with the standard `logging` library, which that setup doesn't touch. The CLI also prints the report on stdout, and `runs/<id>.log` (T3.5) is readable text that is used to follow a run.
- **Options:** (a) rewrite every log call as a structlog event; (b) keep the `logging` calls and give a handler structlog's JSON formatter (`ProcessorFormatter`), so each record becomes JSON with `run_id` from `contextvars`; within (b), either (b1) replace `runs/<id>.log` with JSON or (b2) add `runs/<id>.jsonl` beside it.
- **Choice:** (b2). Every run writes the same records twice: readable text in `.log`, one JSON object per line in `.jsonl`, each line with `run_id`. The CLI binds `run_id` once; asyncio tasks and LangGraph nodes copy the context, so lines from parallel researchers and verify calls carry it too. The gateway's per-call line and `run_started`/`run_finished` add fields with `extra=` (agent, task, model, tokens, ms, stop; seconds, calls, revisions), which become JSON keys. S4.1's `setup_logging` is kept for the W7 worker, and it also gives the root handler the JSON formatter.
- **Tracing, also extending S4.1b:**
  - The Langfuse client is created from Settings, because `.env` isn't exported to the environment.
  - Without keys, tracing is off, and Langfuse's per-call warning is silenced.
  - `flush()` runs before the CLI exits, so a short process doesn't lose its trace.
  - Each generation is named `agent/task`.
  - The run span sends only the question (`capture_input/output=False`), not the gateway object or the whole state.
  - Cost is left out until the W5 price table.
  - **Timing fix (found in the first trace, then in every run log since W2):** per-call `ms` (log line, usage tally, `LLMResult.latency_ms`) was measured from before the call queued for one of the 4 concurrency slots, so verify calls showed 8–30 s (medians 11–28 s) for about 3–4 s of model time (step time × 4 ÷ calls). Now `ms` is timed inside the slot, and the queueing is a separate `wait_ms` (log: `… 3012ms wait=11840ms …`). The generation moved with it, onto the method that sends the request (`_send`, what S4.1b says to decorate), so it measures the same thing, and **each HTTP attempt is its own generation**: a retried call shows one ERROR generation named like the call, then the one that answered. Test: 8 calls through 4 slots, 0.1 s each, record about 0.1 s each (the old gateway: 0.21 s for the last 4).
  - Each generation's metadata has `agent`, `task`, `wait_ms` (this attempt's queueing for a slot; the generation's own duration is model time) and `stop_reason`. A cut-off answer (`max_tokens`) is a WARNING generation with "cut off at max_tokens", so cut-offs show in Langfuse as they do in the log. Checked offline with the real client and an in-memory exporter: cut-off → WARNING + `max_tokens`; 529 then 200 → ERROR attempt, then `end_turn`; 5 calls through 4 slots → each ~104 ms, the 5th with `wait_ms` 105.
  - Only spans made by the Langfuse SDK are exported (`should_export_span=is_langfuse_span`). The Anthropic SDK (2.18+) also creates an OpenTelemetry span per request (`anthropic.messages.create`, metadata only), and Langfuse's default filter exports every `gen_ai` span. In the first real trace (`8e74ee5d`) every call showed up twice, and Langfuse, which prices calls itself from the model name, counted the cost twice.
  - langfuse 5.3 renamed the host setting to `LANGFUSE_BASE_URL` (S4.1b, written for 5.2, says `LANGFUSE_HOST`).
- **Trade-off:** two log files per run, and JSON `event` values are the same sentences as the text log rather than short event names, so filtering is by `logger`, `agent` and the `extra` fields, plus text search. Rewriting every call as an event (a) would give cleaner events but touches every module for no new information.
- **Measured result:** tests show one JSON line with `run_id`, every line of a CLI run's `.jsonl` carrying that run's id (including the parallel researchers), and the gateway's numbers as keys. One record per JSON line; the text `.log` can have more lines, because a rejected-quote record spans two text lines (real runs: 5 rejections, 5 more text lines). The fake-run test has none, so the counts match there. Real runs, checked against Langfuse exports. Before the filter, `8e74ee5d` had 89 of our generations (the same count, tokens 723,750 / 17,757 and cost $0.0813 as `runs/8e74ee5d.json`) plus 91 SDK spans (one per HTTP attempt, 2 of them the retried connection errors), so Langfuse showed $0.1625, double the real cost. After the filter, `3c7ec2f5` has 1 `research_run` span and 74 generations, 0 SDK spans, 667,863 / 17,364 tokens and $0.0755, all equal to `runs/3c7ec2f5.json`: one generation per answered call (retries were inside it until the timing fix; now each attempt is a generation). The filter was also checked offline with an in-memory exporter (2 spans per call before, 1 after).

### D12: Prompt versioning (T4.5) built before the dataset (T4.2); model names kept beside the prompt tags (W4, 2026-12-26), extending S4.6

- **Context:** PLAN.md lists T4.2 → T4.5, but the study guide's build order (PDF p.146) puts T4.5 third, right after T4.1, because the trace tags and the eval summary both call `active_tags()`. If the eval runner and the baseline came first, the baseline would not record which prompt versions produced it.
- **Options:** (a) keep the PLAN order; (b) follow the guide: T4.5, then T4.2 → T4.3 → T4.4.
- **Choice:** (b), as the guide says, with the user's OK. S4.6's `loader.py` is copied as written. The 7 `*_SYSTEM` strings moved word for word into `prompts/<name>.v1.md`; a one-off script checked each loaded text against the old constant in git (7 of 7 identical), so the move changes nothing the model sees. Not in S4.6:
  - The Langfuse tags are the model names (kept from T4.1) plus `active_tags()`, so runs can be filtered by model as well as by prompt.
  - `runs/<id>.json` gets `prompt_versions`, the "run row" S4.6 names (there is no database until W7). The `run_started` JSON log line carries the same list, and the text log prints it.
  - The W1 baseline pipeline (`pipeline/baseline.py`) keeps its inline prompts. It is the fixed W1 comparison and not one of the 7 names in `ACTIVE`.
- **Trade-off:** `lru_cache` means a running process won't see an edited prompt file until it restarts. That's fine for the CLI and the eval runner (one process per run), and it matters again for the W7 worker.
- **Measured result:** the tags are `planner@v1#850b54`, `researcher@v1#c76a3f`, `analyst@v1#ec0630`, `writer@v1#1a072a`, `extract@v1#c31b96`, `verify@v1#aa6643` and `revise@v1#ba5638`. The planner tag equals the guide's reference output (p.150). Tests show that a run with a revise round sends exactly these 7 texts, and that the run's `.json`, its JSON log and its trace tags all carry `active_tags()`. The wheel includes the `.md` files. **Still to do:** the "eval summary" half of T4.5's acceptance is done in T4.4, when `run_evals.py` exists and writes `active_tags()` into the summary.
