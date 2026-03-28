# Workspace

## Overview

pnpm workspace monorepo using TypeScript. Each package manages its own dependencies.

## Stack

- **Monorepo tool**: pnpm workspaces
- **Node.js version**: 24
- **Package manager**: pnpm
- **TypeScript version**: 5.9
- **API framework**: Express 5
- **Database**: PostgreSQL + Drizzle ORM
- **Validation**: Zod (`zod/v4`), `drizzle-zod`
- **API codegen**: Orval (from OpenAPI spec)
- **Build**: esbuild (CJS bundle)

## Structure

```text
artifacts-monorepo/
├── artifacts/              # Deployable applications
│   └── api-server/         # Express API server
├── lib/                    # Shared libraries
│   ├── api-spec/           # OpenAPI spec + Orval codegen config
│   ├── api-client-react/   # Generated React Query hooks
│   ├── api-zod/            # Generated Zod schemas from OpenAPI
│   └── db/                 # Drizzle ORM schema + DB connection
├── scripts/                # Utility scripts (single workspace package)
│   └── src/                # Individual .ts scripts, run via `pnpm --filter @workspace/scripts run <script>`
├── pnpm-workspace.yaml     # pnpm workspace (artifacts/*, lib/*, lib/integrations/*, scripts)
├── tsconfig.base.json      # Shared TS options (composite, bundler resolution, es2022)
├── tsconfig.json           # Root TS project references
└── package.json            # Root package with hoisted devDeps
```

## TypeScript & Composite Projects

Every package extends `tsconfig.base.json` which sets `composite: true`. The root `tsconfig.json` lists all packages as project references. This means:

- **Always typecheck from the root** — run `pnpm run typecheck` (which runs `tsc --build --emitDeclarationOnly`). This builds the full dependency graph so that cross-package imports resolve correctly. Running `tsc` inside a single package will fail if its dependencies haven't been built yet.
- **`emitDeclarationOnly`** — we only emit `.d.ts` files during typecheck; actual JS bundling is handled by esbuild/tsx/vite...etc, not `tsc`.
- **Project references** — when package A depends on package B, A's `tsconfig.json` must list B in its `references` array. `tsc --build` uses this to determine build order and skip up-to-date packages.

## Root Scripts

- `pnpm run build` — runs `typecheck` first, then recursively runs `build` in all packages that define it
- `pnpm run typecheck` — runs `tsc --build --emitDeclarationOnly` using project references

## Packages

### `artifacts/api-server` (`@workspace/api-server`)

Express 5 API server. Routes live in `src/routes/` and use `@workspace/api-zod` for request and response validation and `@workspace/db` for persistence.

- Entry: `src/index.ts` — reads `PORT`, starts Express
- App setup: `src/app.ts` — mounts CORS, JSON/urlencoded parsing, routes at `/api`
- Routes: `src/routes/index.ts` mounts sub-routers; `src/routes/health.ts` exposes `GET /health` (full path: `/api/health`)
- Depends on: `@workspace/db`, `@workspace/api-zod`
- `pnpm --filter @workspace/api-server run dev` — run the dev server
- `pnpm --filter @workspace/api-server run build` — production esbuild bundle (`dist/index.cjs`)
- Build bundles an allowlist of deps (express, cors, pg, drizzle-orm, zod, etc.) and externalizes the rest

### `lib/db` (`@workspace/db`)

Database layer using Drizzle ORM with PostgreSQL. Exports a Drizzle client instance and schema models.

- `src/index.ts` — creates a `Pool` + Drizzle instance, exports schema
- `src/schema/index.ts` — barrel re-export of all models
- `src/schema/<modelname>.ts` — table definitions with `drizzle-zod` insert schemas (no models definitions exist right now)
- `drizzle.config.ts` — Drizzle Kit config (requires `DATABASE_URL`, automatically provided by Replit)
- Exports: `.` (pool, db, schema), `./schema` (schema only)

Production migrations are handled by Replit when publishing. In development, we just use `pnpm --filter @workspace/db run push`, and we fallback to `pnpm --filter @workspace/db run push-force`.

### `lib/api-spec` (`@workspace/api-spec`)

Owns the OpenAPI 3.1 spec (`openapi.yaml`) and the Orval config (`orval.config.ts`). Running codegen produces output into two sibling packages:

1. `lib/api-client-react/src/generated/` — React Query hooks + fetch client
2. `lib/api-zod/src/generated/` — Zod schemas

Run codegen: `pnpm --filter @workspace/api-spec run codegen`

### `lib/api-zod` (`@workspace/api-zod`)

Generated Zod schemas from the OpenAPI spec (e.g. `HealthCheckResponse`). Used by `api-server` for response validation.

### `lib/api-client-react` (`@workspace/api-client-react`)

Generated React Query hooks and fetch client from the OpenAPI spec (e.g. `useHealthCheck`, `healthCheck`).

### `scripts` (`@workspace/scripts`)

Utility scripts package. Each script is a `.ts` file in `src/` with a corresponding npm script in `package.json`. Run scripts via `pnpm --filter @workspace/scripts run <script>`. Scripts can import any workspace package (e.g., `@workspace/db`) by adding it as a dependency in `scripts/package.json`.

### `artifacts/chem-checker` (`@workspace/chem-checker`)

React + Vite web app for automated analytical chemistry lab report checking. Served at `/`.

- Upload page: file upload (docx/pdf) or paste raw text, triggers checking, shows results
- Reference DB page: searchable table of all 30 substances in the database
- Calls `/api/reports/check` (file upload) and `/api/reports/check-text` (text input)

### Chemistry Checker Backend

The report checking logic is implemented in Python (`artifacts/api-server/src/python/checker.py`):
- **Parsing**: `python-docx` for DOCX, `PyMuPDF` for PDF, plain text fallback
- **Reference DB**: `reference_db.json` — 104 substances (v2 schema); 30 key substances filled with stability, meltingPointC, decompositionTempC, solubilityWater, solubilityCode, colorNotes
- **Reference check** (`check_reference_data`): Compares extracted melting points (meltingPointC primary) and colours vs DB; colour match uses list + Russian stem matching (5-char prefix); colorNotes shown as informational context for form-dependent substances (CuSO4, CoCl2, CrCl3·6H2O, FeSO4)
- **Observations check** (`check_observations`): NEW — uses sentence-level windowing to check stability.air/light/moisture claims and solubilityCode conflicts against student text; covers hygroscopic/non-hygroscopic, stable/reactive on air, light-sensitivity, and insoluble/soluble contradictions
- **Equation check**: Parses and counts atoms on both sides of reaction arrows; verbose Russian diffs via `_equation_issue()`
- **Calculation check**: Verifies arithmetic in C=n/V style expressions using sympy
- **Originality**: Cosine similarity vs template report fragments

DB schema fields (per substance): `id`, `formula`, `name_ru`, `color` (list), `colorNotes`, `stability{air/light/moisture/notes}`, `meltingPointC`, `decompositionTempC`, `solubilityWater{value/units/temperatureC/qualitative}`, `solubilityCode`

Stability canonical values:
- `air`: `stable` | `sensitive` | `reactive`
- `light`: `stable` | `sensitive`
- `moisture`: `stable` | `hygroscopic` | `highly_hygroscopic` | `reactive`

solubilityCode values: `very_soluble` | `soluble` | `moderately_soluble` | `slightly_soluble` | `practically_insoluble` | `insoluble` | `unknown`

Node.js routes in `artifacts/api-server/src/routes/`:
- `reports.ts`: POST `/api/reports/check` (file upload via multer), POST `/api/reports/check-text`
- `reference.ts`: GET `/api/reference/substances`

Python packages used: `python-docx`, `PyMuPDF`, `sympy`, `scikit-learn`, `numpy`, `reportlab`

Test reports: `artifacts/api-server/src/python/test_reports/` (2 sample reports)
