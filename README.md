# SiteScope

A FastAPI application that audits the quality and accessibility of a website (SENG 461 term project).

Live at: <https://sitescope-de4zuxhata-ew.a.run.app> (setup in [deploy/cloudrun.md](deploy/cloudrun.md)).

Status: version 1.0.0. All eight slices are built and the service is published. The speed and AI agreement
measurements and the licence are still open; they are marked `TODO` below.

The interface is in Turkish. This document writes button and page names as they appear on screen, with the English
meaning in parentheses. The documents under `docs/` are in Turkish.

## Purpose

SiteScope takes an address, collects the pages of the site in a real browser, runs its rules and produces a score card
out of 100 **backed by evidence**, with AI-assisted fix suggestions. It rests on three ideas:

- A page is collected once; every rule reads the same snapshot, and no rule goes out to the network.
- Every measurement is a rule; the score is the rule's success ratio times its weight in the profile file.
- The core is a library; the web interface and the command line tool are two entry points to the same core.

## Features

- **Site crawl:** pages are discovered from the start address (obeying robots.txt and the sitemap) and opened one by
  one in Chromium.
- **24 rules, 5 categories:** each category is worth 20 points, 100 in total. Every finding carries evidence (the page
  address with an element selector, a header name or a resource address); every rule explains the value it measured,
  the threshold and the score.
- **Audit options:** scope (categories), view (**Mobil** (mobile), **Masaüstü** (desktop) or, for signed-in users,
  **İkisi birden** (both at once)), page count, model.
- **Live progress:** page scores appear on screen as the pages are collected; the audit goes on even if the tab is
  closed.
- **Score card:** total, category and page scores; rule explanations and findings in the category and page details.
- **AI:** readability (E1), quality of text alternatives (E2), language consistency (E4) and the fix plan.
  Gemini (`gemini-3.5-flash-lite`, free tier) is the default; Claude Haiku 5.5 is an option and the fallback for accounts with access. The card is still
  produced when the AI is off.
- **Accounts:** sign-in with e-mail and password, GitHub or Google; e-mail verification and password reset; page and
  site quotas by account.
- **Outputs:** PDF and Markdown report, score trend per site, and for accounts with access a comparison of several
  sites and CSV export.
- **Cache and courtesy:** the result for the same site comes from the cache for 1 hour; a site is crawled at most once
  in 10 minutes.

| Category | Rules | Points |
|---|---|---|
| A – Accessibility | A1 Text alternatives, A2 Colour contrast, A3 Forms, A4 Structure, A5 Keyboard and focus | 20 |
| B – SEO | B1 Title and description, B2 Crawlability, B3 Structured data, B4 Mobile friendliness | 20 |
| C – Performance | C1 Loading, C2 Stability and response, C3 Page weight, C4 Images, C5 Caching and compression | 20 |
| D – Security | D1 HTTPS, D2 Security headers, D3 Cookies, D4 Mixed content, D5 Information leakage | 20 |
| E – Content | E1 Readability, E2 Quality of text alternatives, E3 Link texts, E4 Language consistency, E5 Trust elements | 20 |

What the rules measure and their points: [architecture document, "Kural kataloğu" (rule catalogue)](docs/architecture.md#kural-kataloğu).
The reasons for the thresholds: [docs/thresholds.md](docs/thresholds.md).

## Screenshots

The screenshots were taken with Playwright from the application running locally. The audited site is the sample site
in the repository (`tests/fixtures/sites/multipage`, 5 pages); nobody was signed in and the AI was off. That is why
the highest score reads 64 instead of 100: the weight of the rules that are not applicable is taken off the
highest score (see [Method and limits](#method-and-limits)).

| Screen | Screenshot |
|---|---|
| Audit form: address, scope, view, page count | ![Audit form](docs/img/screens/01-form.png) |
| Live progress: scores are added as the pages are collected | ![Live progress page](docs/img/screens/02-progress.png) |
| Score card: total, category and page scores | ![Score card](docs/img/screens/03-result.png) |
| Category detail: the ratio, weight and explanation of every rule | ![Detail of the accessibility category](docs/img/screens/04-category.png) |
| Page detail: rule results and findings with their evidence | ![Detail of one page](docs/img/screens/05-page.png) |
| **Giriş yap** (Sign in) page | ![Sign-in page](docs/img/screens/06-login.png) |

## Architecture

A hexagonal structure: a pure core, with the outside dependencies behind interfaces (ports). There are two entry
points (web and command line), two layers and six interfaces; dependencies always point inwards, to the core.

![System architecture: 2 entry points, 2 layers, 6 interfaces](docs/img/system-architecture.png)

The dependency rule: `core` imports nothing; `ports` imports only `core`; `adapters`, `app` and `web` import `core`
and `ports`. Adapters are chosen only in `sitescope/main.py`; `lint-imports` checks the rule in CI.

The flow of one audit:

```mermaid
flowchart LR
    A[Address] --> B[Address safety]
    B --> C[Discovery and crawl plan]
    C --> D[Pages open in the browser]
    D --> E[Snapshot]
    E --> F[Rules]
    E --> G[AI tasks]
    F --> H[Score card]
    G --> H
    H --> I[Result page, report, trend]
```

| Folder | Contents |
|---|---|
| `sitescope/core/` | Data model, rules, discovery logic, address safety, scoring; no network, browser or database |
| `sitescope/ports/` | Six interfaces: browser, HTTP, timing measurement, LLM, storage, e-mail |
| `sitescope/adapters/` | Playwright, HTTP client, PageSpeed, Gemini and Claude, SQL storage, SMTP, PDF and Markdown report |
| `sitescope/app/` | Audit pipeline, job queue, quotas, cache, AI tasks |
| `sitescope/web/` | JSON endpoints, pages, live progress, sign-in |
| `sitescope/profiles/` | Thresholds and weights (`default.yaml`) |

- The single source of the design: [docs/architecture.md](docs/architecture.md)
- Decision records: [docs/adr/](docs/adr/README.md)
- Tool list: [docs/tools.md](docs/tools.md)

## Installation

Requirements: Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/ThatsKafiBRO/sitescope.git
cd sitescope
uv sync                                 # dependencies
uv run playwright install chromium      # the browser the audit uses
cp .env.example .env                    # settings; by default the AI is off and the database is SQLite
uv run alembic upgrade head             # database schema
```

Settings are read from the `.env` file (prefixed with `SITESCOPE_`); all of them are explained in
[.env.example](.env.example). The ones needed most often:

| Setting | What it does | Default |
|---|---|---|
| `SITESCOPE_LLM` | AI provider: `off`, `gemini`, `claude`, `auto` | `off` |
| `SITESCOPE_GEMINI_API_KEY`, `SITESCOPE_ANTHROPIC_API_KEY` | AI keys | empty |
| `SITESCOPE_GEMINI_MODEL` | Gemini model; chosen on 23 December 2026 from measured answer times and free-tier limits ([ADR-0003](docs/adr/0003-gemini-modeli.md)) | `gemini-3.5-flash-lite` |
| `SITESCOPE_PAGESPEED_API_KEY` | PageSpeed key; while empty C1 and C2 are not measured | empty |
| `SITESCOPE_DATABASE_URL` | Database; PostgreSQL when published | local SQLite file |
| `SITESCOPE_ALLOWLIST` | E-mail addresses of the accounts with access | empty |
| `SITESCOPE_GITHUB_CLIENT_ID`, `SITESCOPE_GOOGLE_CLIENT_ID` and their secrets | Sign-in with a provider; without both, the provider is not offered | empty |
| `SITESCOPE_SMTP_USERNAME`, `SITESCOPE_SMTP_PASSWORD` | E-mail account; while empty, mails are printed to the console locally | empty |

Secrets do not enter the repository; the `.env` file is never committed.

## Running

### Local

```bash
uv run uvicorn sitescope.main:build_app --factory --port 8000
```

The application opens at `http://localhost:8000`; `http://localhost:8000/health` must answer `{"status":"ok"}`.

### Docker

The image contains Chromium and the system libraries; on start it sets up the schema and starts the server.

```bash
docker build -t sitescope .
docker run --rm -p 8000:8080 --env-file .env \
  -e SITESCOPE_DATABASE_URL=sqlite+aiosqlite:////tmp/sitescope.db sitescope
```

The application is again at `http://localhost:8000`. The SQLite file of this command is deleted with the container;
for data that lasts, point `SITESCOPE_DATABASE_URL` at a PostgreSQL address. Publishing (Cloud Run and Cloud SQL):
[deploy/cloudrun.md](deploy/cloudrun.md), settings: [deploy/settings.md](deploy/settings.md).

### Tests

```bash
uv run ruff check .
uv run ruff format --check .
uv run lint-imports
uv run mypy sitescope
uv run pytest                 # no network; sends nothing to real sites or AI services
uv run pytest -m browser      # real Chromium, with the sample sites of the repository
```

## Usage

### Web interface

1. On the home page write the address, choose the scope, the view and the page count, and press **Denetimi başlat**
   (Start the audit).
2. The **Denetim sürüyor** (Audit in progress) page shows the page scores as they are collected; once the audit is
   done the same address opens the score card. With **İkisi birden** (both at once) the mobile and the desktop audit
   run as two linked audits and the page shows them side by side.
3. From the score card you go down to the category and page details; the explanation of every rule and the evidence
   of the findings are there.
4. Report: `/api/audits/<id>/report.pdf` and `/api/audits/<id>/report.md`.
5. A signed-in user gets the AI rules, a higher page limit and the trend at `/sites/<host name>`.

| Account | Sites it can audit | Pages per audit | AI |
|---|---|---|---|
| Not signed in | 3 audits an hour per IP | 5 | None: code rules only |
| Standard member (e-mail verified) | At most 2 different sites a day, 4 a week | At most 15 | Gemini only |
| Account with access (allowlist) | Unlimited; comparison of several sites | No limit | Gemini and Claude |

All endpoints: [architecture document, "Uç noktalar" (endpoints)](docs/architecture.md#uç-noktalar).

### Command line

```bash
uv run sitescope audit https://ornek.com              # one page, score card table
uv run sitescope audit https://ornek.com --pages 5    # at most 5 pages
uv run sitescope audit https://ornek.com --json       # the whole result as JSON
```

The command line audits in the mobile view with every category; the AI follows the `SITESCOPE_LLM` setting in `.env`.
The exit code is 2 when the address is not http or https, and 1 when the audit cannot go on.

## Method and limits

### Method

- **Collection:** every page opens in an isolated browser context; the HTML, the response headers, the resource list,
  the axe-core findings and the browser measurements are joined in one snapshot. The rules read only this snapshot.
- **Score:** every rule returns a ratio between 0 and 1; score = ratio × weight. Thresholds and weights are in
  `sitescope/profiles/default.yaml`; there are no fixed numbers in the code.
- **Rule that is not applicable:** when there is nothing to measure (e.g. A3 on a page without a form) or the
  measurement could not be taken, the rule is shown as **Uygulanamaz** (Not applicable); its weight does not count as
  zero points, it is taken off the highest score. That is why a card can read "58 / 64".
- **Combining into the site:** page rules are scored page by page and combined in the site score; site rules
  (e.g. robots.txt, the HTTPS redirect) are measured once.
- **Evidence:** there is no finding without evidence; every finding carries the page address with a selector, a
  header name or a resource address.
- **AI:** the page text goes to the model marked as untrusted data, and instructions in it are ignored; the model's
  output is validated against a schema. The page text is not stored.
- **Address safety:** every address the server goes to is checked; only http and https are accepted, and private and
  local address ranges and the cloud management address are refused. Details:
  [architecture document, "Güvenlik ve kotalar" (security and quotas)](docs/architecture.md#güvenlik-ve-kotalar).

### Limits

- **An automatic audit does not replace a human review.** The rules look at signs that can be measured; the score is
  not a certificate of conformance.
- **C1 and C2 are measured only with a PageSpeed key.** When `SITESCOPE_PAGESPEED_API_KEY` is empty PageSpeed is not
  called; the two rules read "Uygulanamaz" (Not applicable) and 11 points come off the highest score. With a key, only
  the start page and two more pages are measured. It has not been tried against the real service yet (the tests run
  with recorded answers).
- **With the AI off, or without signing in,** E1, E2 and E4 are not applicable (15 points); the highest score that can
  be measured is 85. A visitor's card says that the AI rules run for signed-in users. The `SITESCOPE_LLM=mock` setting
  behaves like `off` in this version.
- **The AI service can fail to answer.** One call may take up to `SITESCOPE_LLM_TIMEOUT_SECONDS` (60 by default); when
  the provider refuses the call or does not answer in that time, E1, E2 and E4 are not applicable for that audit and
  their explanation says that the service did not answer.
- **AI scores are an indication.** The model's agreement with human scores has not been measured yet
  (see [AI agreement](#ai-agreement)); agreement will be measured only for E1 and E2, not for E4 or the fix plan.
- **The thresholds have not been calibrated with real sites yet;** the starting values and their reasons are in
  [docs/thresholds.md](docs/thresholds.md).
- **The security audit is passive only** (headers, cookies, HTTPS); no attack is tried against the site, so
  application vulnerabilities are not found.
- **Page limit:** an audit covers the first pages that are discovered, not the whole site (5 for a visitor, at most 15
  for a member). Pages that robots.txt forbids and pages that need a sign-in are not audited.
- **Single instance:** the job queue, the cache and the comparison lists live in the process memory; if the
  application restarts, a running audit is cut short (it is marked at start-up) and the cache is emptied. The browser
  runs one audit at a time.
- **İkisi birden** (both at once: mobile and desktop side by side) is for signed-in users only, from the form or the
  API (`POST /api/audits`). It counts as one audit for the quota and takes twice the time.
- **A visitor's audit has no owner.** Until the application restarts, whoever has its id can delete it through the
  API (`DELETE /api/audits/<id>`); after a restart it can no longer be deleted. The interface has no delete button.
- **Speed and memory values have not been measured yet** (see [Speed](#speed)).

## Speed

Design targets for a 10-page audit and the values measured on the published service. No unmeasured value is written.

| Moment | Target | Measured | Line in the script output |
|---|---|---|---|
| Score of the first page on screen | 5–8 seconds | TODO (Y86: to be measured on the published service) | `first_page_seconds` |
| Rules of our own browser done | 40–60 seconds | TODO (Y86: to be measured on the published service) | `last_page_seconds` |
| AI results added | 10–15 seconds more | TODO (Y86: to be measured on the published service) | `last_ai_rule_seconds` − `last_page_seconds` |
| Result from the cache | under 1 second | TODO (Y86: to be measured on the published service) | `repeat_end_seconds` |
| First request while the application sleeps | 5–10 seconds of extra waiting | TODO (Y86: to be measured on the published service) | `first_request_seconds` |
| Peak memory (at the 2 GiB limit) | – | TODO (Y86: to be measured on the published service) | Cloud Run metrics |

Page count, site, date and account type of the measurement: TODO (Y86: to be written with the measurement).

### How it is measured

The script asks the published service for the same audit twice and writes the arrival times of the progress events
in seconds, counted from the moment the audit was asked for; the second audit comes from the cache.

```bash
export MEASURE_SESSION=<value of the session cookie>   # a signed-in account; without it, measures as a visitor
uv run python scripts/measure_audit.py <site address> --service <service address>
```

- The service sets the page count by the account: at most 5 for a visitor, at most 15 for a member. For a 10-page
  measurement, sign in and choose a site of about 10 pages; the number of pages opened is on the `audit:` line of the
  output.
- The AI line is measured only with a signed-in account. `MEASURE_SESSION` is the value of the `sitescope_session`
  cookie, read from the developer tools after signing in in the browser; it is kept secret and written nowhere.
- `last_page_seconds` is the moment the score of the last page arrived. The timing rules (C1 and C2) are added later,
  with the PageSpeed answer; the whole audit is the `end_seconds` line.
- If the `repeat:` line does not say `from the cache`, the second audit did not come from the cache and the value does
  not count as the cache time.
- The service runs with at least one instance, so the sleep state does not occur in ordinary use.
  `first_request_seconds` is the wake-up time only if the service runs no instance at that moment (when the minimum
  instance count is set to 0 for a while and the service is left idle).
- Memory is read from the container memory usage on the Cloud Run metrics page while the audit runs. Run inside the
  container without `--service`, the same script carries out the audit itself and also writes the peak memory.
- Courtesy to the target site: the audited site must be one whose robots.txt allows it and whose owner will not mind.

## AI agreement

The accuracy of the AI rules is measured separately: 50 paragraphs and 50 text alternatives are scored independently
by two people, the model scores the same records, and the exact agreement rate is calculated. The target is at least
70%. No unmeasured value is written.

| Model | Paragraph (E1): exact agreement | Text alternative (E2): exact agreement |
|---|---|---|
| Gemini | TODO (Y73: to be measured) | TODO (Y73: to be measured) |
| Claude Haiku 5.5 | TODO (Y73: to be measured) | TODO (Y73: to be measured) |

Method, agreement between the raters, known weaknesses and the model note: [eval/REPORT.md](eval/REPORT.md).

## Team and roles

| Member | Role | Modules they are responsible for | Card |
|---|---|---|---|
| Duhan Kaan Şenol | 1. Core and orchestration (team lead) | Data model, scoring, audit pipeline, job queue, quotas, API, storage, interfaces, CLI | [docs/team/duhan.md](docs/team/duhan.md) |
| Hüseyin Tutak | 2. Page collection and crawling | Browser, HTTP and PageSpeed adapters, discovery, address safety, sample sites, CI | [docs/team/huseyin.md](docs/team/huseyin.md) |
| Yılmaz Şanlı | 3. Rules and profiles | 21 code rules, profile model and thresholds | [docs/team/yilmaz.md](docs/team/yilmaz.md) |
| Melih Adıgüzel | 4. AI and report | LLM interface and adapters, AI tasks, E1, E2 and E4, reports, agreement measurement | [docs/team/melih.md](docs/team/melih.md) |
| Mürsel Debbağ | 5. Accounts and interface | Sign-in, e-mail, pages and templates, this document | [docs/team/mursel.md](docs/team/mursel.md) |

Details of the roles: [architecture document, "Beş rol" (five roles)](docs/architecture.md#beş-rol). Contribution
rules and review pairs: [CONTRIBUTING.md](CONTRIBUTING.md).

## Versions

The project moves in eight vertical slices; at the end of each slice there is a product that works end to end and a
version tag. Release notes: [CHANGELOG.md](CHANGELOG.md).

| Version | Slice | Works at the end |
|---|---|---|
| v0.1.0 | 0. Thin line | One page from the command line, with two rules |
| v0.2.0 | 1. Browser and crawl | Multi-page collection, with accessibility findings |
| v0.3.0 | 2. Code rules | Full card in the mode without AI |
| v0.4.0 | 3. Jobs and persistence | Audit from the web, staged result, cache |
| v0.5.0 | 4. Accounts and quotas | Sign-in by three methods, access levels |
| v0.6.0 | 5. AI | Full 100-point card and fix plan |
| v0.7.0 | 6. Outputs | Report, trend, comparison of several sites |
| v1.0.0 | 7. Release | The version that runs on the internet, measured |

## Licence

TODO (team decision: no licence has been chosen yet; once it is, a `LICENSE` file will be added and named here).
