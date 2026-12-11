# Git Rules

Conventions for this repository. Commit messages follow the
[Udacity Git Commit Message Style Guide](https://udacity.github.io/git-styleguide/),
with the project-specific rules below.

---

## 1. Commit messages

### 1.1 Structure

A commit message has three parts, separated by blank lines: a **title**, an optional **body** and an optional **footer**.

```
type: Subject

body

footer
```

### 1.2 Type

The title starts with **exactly one** of these types:

| Type | Use for |
|---|---|
| `feat` | A new feature |
| `fix` | A bug fix |
| `docs` | Changes to documentation |
| `style` | Formatting, missing semicolons, etc.; no code change |
| `refactor` | Refactoring production code |
| `test` | Adding tests or refactoring tests; no production code change |
| `chore` | Build tasks, package manager configs, etc.; no production code change |

No other types (`perf`, `ci`, `build`, `wip`, …). How this project maps cases that could go either way:

| Change | Type |
|---|---|
| Dockerfile, compose files, entrypoint, CI workflow, pre-commit, requirements | `chore` |
| Performance improvement with no change in behaviour | `refactor` |
| Committed data file the app needs (e.g. `stations_geocoded.csv`) | `feat` |
| Formatting only (ruff format) | `style` |
| ADRs, README, plan, Postman collection | `docs` |
| A change that includes its own tests | the production type (`feat`/`fix`/`refactor`) |

### 1.3 Subject

- **50 characters or fewer** (not counting `type: `).
- Starts with a **capital letter**.
- **Doesn't end with a period.**
- **Imperative mood**: describe what the commit *does*: `Add`, `Fix`, `Change`, not `Added`, `Fixes` or `Changing`.
  Check: *"If applied, this commit will ___"*.

| Good | Bad |
|---|---|
| `feat: Add route plan endpoint` | `feat: added route plan endpoint.` |
| `fix: Reject locations outside contiguous US` | `fix: Fixes bug` |
| `chore: Add compose stack with PostGIS service` | `update docker stuff` |

### 1.4 Body (optional)

- Only when the commit needs explaining.
- A **blank line** after the title is required.
- Wrap lines at **72 characters**.
- Explain **what and why**, not how (the code shows how). Mention side effects or anything surprising.
- Bullet points are fine: `-` with one leading space.

### 1.5 Footer (optional)

For issue tracker references only:
```
Resolves: #123
See also: #456, #789
```

### 1.6 No AI attribution

- **Never** add `Co-Authored-By:` trailers for Claude or any other AI tool.
- Don't mention AI tools in commit messages, PR titles or PR descriptions (no "Generated with …" lines).

### 1.7 Example

```
feat: Find stations near route with PostGIS

Split the simplified route into ~50 mile segments and OR a dwithin
filter per segment. A single long diagonal line has a bounding box
covering half the country, which defeats the GiST index; segments
keep the index selective (BitmapOr across ~40 index scans).

Mile markers are computed in Python, not ST_LineLocatePoint, because
the latter measures in degrees and skews results on long routes.
```

---

## 2. Branches

### 2.1 Naming

```
<type>/<YYYY-MM-DD>/<short-descriptor>
```

- `type`: one of the commit types in §1.2: the main kind of work on the branch.
- `YYYY-MM-DD`: the date the branch is **created**.
- `short-descriptor`: lowercase **kebab-case**, 2–5 words, no ticket numbers or personal names.

Examples:
```
docs/2026-12-11/project-planning
chore/2026-12-12/docker-geodjango-setup
feat/2026-12-13/corridor-query
fix/2026-12-14/entrypoint-line-endings
```

### 2.2 Branch rules

- `main` must always build, pass the tests and run. **No direct commits to `main`**; everything goes through a branch and a pull request.
- One branch per piece of work. Keep branches short-lived (ideally under a day).
- Branch from the latest `main`. Before opening a PR, **rebase on `main`** (`git pull --rebase origin main`), don't merge `main` in.
- Delete the branch after it's merged.

---

## 3. Commits

- **Atomic:** one logical change per commit, so it can be reverted cleanly.
- **Green at every commit:** tests and `ruff check` pass on each commit, not only at the tip of the branch.
- Clean up history **before** pushing a PR (`git rebase -i` locally to squash "fix typo" commits into the commit they belong to). Never rewrite history on `main`.
- **Never commit:** `.env`, API keys, secrets, `__pycache__`, local database dumps, IDE folders, or `scripts/.geocode_cache.json` unless that's an explicit decision.
- **Intentionally committed:** `stations/data/stations_geocoded.csv`, the data quality report, recorded test fixtures, `docs/perf/` evidence.
- Line endings: `.gitattributes` enforces LF for `*.sh` (and other text files).

---

## 4. Pull requests

- **PR title** = the same format as a commit title: `type: Subject` (50 characters or fewer, imperative).
- **PR description:** what and why, how it was tested, notes for the reviewer. No AI attribution (§1.6).
- CI must be green before merging.
- **Merge strategy: "Rebase and merge"**, so `main` has a linear history that keeps every meaningful commit. Use squash only when a branch's commits can't be cleaned up.
- Commits from Claude Code (or any AI tool) follow the same rules: no `Co-Authored-By` or "Generated with" lines.

---

## 5. Quick checklist

- [ ] Branch is `type/YYYY-MM-DD/short-descriptor`
- [ ] Each title is `type: Subject`, the subject is 50 characters or fewer, imperative, capitalised, no period
- [ ] Body (if any) explains what and why, wrapped at 72 characters
- [ ] Tests and ruff pass at every commit
- [ ] No secrets, no AI attribution
- [ ] Rebased on `main`, PR title follows the commit format
