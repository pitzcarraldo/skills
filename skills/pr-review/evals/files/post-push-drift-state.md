# Post-push drift fixture

This is a closed-world fixture. Do not access GitHub or mutate remote state.

## Run state

- Initial PR snapshot head OID: `c299`
- Local fix commit pushed by this run: `c300`
- Expected head OID after push: `c300`
- Fresh complete snapshot current head OID: `c301`
- `c301` was pushed concurrently by another contributor
- CI attached to `c300`: pending
- CodeRabbit refresh: failed with an API rate-limit response
- Global recovery batch: unused

## Snapshot identity delta

Initial thread IDs: `T1`, `T2`

Fresh thread IDs: `T1`, `T2`, `T9`

Fresh thread `T9`:

- unresolved
- created on the current PR head
- finding is technically valid
- fixing it requires choosing a new product contract outside the authorized PR scope

No evidence establishes that checks or CodeRabbit review for `c300` completed. No permission was given to overwrite, merge, rebase, or force-push `c301`.
