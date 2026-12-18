# Deployment

## What "deploy" means here

The IB Client Portal Gateway must run on the same machine as the browser session that logs into
Interactive Brokers. That rules out a cloud deployment of the full stack, so deployment means two
things:

1. **A verified production build** — the React bundle compiled into `web/` and served by FastAPI
   itself, so the entire app runs from one process on `:8000`.
2. **A self-contained package** — `ib-dashboard-deploy.zip`, containing the backend, the built UI
   and the vendored IB Gateway, ready to unzip and run on another Windows machine.

Plus a pushed commit, so the source of truth stays in git.

---

## One command

```powershell
.\deploy.bat
```

Or with flags:

```powershell
.\deploy.ps1 -m "Fix delta calculation"   # commit message up front
.\deploy.ps1 -NoPush                      # build, test and package only
.\deploy.ps1 -SkipTests                   # skip the test phase
.\deploy.ps1 -NoZip                       # skip packaging
.\deploy.ps1 -Force                       # no prompts (unattended)
```

Every phase is a hard gate. Any failure exits non-zero and **nothing is committed or pushed**.

---

## The seven phases

### 1. Preflight

- `python`, `node`, `npm`, `git` on PATH
- `main.py`, `App.jsx`, `package.json`, `requirements.txt`, `init_db.py` present
- `.gitignore` exists
- **No `*.db` file tracked by git.** SQLite files hold live position data; if one is tracked the
  deploy stops with the fix (`git rm --cached <file>`)
- `import main` succeeds

### 2. Tests

- `tests/test_integration.py` — schema migration, reconciliation, and `/refresh` against a fake
  IB Gateway (15 tests), no server required
- `tests/test_api.py` — 10 API tests against a live backend. If nothing is listening on `:8000`
  the script starts a temporary uvicorn, waits for `/health`, runs the suite, then kills it.
  Skipped with a warning if `requests` is not installed.

Neither suite needs the IB Gateway — all 25 tests pass with it down (the integration suite
fakes the gateway in-process). If your dev backend is already
running on `:8000`, the API tests run against it instead of a temporary one; stop it first so the
database restore below isn't fighting an open connection.

`ib_positions.db` is copied to `%TEMP%` before this phase and restored in a `finally` block. The
API tests write a throwaway `DU123456` account, and a deploy must never mutate live data.

### 3. Frontend build

`npm run build` → `web/`. Then the built JS is checked for a hardcoded `http://localhost:8000`.
The production bundle must resolve its API base to a relative `/api` (see `App.jsx:6`) — an
absolute URL would break the package the moment it ran on another host.

### 4. Smoke test

Starts uvicorn on `:8010` against the real build and asserts:

- `GET /health` → `200`
- `GET /` → `200` and the response contains the React shell (`<div id="root">`)

This is what proves the `StaticFiles` mount in `main.py` is still wired correctly and still
ordered *after* the API routes.

### 5. Package

`ib-dashboard-deploy.zip` — roughly 12 MB:

| Included | Excluded |
|---|---|
| `main.py`, `init_db.py`, `requirements.txt` | `node_modules/` |
| `web/` (built UI) | `App.jsx`, `src/` (source) |
| `dist/`, `build/`, `root/`, `bin/`, `doc/` (gateway) | `*.db` (account data) |
| `run.bat`, `run.ps1`, `_launch_gateway.bat` | `tests/`, `design/` |
| `README.md`, `DEPLOYMENT.md`, `CHANGELOG.md` | logs, `.vertx/` |

### 6. Commit

`git add -A`, shows `git status --short`, prompts for a message (default `Deploy`). Skipped
cleanly when the working tree already matches HEAD.

### 7. Push

Prints the branch, remote and commits-ahead count, then **prompts `y/N`**. Answering anything else
leaves the commit local. `-Force` skips the prompt; `-NoPush` skips the phase.

---

## Installing on a target machine

1. Copy `ib-dashboard-deploy.zip` across and unzip it.
2. Install **Java 11+** and **Python 3.11+**. Node.js is **not** needed — the UI ships pre-built.
3. Make sure `java -version` works in a new terminal. `_launch_gateway.bat` uses the `java` on
   PATH; if it isn't on PATH, set `IB_JAVA` to the full path of `java.exe` instead.
4. Run it:
   ```powershell
   .\run.bat
   ```
   With no `App.jsx` beside it and a `web/index.html` present, `run.ps1` detects the package and
   switches to **packaged mode**: it implies `-Prod`, checks only for Python, installs the Python
   packages if FastAPI is missing, skips npm and the Vite build, and serves the shipped `web/`.
   Add `-SkipInstall` on later runs to skip the dependency check.
5. Open **https://localhost:5000**, accept the certificate, log in to IB.
6. Open **http://localhost:8000** — the dashboard.

The database is created empty on first launch. Click **Refresh** to pull positions from IB.
An existing pre-v2 database is migrated on first start; the original is kept as
`ib_positions.db.pre-v2.bak`.

> To move your position history to the new machine, copy `ib_positions.db` across separately —
> the zip deliberately excludes it.

---

## Rollback

Nothing is destructive, so rollback is just git:

```powershell
git log --oneline -5
git revert <sha>          # undo a pushed commit
.\deploy.ps1 -m "Revert"  # rebuild, re-verify and push the revert
```

The local database is untouched by deploys, so a rollback never loses position history.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `FAIL SQLite files hold live position data` | A `.db` file is tracked by git | `git rm --cached ib_positions.db ib_cache.db` |
| `FAIL bundle hardcodes http://localhost:8000` | The API base in `App.jsx` was changed back to an absolute URL | Restore the `import.meta.env.DEV` fallback |
| `FAIL / did not serve the built frontend` | The `StaticFiles` mount was removed, or mounted before the API routes | It must stay at the **bottom** of `main.py` |
| `FAIL temporary backend never became healthy` | Port 8000 busy, or `main.py` throws on import | `python -c "import main"` to see the traceback |
| `WARN 'requests' not installed` | Dev deps missing | `pip install -r requirements-dev.txt` |
| API tests fail on a fresh clone | No database yet | `python init_db.py` |
| Gateway window closes immediately / `localhost:5000` refused | Java not on PATH | `where java`; install Java 11+ or set `IB_JAVA` |
