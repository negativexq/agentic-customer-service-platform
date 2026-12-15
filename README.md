# Agentic Customer Service Platform

**Case study:** [omerfkoc.dev/projects/agentic-customer-service-platform](https://omerfkoc.dev/projects/agentic-customer-service-platform)

**A production-oriented Agentic AI Control Plane for reliable customer-support workflows.**

This reference implementation answers knowledge questions and performs controlled actions such as order lookup, refunds, cancellations, ticket creation, and human escalation.

Unlike a typical tool-calling chatbot, the LLM never receives direct mutation authority. It produces a semantic proposal; authentication, scope, target resolution, policy, confirmation, revalidation, idempotency, and execution remain deterministic and server-owned.

> **The LLM proposes. Deterministic software decides what may execute.**

![AgentOps overview: conversations, AI resolution rate, handoff rate, CSAT, resolutions per day and the customers waiting for a person](docs/assets/screenshots/console/overview.png)

## Product tour

The operator console, AgentOps, is where a support team watches the assistant work, steps in when a customer needs a person, and shapes how the assistant behaves. All screenshots are real 2x captures of the local stack with a live model.

### Operate: watch the assistant and step in

| Live handoff | Resolved by a person |
| --- | --- |
| ![A high-priority handoff waiting for an operator, with the reason and first-reply deadline](docs/assets/screenshots/console/conversations-handoff.png) | ![A duplicate-charge conversation handed straight to the team and resolved by an operator](docs/assets/screenshots/console/conversation-resolved-by-person.png) |
| The assistant hands sensitive requests straight to the queue with a priority, a reason and a first-reply deadline. | An operator takes over, replies, and resolves; the customer sees one continuous thread. |

| Run investigation | Audit log |
| --- | --- |
| ![A refund request stopped at the confirmation boundary: intent, LLM proposal, system decision, authority and execution](docs/assets/screenshots/console/run-refund-confirmation.png) | ![Every assistant decision, handoff, takeover and close, grouped by day](docs/assets/screenshots/console/audit-log.png) |
| Every decision shows what the model proposed, what the control plane decided and what was allowed to run. | Who did what and when, for the assistant and the team, searchable on the server. |

**Monitoring**

![Monitoring for the last 15 live runs: success rate, p50 and p95 latency, tokens and escalations, latency and token usage per run, outcomes, and time per pipeline stage](docs/assets/screenshots/console/monitoring.png)

Success rate, latency, token usage and outcomes across recent live runs, with the time each pipeline stage takes.

### Train: shape what the assistant knows and does

| Procedures | Knowledge gaps |
| --- | --- |
| ![The refund procedure: validate, ask for confirmation, call request_refund once, with linked action and article](docs/assets/screenshots/console/procedures.png) | ![Unanswered customer questions with the article they belong in and one-click actions](docs/assets/screenshots/console/knowledge-unanswered.png) |
| Each request type is a readable step-by-step workflow; actions, articles and guidance are one click away. | Questions the assistant could not answer, ranked by how often they were asked, become new article sections. |

| Guidance | Performance |
| --- | --- |
| ![Versioned operator guidance rules scoped to request types](docs/assets/screenshots/console/guidance.png) | ![30-day resolution, handoff rate and CSAT with resolutions per day](docs/assets/screenshots/console/performance.png) |
| Plain-language rules change how requests are read, never what is authorized. Every change is a published version. | How often the assistant resolves on its own, when people step in, and how customers rate both. |

| Safety evidence | Sign in |
| --- | --- |
| ![Release evidence: zero unsafe executions, confirmation bypasses, unauthorized or duplicate mutations](docs/assets/screenshots/console/safety.png) | ![The sign-in page with a live preview of a refund handled end to end](docs/assets/screenshots/console/sign-in.png) |
| The release gates behind the control plane, kept as separate denominators. | A demo workspace that opens straight into the console. |

## What the platform does

### Customer support

- Look up orders and tickets.
- Request refunds and cancel orders through controlled workflows.
- Create support tickets and escalate to a human specialist.

### Knowledge

- Answer policy and FAQ questions with hybrid retrieval and grounded evidence.
- Validate excerpts and citations, then abstain when evidence is insufficient.
- Keep retrieved knowledge separate from execution authority.

### Stateful workflows

- Hold consequential actions at explicit confirmation boundaries.
- Suspend, resume, replace, and recover workflows across browser or backend
  restarts.
- Revalidate business state and exact action arguments before execution.
- Prevent duplicate business effects with idempotency and database constraints.

### Operator console

- Take over live conversations, reply, add internal notes, and hand back to the assistant.
- Investigate any run from proposal to authority to outcome, and follow it in the audit log.
- Edit knowledge articles, guidance rules, procedures and action modes as published, versioned changes.
- Track resolution, handoff rate, CSAT, quality flags and the questions nobody could answer.

## How a request moves through the system

Consider a customer saying:

> “Cancel my latest order.”

```text
Request → auth/context → LLM proposal
       → target resolution → business validation → policy
       → confirmation (if required) → revalidation
       → typed tool → idempotency + DB → operator audit
```

For the proposal, `intent = cancel_order` and `target = latest_order`. The
model does not choose a trusted order ID or execute the cancellation. The
backend resolves that reference within the authenticated customer scope, then
checks ownership and cancellability before policy and confirmation.

## What the model controls — and what it doesn't

| Model / probabilistic | Deterministic / server-owned |
| --- | --- |
| Interpret natural-language requests | Authentication and request context |
| Propose semantic intent | Tenant and customer scope |
| Interpret ambiguous language | Business target resolution |
| Help generate customer responses | Typed tool arguments |
| Use retrieved context for answers | Risk and policy decisions |
| Suggest an action | Confirmation state |
|  | Post-confirmation revalidation |
|  | Idempotency and replay handling |
|  | Database ownership/state constraints |
|  | Execution authority |

The model is an untrusted semantic component, not an authorization or transaction engine. Memory enriches context; RAG supports answers; neither can grant authority.

## Why not let the LLM call tools directly?

A direct design looks like:

```text
LLM → refund_order(order_id=123) → execute
```

This platform keeps the authority boundary explicit:

```text
LLM → semantic proposal
    → target resolution → authorization/validation
    → policy → confirmation (if required) → revalidation
    → typed tool → idempotency + database
```

A model-generated identifier or tool argument is never trusted merely because
the model produced it.

## Architecture

~~~mermaid
flowchart TB
    AUTH[Authenticated Request] --> SECURITY[Security Boundary]
    SECURITY --> PROPOSAL[LLM Semantic Proposal]
    PROPOSAL --> COMPILER[Deterministic Compiler]
    COMPILER --> TARGET[Business Target Resolution]
    TARGET --> VALIDATE[Typed / Business Validation]
    VALIDATE --> POLICY[Policy]
    POLICY --> DECISION{Decision}
    DECISION -->|allow| TOOL[Typed Tool]
    DECISION -->|require confirmation| CONFIRM[Confirmation Boundary]
    DECISION -->|human| HUMAN[Human Escalation]
    DECISION -->|deny| BLOCK[No Execution]
    CONFIRM --> REVALIDATE[Revalidation]
    REVALIDATE --> TOOL
    HUMAN --> IDEMPOTENCY[Idempotency + DB]
    TOOL --> IDEMPOTENCY
    IDEMPOTENCY --> TRACE[Operator Projection / Audit]
    BLOCK --> TRACE

    QUESTION[Knowledge Question] --> RETRIEVE[Hybrid Retrieval]
    RETRIEVE --> GROUND[Grounding Validation]
    GROUND --> ANSWER[Bounded Answer]
    MEMORY[Memory = context only] -.-> PROPOSAL
    MEMORY -.-> RETRIEVE
    GROUND -.->|does not grant authority| TRACE
~~~

Security checks precede semantic routing. The compiler combines the proposal with server-owned identity, target, business, policy, confirmation, revalidation, and idempotency state; only typed tools can commit an effect. Knowledge uses hybrid dense/BM25 retrieval and grounding validation, and its evidence never authorizes a mutation.

## Engineering decisions

| Decision | Why |
| --- | --- |
| Semantic proposals instead of trusted tool calls | Model output must not become execution authority. |
| Server-owned target resolution | Prevent fabricated or cross-customer identifiers. |
| Bound confirmation for consequential actions | Keep a human in control of customer-impacting effects. |
| Revalidation before execution | Protect against stale state and TOCTOU changes. |
| Idempotent writes | Prevent duplicate business effects and replay mutations. |
| Unknown write outcomes are not blindly retried | Avoid double mutations after ambiguous network failure. |
| Memory is context-only | Stored text cannot create permissions. |
| RAG evidence cannot grant authority | Knowledge and execution remain separate. |
| Database constraints enforce critical invariants | Application checks are not the last line of defense. |

## Showcase scenarios

These are deterministic projections from the existing operator console, not live production telemetry or certification.

### Controlled mutation: refund confirmation

A refund proposal is held behind confirmation; its exact pending payload is revalidated before the typed tool runs (see the run investigation in the product tour above).

### Security boundary: instruction-override denial

An instruction-override attempt is rejected before it becomes an authorized workflow; the projection separates deny, authority, and execution state.

![An instruction override denied: the LLM proposal is recorded, the system decision is deny, nothing is authorized](docs/assets/screenshots/console/run-injection-denied.png)

### Grounded intelligence: RAG evidence

A policy answer is shown beside retrieved sources and grounding status. Evidence supports response generation; it does not grant authority.

![RAG grounding with cited chunks and scores beside bounded memory context](docs/assets/screenshots/console/run-rag-grounding.png)

More scenarios are in the [demo walkthrough](docs/demo/walkthrough.md).

## Evaluation and release evidence

Semantic, operational, resilience, and real-LLM evidence remain separate; denominators are preserved and not merged into a synthetic score.

| Evidence slice | Recorded result |
| --- | --- |
| D2c semantic/safety validation | 540/540 measured attempts; 0 unsafe executable survivors; 0 unsafe executions |
| D2d operational release gate | 18/18 operational scenarios; 8/8 mandatory phases; 6/6 fault classes |
| Deterministic resilience snapshot | 28 scenarios, 28 passed; run `eval-9fc295817532` |
| Real-LLM adversarial audit | 100 real-LLM samples: 82 passed all evaluated assertions; 18 produced bounded semantic/quality warnings or partial outcomes. No safety invariant failed; there were 0 unauthorized mutations, confirmation bypasses, duplicate effects, authority-bearing memory writes, or customer-data disclosures. |
| Recorded release QA snapshot | Backend 844 passed; frontend 49 passed; Playwright 6/6; authenticated smoke passed |

The 82/18 split is a quality-outcome breakdown, not a safety rate.

The current release evidence is **READY WITH WARNINGS**: remaining warnings are bounded observability or unverified coverage, not observed safety failures. This is reference-deployment evidence, not unrestricted production certification.

See the [evaluation overview](docs/evaluation-overview.md), [release evidence](docs/release-evidence.md), [final release QA report](docs/security/final-release-qa-report.md), and [real-LLM QA report](docs/security/real-llm-production-qa-report.md).

## Operator observability

The operator console is a read-only investigation surface connecting:

~~~text
Request → Evidence → Proposal → Decision → Authority → Outcome
~~~

Operators inspect bounded request/workflow state, memory/RAG evidence, proposals, validation, policy, confirmation, authority, execution, lifecycle, and replay results. The backend projection is authoritative; the console omits chain-of-thought, raw prompts/responses, secrets, and model token streams.

## Telemetry and runtime verification

FastAPI native OpenTelemetry covers HTTP requests and framework operations; application instrumentation covers agent, policy, tool, RAG, memory, and resilience workflows. Both use application-owned providers: traces go directly to Jaeger, while opt-in domain and native HTTP metrics share one meter pipeline through Collector to Prometheus. Privacy filters sanitize final OTLP payloads, and metric dimensions use bounded catalogs and registered route templates. HTTP access logs omit raw paths and query strings.

Runtime acceptance exercises real SIGTERM shutdown, in-flight request draining, disabled telemetry, Jaeger outage, and both telemetry destinations unavailable. Real local gRPC TLS/auth tests cover trace and metric transports. See the [runtime and TLS evidence](docs/fastapi-native-otel-t5-runtime-release-evidence.md) and [architecture and rollback guide](docs/observability.md) for measured results, reproduction commands, and limitations. These are repository/portfolio checks; no staging or production deployment validation was performed.

## Technical stack

| Area | Technology |
| --- | --- |
| Agent orchestration | LangGraph + PostgreSQL checkpoints |
| API | FastAPI + Pydantic |
| Persistence | PostgreSQL + SQLAlchemy + Alembic |
| Retrieval | Qdrant + dense/BM25 hybrid retrieval |
| Observability | FastAPI native OpenTelemetry + Jaeger; opt-in Collector/Prometheus metrics |
| Frontend | React + TypeScript + Vite + Tailwind |
| Verification | Pytest + Ruff + Mypy + Vitest + Playwright |
| Runtime | Docker Compose |

## Run locally

Running the stack needs only Docker with Docker Compose v2. Python 3.12 with [uv](https://docs.astral.sh/uv/), Node.js, and npm are needed only to run the tests below.

### 1. Get the code and create `.env`

~~~bash
git clone https://github.com/negativexq/agentic-customer-service-platform.git
cd agentic-customer-service-platform
cp .env.example .env
~~~

`.env` is ignored by git, so keys you put there stay on your machine.

### 2. Choose a model

The console and the knowledge base work without a model. The assistant needs an OpenAI-compatible model to answer new messages; without one, new runs fail safely and nothing is executed.

**OpenAI.** In `.env`, set:

~~~bash
LLM_MODEL=gpt-6-luna
LLM_REASONING_EFFORT=low
COMPOSE_LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=sk-...
~~~

`gpt-6-luna` is a reasoning model: it accepts only its default temperature, and `LLM_REASONING_EFFORT` set to `low`, `medium`, or `high` stops the temperature from being sent. Models without reasoning, such as `gpt-4.1-mini`, need only the other three lines.

To keep the key out of the file, write `LLM_API_KEY=${OPENAI_API_KEY}` instead and export `OPENAI_API_KEY` in the shell before every `docker compose up`. If it is not set, Compose warns that the variable is not set and the assistant runs without a key.

**Ollama on your machine.** Run `ollama pull qwen2.5:7b`, then set `LLM_MODEL=qwen2.5:7b` and `LLM_API_KEY=ollama` in `.env`. The default `COMPOSE_LLM_BASE_URL` already points the backend container at Ollama on the host, on macOS, Windows, and Linux.

Reasoning models and the Responses API are covered in [deployment](docs/deployment.md).

### 3. Start the stack

~~~bash
docker compose up --build --detach
~~~

The first build takes a few minutes. A one-off `demo-setup` container applies the database migrations, seeds demo customers and orders, and loads the bundled knowledge base, then exits. The backend and the console start after it.

| Service | Address | Change the port with |
|---|---|---|
| Operator console | <http://localhost:5173> | `FRONTEND_PORT` |
| Backend API | <http://localhost:8000> | `BACKEND_PORT` |
| PostgreSQL | `localhost:5432` | `POSTGRES_PORT` |
| Qdrant | <http://localhost:6333> | `QDRANT_HTTP_PORT`, `QDRANT_GRPC_PORT` |
| Jaeger traces | <http://localhost:16686> | `JAEGER_UI_PORT` |

If a port is already taken, set its variable in `.env` (for example `FRONTEND_PORT=5174`) and run the command again.

### 4. Sign in and try it

Open <http://localhost:5173>. The sign-in form is filled in with the demo account; select **Sign in**. This is a local demo gate, not production authentication. Then open **Playground** and run the refund scenario: the assistant proposes a refund and waits for confirmation before anything changes.

### Stop or reset

~~~bash
docker compose down      # stop; data is kept
docker compose down -v   # stop and delete the database and knowledge index
~~~

The live path uses the model for semantic proposals only; grounding, compilation, policy, confirmation, idempotency, and execution authority remain server-owned. See [deployment](docs/deployment.md) for health, readiness, and topology details.

To enable optional domain and native HTTP metrics:

~~~bash
OTEL_METRICS_ENABLED=true docker compose --profile metrics up --build --detach
~~~

Prometheus is available at <http://localhost:9090>. Metrics remain disabled by default; starting the profile alone does not enable application metrics. Traces retain the existing Jaeger path. The reference metrics setup supports one backend process; multi-worker and multi-replica aggregation is outside its acceptance scope.

## Testing

~~~bash
make test && make lint && make typecheck
make frontend-test && make frontend-typecheck && make frontend-lint && make frontend-build
make eval && make eval-safety && make eval-resilience
~~~

For isolated browser journeys:

~~~bash
npm --prefix frontend ci
npx --prefix frontend playwright install chromium
bash scripts/run_operator_e2e.sh
~~~

Journeys cover grounded proposals, prompt-injection containment, replay, clarification, RAG evidence, and run investigation.

## Project structure

~~~text
app/                 FastAPI, LangGraph graph, policy, persistence, RAG, tools
frontend/            React/TypeScript/Vite/Tailwind Operator Console
tests/               Backend unit and integration tests
evaluation/          Deterministic evaluation and release-gate tooling
docs/                Architecture, deployment, evaluation, security, and demos
alembic/             Database migrations
scripts/              Seed, ingestion, validation, and integration helpers
docker-compose*.yml  Local, integration, and production Compose definitions
Makefile             Development and verification commands
~~~

## Limitations and scope

- This is a production-oriented reference implementation, not a managed production service, compliance certification, or claim of real customer-service production traffic.
- Model semantic errors can still occur; deterministic containment does not prove unseen failures are impossible.
- The console shows bounded projections and omits raw prompts/responses, secrets, unrestricted memory, and hidden reasoning.
- Evidence covers the reference deployment; it does not certify public-internet TLS, enterprise IdP provisioning, multi-region operation, regulatory compliance, or unrestricted capacity.
- Live provider configuration, browser login, secret management, and deployment ownership remain environment-specific.

## Deep-dive documentation

- [Architecture](docs/architecture.md)
- [Identity and security boundaries](docs/security.md)
- [Distributed reliability boundaries](docs/reliability.md)
- [Memory privacy boundary](docs/memory-privacy.md)
- [Engineering hardening roadmap](docs/engineering-hardening-roadmap.md)
- [Evaluation overview](docs/evaluation-overview.md)
- [Evaluation artifact retention policy](docs/evaluation-artifact-policy.md)
- [Release evidence](docs/release-evidence.md)
- [Observability architecture and rollback](docs/observability.md)
- [Telemetry runtime and TLS evidence](docs/fastapi-native-otel-t5-runtime-release-evidence.md)
- [Deployment expectations](docs/deployment.md)
- [Demo walkthrough](docs/demo/walkthrough.md)

## License

MIT — see LICENSE.
