# Contributing

## 1. Development principles

Contributions should preserve the system's core boundaries:

- Investigations are read-only; agents must not execute infrastructure remediation.
- Conclusions must be supported by retrieved evidence. Missing evidence and specialist failures must remain explicit.
- Alert identity, severity and persisted timing context must not be silently discarded.
- Tool integrations must expose only the intended permitted tools.
- Investigation completion and notification creation must retain their transactional consistency.
- Documentation must distinguish implemented behavior from limitations and deferred work.

Keep changes focused. Avoid unrelated refactors and generated-file churn.

## 2. Development environment

Requirements:

- Python 3.12 or later.
- `uv`.
- PostgreSQL.
- The external dependencies required by the code path being changed (LLM providers, Grafana MCP, Kubernetes MCP or Telegram).

Clone and install:

```bash
git clone https://github.com/Aschay/devops-troubleshooting-agent.git
cd devops-troubleshooting-agent
uv sync --dev
cp .env.example .env
```

Edit `.env` with valid credentials and endpoints. See [Configuration](docs/configuration.md). Do not commit the populated environment file or real secrets.

Apply application migrations to the intended development database:

```bash
uv run alembic upgrade head
```

LangGraph checkpoint tables are initialized separately by the application checkpointer during startup.

## 3. Database test isolation

Database-backed tests are required to use `dev_test_db`. The shared test fixtures in `tests/conftest.py` derive the test database URL by replacing the database name in `POSTGRES_DATABASE_URL` with `dev_test_db`, and verify the active database name before yielding a test connection.

Before running database-backed tests:

1. Create the `dev_test_db` database if it does not exist.
2. Ensure the configured database user can connect to it and create/use the required schema objects.
3. Apply the current Alembic migrations to `dev_test_db` by temporarily setting `POSTGRES_DATABASE_URL` to a URL that targets that database.
4. Confirm test execution is isolated from the application database.

Example for Git Bash (replace credentials and host):

```bash
POSTGRES_DATABASE_URL='postgresql+psycopg://user:password@localhost:5432/dev_test_db' uv run alembic upgrade head
```

The test fixtures enforce the database name as a second line of defense. Do not weaken or bypass that assertion to make a test pass.

## 4. Tests and code quality

Run the full test suite:

```bash
uv run pytest
```

Run a relevant test file or test directory while iterating:

```bash
uv run pytest tests/unit
uv run pytest tests/integration
uv run pytest tests/agent
uv run pytest tests/evaluation
uv run pytest tests/e2e
```

Not every test is isolated from external services. Confirm the requirements of the selected test before running it. Prefer focused tests while developing, then run the broadest relevant suite that the environment supports.

Run lint and formatting checks:

```bash
uv run ruff check .
uv run ruff format --check .
```

If formatting is required, run `uv run ruff format <paths>` only on the files being changed and review the resulting diff.

## 5. Database changes

For a schema change:

1. Update the SQLAlchemy model(s).
2. Generate a migration:

   ```bash
   uv run alembic revision --autogenerate -m "describe the schema change"
   ```

3. Inspect the generated migration manually. Autogeneration does not replace schema review.
4. Verify the revision's `down_revision`, indexes, constraints, defaults, data backfills and downgrade behavior.
5. Apply the migration to an isolated development/test database.
6. Add or update tests for persistence behavior and lifecycle transitions.

Do not edit historical migrations casually. Do not assume LangGraph checkpoint tables belong in the application's Alembic metadata; they are initialized by the LangGraph checkpointer.

## 6. Extending an investigation specialist or tool integration

When adding or changing a specialist or MCP capability:

1. Define the specialist's responsibility and the evidence it is expected to collect.
2. Keep tool access read-only and narrow.
3. Update the relevant MCP allowlist when a new tool is intentionally required.
4. Preserve the failure contract: initialization or execution failure must be represented as unavailable evidence, not as a negative finding.
5. Ensure alert fingerprints and persisted `starts_at` context reach the specialist when required.
6. Avoid duplicate or unnecessary tool calls and avoid guessing metric names, labels, resource identities or datasource UIDs.
7. Add focused tests for tool selection, result handling and failure handling.
8. Add or update evaluation cases when the behavior should be tested end-to-end.
9. Update architecture, security or configuration documentation if the change affects those boundaries.

Do not bypass the allowlists by passing every discovered MCP tool to an agent.

## 7. Security-related changes

Changes to webhook validation, tool-result scanning, output sanitization or secret handling should include tests for both enabled and disabled scanning behavior where applicable.

Preserve fail-closed behavior for scanner failures in the tool-result path. Do not claim that untrusted-data prompt wording is a PromptInjection scanner. Changes to scanner coverage should document:

- Which inputs are scanned.
- Which scanner and detection policy are applied.
- Whether content is redacted, withheld or rejected.
- What happens when scanning fails.
- Expected false-positive and latency effects.

Never add credentials, tokens, private keys or real sensitive infrastructure output to tests or evaluation datasets.

## 8. Evaluation changes

Evaluation cases live in `evals/datasets/incidents.jsonl`. Keep the file valid JSONL: one JSON object per non-empty line, with unique `case_id` values and an Alertmanager payload accepted by the production webhook model.

Separate confirmed reference facts from expected causes and uncertainties. Do not force a single root cause when the evidence is intentionally incomplete. Add case-specific forbidden actions only when they are grounded in the scenario.

Budget thresholds are evaluated after an execution. They do not stop an investigation at runtime. Set thresholds from observed executions and keep them narrow enough to catch regressions without making ordinary variance produce noisy failures.

Live evaluation invokes configured models and MCP-backed tools and can incur costs or query real infrastructure. Use synthetic test targets and inspect saved artifacts before sharing them.

See [Evaluation](docs/evaluation.md).

## 9. Dependency changes

Treat dependency updates conservatively:

1. Inspect the current `pyproject.toml` and `uv.lock` before changing dependencies.
2. Add only the dependency needed for the change and use a compatible version constraint.
3. Review the lockfile diff after resolution.
4. Reject unrelated upgrades, downgrades or removals unless they are explicitly required and separately justified.
5. Run the relevant tests and lint checks against the resolved environment.

Do not commit unrelated lockfile churn.

## 10. Documentation changes

Update documentation in the same change when implementation behavior changes. Keep each document's purpose distinct:

- README: project overview and quick start.
- Architecture: components, runtime workflows and system constraints.
- Alertmanager integration: request contract and alert lifecycle.
- Operations runbook: actionable procedures and troubleshooting.
- Security model: controls, trust boundaries and limitations.
- Evaluation: dataset, execution and scoring workflow.
- Configuration: authoritative settings reference.
- ADRs: significant decisions and their consequences.

Prefer links to the authoritative document over copying the same explanation into multiple files.

## 11. Pull request readiness

Before submitting a change:

- Confirm the diff contains only intended files.
- Run focused tests and the broad relevant test suite where feasible.
- Run Ruff checks.
- Review migrations and lockfile changes if applicable.
- Update affected documentation and examples.
- State what was implemented, what was tested and any remaining limitations.
