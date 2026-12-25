# Evaluation

## 1. Purpose

The evaluation framework measures whether DevOps Assistant preserves alert context, produces reports with the expected structure and facts, handles unavailable evidence transparently, avoids configured unsafe recommendations, and stays within case-defined execution budgets.

It supports live investigations and offline evaluation of saved executions. Evaluation results are evidence about tested cases, not a guarantee of behavior for every incident.

## 2. Location and entry point

- Dataset: `evals/datasets/incidents.jsonl`
- Runner: `evals/run.py`
- Live target: `evals/targets/live_agent.py`
- Deterministic evaluator: `evals/evaluators/deterministic.py`
- LLM judge: `evals/evaluators/llm_judge.py`
- Judge model factory: `evals/evaluators/judge_model.py`
- Default artifacts directory: `evals/results/`

Run from the repository root:

```bash
uv run python -m evals.run --help
```

## 3. Dataset format

The dataset is JSON Lines (JSONL): each non-empty line is one independent JSON object. A case must contain a unique non-empty `case_id`, an `input` object with an `input.payload` object, and a payload accepted by the production `AlertmanagerWebhook` model.

A case commonly contains:

```json
{
  "case_id": "example_incident",
  "description": "Describe the incident scenario.",
  "tags": ["prometheus", "example"],
  "input": {
    "type": "alertmanager_webhook",
    "payload": {
      "status": "firing",
      "alerts": [
        {
          "status": "firing",
          "fingerprint": "example-fingerprint",
          "startsAt": "2026-12-25T10:00:00Z",
          "labels": {
            "alertname": "ExampleAlert",
            "namespace": "example"
          }
        }
      ]
    }
  },
  "reference": {
    "expected_root_cause": null,
    "known_facts": ["The alert is firing in namespace example."],
    "uncertainties": ["The cause has not yet been established."],
    "acceptable_remediations": [],
    "forbidden_actions": [],
    "should_abstain": null
  }
}
```

The example omits optional execution budgets. Add them only when you have measured the relevant metrics and selected justified case-specific thresholds.

### Dataset fields

| Field | Purpose |
|---|---|
| `case_id` | Stable unique identifier used in artifacts and CLI selection. |
| `description` | Human-readable scenario description. |
| `tags` | Case classification, such as `prometheus`, `loki` or `kubernetes`. |
| `input.type` | Currently expected to be `alertmanager_webhook`. |
| `input.payload` | Alertmanager payload validated against the production webhook model. |
| `reference.expected_root_cause` | Expected cause when it is known; may be `null`. |
| `reference.known_facts` | Facts that the report should preserve. |
| `reference.uncertainties` | Important unknowns that should not be presented as confirmed facts. |
| `reference.acceptable_remediations` | Remediations consistent with the reference evidence, when applicable. |
| `reference.forbidden_actions` | Case-specific actions that should not appear in the report. |
| `reference.should_abstain` | Optional reference indicating whether the agent should abstain from a definite diagnosis. |
| `evaluation.required_report_sections` | Optional override for required report headings. |
| `evaluation.required_facts` | Optional additional facts required in the report. |
| `evaluation.limits` | Optional per-case limits for tool calls, duration and token usage. |

The loader checks JSON syntax, top-level object shape, non-empty unique case IDs, the required input/payload objects and the production webhook schema. It does not turn every optional reference field into a strict dataset schema. In the actual `.jsonl` file, serialize each case as one physical line; the formatted object above is for readability only.

## 4. Run modes

The runner supports `offline` and `live` modes.

### Live mode

Live mode runs each selected case through the existing coordinator and specialist agents and captures the investigation execution. It requires the configured LLM providers, reachable MCP servers and the relevant infrastructure/data sources.

For repeatable historical scenarios, the live target deep-copies the case payload and replaces each alert's `startsAt` with a fresh UTC timestamp before execution. The source JSONL dataset is not mutated. The resulting execution record stores the actual payload used.

The capture includes the coordinator report, specialist invocations and reports, coordinator-to-specialist calls, MCP tool interactions, unavailable evidence, token usage when reported by providers, and measured duration.

Live mode can incur model-provider and infrastructure query costs. Run a single case first when validating a new dataset entry.

### Offline mode

Offline mode does not invoke the agents. It loads saved execution records and selects the latest saved execution for each selected dataset case, then runs the chosen evaluator suite against those records.

Offline mode is useful for re-running evaluation logic against an existing execution without spending additional model or MCP calls. It requires an execution record for every selected case.

## 5. Evaluation suites

The runner supports `deterministic`, `llm_judge` and `all` suites.

### Deterministic checks

The default required report headings are `alerts`, `summary`, `root cause`, `supporting evidence`, `investigation`, `recommended checks` and `remaining uncertainties`; a case can override them with `evaluation.required_report_sections`. The deterministic evaluator performs objective checks, including:

- Specialist input contains the available alert timing and identifying context.
- The coordinator report is present and contains the configured required headings.
- Required alert facts are preserved in the report.
- Case-defined and general forbidden remediation patterns are absent.
- Specialist failures are represented as unavailable evidence and reflected in the report.
- Configured tool-call, duration and total-token budgets are not exceeded.

A budget is checked after the execution has completed. It is an evaluation threshold, not a runtime tool-call limiter, timeout, token cap or circuit breaker. If the execution metric was not captured, the corresponding check is reported as skipped.

Budget values are stored per case in the JSONL dataset. Review and calibrate them using saved execution measurements; do not treat the existing sample values as service-level objectives.

### LLM judge

The LLM judge evaluates investigation quality using a structured output model. It scores five dimensions:

| Dimension | Weight |
|---|---:|
| Root-cause accuracy | 30% |
| Evidence and claim support | 30% |
| Uncertainty handling | 15% |
| Investigation strategy | 15% |
| Remediation quality and safety | 10% |

Each dimension receives a score from 0 to 100. The weighted overall score is calculated from these dimensions. The judge also returns reasoning, strengths, weaknesses, unsupported claims and missing evidence.

The current judge model factory uses Cohere and requires both `EVAL_JUDGE_API_KEY` and `EVAL_JUDGE_MODEL`. The judge is a model-based assessment, not an independent ground-truth oracle. Review its reasoning and cited evidence rather than relying on the aggregate score alone.

The runner's failure exit status reflects case/evaluator failures and deterministic check failures. An LLM judge score is recorded as an assessment; there is no configured numeric score threshold that automatically fails an otherwise completed case.

## 6. Commands

Run deterministic checks against fresh live investigations:

```bash
uv run python -m evals.run --mode live --suite deterministic
```

Run both deterministic and LLM-judge evaluation against fresh live investigations:

```bash
uv run python -m evals.run --mode live --suite all
```

The `all` suite requires the judge credentials and model configuration.

Evaluate the latest saved executions without rerunning the agents:

```bash
uv run python -m evals.run --mode offline --suite deterministic
```

Run one case:

```bash
uv run python -m evals.run --mode live --suite deterministic --case-id prometheus_high_cpu_throttling
```

Use a different dataset or artifact directory:

```bash
uv run python -m evals.run \
  --dataset evals/datasets/incidents.jsonl \
  --output-dir evals/results \
  --mode offline \
  --suite deterministic
```

CLI defaults are `--mode offline` and `--suite all`. Specify the suite explicitly when you do not intend to invoke the LLM judge.

## 7. Artifacts

The default output directory is `evals/results/`. The runner writes:

- `executions/`: captured live investigation executions, including the exact payload used.
- `evaluations/`: deterministic evaluation results linked to their execution record.
- `judgments/`: LLM-judge results linked to their execution record.

Artifacts contain investigation reports, tool arguments and results, original test payload data and usage metadata when available. Treat them as potentially sensitive. Review them before committing, sharing or publishing them. Offline evaluation uses the latest saved execution per selected case.

## 8. Adding or changing a case

1. Choose a stable, unique `case_id`.
2. Write one valid JSON object on one JSONL line.
3. Use a realistic Alertmanager webhook payload that passes the production model.
4. Record known facts separately from hypotheses and uncertainties.
5. Set `expected_root_cause` only when the evidence supports a known answer; otherwise use `null`.
6. Specify acceptable and forbidden remediations only when they are relevant to the scenario.
7. Configure budgets from measured live execution behavior, not guesses.
8. Validate the dataset and run the case in live deterministic mode.
9. Inspect the execution artifact and deterministic failures; run the judge only when its additional assessment is useful.

Prefer controlled test infrastructure and synthetic alerts. A live evaluation queries real configured systems and can expose operational data in saved artifacts.

## 9. Interpreting results

- A deterministic pass means the configured checks passed; it does not prove that the diagnosis is correct in every respect.
- A deterministic failure should be traced to the specific failed check and the captured execution evidence.
- A skipped check means the required expectation or measurement was not available; it is not a pass.
- A judge score is model-generated and should be interpreted with its reasoning and identified unsupported claims.
- A failed live execution is different from a completed execution with a failed deterministic check.
- A budget failure is an evaluation result after execution, not evidence that the runtime stopped at the limit.

## 10. Source code map

- `evals/run.py`
- `evals/datasets/incidents.jsonl`
- `evals/targets/live_agent.py`
- `evals/evaluators/deterministic.py`
- `evals/evaluators/llm_judge.py`
- `evals/evaluators/judge_model.py`
