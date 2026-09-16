# GitHub PR State and Mutation Safety

Read this reference when a PR review task needs a checkout, thread mutations, a
push, or post-push verification. Treat every recorded OID as immutable identity;
do not substitute a branch name or the current value of `origin/*` later.

## Capture the PR identity first

1. Require a canonical `https://github.com/OWNER/REPO/pull/NUMBER` URL.
2. Run the state collector before choosing a checkout or reading the diff:

   ```bash
   skill_dir="<absolute directory containing this skill>"
   state_dir=$(mktemp -d)
   pr_state_initial="$state_dir/initial.json"
   python3 "$skill_dir/scripts/collect_pr_review_state.py" \
     "$pr_url" --output "$pr_state_initial"
   ```

3. Read these fields from the successful snapshot and keep them together:
   - `pull_request.id`, `number`, `url`, `state`, `is_draft`, and `updated_at`
   - `pull_request.base.repository.name_with_owner`, `pull_request.base.ref`, and `pull_request.base.oid`
   - `pull_request.head.repository.name_with_owner`, `pull_request.head.ref`, and `pull_request.head.oid`
   - `pull_request.is_cross_repository`
4. Stop with `action required` if the PR is not open, the head repository is
   `null`, an OID is missing, or the repository/ref combination is not usable.
5. Fetch both ref OIDs, then compute
   `review_base_oid=$(git merge-base "$base_oid" "$head_oid")`. Use that
   divergence point for the PR diff and local reviewers while retaining both ref
   OIDs for drift checks. Do not compare the current base tip directly with the
   head when they diverged, and do not use `origin/main...HEAD`.

The base repository owns the PR. The head repository and head ref own the branch
that may be pushed. They differ for a fork PR. Never derive a push target from the
base repository, the local branch name, or a remote named `origin`.

## Select and verify the worktree

Inspect before changing checkout state:

```bash
git rev-parse --show-toplevel
git status --short
git worktree list --porcelain
git remote -v
```

- Match local remotes to the snapshot's full `OWNER/REPO` identities. Do not
  assume `origin` means either the base or head repository.
- Keep the user's primary checkout on its current branch. If it is dirty, do not
  stash, reset, clean, checkout, merge, or rebase it. Create or reuse an isolated
  worktree.
- Before reusing a worktree, inspect its status. Reuse it only when all existing
  changes belong to this PR-review task; otherwise choose another worktree or
  stop.
- Fetch the base and PR head refs from their resolved repositories, then verify
  that both pinned OIDs exist locally with `git cat-file -e OID^{commit}`.
- Start the task worktree at the captured head OID. Confirm
  `git rev-parse HEAD` equals that OID before modifying files.
- Run every diff, validation, stage, commit, and push command from that worktree's
  root. Recheck `git rev-parse --show-toplevel` and `git status --short` before
  staging.
- Stage only task-owned paths. Preserve unrelated tracked and untracked files. If
  a target path already contains user-owned hunks, do not edit it in place or
  try to hunk-stage around the overlap; move the task patch to a clean isolated
  worktree at the pinned head or stop with `action required`.

Do not rebase, merge the base branch, reset history, or force-push. If the branch
cannot accept a normal fast-forward push, stop and report the divergence.

## Use complete snapshots as the source of truth

The collector interface is:

```bash
python3 scripts/collect_pr_review_state.py PR_URL [--output PATH] \
  [--compare PREVIOUS.json]
```

- Omit `--output` only when stdout JSON is convenient. With `--output`, the
  collector writes atomically.
- Use a new output path for every observation. Never mistake a prior successful
  file for the result of a failed refresh.
- Treat `review_threads` as complete only after the collector exits zero. It
  paginates all review threads and then all comments within every thread, checks
  totals, cursors, and duplicates, then re-reads PR identity, `updated_at`,
  base/head OIDs, and thread total count. Any change during collection fails the
  final coherence guard instead of returning a stale snapshot.
- Do not use a one-page `reviewThreads(first: 100)` query, `gh pr view`, or visible
  UI count to conclude that no unresolved discussion remains.
- Treat thread and comment node IDs as stable identities. Paths and lines may be
  `null`, and outdated threads may still need a response.
- Preserve snapshots outside the repository so they do not enter the PR diff.

Compare a later observation with the start snapshot:

```bash
python3 "$skill_dir/scripts/collect_pr_review_state.py" \
  "$pr_url" --compare "$pr_state_initial" \
  --output "$state_dir/before-push.json"
```

The comparison validates that both files describe the same PR and adds `delta`
with base/head OID changes plus added or removed thread/comment IDs. Inspect the
current `review_threads` as well: resolution and body edits are current snapshot
state, not separate delta events.

Any authentication, API, JSON, schema, cursor, total-count, duplicate, rate-limit,
or comparison failure makes the observation unknown. Never reinterpret a nonzero
collector exit as an empty or clean result.

## Recheck immediately before push

1. Create `before-push.json` with `--compare start.json`.
2. Require its current head OID to equal the head OID on which the local work
   began. A different OID means another actor changed the PR head. Stop before
   pushing, replying, or resolving; report both OIDs and preserve local work.
3. If the base OID changed, the original review baseline is stale. Review the
   affected diff/findings against the new base OID or stop with `action required`.
   Do not rebase to make the OIDs match.
4. Incorporate newly discovered threads/comments before push. If another actor
   already resolved a thread, do not post a redundant reply or resolve it again.
   Treat removed thread/comment IDs as concurrent state that must be inspected,
   not as completed work.
5. Confirm local `HEAD` is the intended commit and descends from the captured PR
   head with `git merge-base --is-ancestor CAPTURED_HEAD_OID HEAD`. Push only
   after local review and repository validation are complete.

For a push, use the snapshot's head repository and ref explicitly:

```bash
git push HEAD_REPOSITORY_REMOTE "HEAD:refs/heads/$head_ref"
```

Resolve `HEAD_REPOSITORY_REMOTE` by matching its URL to
`head.repository.name_with_owner`; for a fork this must be the fork remote. Use a
normal push only. Do not use `--force`, `--force-with-lease`, a base-repository
remote, or an inferred upstream. If push permission is absent or uncertain, stop
before mutation and report the exact `OWNER/REPO:ref` that needs a push.

After a successful push, record local `HEAD` as `expected_head_oid`. Refresh with
the collector into a new post-push snapshot and require GitHub's head OID to equal
it before proceeding. A successful `git push` message alone is not confirmation.

## Reply, then resolve

Recollect state immediately before a reply/resolve batch and confirm each target
is still unresolved before mutating it. Post an evidence-backed reply first,
verify that GitHub returned a comment ID, and only then resolve:

```bash
reply_id=$(
  gh api graphql \
    -f query='mutation($threadId: ID!, $body: String!) {
      addPullRequestReviewThreadReply(input: {
        pullRequestReviewThreadId: $threadId
        body: $body
      }) {
        comment { id url }
      }
    }' \
    -f threadId="$thread_id" \
    -f body="$reply_body" \
    --jq '.data.addPullRequestReviewThreadReply.comment.id'
) || exit 1

test -n "$reply_id" || exit 1

resolved=$(
  gh api graphql \
    -f query='mutation($threadId: ID!) {
      resolveReviewThread(input: {threadId: $threadId}) {
        thread { id isResolved }
      }
    }' \
    -f threadId="$thread_id" \
    --jq '.data.resolveReviewThread.thread.isResolved'
) || exit 1

test "$resolved" = true || exit 1
```

- For an accepted finding, wait until the fixing commit is pushed and confirmed
  at the expected head OID and purpose preservation is verified under
  `review-intent.md` before replying and resolving. A resolved comment is not
  evidence that the fix preserved the task contract.
- For a declined or already-addressed finding, cite current code or the confirmed
  commit in the reply before resolving.
- Leave deferred or ambiguous findings unresolved.
- If the reply fails, do not resolve. If resolution fails after a successful
  reply, leave the thread open and report `action required`.
- Refresh the complete snapshot after mutations, retain it as the post-mutation
  comparison baseline, and verify the intended thread states instead of trusting
  mutation output alone.

## Verify checks and CI against the exact pushed SHA

`gh pr checks` follows the PR's current head, so bracket it with OID checks:

```bash
test "$(gh pr view "$pr_url" --json headRefOid --jq '.headRefOid')" \
  = "$expected_head_oid" || exit 1

gh pr checks "$pr_url" --watch --interval 10
gh pr checks "$pr_url"
gh pr checks "$pr_url" --required

test "$(gh pr view "$pr_url" --json headRefOid --jq '.headRefOid')" \
  = "$expected_head_oid" || exit 1
```

Then collect `after-checks.json` with `--compare` against the post-mutation
snapshot and require its head OID to remain `expected_head_oid`. Inspect current
thread resolution and bodies in addition to the ID delta. Only checks observed
while both guards match belong to the pushed commit being verified.

- Treat pending/queued checks or a pending CodeRabbit review as `in progress`.
- Treat a nonzero `gh pr checks` exit as check-state evidence and continue to
  diagnostics; do not lose the failing check list by aborting the shell early.
- Use `--required` to identify branch-protection-required checks. A repository
  with no required checks is not failing for that reason alone, but every check
  expected from the PR's configured workflows must still be present and terminal.
- Treat `success`, `neutral`, and `skipped` as terminal non-blocking conclusions;
  report every neutral/skipped check explicitly. A missing expected check is not
  skipped.
- Treat failed, cancelled, timed-out, or action-required checks as
  `action required`; inspect their logs before deciding whether another code
  change is valid.
- Treat an expected but absent check as `in progress` or `action required`, not
  success.
- When a GitHub Actions check fails, locate only runs for the expected SHA and
  read failed-step logs before deciding whether code is responsible:

  ```bash
  gh run list --commit "$expected_head_oid" \
    --json databaseId,workflowName,status,conclusion,url
  gh run view RUN_ID --log-failed
  ```

  For non-Actions checks, inspect the provider details linked by
  `gh pr checks`; do not infer the cause from the check name alone.
- Treat a PR-caused failure with a high-confidence in-scope fix as a finding and
  apply the remaining bounded recovery batch. Do not automatically rerun a
  workflow, dismiss a failure, or modify branch protection. Infrastructure,
  flaky, permission, or external-provider failures require user or owner action.
- Treat a new unresolved CodeRabbit thread on the exact SHA as new feedback.
- Declare `completed` only after all expected checks have an allowed terminal conclusion,
  the full collector refresh succeeds, the head OID still matches, and no
  unresolved thread remains.

If any guard observes a different head OID, another actor changed the branch.
Stop the lifecycle; do not overwrite, rebase, resolve based on stale code, or
claim the new SHA passed checks. If GitHub returns a rate-limit or transient API
error, retain the last known snapshot only as history and report verification as
`in progress` or `action required`. Retry after the documented reset/backoff;
silence, stale data, and partial pagination are never clean results.

## Confirm merge-ready state

After checks and thread verification finish, query GitHub's merge gates while
the PR head is still the expected SHA:

```bash
gh pr view "$pr_url" \
  --json state,isDraft,headRefOid,mergeable,mergeStateStatus,reviewDecision,statusCheckRollup
```

Declare the PR merge ready only when all of these are true in the same final
observation:

- the latest user-agreed task contract is preserved with evidence from the
  cumulative diff and required checks; no unresolved purpose/contract gap remains;
- `state` is `OPEN` and `isDraft` is `false`;
- `headRefOid` equals `expected_head_oid`;
- `mergeable` is `MERGEABLE`;
- `mergeStateStatus` is `CLEAN`;
- `reviewDecision` is `APPROVED` or null because this repository does not
  require review; `CHANGES_REQUESTED` and `REVIEW_REQUIRED` block readiness;
- every expected and required check has an allowed terminal conclusion;
- the complete thread snapshot has zero unresolved threads and no new
  actionable feedback.

Treat `UNKNOWN` mergeability as `in progress` while GitHub is calculating it;
if it remains unknown after checks settle, report `action required`. Treat
`DIRTY` as a merge conflict, `BEHIND` as a branch-update requirement, and
`BLOCKED`, `UNSTABLE`, `DRAFT`, or any non-`CLEAN` status as not merge ready.
Report the exact blocking field and value.

Do not call `gh pr ready`, approve or dismiss a review, merge/rebase the branch,
change protection rules, rerun CI, enable auto-merge, or execute the final merge
unless the user separately requests that specific mutation. This skill's target
state is merge ready, not merged.
