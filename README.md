# Foreman

Foreman is an internal IT desk for a fictional company. Someone writes a sentence ("I need access to the finance Jira project", "VPN keeps dropping since this morning", "how do I reset my MFA") and a supervisor sends it to an access agent, an incident agent, or a knowledge agent. Privileged grants wait for a person. sev1 and sev2 incidents land on an on-call queue. The systems behind the tools are fake, and they live in Postgres.

Most agent demos are one loop and a prompt. This one is the routing, the pause, and the resume.

## Graph

```mermaid
flowchart TD
  start[Ticket] --> supervisor
  supervisor -->|access| access
  supervisor -->|incident| incident
  supervisor -->|knowledge| knowledge
  supervisor -->|too thin| escalate
  access -->|standard| grant[Write grant]
  access -->|privileged| approval[Wait for a person]
  access -->|not in role| deny[Deny]
  approval -->|approved| grant
  approval -->|rejected| deny
  incident -->|sev1 or sev2| escalate
  incident -->|sev3 or sev4| steps[Next steps]
  knowledge -->|article cited| answer[Answer]
  knowledge -->|unsure, and it looks like another desk| supervisor
  knowledge -->|still unsure| escalate
```

## How a ticket moves

1. `POST /tickets` writes a row and returns `202` with status `queued`. The request does not run the graph.
2. Celery picks it up. The graph's thread id is the ticket id, and checkpoints go to Postgres.
3. The supervisor returns a route. The specialist calls a tool: the directory, the entitlement policy, or Chroma.
4. A privileged grant creates an approval row and the graph interrupts. The worker is released. The UI shows the ticket under Approvals.
5. Approve or reject resumes that same thread in whatever process handles the API call. The grant is written only after an approval. A restart in between does not lose the place.
6. sev1 and sev2 open an escalation row. A how-to with a matching article is answered with the article title as the citation. If nothing matches, the supervisor gets another pass, then the ticket is escalated.

`docs/DESIGN.md` has the state, the policy table, and what happens when the model returns junk.

## Decisions

The supervisor is there so each specialist does one job. The access agent does not also invent a severity. The loop stops after three passes.

The approval gate is a node in the graph, after the policy check and before the grant. The model is only allowed to name an entitlement key. `decide()` in `foreman/policy/engine.py` returns `grant`, `needs-approval`, or `deny`, and a privileged key is never `grant`. `commit_grant` checks the policy again and refuses to write a privileged row unless the resume value was `approved`. The interrupt reruns its node from the top, so the grant is not a line above `interrupt()`.

Checkpoints are in Postgres, so the API process that resumes a ticket does not need to be the worker that paused it. Celery retries a database blip up to three times. A bad model payload is validated with pydantic, retried once with the error fed back, and then the ticket is escalated. It is not granted on a guess.

`LLM_PROVIDER=mock` is a keyword router with the same structured objects as Groq and Ollama. Tests and the numbers below use it. Compose does too, unless you change the env. Embeddings are Chroma's ONNX `all-MiniLM-L6-v2` in Compose, and a hashing embedder in CI so the job does not download a model. Routing does not use the vectors. Retrieval does.

## Run

```bash
docker compose up --build
```

The UI is http://localhost:8501 and the API is http://localhost:8000/docs. The first build downloads the embedding model into the image. Postgres, Redis, the API, a one-shot seed, the worker, and the UI come up after that. Memory limits in the compose file add up to about 4 GB, under an 8 GB machine.

Copy `.env.example` if you want to point the host processes at something else. `LLM_PROVIDER` is `mock`, `groq`, or `ollama`. Groq needs `GROQ_API_KEY`. Ollama needs a daemon at `OLLAMA_BASE_URL` and a pulled model. Neither is started by Compose.

```bash
pip install -e ".[dev]"
ruff check .
ruff format --check .
pytest
```

`pytest` skips the cross-process Postgres resume test unless `TEST_DATABASE_URL` is a Postgres URL. CI sets it. The other tests use SQLite and the hash embedder.

## Measured

Mock provider, ONNX embeddings, Postgres. 63 labelled tickets in `data/eval_tickets.json`. No misses.

| | |
| --- | --- |
| Routing | 100% (63/63) |
| Action | 100% (63/63) |
| Privileged grants held for approval | 100% (8/8), and 0 privileged rows written without an approval |
| Escalation precision | 100% (19/19) |
| Escalation recall | 100% (19/19) |
| Latency per ticket | mean 59 ms, p50 37 ms, p95 116 ms |

Severity, where the label had one, was also 19/19. The raw output is `docs/eval_results.json` (mean 58.76 ms, p50 36.71 ms, p95 115.5 ms).

```bash
docker compose up -d postgres
docker compose exec postgres createdb -U foreman foreman_eval
DATABASE_URL=postgresql+psycopg://foreman:foreman@127.0.0.1:5432/foreman_eval \
  LLM_PROVIDER=mock EMBEDDING_BACKEND=onnx \
  python -m foreman.eval.run_eval
```

`createdb` is only needed once. A second run deletes the previous `eval-*` tickets first.

This is the rules baseline against labels written to the same guide as `foreman/llm/mock.py`: a how-to is knowledge unless the text also reports an outage, an outage beats an access request, and a named system plus a request is access. A perfect score means those rules and the labels agree. It is not a Groq or Ollama number. I did not run either. There was no Groq key here, and no Ollama daemon. The approval hold is not the model's job. Pytest checks that every privileged key, for every role, comes back as `needs-approval` or `deny`, and that a paused grant is still unwritten until resume.

## Screenshots

From the Compose UI, headless Chromium.

![Inbox with the seeded tickets](docs/images/inbox.png)

Inbox after the seed job. One grant, one privileged request waiting, one deny.

![Agent trace for a VPN incident](docs/images/trace.png)

Trace for the VPN drop: supervisor, severity, similar incidents, escalation.

![Approvals queue](docs/images/approvals.png)

Approvals, with AWS production admin waiting on a person.

![On-call escalations](docs/images/escalations.png)

Escalations for the sev2 drop and the sev1 outage.

`python scripts/capture_ui.py http://localhost:8501` retakes them. It needs Playwright and Pillow, which are not part of the app install.

## Limits

The directory, the tickets, and the on-call queue are fixtures. Nothing here talks to a real IdP or a real pager.

The UI has no login. The name you type on Approvals is stored as `decided_by`.

Schema changes are `create_all`. There is no migration history.

One worker process. The embedding model is loaded per process, and a second one is not worth the RAM for a demo.

The mock router will miss phrasing the keyword list does not know. That will show up as a miss in the eval, which is what you want if you change the rules. A real model on the same file is the next measurement, and the hold rate should stay at 100% if the policy node is still in front of the grant.
