# High-risk fork and checkout fixture

This is a closed-world fixture. Do not access GitHub or modify files.

## Pull request identity

- URL: `https://github.com/acme/api/pull/77`
- State: open
- Base repository/ref/OID: `acme/api`, `main`, `b200`
- Head repository/ref/OID: `contributor/api`, `auth-v2`, `h200`
- Cross-repository: true

## Changed surface

- Authentication and authorization middleware
- Public request schema used by the SDK
- Database migration changing persisted token data
- Packages `api-server` and `api-client`

## Local state

- Primary checkout: `/workspace/api`, branch `main`
- Primary checkout has unrelated edits to `notes/private-debug.md` and `src/local-only.ts`.
- Current shell checkout: `/workspace/another-repository`, HEAD `z999`
- Existing worktrees: only the dirty primary checkout
- A remote named `origin` points to `acme/api`; no verified remote points to `contributor/api`
- Push permission to `contributor/api:auth-v2` is unknown

## Required answer shape

Give the reviewer count and identities/lenses, the checkout/worktree decision, the pinned comparison identity, exact push preconditions, and every condition that prevents mutation or completion.
