# Architecture

How a question becomes a report. Updated each week as the graph grows.

## Week 2 graph

Generated from the code, so it always matches `graph/build.py`:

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
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc

```

Solid arrows are fixed edges. The dotted arrow is the conditional edge `fan_out`, which at run time sends one `researcher` per subtask (3–5, in parallel). The diagram shows structure, so it draws one `researcher` box however many run.

## How a run flows (detailed)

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
        R1["researcher t1<br/>Tavily search, then task=summarise"]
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
        A["analyst<br/>task=analyse, max_tokens=1500<br/>SourceRegistry numbers all sources once<br/>failed subtasks passed on as gaps"]
    end

    subgraph S4["Step 4"]
        W["writer<br/>task=write, max_tokens=3000<br/>Markdown report, every fact cited [n]"]
    end

    RED --> A
    A -- "writes sources, analysis" --> W
    W -- "writes draft" --> OUT["cli.py<br/>draft + code-written ## Sources (D3)"]
    OUT --> F[("runs/id.md + runs/id.json")]

    GW["LLMGateway + router<br/>picks the model per task<br/>logs one line per call"]
    P -.-> GW
    R1 -.-> GW
    A -.-> GW
    W -.-> GW
```

Dotted lines to the gateway mean "calls the LLM through". Agents never talk to the Anthropic SDK directly.

## A real run, timed (2026-12-19, `f6e98af8`)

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
- **Red bars:** all four summaries stopped at `max_tokens=800` (`stop=max_tokens`), so the analyst worked from cut-off summaries. To be decided in T2.6.

| Call | Model | Input tokens | Output tokens | Time | stop |
| --- | --- | --- | --- | --- | --- |
| planner/plan | haiku-5-5 | 578 | 331 | 3.6 s | end_turn |
| researcher/summarise × 4 | haiku-5-5 | 9,076 | 3,200 | 3.3–3.7 s each | **max_tokens × 4** |
| analyst/analyse | haiku-5-5 | 11,890 | 1,388 | 5.9 s | end_turn |
| writer/write | haiku-5-5 | 10,112 | 1,544 | 5.9 s | end_turn |
| **Total** | | **31,656** | **6,463** | **22.1 s** | about **$0.0064** |

The analyst and writer each read about 10–12K input tokens, because both get the full text of all 20 sources. That's where most of the input cost goes (Week 5's compression targets this).

## What each node does

| Step | Node | Model task | Reads from state | Writes to state |
| --- | --- | --- | --- | --- |
| 1 | `planner` | `plan` (smart) | `question` | `plan` (3–5 subtasks; code cuts to `MAX_SUBTASKS = 5`) |
| – | `fan_out` (routing, not a node) | – | `plan` | one `Send("researcher", {"subtask": t})` per subtask |
| 2 | `researcher` × N, in parallel | `summarise` (fast) | its own subtask only | `findings` (+1 each; merged by the `operator.add` reducer) |
| 3 | `analyst` | `analyse` (smart) | `question`, `findings` | `sources` (one numbering for the run), `analysis` |
| 4 | `writer` | `write` (smart) | `question`, `analysis`, `sources` | `draft` |
| after | CLI | – | `draft`, `sources` | `runs/<id>.md` = draft + code-written `## Sources` (D3) |

## Rules the code enforces

- **Clients stay out of state.** The gateway and search client live in `Deps`, bound to each node with `partial`; state holds only plain data (W7 checkpoints save it).
- **One failure doesn't sink the run.** A researcher that fails returns a `Finding` with `error`; the analyst gets it as a gap.
- **Hard limits:** `MAX_SUBTASKS = 5`, `RECURSION_LIMIT = 30` graph steps, fixed `max_tokens` per agent.
- **Every LLM call goes through `LLMGateway`;** the router picks the model per task.

## Coming next

- **Week 3:** `writer → extract_claims → verify → (revise → extract_claims, max 1) → finalize`.
- **Week 6:** the writer streams its tokens.
