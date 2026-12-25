# Aethos PS — Platform Review

| | |
|---|---|
| Date | 2026-12-18 |
| Commit reviewed | `33c6f7e` on `main` (pulled 2026-12-18) |
| Companion document | [`AETHOS_PS_IMPLEMENTATION_PLAN_2026-12-18.md`](AETHOS_PS_IMPLEMENTATION_PLAN_2026-12-18.md) |
| Builds on | `docs/qa/launch-readiness-review-2026-09-09.md`, `docs/team/LAUNCH_GAP_IMPLEMENTATION_PLAN.md`, `docs/architecture/nous-hermes-agentic-assessment.md` |

## 1. Summary

The accounting core is sound and the guides are mostly honest about what is missing, but the platform is **not yet safe to run as a multi-tenant agentic ERP on Hermes**, and the scenario demo guide v2 cannot be presented as written.

The five things that matter most:

1. **Hermes is on by default and is not isolated per tenant.** One Hermes process and one profile serve every tenant, conversation storage is switched on (`store: true`), the user's message and tool results reach the model unmasked, and the tool broker is reachable from the internet behind one shared token. The guide says the default runtime is the built-in one; the code says Hermes.
2. **The database is not the security boundary the docs describe.** The `tenant_isolation` policy on every table depends on a session variable nothing sets. All writes run under the service-role key, so a single missing tenant filter in Python is a cross-tenant write. Reads through Supabase directly are tenant-scoped but not role-scoped, so every "admin only" read in the API can be bypassed by any member, including timesheet-only employees on about 23 tables.
3. **Several controls the user guide promises are not enforced.** A single AP user can take a payment batch of any size from draft to settled alone. Read-only roles (viewer, auditor) can upload and hard-delete source documents, escalate Inbox tasks, and open the Stripe portal to cancel the subscription. Any `manager`-level persona can post manual journals below the threshold.
4. **Posted financial records are only partly immutable.** Posted journal headers are protected against update; journal lines, journal deletes, invoices, bills and payments are not. Period lock is enforced in two services out of roughly nine and not at all in the database.
5. **There is no platform-administrator role, no long-term agent memory, and no error tracking or alerting.** These are the three biggest missing capabilities for the stated ambition.

Nothing here was found by running the system. This is a static review of code, migrations and documents; the live database was not inspected (see §2).

## 2. Scope, method and limits

**Reviewed**

- Backend: `backend/app` (41 routers, services, agents, workers, core auth/RBAC), 118 migrations in `backend/supabase/migrations`, `seed.sql`, demo seed scripts.
- Frontend: `frontend/src/app` and `frontend/projects/timesheet`, nginx config.
- Hermes integration: `integrations/hermes/**`, `scripts/deploy/install-aethos-hermes-profile.sh`, compose files, deploy workflows.
- The five guides published in-app:

| Guide | Source file |
|---|---|
| Aethos PS platform user guide | `docs/user-guide/platform-user-guide.md` |
| Scenario-based demo guide v2 | `docs/DEMO_GUIDE_v2.md` |
| Nous on Hermes — runtime and learning operations | `docs/infra/HERMES_RUNTIME_OPERATIONS.md` |
| Aethos demo guide | `docs/DEMO_GUIDE.md` |
| Aethos Nous prompt library | `docs/copilot/prompt-library.md` |

**Method.** Seven parallel read-only audits (roles, platform-guide functionality, demo guide v2, Hermes runtime, prompt library, database, application security and observability). The headline findings of each were then re-checked directly against the cited code; those are marked **Confirmed** below. Findings marked **Reported** come from an audit with file-and-line evidence but were not independently re-read. Findings marked **To confirm** depend on something outside the repository.

**Limits**

- **The live database was not inspected.** The Hostinger connector was not authorised in this session, so the schema review is of the migration files only. Three findings depend on live state: the RPCs the backend calls that no migration defines (DB-02), default Supabase grants to `anon`/`authenticated` (DB-03, DB-04), and any out-of-band objects.
- Nothing was executed: no app, no tests, no model calls. Behaviour that depends on a model's tool choice is inferred.
- Upstream Hermes behaviour (built-in toolsets, native memory defaults) is not in this repository and is marked **To confirm**.
- GitHub issue state was not read, so "still open" refers to the code, not the tracker.

## 3. Scorecard

| Area | Assessment | Main reason |
|---|---|---|
| Accounting core (journals, balance, single posting path) | Good | One chokepoint (`post_journal`), balance and completeness triggers, atomic RPC |
| API authorization (roles) | Partial | Tenant gate is solid; privilege catalogue is mostly unenforced; four read-only-role mutations |
| Database isolation and integrity | Weak | RLS is read-side defence only; partial immutability; no DB period lock |
| Nous / Hermes architecture | Partial | Clean runtime seam and HITL-only writes; isolation, memory and masking gaps |
| Prompt-level security | Partial | Writes always go to Inbox; no injection fencing, no PII masking on Hermes, no cost limits |
| UI security | Partial | No XSS sinks in chat; no CSP or security headers; token in `localStorage`; guide HTML public |
| Functional conformance to user guide | Good with exceptions | Three workflows broken (Pay Bills, Run Billing, milestone invoicing) |
| Demo guide v2 conformance | Poor | Seed data contradicts the guide's figures; about a third of scenarios broken or unsupported |
| Observability | Weak | No error tracking, metrics, alert delivery or worker logging pipeline |
| Platform administration | Absent | No role, API or UI |

## 4. Guide-versus-code conformance

### 4.1 Platform user guide

Mostly accurate, and it hedges many known gaps. The mismatches:

| ID | Guide says | Code does | Status | Fix in |
|---|---|---|---|---|
| UG-01 | Pay Bills carries a batch `draft → approved → sent_to_bank → settled` (§6) | "Mark as sent" returns 409 until bank details are confirmed; no UI calls the confirm endpoint, so the wizard cannot get past that step (`bill_payments_service.py:219-225`, `pay-bills.component.ts:587-600`) | Reported | Code |
| UG-02 | Extraction is AI-driven for engagement letters, vendor invoices, receipts, dividend notices, COSEC (§8) | Document type is chosen from filename keywords; two filenames return canned demo payloads without reading the file; COSEC output is built from the filename; dividend notices become bill drafts (`workers/document_extraction.py:100-120, 396-524`) | Reported | Code |
| UG-03 | Missing tax setup blocks invoice draft or posting (§5) | Tax is optional and silently zero (`invoices_service.py:176-185`, `invoice_drafter_agent.py:703`) | Reported | Code or guide |
| UG-04 | Approval and send are separate explicit steps (§5) | The API lets a `draft` invoice be sent, skipping approval and the AR journal (`invoices_service.py:744`) | **Confirmed** | Code |
| UG-05 | Money-out needs Admin or higher, Owner at 50,000+; direct actions keep requester/approver and amount controls | Direct payment-batch approval has no maker-checker, amount or role check beyond one privilege (`bill_payments_service.py:190-207`) | **Confirmed** | Code |
| UG-06 | Viewer and auditor have no create/edit/delete | They can upload, extract and hard-delete documents (`documents.py:169, 324, 410`), escalate Inbox tasks (`inbox.py:141`), and open the Stripe portal or start a trial (`billing.py:49, 223`) | **Confirmed** | Code |
| UG-07 | Accounting actions are Admin or higher | Manual journals post directly for any `manager` projection below the threshold (`accounting.py:1155-1181`) | **Confirmed** | Code |
| UG-08 | Users cannot change their own role | Only the legacy role is compared; a tenant admin can add catalogue roles such as `finance_controller` to themselves (`tenant_users_service.py:201-205`) | **Confirmed** | Code |
| UG-09 | Whichever runtime answers, the same rules apply | Hermes broker checks per-tool privileges strictly; the built-in runtime allows on privilege or legacy role and skips domain privileges (`graph.py:946-952`, `atlas_broker.py:112-143`) | Reported | Code |
| UG-10 | Admins control autonomy | `set-level` and the kill switches need only `manager` (`agents.py:615-690`) | Reported | Code |
| UG-11 | No same-bill open-batch check; no bank-detail control | Both now exist (`bill_payments_service.py:73-93`) | Reported | Guide |
| UG-12 | (not documented) | Seven close-proposal actions, recurring journal templates, close checklist, ten scheduled jobs, retainer ledger, revenue-recognition schedules, vendor-onboarding approval | Reported | Guide |

### 4.2 Scenario-based demo guide v2

**Cannot be presented as written.** Of 31 scenario blocks: 4 work, 18 partially work, 5 are broken, 4 are unsupported.

| ID | Problem | Status | Fix in |
|---|---|---|---|
| DG-01 | The seed command in the guide fails (`--reset` needs `--require-tenant-name`) and creates no login user (`seed_demo_v2.py:556-558`) | Reported | Guide |
| DG-02 | Seeded figures contradict the guide almost everywhere: Nexus fees (£48,000/£9,000 vs £42,000/£8,500), project names, Alice's rates and hours, expenses, Brightwater retainer and invoice number, milestone totals, bill number and due date, Alderton engagement count (3 vs 7), locked period (May vs June) | Reported | Seed or guide |
| DG-03 | "Run Billing" toasts "Invoice drafted — view in Invoices" but calls a non-persisting endpoint, so nothing is created (`pay-bills.component.ts:663-672`, `invoices.py:103-108`) | **Confirmed** | Code |
| DG-04 | Seeded time entries have no status, default to `draft`, and the drafter bills only `approved`; they can never be invoiced | Reported | Seed |
| DG-05 | Mixed billing adds the whole fixed fee on every run, with no milestone split or already-billed guard (`invoice_drafter_agent.py:233-252`) | Reported | Code |
| DG-06 | Milestone engagements draft empty invoices: the drafter reads `billing["milestones"]`, a column that does not exist; no "mark milestone complete" flow | Reported | Code |
| DG-07 | The "log time yesterday" prompt always fails; the parser needs "on … project" and "today" or an explicit date, and does not fall through to the model (`atlas_deterministic_responses.py:1338-1365`) | Reported | Code |
| DG-08 | First vendor-invoice upload is flagged as a duplicate because the seed pre-creates the same vendor invoice number | Reported | Seed |
| DG-09 | Seeded Inbox tasks no-op or return 422 on approval (unknown kinds; a payload with no `tool_name`) | Reported | Seed |
| DG-10 | Prompted actions with no tool on any runtime: update headcount, update milestone amount, per-event COSEC billing, comparable-matter quote, approve a billing run from a chat card | Reported | Guide (mark as talk-track) or new tools |
| DG-11 | Chart of accounts and journals in the guide are fictional (accounts 1101, "Dividend Income — Foreign"); the guide says journals are created by database triggers, which contradicts ADR 0001 | Reported | Guide |
| DG-12 | Navigation drift: top nav not left rail, 19 report tabs not 12, labels renamed, filters described that do not exist | Reported | Guide |

v3 (`docs/DEMO_GUIDE_v3_END_TO_END.md`) already corrects much of this but is not one of the five published guides, and is itself stale in three places. Recommendation: retire v2's step lists in favour of v3 after fixing DG-03 to DG-07.

### 4.3 Nous on Hermes — runtime and learning operations

Stale in both directions: it understates controls that have landed and misses live risks.

| ID | Guide says | Code does | Status |
|---|---|---|---|
| HG-01 | Default runtime is `aethos_basic` | Default is `hermes_agent` in `config.py:122` and `docker-compose.hostinger.yml:65` | **Confirmed** |
| HG-02 | No per-user read authorization on broker tools | Broker now enforces per-tool privileges, a member write floor, kill switch and circuit checks (`atlas_broker.py:112-165`) | Reported |
| HG-03 | Hermes tool calls are absent from the tool ledger | They are ledgered, but not linked to the chat turn's run | Reported |
| HG-04 | A `nous_hermes_runtime` run row means Hermes answered | The row is written before streaming and marked succeeded on fallback; `chat_messages.model` also says Hermes on fallback (`chat.py:331-399`) | Reported |
| HG-05 | Keep the broker on loopback / internal network only | nginx proxies all of `/api/`, including `/api/v1/atlas-tools/execute` (`frontend/nginx.conf:27`) | **Confirmed** |
| HG-06 | Profile uses an OpenRouter key; do not reuse personal profile credentials | Profile is `provider: openai-codex`, model `openai/gpt-5.5`; the installer sources `~/.hermes/.env` after the profile env, so host-level values win | Reported |
| HG-07 | 28 tools, 7 skills | 29 tools, 8 skills | **Confirmed** (29 in `config.yaml`) |
| HG-08 | Output filter does a full-answer scan | After the first 160 characters each delta is scanned alone; a pattern split across deltas passes | Reported |
| HG-09 | (omitted) | The built-in runtime sends only the system prompt and the current message; it has no conversation memory (`graph.py:663-666`) | **Confirmed** |

### 4.4 Aethos demo guide (v1)

Self-declared archived, but still published in-app. Wrong today: every route lacks the `/app/` prefix; "Billing Runs → Confirm" does not exist; Pay Bills steps are different; "triggered by the database" is false; "six management reports" is 19; sample PDFs named in it do not exist; FX source is wrong. **Recommendation: remove it from the guide catalogue** (`frontend/scripts/generate-guides.mjs:65`).

### 4.5 Nous prompt library

Roughly a third of the prompts work on both runtimes; most of the rest work only on Hermes; a handful are broken or unsupported.

| ID | Prompt (library line) | What happens | Status |
|---|---|---|---|
| PL-01 | "Prepare a GBP 1,000 month-end payroll accrual journal" (100) | Creates an Inbox journal labelled "Alderton Trust dividend income", DR 1100 / CR 4000 — right amount, wrong everything else (`atlas_deterministic_responses.py:982-992`) | Reported |
| PL-02 | Dispatch approved plan items (41) | Creates a new action plan instead | Reported |
| PL-03 | "Log time for Sarah Patel" (55) and the UI "Log time" chip | Always fails to parse; the tool has no employee argument | Reported |
| PL-04 | Read prompts as viewer/auditor (80, 94, 109, 214 and others) | Refused as writes, because intent matching uses substrings ("pay" in "payment", "lock" in "blockers") | Reported |
| PL-05 | About 35 read prompts | Hermes-only; the built-in runtime (and any fallback) has no tool and answers generically | Reported |
| PL-06 | Configure schedule (37), revenue tie-out (58), GBP settlement (60), 30-day cash view (132), vendor onboarding (121), policy what-if (112), Series A milestone (216) | No tool on either runtime | Reported |
| PL-07 | The "Router scope" note (23-28) | Stale: those intents now hand off to the runtime | Reported |
| PL-08 | Whole library | No prompt is run through the agent in CI; the eval gate scores canned fixture answers with 8 generic cases | Reported |

## 5. Findings

Severity: **Critical** = exploitable cross-tenant or financial-integrity failure; **High** = control failure or likely incident; **Medium**; **Low**.

### 5.1 Security when using the platform through the UI and API

| ID | Sev | Finding | Evidence | Status |
|---|---|---|---|---|
| SEC-01 | High | Plaintext test-account credentials and JWTs are committed. The Supabase project is the one production uses. | `docs/qa/screenshots/real-data-r-real-1/tenant-a.json`, `tenant-b.json` (tracked; keys `email`, `password`, `jwt`, `mint_jwt_hs256`) | **Confirmed** |
| SEC-02 | High | Stripe settlement is under-validated: no `payment_status == "paid"` check, no amount-versus-balance check, no check that the event's Connect account belongs to the tenant. A crafted or delayed session can mark an invoice paid. | `stripe_checkout_payments.py:60-135`, `webhooks.py:373-383` | **Confirmed** (no such checks present) |
| SEC-03 | High | JWT verification accepts HS256 against the Supabase JWT secret alongside ES256, with audience and issuer unchecked. Anyone holding that secret can mint a token for any user. The secret defaults to empty with no production guard. | `core/auth.py:93-117`, `core/config.py:34` | **Confirmed** |
| SEC-04 | High | Approved collections email is an open relay: recipient, subject and HTML body come from an editable payload and go straight to Resend from the platform domain. | `inbox_service.py:1174-1198` | **Confirmed** |
| SEC-05 | High | Hermes tool broker is internet-reachable behind one static bearer, with no rate limit, running as service role. | `frontend/nginx.conf:27`, `router.py:96` | **Confirmed** |
| SEC-06 | Medium | Rate limiting covers signup and public invoices only, and defaults to in-memory with two API workers. Chat, uploads, the broker and the password-change endpoint are unlimited. | `main.py:136-153`, `docker-compose.hostinger.yml:86` | **Confirmed** |
| SEC-07 | Medium | No CSP or security headers on either SPA; the access token is mirrored to `localStorage`; the app can be framed. | `frontend/nginx.conf` (only `Cache-Control`), `auth.service.ts:67,124` | **Confirmed** (headers) |
| SEC-08 | Medium | Guide HTML, including the Hermes operations guide, is served without authentication. | `frontend/public/guide-content/` | **Confirmed** |
| SEC-09 | Medium | Signup and invites create users with `email_confirm: True`; no email ownership check, no CAPTCHA; invites return a temporary password to the inviting admin; no password reset flow. | `auth.py:329-335`, `tenant_users_service.py:89-174` | Reported |
| SEC-10 | Medium | Uploads trust the client-declared content type, read the whole body before the size check, and are not scanned; nginx has no `client_max_body_size`, so files over 1 MB are probably rejected. | `documents.py:188-205` | Reported |
| SEC-11 | Medium | Stripe Connect OAuth `state` is the tenant ID; an owner can be tricked into linking an attacker's Stripe account. No uniqueness on the Connect account. | `stripe_connect.py:77-87` | Reported |
| SEC-12 | Medium | Unknown-`kid` tokens trigger a synchronous JWKS fetch inside an async dependency; a stream of bogus tokens can stall the API. | `core/auth.py:59-111` | Reported |
| SEC-13 | Medium | Dev and prod share one Supabase project, with keys baked in at build time. | `environment.ts`, `environment.prod.ts` | **Confirmed** |
| SEC-14 | Medium | CI security gates are advisory (`|| echo`, `|| true`); no SAST or image scanning. | `.github/workflows/ci.yml:49,66` | Reported |
| SEC-15 | Medium | The production secret blob is interpolated into a shell command in the deploy workflow. | `deploy-hostinger.yml:57-58,101` | Reported |
| SEC-16 | Low-Med | CSV exports write vendor-supplied values raw (formula injection). | `bill_payments_service.py:451-462` | Reported |
| SEC-17 | Low | Public invoice endpoint returns the internal ID, serves drafts, and tokens never expire. `/health/ready` is public and returns DB error text. 36 endpoints return raw exception text. | `invoices.py:213-239`, `main.py:176-197` | Reported |
| SEC-18 | Low | The HTTP interceptor attaches the bearer and tenant header to every request regardless of host. | `auth.interceptor.ts:74-83` | Reported |

No object-level authorization hole (IDOR) was found in a scan of ID-filtered queries. The residual risk is structural: 37 of 41 routers use the service-role client, so each Python tenant filter is the only barrier (see DB-01).

### 5.2 Security roles

Authorization today is a legacy eight-level hierarchy (`require_role`) on about 90% of mutating endpoints. The 22-role catalogue and its ~75 privilege codes exist in the database, but only 18 codes are enforced.

| ID | Sev | Finding | Status |
|---|---|---|---|
| RBAC-01 | High | Payment-batch approval: no maker-checker, no amount threshold. See UG-05. | **Confirmed** |
| RBAC-02 | High | Read-only roles can upload, extract and hard-delete documents. See UG-06. | **Confirmed** |
| RBAC-03 | High | Any member can open the Stripe Customer Portal or start a trial. | **Confirmed** |
| RBAC-04 | High | Manual journals post for any `manager` projection. See UG-07. | **Confirmed** |
| RBAC-05 | Medium | Specialist roles that project to legacy `admin` (AI Operations Admin, GL Accountant) get full admin finance powers: approve money-out, lock periods, change approval policy. | Reported |
| RBAC-06 | Medium | Inbox escalate is open to read-only roles and can assign to a deactivated owner. | **Confirmed** (no role gate) |
| RBAC-07 | Medium | Inbox maker-checker covers manual journals only; a manager can approve their own Nous-drafted invoice, reminder or bill. | Reported |
| RBAC-08 | Medium | Self-assignment of catalogue roles. See UG-08. | **Confirmed** |
| RBAC-09 | Medium | Autonomy and kill-switch controls are manager-gated, not admin. | Reported |
| RBAC-10 | Medium | The two Nous runtimes authorize differently. See UG-09. | Reported |
| RBAC-11 | Low | Catalogue, Python and TypeScript drift: UI ranks approver equal to member; catalogue grants privileges the API then denies; 9 personas in code versus 22 catalogue roles. | Reported |
| RBAC-12 | — | **No platform-administrator role exists.** See §6. | **Confirmed** |

The enforced role-by-capability matrix is in Appendix A.

### 5.3 Database schema

82 tables, all with RLS enabled, none with `FORCE ROW LEVEL SECURITY`. Money types are correct throughout (`NUMERIC(15,2)`; no float columns). The role enum matches Python.

| ID | Sev | Finding | Status |
|---|---|---|---|
| DB-01 | High | `tenant_isolation` is a dead policy: nothing sets `app.current_tenant_id`. No table has a working write policy for `authenticated`; all writes use the service role. The database enforces no tenant or role boundary on writes. | Reported (78 service-role vs 42 user-RLS dependency sites) |
| DB-02 | High | The backend calls RPCs no migration defines: `set_config` (four sites in `agents_service.py`) and `get_tenant_for_email` (`tenant_repo.py:75`). It also reads tables `expenses` and `collection_activities` that no migration creates. Either these fail at runtime or production has out-of-band objects. | **To confirm** on live DB |
| DB-03 | High | View `tenant_user_effective_privileges` is not `security_invoker`, so it bypasses RLS and exposes every tenant's user-to-privilege map to any API key holder under default Supabase grants. | **Confirmed** (definition); exposure to confirm |
| DB-04 | High | `append_financial_event` is `SECURITY DEFINER`, takes a tenant ID with no membership check, and is revoked only from `PUBLIC`. Under default grants any key holder could forge audit events for any tenant. The hash chain also has no lock, so concurrent appends fork it. | Reported; exposure to confirm |
| DB-05 | High | Posted-journal immutability is partial: no delete guard on `journal_entries`, lines cascade-delete, no update/delete guard on `journal_lines`. A balanced edit of a posted entry passes. | **Confirmed** (only one `prevent_posted_journal_edit` trigger exists) |
| DB-06 | High | No immutability on invoices, bills, payments or payment batches; their lines cascade. | Reported |
| DB-07 | High | Period lock is not enforced in the database, and in the API only for time entries and manual journals. | **Confirmed** (`assert_period_open` has two callers) |
| DB-08 | Medium | `post_journal_entry`: global (not per-tenant) idempotency index; no check that accounts belong to the entry's tenant; no positive-amount check; no unique `(tenant_id, entry_number)`; no `search_path`. | Reported |
| DB-09 | Medium | No composite tenant foreign keys: a child row in tenant A can reference a parent in tenant B. | Reported |
| DB-10 | Medium | The employee firewall misses about 23 tables (chart of accounts, bank transactions, approval policy, AI settings, rate cards, others); employees can read all colleagues' time entries; read policies are not role-aware, so admin-only API reads (financial events, agent runs, cost rates) are readable by any member through Supabase directly. | Reported |
| DB-11 | Medium | Storage policies let any tenant member, including timesheet employees, overwrite or delete tenant documents directly. | Reported |
| DB-12 | Medium | Audit tables other than `financial_events` are not append-only; `agent_suggestions` is described as immutable but is not guarded. | Reported |
| DB-13 | Medium | `check_rate_limit` is executable by `PUBLIC`. | Reported |
| DB-14 | Medium | No retention on chat, agent runs, tool sessions or webhook events. | Reported |
| DB-15 | Low | 65 foreign keys to `tenants` cascade, including invoices and payments; invoice and bill number triggers accept a caller-supplied number; missing unique constraint for duplicate vendor invoices. | Reported |
| DB-16 | Medium | Migration hygiene: numbering gaps, a table used 68 migrations before it was created, non-idempotent early migrations, a header comment that contradicts ADR 0001. Evidence of production drift. | Reported |

### 5.4 Nous and Hermes

**How a chat turn works.** The semantic intent router runs first; 10 of 39 intents answer deterministically, the rest go to the configured runtime. The built-in runtime has 15 tools; Hermes has 29 through the MCP bridge and broker. On both, every non-read tool creates an Inbox task and never writes directly. Tenant and user identity reach the broker only through a server-issued session token; arguments naming another tenant are ignored.

| ID | Sev | Finding | Status |
|---|---|---|---|
| AI-01 | Critical (to confirm) | **Shared Hermes profile.** One profile directory, one conversation store and one skill set serve all tenants. The profile restricts only the MCP tool list; nothing in the repo disables Hermes's built-in tools (terminal, file, memory, skill-writing, session search). If those are on by default, memory and learned skills cross tenants by design, and a prompt-injected session could read other tenants' stored tool results and live session tokens. The systemd unit also grants write access to the whole of `~/.hermes`, which includes other personal profiles on the host. | Profile and unit **Confirmed**; upstream defaults **to confirm** |
| AI-02 | High | **Conversation storage is on in Hermes** (`"store": True`, conversation key `aethos:{tenant}:{user}:{thread}`), with no retention, no erasure path and no coverage in tenant export. The September plan (A8) to disable it has not landed. | **Confirmed** |
| AI-03 | High | **PII reaches the model unmasked on the Hermes path.** The user message is passed straight through; tool results are unmasked on both runtimes. This breaks the project's own critical rule. | **Confirmed** (`atlas_runtime.py:260-263`; no `mask_pii` in the Hermes path) |
| AI-04 | High | **The built-in runtime has no conversation memory.** It sends only the system prompt and current message. Follow-ups ("this bill", "after I approve") have no referent, and a Hermes fallback loses all context. | **Confirmed** |
| AI-05 | High | **No defence against indirect prompt injection.** Read packs return raw extracted document text, task titles and payloads to the model, unfenced. A `suspected_injection` flag exists but does not withhold content. Neither system prompt tells the model that tool and document content is untrusted. | Reported |
| AI-06 | High | **No cost controls.** No chat rate limit, no message length cap, no tenant budget; token and cost columns are never written. | Reported |
| AI-07 | Medium | Session tokens are replayable for 15 minutes, not bound to a turn or tool, never pruned; the only scope (`atlas_tools:read`) is also required for write tools. The signing secret silently falls back to the Supabase JWT secret, then to the tool token. | Reported |
| AI-08 | Medium | Read authorization is inconsistent across the three paths (router handlers: none; built-in runtime: any role; broker: strict). The `atlas.chat` privilege is seeded but never enforced. | Reported |
| AI-09 | Medium | Draft tools have no idempotency key (only manual journal and bill-pay batch dedupe); parallel tool calls are enabled, so a model retry can duplicate invoice drafts and action plans. A prompt can also flood the Inbox. | Reported |
| AI-10 | Medium | The broker's manual-journal handler writes `agent_suggestions`/`hitl_tasks` directly (bypassing `suggestion_writer`), carries demo defaults, and the engagement review hardcodes `autonomy_level=2`. | Reported |
| AI-11 | Medium | Mid-stream Hermes failure appends a complete built-in answer after partial Hermes text; fallback is not recorded on the run or message. | Reported |
| AI-12 | Medium | Hermes turns have no Langfuse trace and no number-fidelity check. Langfuse on the built-in path records unmasked prompts at 100% sampling. | Reported |
| AI-13 | Medium | The self-learning loop is open: corrections are captured from Inbox only, nothing writes `eval_passed_at`, so L3 autonomy is unreachable; there is no chat feedback. | Reported |
| AI-14 | Medium | `agent_memory_items` exists in the schema (migration 0034) but no application code reads or writes it, and it has only the dead policy. | **Confirmed** |
| AI-15 | Medium | Deterministic responders and the document worker contain demo-tenant fixtures (client names, default amounts, canned extraction) in production code paths. | Reported |
| AI-16 | Low | Hermes image unpinned (`:latest`); installer firewall rule order may block the API container and cause silent permanent fallback. | Reported / to confirm |
| AI-17 | Low | Chat UI: approval cards for tool-created drafts are dead code; "Edit" on a card approves it (#507); model markdown renders as raw text; attaching a file triggers extraction on any prompt. | Reported |

**What a prompt cannot do today** (structural controls that hold): cause a write without human approval; raise its own role; read another tenant through broker arguments. These are worth keeping exactly as they are.

### 5.5 Functional gaps

| ID | Sev | Finding |
|---|---|---|
| FUNC-01 | High | Pay Bills wizard cannot complete (UG-01). |
| FUNC-02 | High | Run Billing creates nothing (DG-03). |
| FUNC-03 | High | Milestone invoicing drafts empty invoices; mixed billing re-bills the full fixed fee (DG-05, DG-06). |
| FUNC-04 | High | Document classification by filename and canned fixtures (UG-02). |
| FUNC-05 | Medium | A draft invoice can be sent (UG-04). |
| FUNC-06 | Medium | `automation_schedules` (service and migration 0109) is wired to nothing. |
| FUNC-07 | Medium | Approving COSEC, engagement-onboarding and several alert-type Inbox tasks materialises nothing. |
| FUNC-08 | Medium | Known and documented: no expense GL posting (#518), no onboarding (#519), no invoice void or credit note (#517), no invoice email or PDF (#516), no password reset. |
| FUNC-09 | Low | ERP-entered time is auto-approved; expenses have no approval status. |

### 5.6 Logging and observability

| ID | Sev | Finding |
|---|---|---|
| OBS-01 | High | No error tracking, metrics or alert delivery. Telemetry is an in-process counter, per worker, lost on restart. `ops_alert_webhook_url` is configured but never called. (**Confirmed**) |
| OBS-02 | Medium | The Procrastinate worker never calls `configure_logging()`: no JSON, no PII masking, no trace or tenant fields. |
| OBS-03 | Medium | The trace ID is not carried into queued jobs, Hermes requests or back through the MCP bridge. |
| OBS-04 | Medium | PII masking covers the log message only, not `extra` fields; recipient emails are logged. |
| OBS-05 | Medium | No request or authentication audit trail: access logs are suppressed, JWT failures log at DEBUG, logins are not recorded by the app. |
| OBS-06 | Medium | No job retries, no failed-job monitoring; document extraction swallows exceptions and reports success. |
| OBS-07 | Medium | Tenant health summary returns process-global failure counters to any tenant admin; counter keys come from raw request paths (unbounded). |
| OBS-08 | Medium | No documented backup, point-in-time recovery or restore drill; storage bucket backup unaddressed. |

### 5.7 Infrastructure

| ID | Sev | Finding |
|---|---|---|
| INF-01 | Medium | Container hardening: nginx runs as root; no `read_only`, `cap_drop`, `no-new-privileges` or resource limits; one flat network; worker and migrate receive every API secret. |
| INF-02 | Medium | The API reaches the host through `host.docker.internal`, so it can reach every host listener, not only Hermes. |
| INF-03 | Low | Deploy drift: release workflow references a `web` service that does not exist; default profiles name a `hermes` profile that does not exist; migration success is inferred by log grep. |
| INF-04 | Low | `CODEOWNERS` uses persona handles that are probably not real collaborators. |

## 6. Platform administration

**Not set up.** There is no platform-admin or super-admin role, table, endpoint or screen. All eight roles in `backend/app/core/rbac.py` are scoped to one tenant. The user guide (§ roles, line 173) and both demo guides say so explicitly, and `docs/adr/0005-authorization-model.md` lists a platform-admin plane as deferred (#278 / LR-19). Cross-tenant operations today require direct service-role database access, which is unaudited.

The recommended design is in the implementation plan, workstream **PA**. In short: a separate identity table outside the tenant role catalogue, a separate `/api/v1/platform` router and `/platform` UI, no standing access to tenant financial data, time-boxed and tenant-visible support sessions, and a server-side bootstrap script for the first administrator.

## 7. What is missing for a top-class agentic ERP on Hermes

Grouped by theme; each maps to a workstream in the implementation plan.

**Memory and knowledge (the largest gap against the stated goal)**

- No tenant memory (firm preferences, client quirks, approval habits), no user memory (working style, defaults), no thread summaries.
- No retrieval over the tenant's own documents, policies or history.
- No shared product-knowledge layer (the guides, accounting rules, market tax rules) that every tenant's agent can draw on.
- No memory governance: review, edit, delete, export, retention.

**Agent architecture**

- Two runtimes with different tools, different authorization and different memory. There should be one tool catalogue and one authorization model, with Hermes as the reasoning runtime and the built-in loop as a like-for-like fallback.
- "Role sub-profiles" are one prompt skill, not scoped agents with their own tools.
- No planner, no resumable long-running task, no step budget on Hermes.
- Background workers (collections, close, project health, finance ops) run separately from Nous: they do not share memory, cannot be asked about, and do not report into the conversation.

**Tools the agent lacks**

- Cash forecast (13-week / 30-day).
- Generic record lookup by number with decision trail.
- Project P&L and budget-versus-actual (a `get_project_pnl` tool exists in the registry but is not exposed).
- Revenue-recognition and invoice-to-journal tie-out.
- Payment and FX settlement read.
- Vendor and client create/update with bank-detail change review.
- Journal reversal, period lock/unlock request, close override.
- Expense submission and approval; time approval; time on behalf of another person.
- Credit note, write-off, void, resend, payment-link generation.
- Schedule and approval-policy changes; policy what-if.
- Capacity and utilisation forecast.
- Audit sampling.
- Tax summary.
- Milestone and engagement amendment.

**Chat experience**

- Approve, edit and reject inside the chat for every draft type (today: document extraction cards only).
- Citations and source links on every figure; number-fidelity on both runtimes.
- Markdown and table rendering (sanitised).
- Thumbs up/down feedback feeding the learning loop.
- Runtime badge ("Nous · Hermes" / "Nous · fallback").
- Proactive digests (daily finance brief, exceptions) delivered into the chat and by email.

**Governance**

- Per-tenant and per-user token and cost budgets with metering.
- Per-tenant model policy on Hermes (today one hardcoded model for everyone).
- Prompt and skill version registry with evaluation before promotion.
- Closed learning loop: correction → curated candidate → evaluation → promotion, with `eval_passed_at` actually written.
- Agent action audit trail visible to the tenant.

**Platform**

- Platform-admin plane (§6).
- Tenant data export and erasure covering agent memory and Hermes state.
- Workspace switcher, CSV import, notifications, bank feeds, Xero/QuickBooks connectors (already on the roadmap).

## 8. What is done well

- One journal posting path with a guardian, balance and completeness triggers, and an atomic RPC.
- Tenant membership is re-verified on every request, uncached, fail-closed, returning 404 so tenant existence is not revealed.
- Every agent write on both runtimes goes to the Inbox; the broker ignores model-supplied tenant and user IDs.
- The broker now enforces per-tool privileges with a fail-closed posture.
- Stripe webhook verifies the raw-body signature, guards live mode, and returns 500 on handler failure.
- The chat UI has no HTML injection sinks.
- Money is `Decimal` / `NUMERIC(15,2)` everywhere.
- Financial events are hash-chained and append-only.
- The guides are unusually candid about what is not built.
- CI runs gitleaks and Dependabot; the deploy verifies the build SHA.

## 9. Status of the September launch-gap plan

Checked against code, not the issue tracker.

| Item | Subject | State in code |
|---|---|---|
| A1 | Guide HTML behind auth | Open |
| A2 | Environment separation, runtime config | Open |
| A3 | Tool-broker policy bypass (#529) | Largely done (#594, #614); manual-journal handler still bypasses `suggestion_writer` |
| A4 | Period lock at API layer (#500) | Open |
| A5 | Stripe idempotency keys (#502) | Appears done (28 uses for 7 create/modify calls) — not line-checked |
| A6 | Rate limits on chat and broker (#503) | Open; backend default still `memory` |
| A7 | Scanned documents sent raw to the model (#498) | Not checked |
| A8 | Hermes memory disabled (#531) | Open; `store: True` |
| A9 | Chat card Edit approves (#507) | Open |
| A11 | CI gates hard-fail (#495) | Open |
| A12 | Password recovery and invite email | Open |
| A14 | Invoice delivery email (#516) | Open |
| B1 | Live semantic responders | Partly done: 29 intents now hand off to the runtime; fixtures remain |
| B5 | Autonomy loop | Open |
| B6 | Billing Runs UI (#515) | A panel exists but is broken (DG-03) |

## 10. Recommended order

1. **This week — contain.** SEC-01, SEC-05, AI-01, AI-02, AI-03, DB-03, DB-04, DB-13, RBAC-02, RBAC-03, SEC-08. Small changes, high risk reduction. Decision taken 2026-12-18: Hermes stays the default runtime, so the Hermes lockdown, storage-off, masking and broker block ship first and together.
2. **Next — control integrity.** RBAC-01, RBAC-04, DB-05, DB-06, DB-07, SEC-02, SEC-03, SEC-04, DB-10, DB-11.
3. **Then — make Hermes the backbone properly.** One tool catalogue and authorization model, Aethos-owned memory and knowledge, injection fencing, budgets, tracing.
4. **In parallel — platform admin plane, observability, functional fixes and guide corrections.**
5. **Then — agentic features.**

Detail, sequencing and per-layer changes are in the implementation plan.

## Appendix A — Role × capability matrix as enforced by the API

| Capability | owner | admin | manager | approver | member | viewer / auditor | employee |
|---|---|---|---|---|---|---|---|
| Read ERP lists, reports, journals, Inbox, employees (including cost rate) | Y | Y | Y | Y | Y | Y | N |
| Financial events list/export, tenant health, webhook events | Y | Y | N | N | N | N | N |
| Agent runs, eval candidates, effective approval policy | Y | Y | Y | N | N | N | N |
| Create/edit clients, engagements, projects, employees, expenses, billing run | Y | Y | Y | N | N | N | N |
| Time entry create/edit | Y | Y | Y | Y | Y | N | portal, own only |
| Timesheet approvals | Y | Y | Y | N | N | N | N |
| Manual journal post (below threshold) and reverse | Y | Y | Y | N | N | N | N |
| Inbox decide: draft, money-in, external send | Y | Y | Y | Y | N | N | N |
| Inbox decide: money-out below 50k, accounting | Y | Y | N | N | N | N | N |
| Inbox decide: money-out 50k and above | Y | N | N | N | N | N | N |
| Inbox escalate | Y | Y | Y | Y | Y | **Y** | N |
| Period lock, year-end close, close overrides, tax rates, rate cards, approval policy, AI settings | Y | Y | N | N | N | N | N |
| Period unlock, billing-run approve, Stripe Connect, tenant delete | Y | N | N | N | N | N | N |
| Agent pause/resume, set autonomy level | Y | Y | Y | N | N | N | N |
| Document upload, extract, delete | Y | Y | Y | Y | Y | **Y** | N |
| Stripe Customer Portal, start trial | Y | Y | Y | Y | Y | **Y** | N |
| Invoices, bills, bill payments, procurement mutations | by privilege only | | | | | | |
| Tenant users and security roles | privilege and legacy admin+; only owner grants owner | | | | | | |
| Nous draft tools | Y | Y | Y | Y | Y | N | N |

Bold **Y** marks access that contradicts the user guide.

---

⚠ DRAFT ONLY — Requires review and approval by a qualified Alvarez and Marsal professional before use.
