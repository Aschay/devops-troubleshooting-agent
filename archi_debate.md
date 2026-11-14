# From Deterministic Workflow to Multi-Agent Investigation

### Why the original deterministic workflow is limiting

The initial LangGraph implementation uses a predefined collection sequence:

```text
                 initialize
                  /     \
                 /       \
       Kubernetes       Prometheus
        collection       collection
                 \       /
                  \     /
                Loki collection
                      |
                     END
```

Kubernetes and Prometheus evidence are collected in parallel. Loki collection runs after both collectors finish.

This is a useful foundation, but the investigation path is determined by the code in advance:

- The workflow decides which evidence sources to query.
- Loki receives a predefined query and time window.
- The LLM does not decide what to investigate next.
- Evidence may be collected even when it is not relevant to the incident.
- The workflow cannot adapt its investigation based on unexpected findings.

This predictable execution model works well for fixed pipelines, but it is restrictive for troubleshooting, where the next investigation step should depend on what the evidence reveals.

### Why move toward a multi-agent architecture?

Different evidence sources require different investigation approaches. The target architecture introduces specialized agents coordinated by a central agent.

| Agent | Investigation focus |
|---|---|
| Kubernetes agent | Pod failures, restarts, deployments, events, and container states |
| Prometheus agent | CPU, memory, latency, error rates, and resource trends |
| Loki agent | Application errors, stack traces, log patterns, and timelines |
| Coordinator | Plans the investigation, delegates tasks, correlates findings, and decides next steps |

Each specialist uses an LLM to interpret its evidence and decide which relevant read-only tools to call. The coordinator determines which specialist should investigate and whether additional evidence is needed.

### Example: investigating a failing application

Imagine an alert reports that `checkout-api` has a high HTTP 500 rate.

1. The coordinator receives the incident.
2. The Kubernetes agent discovers that a pod is repeatedly restarting.
3. The Prometheus agent investigates memory usage and discovers a spike.
4. Based on those findings, the coordinator asks the Loki agent to inspect logs for that specific pod around the restart time.
5. The Loki agent finds an out-of-memory error.
6. The coordinator correlates the findings and identifies a likely root cause.

The investigation is driven by findings rather than by a predefined collection sequence.

### The fundamental difference

| Deterministic workflow | Multi-agent investigation |
|---|---|
| Python determines the collection steps | The coordinator determines investigation steps |
| Fixed queries and time windows | Context-dependent queries |
| Predetermined execution path | Adaptive investigation |
| Primarily collects evidence | Investigates and interprets evidence |
| LLM primarily summarizes collected results | LLM reasons, delegates, and correlates findings |

Multi-agent architecture does not mean removing deterministic code. API calls, input validation, permissions, retries, execution limits, and approval gates remain deterministic. LLMs handle investigation planning, evidence interpretation, hypothesis formation, and correlation.

### Target architecture

```text
                  Coordinator
                 /     |     \
                /      |      \
       Kubernetes  Prometheus  Loki
          agent      agent     agent
                \      |      /
                 \     |     /
                  Coordinator
                       |
                    Diagnosis
```

The goal is to build an agent that can investigate an incident, discover relevant evidence, form hypotheses, test those hypotheses with additional evidence, and explain the likely root cause.

The deterministic workflow is a useful foundation: it established the infrastructure, integrations, and evidence-collection services. The multi-agent architecture is the planned evolution that adds adaptive investigation behavior. It is a future direction, not the current implementation.

Investigation remains read-only. Remediation is a separate workflow: specialized remediation agents may propose actions, but execution requires human approval and authorization, followed by post-action verification and auditing.


## Single-Agent vs. Multi-Agent Architecture

### Can one agent handle the entire investigation?

Yes. A single agent can investigate incidents using Kubernetes, Prometheus, and Loki as tools. It can interpret evidence, choose which tools to call, formulate follow-up queries, test hypotheses, and produce a diagnosis.

A multi-agent architecture is not a requirement for adaptive or agentic investigation.

### Potential limitations of a single agent

1. **Too many responsibilities**

   The agent must understand Kubernetes, PromQL, LogQL, infrastructure metrics, application logs, and how they relate. Its instructions and tool definitions become increasingly complex.

2. **Tool selection errors**

   The agent may choose the wrong tool, generate an invalid PromQL or LogQL query, or investigate the wrong resource.

3. **Context overload**

   Evidence from Kubernetes, Prometheus, and Loki accumulates in one context. As investigations become longer, reasoning can become less focused and token usage can increase.

4. **Domain specialization**

   A general-purpose agent may not reason deeply about each domain. Interpreting Kubernetes restart states, diagnosing memory pressure, and analyzing application logs require different domain knowledge.

5. **Failure isolation**

   When an investigation produces an incorrect result, it can be harder to identify whether the problem originated in Kubernetes investigation, metrics analysis, log analysis, or the agent's overall reasoning.

6. **Independent investigation**

   A single agent can perform parallel tool calls if designed to do so, but multiple specialized agents can independently investigate different hypotheses and return their findings for correlation.

### Comparison

| Aspect | Single agent | Multi-agent |
|---|---|---|
| Architecture | Simpler | More complex |
| Tool management | Centralized | Distributed |
| Domain specialization | Shared instructions | Specialized instructions |
| Parallel investigation | Possible | Natural |
| Context management | Shared context | Separate contexts |
| Coordination overhead | Low | Higher |
| Debugging | Simpler initially | More moving parts |

### Trade-offs of multi-agent architecture

Multiple agents do not automatically produce better results. They introduce additional complexity:

- More LLM calls and token usage.
- More coordination and state management.
- Potentially duplicated investigations.
- More complicated tracing and debugging.
- Additional failure points between agents.

### Conclusion

A single agent with Kubernetes, Prometheus, and Loki tools is a valid architecture for an adaptive DevOps troubleshooting system.

The main limitation is not its ability to investigate. It is that its reasoning, instructions, tool management, and context become harder to manage as the system grows.

The multi-agent architecture is an architectural scaling choice, not a requirement for agentic investigation.