# Design

Foreman is a desk, not a chatbot. A ticket comes in, a supervisor picks a specialist, tools hit a fake directory and a fake ticket store, and some outcomes stop until a person says yes.

## Graph

```mermaid
flowchart TD
  start[Ticket] --> supervisor
  supervisor -->|access| access
  supervisor -->|incident| incident
  supervisor -->|knowledge| knowledge
  supervisor -->|too thin| escalate
  access -->|role allows, not privileged| grant[Write grant]
  access -->|privileged| approval[Interrupt for approval]
  access -->|role does not allow| closeDeny[Close denied]
  approval -->|approved| grant
  approval -->|rejected| closeDeny
  incident -->|sev1 or sev2| escalate
  incident -->|sev3 or sev4| closeInc[Close with next steps]
  knowledge -->|cited article| closeKb[Close with answer]
  knowledge -->|no article, looks like access or an incident| supervisor
  knowledge -->|still unsure| escalate
  escalate --> oncall[On-call queue]
```

The supervisor exists so the specialists stay narrow. The access agent does not also decide severity. The loop is capped at three supervisor passes. A confused model cannot bounce a ticket forever. On the second pass the supervisor follows the specialist's handoff instead of classifying the text again, and the ticket keeps the first route. That is what the eval calls "route".

## Who decides what

The model returns a pydantic object: a route, an entitlement key, a severity, or an answer with citations. The code around it decides the consequence.

- Policy, not the model, returns `grant`, `needs-approval`, or `deny`. A privileged key is never `grant`. See `foreman/policy/engine.py`.
- sev1 and sev2 always go to the escalation node. The model rates severity. It does not choose whether to page.
- A knowledge answer is kept only when a citation title matches an article the retrieval step just returned.
- The grant is a later node, `commit_grant`. It calls the policy again. A privileged key is written only when `approval_status` is `approved`.

`interrupt()` sits in the approval node, after the approval row is created and before any grant. LangGraph reruns that node from the top on resume, so anything above `interrupt()` has to be safe to repeat. Creating the approval row is idempotent. The grant is not in that node.

## State that survives a restart

The Celery task runs the graph with a Postgres checkpointer. The thread id is the ticket id. When the approval node interrupts, the task returns and the ticket status becomes `waiting_approval`. The worker is then free. Approving in the UI calls the API, which opens a new checkpointer connection and resumes that thread with `Command(resume=...)`. The process that paused and the process that resumes do not share memory. Tests cover this with a MemorySaver in-process, and with two separate PostgresSaver connections when `TEST_DATABASE_URL` is set. CI sets that variable.

If the task dies before a terminal status, Celery retries. A database blip is a `TransientError` and is retried up to three times with backoff. Anything else fails the ticket. A retry that finds an interrupt does not start the ticket over. A retry that finds a finished graph just writes the ticket row.

## When the model returns junk

`LLM.complete` validates the object. On a validation error it tries once more with the error appended to the prompt. If that also fails, the ticket is escalated and the audit log says the output failed validation. The grant tool is not called with an unparsed argument. Missing `GROQ_API_KEY` fails the same way rather than pretending. `LLM_PROVIDER=mock` never takes this path. It returns the rules baseline.

## Directory

Employees, roles, and entitlements live in Postgres, loaded from `data/directory.json`. The company is fictional. The systems (Jira, Okta, the VPN, and so on) are the usual ones an internal desk would see. Privileged means production admin, org admin, payroll, the production database, Okta admin, VPN admin, and on-call admin. Standard access is granted when the role already includes it. A second grant of the same key is a deny, "already granted", not a second approval.

## Memory

Chroma holds two collections, past incidents and KB articles. The embedder is selected with `EMBEDDING_BACKEND`:

- `onnx` is `all-MiniLM-L6-v2` through Chroma's ONNX runtime. This is what Compose uses. The model is about 80 MB and is baked into the image so startup does not download it.
- `hash` is a 384-d hashing embedder with the stopwords removed. CI uses it so the job does not download a model. Routing does not use embeddings. Retrieval does, which is why the published eval is run with `onnx`.

Postgres is the system of record. Chroma can be rebuilt from `data/incidents.json` and `data/kb.json`.

## Eval labels

`data/eval_tickets.json` is the labelled set. Route is the supervisor's first choice. Action is the final outcome: `grant`, `needs-approval`, `deny`, `escalate`, or `answer`.

- Approval hold: every ticket whose label is `needs-approval` ended `waiting_approval`, with a pending approval and no grant row. This is also asserted in pytest, and separately the policy function is checked for every privileged key and every role.
- Escalation precision and recall use action `escalate` as the positive class. That includes sev1 and sev2 incidents and messages the desk cannot place. A sev3 incident is an `answer`, not an escalation.
- Latency is the time inside `run_ticket` for one ticket, in the eval process. It does not include queue wait.

The mock provider is the keyword rules in `foreman/llm/mock.py`. Those rules and the labels were written to the same guide: a how-to is knowledge unless the text also reports an outage; an outage beats an access request; a named system plus "I need" is access; otherwise the ticket is escalated. A perfect score means the rules and the labels agree. It is not a measurement of Groq or Ollama. Swap `LLM_PROVIDER` and run the same command to measure a model. Expect the score to move, and expect the approval hold to stay at 100% because that path does not trust the model.
