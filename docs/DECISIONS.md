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
