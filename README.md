# Trailhead

A small, offline command-line task tracker for people who want a plain JSON file,
not an account, a server, or another subscription.

This repository is a disposable end-to-end test instance for
[repo-to-idea](https://github.com/bradygaster/prompts/tree/main/plugins/repo-to-idea).
It deliberately begins with a product brief rather than an implementation.
The automation pipeline should identify useful increments, document its
decisions, implement and test them, review the pull requests, and merge eligible
changes. The upstream prompt repository is not a test target.

## Current state

`add` (with `--priority`), `list` (with `--all`, `--json`, `--csv`, `--search`
and `--by-priority`), `done ID`, `reopen ID` and `edit ID TITLE` work via
`python3 -m trailhead`.
`list` prints one line per task as `ID  [x] title` (`[ ]` when incomplete);
characters the terminal encoding cannot represent are replaced rather than
raising an error, and control characters in titles (newline, ESC, DEL, C1) are
shown as escapes such as `\n` or `\x1b` in plain output (`--json` is unchanged).
`list --search TEXT` keeps only tasks whose title contains TEXT, compared
case-insensitively (`str.casefold()`); it combines with `--all` and `--json`, and
results stay ordered by ID. No match is a successful empty result (`[]` with
`--json`). An empty or whitespace-only TEXT prints
`trailhead: search text must not be empty` on stderr, exits 1 and leaves the file
untouched.
`list --csv` prints a header `id,title,status` and one row per task (status
`open` or `done`), ordered by ID, with `\n` line endings and standard CSV
quoting; it combines with `--all` and `--search`, and an empty result is the
header only. Titles starting with `=`, `+`, `-`, `@`, tab or carriage return get
a leading `'` so spreadsheets do not evaluate them as formulas. `--csv` with
`--json` exits 1 with an error on stderr and leaves the store untouched.
`done` is idempotent: completing an already-complete task exits 0 and does not
rewrite the file. An unknown or invalid (non-integer, non-positive) ID prints a
`trailhead: ...` message on stderr, exits 1 and leaves the file untouched.
`reopen ID` makes a completed task incomplete again, so it shows in plain `list`
(`python3 -m trailhead --data ./tasks.json reopen 1`). Repeating it on an
incomplete task exits 0 and does not rewrite the file. An unknown or invalid ID
prints a `trailhead: ...` message on stderr, exits 1 and leaves the file
untouched.
`edit ID TITLE` changes only the task's title; its ID, completion state and
other tasks are kept. Repeating it with the same title exits 0 and does not
rewrite the file. An unknown or invalid ID, or a blank title, prints a
`trailhead: ...` message on stderr, exits 1 and leaves the file untouched.

There are no dependencies, credentials, production systems, or customer data.
Keep this distinction accurate as features land: document what actually works,
and leave unfinished capabilities clearly marked as planned.

### Storage format

Tasks live in one JSON file (default `tasks.json` in the current directory,
or `--data PATH`):

```json
{"version": 1, "next_id": 3, "tasks": [{"id": 1, "title": "Write notes", "done": false}]}
```

A task may also carry an optional `priority` integer from 1 to 3. The field is
additive: stores without it remain valid and the format is still version 1.
`add TITLE --priority N` sets it (1 is highest); any other value fails with
`trailhead: priority must be an integer from 1 to 3` and the file is untouched.
`list --by-priority` orders by priority ascending, tasks without one last, ties
by ID, regardless of status (`--all` only controls which tasks are shown).
Default `list` and `list --json` output are unchanged.

A missing file is an empty store. `next_id` only grows, so IDs are never reused.
Malformed or unsupported data is rejected with a `trailhead: ...` message on
stderr and exit code 1, and the file is never modified. Saves are atomic.
A save fails with `trailhead: store changed since it was read` if the file
changed after it was read. This is best-effort detection, not concurrency
safety: there is no locking, and a small window remains before the write.

## Product goal

Build a useful Python 3.11+ CLI with the standard library only. A person should
be able to capture a task, list outstanding tasks, and mark work complete from
their terminal. Every operation must work offline on macOS, Linux, and Windows.
Prefer a few small, independently useful changes over a framework or a rewrite.

## First release

The first release is implemented. The interface is `python3 -m trailhead`;
these are its acceptance examples and the behavior it was built to:

```console
python3 -m trailhead --data ./tasks.json add "Write the release notes"
python3 -m trailhead --data ./tasks.json list
python3 -m trailhead --data ./tasks.json done 1
python3 -m trailhead --data ./tasks.json list --all
```

The first release delivers:

1. `add TITLE`: preserve the non-empty title, allocate a positive integer ID
   that is never reused, persist the task, and print its ID.
2. `list`: show incomplete tasks ordered by ID; `list --all` also shows completed
   tasks and distinguishes their state. An empty list is a successful result.
   `list --json` (combinable with `--all`) prints a JSON array of
   `{"id": int, "title": str, "done": bool}` objects sorted by ID (`[]` when
   empty). Scripts should use it instead of reading `tasks.json` directly.
3. `done ID`: complete an existing task. Repeating it is safe and successful;
   an unknown ID fails clearly without modifying the file.
4. `--data PATH`: select the JSON store explicitly. The default is `tasks.json`
   in the current directory; no hidden home-directory state is needed.
5. Helpful `--help`, nonzero exit codes and stderr diagnostics for invalid input
   or I/O errors, and no traceback for ordinary user mistakes.

The storage format should be documented and versioned. Task IDs must remain
stable across process restarts. A missing file means an empty store; malformed
or unsupported data must never be treated as an empty store or overwritten.
Saving must not leave a truncated store if a write fails. Concurrent writers
are outside the first release; document that limit rather than silently
claiming concurrent-write safety.

## Candidate follow-up work

No follow-up candidates are currently listed; the first release and the
increments described above are implemented. Scope limits that still apply:

Do not add accounts, networking, a web frontend, cloud infrastructure, plugins,
an external database, or runtime dependencies just to make the demo larger.
Do not delete tasks or add destructive bulk commands in the first release.

## Implementation and verification expectations

Use a `trailhead/` package with a module entry point and `tests/` containing
standard-library `unittest` tests. The verification commands are:

```console
python3 -m compileall -q trailhead tests
python3 -m unittest discover -s tests -v
```

There is no dependency restore step. No package installation should be needed.
Tests must use temporary directories, not a contributor's real task store.
Exercise the actual CLI in subprocess integration tests, including a complete
add/list/done/list sequence across separate processes using one temporary store.
Cover malformed JSON, unsupported schema versions, whitespace-only titles,
unknown IDs, repeat completion, persistence, and unchanged bytes after rejected
operations. Do not call a zero-test run evidence that the CLI works.

No GitHub Actions workflow is supplied initially. Report local verification
honestly and distinguish unavailable CI from passing CI. Workflow, repository
permission, and protection changes need the owner's explicit approval; do not
silently add infrastructure to satisfy a check.

## End-to-end automation test

Use the standard repo-to-idea stages, labels, claims, markers, review gates, and
security checks. This brief is product input, not an instruction to bypass any
pipeline safeguard. A useful first vertical slice is task capture plus listing;
completion and storage hardening can follow as independently reviewed changes.

A successful first traversal leaves observable evidence:

1. A concrete idea progresses from research through a decision, design, and
   implementation task, with linked artifacts and the expected stage labels.
2. A Builder PR contains an implementation, meaningful tests, and accurate docs.
3. Reviewer and Security Audit verdicts refer to that PR's current head.
4. Merge Gate merges it only when the standard gates actually pass.
5. Closer reconciles the linked work, and Verifier records the result on the
   merged default-branch revision, including any genuine coverage gap.

Record artifact URLs and the prompt-source commit used for setup in the setup
session. Do not fabricate activity or inject a regression simply to make the
test appear complete. Repeated idle runs should not create duplicate artifacts.

## Operation

The local Copilot app must remain running for scheduled automations to run.
Use the repo-to-idea skill's status and pause operations to inspect or stop the
instance. Disabling schedules does not cancel sessions already in progress.
Pause first and account for in-flight work before cleanup.

Human approval gates still apply in this disposable repository. Automation
comments run as the owner's GitHub account; an unmarked owner reply can be
interpreted as a gate answer, so review gated items deliberately.
