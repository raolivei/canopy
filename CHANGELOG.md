# Changelog

Notable releases only — **details belong in commits / PRs**, not here.

## Versioning

Pre-release **0.x**; **1.0.0** when feature-complete.

## [Unreleased]

## [0.11.0] - 2026-12-09

One view of every account, card and investment (#156): a broker-independent trade ledger with average cost per account and the CRA ACB pool, CoinStats crypto, net worth over time from daily closes, and redesigned Accounts, Investments and Overview pages. Built once, from the `v0.11.0` tag.

### Added
- Trade ledger: investment accounts and trade events in any currency, a canonical trade CSV (`docs/TRADE_LEDGER.md`, `examples/trades.csv`) imported by preview then commit with no duplicates on re-import, and an average-cost engine with a per-account view and a CRA ACB view pooled across non-registered accounts, flagging what it can't decide. Bank of Canada rates for any currency against CAD. `/v1/ledger` import, accounts and events; migration `20261206_0018` - #155
- Ledger writers and positions: Wealthsimple statements write the trade ledger (fees, real currency, account-scoped sells, in-kind transfers; re-importing backfills), Questrade sync records opening positions, and events can be added and corrected by hand. `GET /v1/portfolio/positions` (per-account and tax views, any date), `/realized` and `/income` read the ledger; `/v1/portfolio/lots` is deprecated. Prices are quoted in each asset's currency - #155, #142
- CoinStats crypto holdings: read-only sync (`COINSTATS_API_KEY` from Vault) writes each portfolio's holdings the ledger lacks as opening positions at CoinStats' average buy price, with exclusions for portfolios imported elsewhere and a spike command that prints response shapes only. Recorded as a scope exception in `WALLET_TAX_PLAN.md` - #156
- Net worth over time: `GET /v1/networth/timeline` values ledger holdings at daily closes (stored in each day's units, so splits stay right) and Bank of Canada rates, adds account balances carried forward with staleness, subtracts debts, and lists unpriced holdings and unconverted currencies instead of guessing. Insights changes and history read it. A daily job (`python -m backend.jobs.daily`) refreshes rates, prices, backfilled closes and CoinStats; `price_history` gains currency and source (migration `20261207_0019`) - #142, #138
- Accounts: cash, credit cards and loans grouped by type or institution. Each account shows the date its balance was true, with a Stale badge after 45 days. Cards show limit, utilization, due date and minimum payment, and the headline card utilization follows the currency view. Each account has its own page (`/accounts/{asset|liability}/{id}`) with balance history, payment details and its latest transactions, served by `GET /v1/accounts/{kind}/{id}`. The calculation contract gains an Accounts section - #120, #156
- Investments workspace (`/investments`, replacing the lots-based Portfolio page; `/portfolio` redirects): market value, cost, unrealized gain and month-end history; holdings with units, average cost, price, value, gain and weight in a per-account or CRA ACB view, grouped by account, class or currency; allocation; realized gains and dividends by year; a needs-attention list that fixes missing costs in place; trade CSV preview and commit, manual events; a page per security with its accounts, ACB pool and events - #142, #58, #156
- Overview on the canonical net-worth timeline: net worth with its change since last month and in a year, why a point is incomplete, month-end history of investments, cash and debt; investments, cash, owed and card utilization linking to their pages; upcoming card payments; the ledger's value and largest holdings; recent transactions; a freshness strip. Replaces the snapshot-review dashboard - #138, #156

### Changed
- Releases are cut by tag: merging to `main` no longer builds images; a `vX.Y.Z` tag matching `VERSION` builds both images once, and pull-request builds no longer push - #156
- Frontend design foundation: light/dark colour tokens shared by pages and charts; theme choice (light, dark or system) kept across reloads without a flash; self-hosted Inter; one API client and one money format (`<Money>`: privacy-masked, tabular figures, "—" instead of $0.00 for missing values); grouped navigation shared by the sidebar, a mobile "More" sheet and the command palette; shared `MetricCard` and `PageHero`; buttons, inputs, selects, tables, tabs, badges and toasts use the tokens; Tailwind's standard breakpoints are back (`sm` was 375px, so phones got desktop layouts); dialogs move focus in, keep Tab inside and return focus on close, and deleting a transaction shows what will be removed - #156, #50, #53

### Fixed
- Assistant chat requested `undefined/v1/...` and the Integrations page was disabled when `NEXT_PUBLIC_API_URL` was unset, which is how production runs: both use same-origin API URLs; Hide amounts now also masks tables, chart axes and tooltips and uses the symbol the amount would show; masked changes on Cash Flow and Transactions are no longer coloured; there is one Hide amounts control (sidebar, mobile More sheet, command palette) instead of a second copy in page headers; amounts that round to zero no longer show as "-$0.00"; the assistant button no longer covers the mobile tab bar; every Wallet page is reachable on mobile; removed the dead "Bank CSV" import option - #156

## Before 0.11.0

Released by `v0.10.20`. These versions were not recorded here one by one.

### Added
- Exchange page (`/exchange`, Wallet): log currency conversions between your own balances in any ISO currency (e.g. CAD→BRL, CAD→USD) with provider, fee, quoted rate and optional linked accounts; per-pair totals, weighted average rate, fees and spread vs the Bank of Canada rate for CAD↔USD. Standalone ledger: no transactions are written, so Cash Flow and Budgets are unchanged. `/v1/exchange` CRUD + `/summary`, migration `20261123_0017` - #150, #149
- Budgets page (`/budgets`): create/edit/delete budgets with per-category limits, month picker, budget-vs-actual chart, category table with on-track/close/over badges and drill-down to transactions; unconverted spend is listed, not guessed; quarterly periods flagged as pending #116 - #64, #65
- Cash Flow page (`/cashflow`): period totals and savings rate, stacked monthly chart with running net, month/quarter/year comparison, spending and income breakdowns per month, month-by-month table with FX completeness; unconverted amounts are listed, never guessed - #67
- Wallet/Tax workspace switch in the sidebar and mobile bar (persisted, deep-link aware); Wallet navigation gains Budgets and Cash Flow; `/tax` landing page states the Tax workspace is not available yet; shared navigation module - #115
- Budgets: `month=` on status, `PUT`/`DELETE /v1/budgets/{id}/categories/{category_id}`, 409 on duplicate category names, route-level API tests - #114
- `GET /v1/cashflow/comparison` (month/quarter/year vs prior period), `kind=income|expense` on category breakdown, `reporting_currency` on all cash-flow endpoints; route-level API tests via a shared `client` fixture - #113
- Shared calculation contract (`backend/services/calculation/`, `docs/CALCULATION_CONTRACT.md`): half-open calendar periods, flow classification by type, per-currency Decimal totals with explicit FX provenance and no fallback rate, SQL-side monthly aggregation; `Money` response type; assistant tools and query builder use calendar months instead of 30-day windows - #112
- CI quality gate (`ci.yml`): ruff + pytest for the backend, ESLint (zero warnings) + tsc + Jest for the frontend on every PR and on main; `backend/requirements-dev.txt`; jest-dom/jest-axe matcher types for `tsc` - #111
- Consolidated Wallet/Tax roadmap from Monarch account review; parity checks now report unavailable references instead of comparing Canopy against itself. Bank connectivity is out of scope; post-Monarch operation uses file imports and manual entry - #107, #76
- 6 AI assistant tools (budget, cashflow, recurring, patterns, merchant, goals) - #75, #76
- Golden questions regression suite for Monarch parity testing - #76
- Contextual insights: budget warnings, MoM comparisons, anomalies, recurring predictions - #56
- Mobile/A11y: 375px breakpoint, ARIA labels, 18 accessibility tests - #57
- Chart skeleton→data animations (4 charts) with ChartTransition component
- Dark mode toggle button (front page header)
- Monarch Money Parity EPIC roadmap (23 issues, P0-P3) - #47
- Performance: Query monitoring, safety limits, composite indexes (10-50x speedup)
- Migration `20260615_0014`: Transaction table indexes for date/type/category/merchant
- Auto-label workflow: Labels PRs by title/files + concurrency cancellation

### Changed
- CHANGELOG: Simplified to Keep a Changelog standard (74% reduction)
- Ruff config inlined in backend/pyproject.toml (shared extend path did not exist); mechanical lint and format fixes across the backend - #108

### Fixed
- Database migrations take a PostgreSQL advisory lock, so API pods that start together migrate one at a time; new CI job upgrades an empty PostgreSQL database twice at once and checks the schema against the models; that check found models drifting from the migrated schema (`budgets.period` mapped as a native enum over a VARCHAR column, missing index declarations), now aligned with no schema change. Removed `k8s/secrets-template.yaml` (secrets come from Vault); DEPLOYMENT.md describes the GitOps path - #48, #49
- Monarch import no longer drops accounts whose label has no account-type keyword (e.g. payment wallets): they import as cash accounts, and the preview names them, plus any skipped accounts, so they can be checked - #144
- Transaction import keeps two different transactions that share account, date and amount; a statement event from another source now absorbs one matching row instead of all of them - #143
- Budgets: `/v1/budgets` mounted; status route no longer declares one schema while the service returns another; spend computed through the calculation contract (calendar periods, transfers excluded, per-currency with explicit FX); categories loaded in one query instead of N+1; duplicate schema module removed - #114, #83, #84
- Cash flow: calendar months instead of 30-day windows, last day of each month included, transfers/trades excluded, Decimal totals per currency with explicit FX provenance (no cross-currency summing, no fallback rate); `/v1/cashflow` is now mounted and every API router is imported fail-fast with a registration test - #113
- Alembic history loadable again: category taxonomy migration re-identified as `20260616_0015a` (was a duplicate of the budget tables id), guarded for databases that already ran it; single-head test added - #110
- Auto-label workflow: Added concurrency group to cancel duplicate runs
- Backend test suite green again: SQLite JSON variant for transaction tags, rules engine tag reassignment, contextual-insights test model column; rule override semantics documented and tested - #109
- Frontend Docker build: use `npm ci` with lockfile, install verification, and registry retries; build on `ubuntu-latest`; regenerate `package-lock.json` against public npm (fixes CodeArtifact E401 in CI)

### Removed
- Floating AI financial assistant button (bottom-right "More" button)

## [0.10.4] - 2026-05-26

- **Workspace config adoption:** Extend shared Ruff config from workspace-config/python/ruff.toml; symlink ESLint config for Next.js frontend; add Dependabot for automated dependency updates.

## [0.10.5] - 2026-05-01

- **AI Assistant:** Floating chatbot available on all pages (⌘⇧A to toggle). Natural language queries for transactions, spending, portfolio. Features: suggested questions, copy responses, conversation history, function calling with data access. Backend provider abstraction (Ollama/OpenClaw) via `ASSISTANT_PROVIDER` env var. PostgreSQL storage. UI: glassmorphism design, smooth animations, keyboard shortcuts, mobile full-screen.
- **Config consolidation:** Removed `.cursorrules` and `.claude-plugin/` in favor of `CLAUDE.md` as single source of truth for Claude Code project conventions.
- **Database migration:** `20260501_0013` adds `assistant_conversations` and `assistant_messages` tables for chat history.
- **Dependencies:** Added `ollama>=0.3.0` and `openai>=1.0.0` to backend requirements for LLM provider integration.

## [0.10.4] - 2026-04-19

- **Agent / workflow:** `.cursorrules` + **Cursor skills** (`canopy-agent-conventions`, `canopy-backend-patterns`) require **local pytest / lint before push**, not CI as the first signal.
- **Monarch parser:** Dropped the loose **`individual`** investment substring (it matched everyday bank labels like **`Individual (...)`** and routed them to **INVESTMENT**, so `/v1/accounts` stayed empty while `/v1/transactions` showed rows). Tightened markers to **`individual investing`**, **`individual brokerage`**, **`brokerage`**; added **Amex / Discover** debt hints. **Follow-up:** those **`Individual (...last4)`** labels then became **UNKNOWN**, so the importer skipped them and **Accounts** still had nothing — classify **`Individual`/`Joint` + `(...` mask** as **CASH** (still not **`Individual Investing (...)`**). **Further:** normalise Unicode **ellipsis** (`…` → `...`); allow spaces after **`(`** in the mask; add TD-style **cash** substrings (**`banking plan`**, **`all-inclusive`**, **`borderless`**, **`minimum balance`**). **`GET /v1/accounts`** now also lists legacy **`assets.asset_type = other`** rows from **`csv_import`** when the **current** Monarch classifier says **CASH**, so old mis-stored rows show without a full re-import.
- **Alembic `20260423_0011`:** purge migration now deletes **`snapshot_holdings`** (was wrongly checking **`portfolio_snapshot_holdings`**) before removing BR-scoped **`assets`**, avoiding FK failures on `snapshot_holdings_asset_id_fkey` when upgrading old databases.
- **Admin row counts / migrations:** `GET /v1/admin/row-counts` uses **`COUNT(*)`** per table (not ORM `.count()`) so liabilities counts work when the table exists but a newer column is not migrated yet. **`backend/scripts/migrate.sh`** documents **`alembic upgrade head`** for Compose and k8s; production still requires migrations for tables such as **`fx_rates`** and **`portfolio_reviews`**.
- **Settings danger zone / production:** API **CORS** accepts **`CORS_ALLOW_ORIGINS`** (Helm: `canopy.eldertree.xyz` + `.local`). Settings admin fetches use **`credentials: 'include'`**. Frontend image **`NEXT_PUBLIC_API_URL`** defaults empty at build (same-origin `/v1`); removed invalid cluster-only URL from sample k8s. **Do not** set `NEXT_PUBLIC_API_URL` to in-cluster service names in Kubernetes — they are not reachable from the browser.
- **Transactions page:** list/create/delete now call **`NEXT_PUBLIC_API_URL`** (same as Accounts / imports), so Monarch- and Wise-imported rows appear instead of failing silently when the frontend and API run on different origins.
- **Navigation:** **Transactions** promoted to primary sidebar (after Accounts) and added to mobile bottom bar (**Txns**); removed the old collapsed **Advanced** section that hid it.

## [0.10.3] - 2026-04-19

- **Integrations:** Questrate accepts **`QUESTRADE_REFRESH_TOKEN`** from the environment when the request body omits a token (same pattern as **`WISE_API_TOKEN`**), so Vault / External Secrets can inject broker tokens without storing them in the browser. **`GET /v1/integrations/questrade/status`** mirrors Wise; Settings → Integrations lets you Connect / Sync with an empty field when the API has that env var.
- **Wealthsimple:** map Shape-A transaction codes **SPEND** (cash-account debit) and **TRFINTF** (registered transfer in) so monthly statements do not surface unknown-code warnings.
- **CSV import:** Amex Canada **Year-End Summary** preset (`Charges $` / `Credits $`, DD/MM/YYYY); **monthly statement** preset (`Date` / `Amount` / `Account #`, `17 Apr 2026` dates); detection when using Generic CSV; Import options **Amex Year-End Summary (CA)** and **Amex Monthly Statement (CA)**; Monarch default no longer mis-maps those files when headers match.
- README refresh; FIRE optional CAGR from snapshots; net worth chart (stacked area + debt axis); portfolio dividends + positions split; accounts grouping; nav/import/integrations polish + logos; privacy "hide amounts"; **Cursor** project agent skills under `.cursor/skills/` (repo conventions, stack map, UI/backend/import notes).
- Wise sync writes prices; insights use balance history; holdings cash rows show display name (hide Monarch internal symbols). Wise balances ignore CSV balance-history rows so snapshots never override API `current_price` with $0.
- **FX**: If BoC/USDCAD is not cached yet, combined CAD/USD views use a **1.35 display fallback** (backend + portfolio) so balances do not all show as $0; rate is still flagged stale when approximate.
- CI may tag `v$(VERSION)` after image push on `main`.
- **API**: `GET /v1/transactions/annual-report` registered before `/{id}` (fixes 422); `year` query optional (defaults to current calendar year). **UI**: Privacy toggle mount-gates lucide icons (Dark Reader hydration).
- **Dev:** `docker-compose.yml` drops obsolete Compose `version` key (silences CLI warning).

## [0.10.2] - 2026-04-18

- Monarch **Balances** CSV importer + unified monarch file drop; API `{transactions, balances}`; classifier/parser broadened.

## [0.10.1] - 2026-04-18

- Danger Zone reset UI; WS net-worth timeline includes lot book value; accounts from latest balance history; holdings `Decimal` / `$0` fixes; MobileNav hydration guard.

## [0.10.0] - 2026-04-18

- BoC **USDCAD** store + `/v1/fx/*`; **currency view** (CAD / USD / combined) across dashboard, accounts, holdings, timeline; hooks `useCurrencyView` / `useFxRate`.

## [0.9.0] - 2026-04-18

- **Wise integration:** Automated balance sync via Wise API; **`GET /v1/integrations/wise/sync-balances`** fetches multi-currency balances, creates/updates Assets (`type=wise_balance`, USD/EUR/...), writes native-currency balance history, stores FX rates and asset prices; Settings → Integrations shows real-time Wise balance status. **Questrade:** `sync_questrade` Celery task (Questrade account fetch + balance store).
- **Insights endpoint**: `GET /v1/insights/calculate` aggregates holdings, liabilities, dividends, FIRE projection, allocations.
- **Dashboard timeline**: Net worth line chart from portfolio snapshots; YTD performance card; allocation donut with `recharts`.
- **Accounts**: Cash/debt tab; liability rows; balance history; multi-currency display.
- **Holdings**: Performance metrics; lots & cost basis; dividends table; allocation charts.
- **UI polish**: Card stats; table components; dark mode fixes; mobile nav; privacy mode toggles.

## [0.8.0] - 2026-04-14

- Wealthsimple monthly statements parser (Shape-A CSV with monthly sub-CSVs); Monarch Transactions importer; unified CSV classification pipeline; admin debug endpoints.

## [0.7.0] - 2026-04-13

- Portfolio snapshots + holdings; lot tracking; dividend records; real estate assets; liability support; balance history; admin purge endpoints.

## [0.6.0] - 2026-04-11

- FX rate caching (BoC Valet API); portfolio calculations service; multi-currency views.

## [0.5.0] - 2026-04-10

- Celery task queue; Redis integration; Questrade background sync.

## [0.4.0] - 2026-04-08

- Transaction CRUD; categories; CSV import; generic parsers.

## [0.3.0] - 2026-04-06

- Asset management; holdings tracking; price history.

## [0.2.0] - 2026-04-04

- PostgreSQL schema; Alembic migrations; SQLAlchemy ORM.

## [0.1.0] - 2026-04-02

- Initial FastAPI backend scaffold; Next.js frontend; Docker Compose setup; k8s manifests.
