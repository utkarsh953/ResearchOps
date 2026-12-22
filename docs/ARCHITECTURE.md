# Architecture

How a question becomes a report. One section per week: each is a **snapshot of how the system works at the end of that week**, plus what changed since the week before. Earlier weeks are left as they were, so the file shows how the project grows.

## At a glance

| Week | Shape | Added that week | LLM calls per question | Avg time / cost (Haiku) |
| --- | --- | --- | --- | --- |
| W1 | Fixed workflow: queries → parallel search → one write call | Gateway + router, parallel Tavily search, CLI, thinking off (D2), code-written source list (D3) | 2 | 10.8 s / $0.0014 |
| W2 | Graph: planner → parallel researchers → analyst → writer | LangGraph state + reducers, `Send` fan-out, retries + backoff, concurrency cap, circuit breaker + fallback, usage tally and `-v` log (D5), D4 limits | 6–8 | 22.8 s / $0.0065 |
| W3 | (planned) + claim extraction, verification against sources, one revision | | | |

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

## Coming next

- **Week 3:** `writer → extract_claims → verify → (revise → extract_claims, max 1) → finalize`; sources split into chunks so each claim is checked against a quote; pages fetched safely.
- **Week 6:** the writer streams its tokens.
