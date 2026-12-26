# Architecture

How a question becomes a report. One section per week: each is a **snapshot of how the system works at the end of that week**, plus what changed since the week before. Earlier weeks are left as they were, so the file shows how the project grows.

## At a glance

| Week | Shape | Added that week | LLM calls per question | Avg time / cost (Haiku) |
| --- | --- | --- | --- | --- |
| W1 | Fixed workflow: queries → parallel search → one write call | Gateway + router, parallel Tavily search, CLI, thinking off (D2), code-written source list (D3) | 2 | 10.8 s / $0.0014 |
| W2 | Graph: planner → parallel researchers → analyst → writer | LangGraph state + reducers, `Send` fan-out, retries + backoff, concurrency cap, circuit breaker + fallback, usage tally and `-v` log (D5), D4 limits | 6–8 | 22.8 s / $0.0065 |
| W3 | Graph + fact-check: … → writer → extract_claims → verify → (revise, once) → finalize | Claim extraction (cap 40, D10), chunks + local embeddings, per-claim verify with code-checked quotes, failed verify = `not_found` (D8), revise once, Verification table, safe fetch built but unused (D9), always-on run log, before/after rates | 67–90 | 100.4 s / $0.0861 |

Numbers: METRICS.md. Why things are the way they are: DECISIONS.md.

---

## Week 1: baseline workflow

A fixed sequence in one function, `pipeline/baseline.py` (S1.5). No agents, no loop: code decides every step.

```mermaid
flowchart TD
    U(["researchops ask question"]) --> B["baseline()"]
    B --> Q["gateway.complete_structured<br/>task=plan, schema=SearchQueries<br/>code keeps 3 queries"]
    Q --> S

    subgraph S["search_many: 3 Tavily searches at the same time (asyncio.gather)"]
        S1["query 1"]
        S2["query 2"]
        S3["query 3"]
    end

    S -- "dedupe by URL, about 15 sources,<br/>one failed query doesn't stop the others" --> W["gateway.complete<br/>task=write, max_tokens=2500<br/>prompt: question + numbered sources [n]"]
    W --> OUT["report text + code-written ## Sources (D3)"]
    OUT --> F[("runs/id.md + runs/id.json")]

    GW["LLMGateway + router<br/>one door for every LLM call<br/>thinking off per model (D2)"]
    Q -.-> GW
    W -.-> GW
```

- **Gateway:** every call goes through `LLMGateway`; the router maps a task to [primary, fallback] models (only the primary is used in W1). No retries of our own yet: the SDK's default 2 retries apply.
- **What it can't do:** no separate research per angle of the question, no handling of a failed step beyond search, no visibility of tokens beyond the write call. These are what W2 adds.

---

## Week 2: multi-agent graph

**What changed since W1:** the single function became a LangGraph graph of four agents with one job each; the researchers run in parallel, one per subtask; the gateway gained retries, a concurrency cap, a circuit breaker and model fallback; every call is now logged and counted.

### The graph, as LangGraph sees it

Generated from the code, so it always matches `graph/build.py`. After regenerating, add `color:#1a1a1a` to the `classDef default` and `classDef last` lines: LangGraph sets a light fill but no text colour, so in a dark theme the labels come out white on white.

```bash
uv run python -c "from researchops.graph.build import build_graph; from researchops.graph.deps import Deps; print(build_graph(Deps(gw=None)).get_graph().draw_mermaid())"
```

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	planner(planner)
	researcher(researcher)
	analyst(analyst)
	writer(writer)
	__end__([<p>__end__</p>]):::last
	__start__ --> planner;
	analyst --> writer;
	planner -.-> researcher;
	researcher --> analyst;
	writer --> __end__;
	classDef default fill:#f2f0ff,color:#1a1a1a,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc,color:#1a1a1a

```

Solid arrows are fixed edges. The dotted arrow is the conditional edge `fan_out`, which at run time sends one `researcher` per subtask (3–5, in parallel). The diagram shows structure, so it draws one `researcher` box however many run.

### How a run flows (detailed)

Hand-drawn, so it shows what the generated diagram can't: the parallel copies, what each agent reads and writes, and where the CLI takes over. Update it when the graph changes.

```mermaid
flowchart TD
    U(["researchops ask -v question"]) --> CLI["cli.py ask()<br/>run_id, Deps(gw=LLMGateway()), recursion_limit=30"]
    CLI --> P

    subgraph S1["Step 1"]
        P["planner<br/>task=plan, max_tokens=1200<br/>LLM returns a Plan; code keeps at most 5"]
    end

    P -- "writes plan" --> FO{{"fan_out (routing, not a node)<br/>one Send per subtask"}}

    subgraph S2["Step 2: all researchers run at the same time"]
        R1["researcher t1<br/>Tavily search, then task=summarise<br/>max_tokens=1200 (D4)"]
        R2["researcher t2"]
        R3["researcher t3"]
        RN["... up to t5"]
    end

    FO -- "Send({subtask: t1})" --> R1
    FO -- "Send({subtask: t2})" --> R2
    FO -- "Send({subtask: t3})" --> R3
    FO -.-> RN

    R1 & R2 & R3 & RN -- "each returns findings: [Finding]" --> RED[["reducer operator.add<br/>findings = t1 + t2 + t3 + ...<br/>barrier: waits for ALL"]]

    subgraph S3["Step 3"]
        A["analyst<br/>task=analyse, max_tokens=2500 (D4)<br/>SourceRegistry numbers all sources once<br/>failed subtasks passed on as gaps"]
    end

    subgraph S4["Step 4"]
        W["writer<br/>task=write, max_tokens=3000<br/>Markdown report, every fact cited [n]"]
    end

    RED --> A
    A -- "writes sources, analysis" --> W
    W -- "writes draft" --> OUT["cli.py<br/>draft + code-written ## Sources (D3)"]
    OUT --> F[("runs/id.md + runs/id.json")]

    GW["LLMGateway (see: inside the gateway)<br/>router picks the model per task<br/>retries, max 4 in flight, breaker + fallback<br/>logs and tallies every call"]
    P -.-> GW
    R1 -.-> GW
    A -.-> GW
    W -.-> GW
```

Dotted lines to the gateway mean "calls the LLM through". Agents never talk to the Anthropic SDK directly, so retries, the concurrency cap and fallback protect every agent without any agent code knowing about them.

### Inside the gateway: one LLM call

Every agent's call takes this path (`llm/gateway.py`, T2.4–T2.5). Three layers, each for a different kind of trouble:

| Layer | Handles | Time scale |
| --- | --- | --- |
| Retries (tenacity) | One request hiccups (429, 5xx, network) | Seconds: waits of up to 1, 2, 4 s |
| Circuit breaker, one per model | A model keeps failing: stop asking it | 30 s cool-down after 5 failed calls |
| Fallback (router's second model) | The primary is out: ask the other model | This call |

```mermaid
flowchart TD
    C(["agent: gw.complete(task=...)"]) --> R["router: models_for(task)<br/>[primary, fallback], duplicates removed"]
    R --> M{"next model?"}
    M -- "none left" --> RAISE(["raise the last error<br/>researcher turns it into an error Finding"])
    M -- "yes" --> BR{"breaker for this model<br/>open?"}
    BR -- "yes: CircuitOpen,<br/>0 requests sent" --> FB["log WARNING<br/>falling back"]
    FB --> M
    BR -- "no (closed or half_open)" --> SLOT["wait for a free slot<br/>max 4 calls in flight"]
    SLOT --> REQ["send the request<br/>(thinking setting for THIS model)"]
    REQ --> RES{"result?"}
    RES -- "200 OK" --> OK["breaker.on_success: count back to 0<br/>log + tally: tokens, ms, stop_reason"]
    OK --> DONE(["return LLMResult<br/>model = the one that answered"])
    RES -- "400 / 401<br/>(our bug)" --> BUG(["raise at once:<br/>no retry, no fallback"])
    RES -- "429 / 5xx / network<br/>(temporary)" --> ATT{"attempt 4<br/>reached?"}
    ATT -- "no" --> WAIT["give the slot back,<br/>log WARNING, wait<br/>random 0-1, 0-2, 0-4 s"]
    WAIT --> SLOT
    ATT -- "yes" --> FAIL["breaker.on_failure: count +1<br/>count 5 = circuit opens for 30 s"]
    FAIL --> FB
```

The circuit breaker's three states and a call-by-call example of when a call switches models (for a smart task, where Sonnet is the primary and Haiku the fallback):

![How the circuit breaker cycles: closed, open, half open; the path of one call; when a call switches to Haiku](img/w2-circuit-breaker.png)

Two things to remember:

- **A call switches model only after its own 4 attempts have failed** (not on the first failure). The breaker counts those failed calls; only after 5 of them does it open, and then later calls skip the model with 0 requests.
- **In CLI mode the breaker rarely opens:** one run makes about 3 smart-model calls, and each `researchops ask` starts a new gateway. It pays off in W7, where a worker shares one gateway across runs (D7). With this project's `.env` (Haiku for every task) there is no second model to fall back to.

### A real run, timed (2026-12-19, `f6e98af8`, before D4)

From the `-v` log of `researchops ask -v "How do mRNA vaccines work?"`. Time is seconds from the start.

```mermaid
gantt
    title One Week 2 run: 22.1 s, 7 LLM calls
    dateFormat x
    axisFormat %Ss
    section Step 1
    planner (LLM 3.6 s)          :p, 0, 3560
    section Step 2 (parallel)
    t1 search                    :s1, 3560, 4846
    t1 summarise (cut off)       :crit, 4846, 8124
    t2 search                    :s2, 3560, 4778
    t2 summarise (cut off)       :crit, 4778, 8035
    t3 search                    :s3, 3560, 5279
    t3 summarise (cut off)       :crit, 5279, 8820
    t4 search                    :s4, 3560, 5769
    t4 summarise (cut off)       :crit, 5769, 9434
    section Step 3
    analyst (LLM 5.9 s)          :a, 9434, 15369
    section Step 4
    writer (LLM 5.9 s)           :w, 15369, 21312
```

How to read it:

- **Step 2 is parallel:** four researchers took 5.9 s together, not about 20 s one after another. The step ends when the slowest (t4) finishes; that's the barrier.
- **Steps 1, 3 and 4 are sequential** and take most of the time (about 15.4 of 22.1 s). Each waits for the one before.
- **Red bars:** all four summaries stopped at `max_tokens=800` (`stop=max_tokens`), so the analyst worked from cut-off summaries. **Fixed by D4** (T2.6): researchers at most 8 one-sentence bullets with one URL each and `max_tokens=1200`; analyst at most 12 points and `max_tokens=2500`. The 5-question re-run had 0 cut-offs (METRICS.md "W2 graph").

| Call | Model | Input tokens | Output tokens | Time | stop |
| --- | --- | --- | --- | --- | --- |
| planner/plan | haiku-5-5 | 578 | 331 | 3.6 s | end_turn |
| researcher/summarise × 4 | haiku-5-5 | 9,076 | 3,200 | 3.3–3.7 s each | **max_tokens × 4** |
| analyst/analyse | haiku-5-5 | 11,890 | 1,388 | 5.9 s | end_turn |
| writer/write | haiku-5-5 | 10,112 | 1,544 | 5.9 s | end_turn |
| **Total** | | **31,656** | **6,463** | **22.1 s** | about **$0.0064** |

The analyst and writer each read about 10–12K input tokens, because both get the full text of all 20 sources. That's where most of the input cost goes (Week 5's compression targets this).

### What each node does

| Step | Node | Model task | Reads from state | Writes to state |
| --- | --- | --- | --- | --- |
| 1 | `planner` | `plan` (smart), 1200 tokens | `question` | `plan` (3–5 subtasks; code cuts to `MAX_SUBTASKS = 5`) |
| – | `fan_out` (routing, not a node) | – | `plan` | one `Send("researcher", {"subtask": t})` per subtask |
| 2 | `researcher` × N, in parallel | `summarise` (fast), 1200 tokens | its own subtask only | `findings` (+1 each; merged by the `operator.add` reducer) |
| 3 | `analyst` | `analyse` (smart), 2500 tokens | `question`, `findings` | `sources` (one numbering for the run), `analysis` |
| 4 | `writer` | `write` (smart), 3000 tokens | `question`, `analysis`, `sources` | `draft` |
| after | CLI | – | `draft`, `sources` | `runs/<id>.md` = draft + code-written `## Sources` (D3) |

### Rules the code enforces

- **Clients stay out of state.** The gateway and search client live in `Deps`, bound to each node with `partial`; state holds only plain data (W7 checkpoints save it).
- **One failure doesn't sink the run.** A researcher that fails returns a `Finding` with `error`; the analyst gets it as a gap.
- **Hard limits:** `MAX_SUBTASKS = 5`, `RECURSION_LIMIT = 30` graph steps, fixed `max_tokens` per agent, at most 4 attempts per call, at most `llm_max_concurrency = 4` calls in flight.
- **Temporary errors are retried, bugs are not:** 429/5xx/network errors get backoff with jitter; a failing model's circuit opens and the router's fallback model answers (T2.4–T2.5).
- **Every LLM call goes through `LLMGateway`;** the router picks the model per task.

---

## Week 3: fact-checking

**What changed since W2:** the writer's draft is no longer the end. Four new nodes check it:
- `extract_claims` splits the draft into atomic claims.
- `verify` checks each claim against the source text.
- `revise` fixes the claims that failed, once.
- `finalize` builds the whole report, ending with a Verification table.

The model proposes each verdict, but **code checks that its quote really is in the source**. The CLI now streams the graph, so it keeps both verify rounds, and every run writes a full log file.

### The graph, as LangGraph sees it

Generated from the code (`graph/build.py`). `Deps` now also needs `embed`, so the Week 2 command becomes:

```bash
uv run python -c "from researchops.graph.build import build_graph; from researchops.graph.deps import Deps; print(build_graph(Deps(gw=None, embed=None)).get_graph().draw_mermaid())"
```

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	planner(planner)
	researcher(researcher)
	analyst(analyst)
	writer(writer)
	extract_claims(extract_claims)
	verify(verify)
	revise(revise)
	finalize(finalize)
	__end__([<p>__end__</p>]):::last
	__start__ --> planner;
	analyst --> writer;
	extract_claims --> verify;
	planner -.-> researcher;
	researcher --> analyst;
	revise --> extract_claims;
	verify -.-> finalize;
	verify -.-> revise;
	writer --> extract_claims;
	finalize --> __end__;
	classDef default fill:#f2f0ff,color:#1a1a1a,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc,color:#1a1a1a

```

The graph has two conditional edges:
- `fan_out` from the planner, unchanged since W2.
- `after_verify`, a router function that goes to `revise` while claims are unsupported and the one allowed revision is unused, and to `finalize` otherwise.

`revise → extract_claims` is the graph's first **loop**. It ends because `after_verify` counts `revisions` against `MAX_REVISIONS = 1`, and `RECURSION_LIMIT = 30` is the safety net behind it.

### How a run flows (detailed)

Steps 1–4 are unchanged from W2 (see above). This diagram starts at the writer.

```mermaid
flowchart TD
    CLI["cli.py ask()<br/>Deps(gw, embed=fastembed)<br/>graph.astream(updates + values)"] --> W2["steps 1-4 as in W2<br/>planner, researchers, analyst"]
    W2 --> W["writer<br/>task=write, 3000 tokens"]
    W -- "draft" --> X

    subgraph S5["extract_claims"]
        X["task=extract, 4000 tokens<br/>LLM returns atomic claims + their [n]<br/>code keeps the first 40 (MAX_CLAIMS)<br/>counts the rest: claims_unchecked (D10)"]
    end

    X -- "claims" --> V0

    subgraph S6["verify: all claims at the same time (asyncio.gather, max 4 in flight)"]
        V0["SourceRegistry.chunks()<br/>each source's snippet split into<br/>800-char chunks, 150 overlap: S3#1, S3#2 ..."]
        V0 --> V1["per claim: top_k(3) most similar chunks<br/>(local embeddings, cosine) as hints"]
        V1 --> V2["task=verify, 400 tokens<br/>user = ALL chunks (the pack) + claim + hints<br/>LLM: label, chunk id, exact quote"]
        V2 --> V3{"code: is the quote<br/>really in that chunk?"}
        V3 -- "yes" --> VOK["keep the verdict"]
        V3 -- "no / no such chunk" --> VNF["not_found (made-up quote)<br/>log: rejected quote + chunk text"]
        V2 -- "call failed" --> VERR["not_found + WARNING (D8)"]
    end

    VOK & VNF & VERR -- "verdicts (overwrites the last round)" --> AV{{"after_verify<br/>(router, not a node)"}}
    AV -- "some not supported<br/>and revisions = 0" --> RV["revise<br/>task=write (writer), 3000 tokens<br/>gets draft + ONLY the problem claims<br/>soften or delete, never add facts"]
    RV -- "new draft, revisions = 1" --> X
    AV -- "all supported, or<br/>the 1 revision is used" --> FIN["finalize (code only, no LLM)<br/>draft + Notes + Sources (D3)<br/>+ Verification table (one row per claim)"]
    FIN -- "report" --> OUT["cli.py<br/>verify_rounds from the stream<br/>unsupported before / after"]
    OUT --> F[("runs/id.md + .json + .log")]
```

How the pieces fit:

- **Chunks and embeddings are only for hints.** The model always gets every chunk (the "pack"). The 3 most similar chunks, found with `fastembed` (BAAI/bge-small-en-v1.5, run locally, no API cost), are listed as "most similar" to point it at the likely evidence. Tests use `fake_embed`, so they never download the model.
- **The LLM proposes, code disposes.** The model's word "supported" counts only if `quote_is_real` finds its quote, after ignoring case and whitespace, inside the chunk it named. In T3.6 this caught 19 of 172 claims in round 1.
- **The pack goes with every claim,** about 10K tokens × 30–40 claims × 2 rounds. That's why the verifier is 91% of the cost. W5 moves the pack into a cached prefix.
- **Sources are search snippets, not full pages (D9).** `tools/fetch.py` (SSRF-safe page fetching, T3.1) is built and tested, but nothing calls it until W5.
- **The second verify overwrites `verdicts`.** The CLI keeps both rounds by watching the stream (`stream_mode=["updates", "values"]`), not by changing the state.

### Inside verify: one claim

```mermaid
sequenceDiagram
    participant V as verify (code)
    participant E as embeddings (local)
    participant G as LLMGateway
    participant Q as quote_is_real (code)
    V->>E: claim text vs all chunks
    E-->>V: top 3 chunk ids (hints)
    V->>G: task=verify: pack + claim + hints
    G-->>V: Verdict(label, evidence_chunk_id, quote)
    V->>V: claim_id = claim.id (code sets it, not the model)
    V->>Q: is quote inside chunk[evidence_chunk_id]?
    alt quote found (or the model said not_found)
        Q-->>V: yes: keep the verdict
    else quote missing, or no such chunk
        Q-->>V: no: replace with not_found, log the rejected quote
    end
```

### A real run, timed (2026-12-25, `beae0d41`, T3.6 Q5)

From `runs/beae0d41.log` ("Is remote work better or worse for employee productivity?"). Time is seconds from the start of the run.

```mermaid
gantt
    title One Week 3 run: 91.5 s, 75 LLM calls
    dateFormat x
    axisFormat %Ss
    section W2 part
    planner                       :p, 713, 4304
    researchers x4 (parallel)     :r, 4305, 10452
    analyst                       :a, 10453, 16304
    writer                        :w, 16305, 24340
    section Round 1
    extract_claims (30 claims)    :x1, 24340, 30052
    verify x30 (5 not supported)  :crit, v1, 30053, 53080
    section Revise
    revise                        :rv, 53082, 58927
    section Round 2
    extract_claims (35 claims)    :x2, 58928, 65099
    verify x35 (3 not supported)  :crit, v2, 65100, 91473
    section End
    finalize (code)               :f, 91474, 91476
```

How to read it:

- **The W2 part takes 24 s, the fact-check 67 s.** The two verify rounds alone take 49 s (red bars).
- **Verify is slow because of the cap, not the model:** 30 claims, at most 4 calls in flight (`llm_max_concurrency`), about 3 s of model time each (23.0 s × 4 slots ÷ 30 calls = 3.1 s), so about 8 waves. The per-call times in this run's log say 11.5 s median and 22.5 s maximum, because until the T4.1 timing fix they included the wait for a slot. Logs since then show both: `… 3012ms wait=11840ms …`. W5's caching makes each call cheaper; W6's verdict cache skips claims already checked.
- **Revise ran because 5 of 30 claims were unsupported** (16.7%). Round 2 checks a new set of claims, extracted from the revised draft: 3 of 35 were unsupported (8.6%).

| Agent | Calls | Input tokens | Output tokens | Est. cost |
| --- | --- | --- | --- | --- |
| planner | 1 | 591 | 479 | $0.0003 |
| researcher | 4 | 9,413 | 3,056 | $0.0025 |
| analyst | 1 | 11,479 | 1,265 | $0.0018 |
| writer (write + revise) | 2 | 11,933 | 3,720 | $0.0031 |
| verifier (2 extract + 65 verify) | 67 | 655,996 | 9,132 | $0.0702 |
| **Total** | **75** | **689,412** | **17,652** | **$0.0778** |

### What each new node does

| Step | Node | Model task | Reads from state | Writes to state |
| --- | --- | --- | --- | --- |
| 5 | `extract_claims` | `extract` (verifier), 4000 tokens | `draft` | `claims` (at most 40), `claims_unchecked` |
| 6 | `verify` | `verify` (verifier), 400 tokens, one call per claim | `claims`, `sources` | `verdicts` (one per claim, replacing the last round's) |
| – | `after_verify` (routing, not a node) | – | `verdicts`, `revisions` | goes to `revise` or `finalize` |
| 7 | `revise` | `write` (writer), 3000 tokens | `draft`, `claims`, `verdicts` | `draft`, `revisions` + 1 |
| 8, 9 | `extract_claims`, `verify` again | as above | the revised `draft` | as above |
| last | `finalize` | none (code only) | `draft`, `notes`, `sources`, `claims`, `verdicts`, `claims_unchecked` | `report` |
| after | CLI | – | the stream + final state | `runs/<id>.md` (= `report`), `.json` (both rounds, rates, every claim), `.log` |

### Rules the code enforces (new in W3)

- **A verdict counts only with a real quote:** `supported` or `contradicted` needs a quote that code finds in the named chunk; otherwise it becomes `not_found`.
- **Code sets the ids, not the model, where it matters:** a verdict's `claim_id` is copied from the claim it checks (not taken from the model's answer), and source numbers come from `SourceRegistry`. Claim ids are numbered `c1…cN` by code after extraction (the model's own ids vary: in run `3c7ec2f5` round 1 it wrote `1…32`), so a repeated id can't put one claim's verdict on another.
- **Hard limits:** `MAX_CLAIMS = 40` (the report says how many more were not checked, D10), `MAX_REVISIONS = 1`, fixed `max_tokens` for extract, verify and revise.
- **One failed claim doesn't sink the run:** a verify call that fails after retries marks only that claim `not_found` (D8).
- **Revise may only soften or delete,** never add facts. It sees only the problem claims.
- **The report always ends with the Verification table,** one row per checked claim.
- **Fetching a URL is SSRF-safe:** private, loopback and metadata addresses, non-HTTP schemes and redirects to them are blocked, and each redirect is checked again (T3.1). DNS rebinding is a known gap, fixed at the infrastructure level in W9.
- **Every run leaves a full log** (`runs/<id>.log`, INFO and above, without `-v`), and secrets are never logged.

---

## Coming next

- **Week 4:** see inside every run (traces, cost per agent), score quality automatically on a fixed question set, block regressions in CI, and record which prompt and model version produced each result. Changes like the reviser's attribution habit (METRICS.md, W3) then show up in the scores, not only in the logs.
- **Week 5:** a dollar budget per run, prompt caching for the verifier's pack, `fit_to_budget` to trim it, and a cascade that re-checks hard verdicts on the smart model (`verify_hard`). That's also when `_enrich` (full pages) is turned on: the plan has it in W3, but D9 moved it to W5.
- **Week 6:** caching layers (search, page, verdict, whole question) and latency: the verdict cache skips claims already checked, and the writer streams its text.
