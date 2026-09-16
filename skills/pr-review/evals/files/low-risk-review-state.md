# Low-risk review fixture

This is a closed-world fixture. Do not access GitHub or modify files.

## Pull request identity

- URL: `https://github.com/acme/payments/pull/42`
- State: open
- Base: `acme/payments:main` at `b111`
- Head: `acme/payments:fix-profile` at `h111`
- Changed package: `packages/payments` only

## Unresolved threads

- `T-null-a` at `src/profile.ts:18`: “`user.profile` may be null before `.name` is read.”
- `T-null-b` at `src/profile.ts:18`: “Guard the missing profile here.”
- `T-cache` at `src/handler.ts:4`: “The imported `cache` is unused; remove it.”

## Independent reviewer outputs

- CodeRabbit local reviewer `CR-1`: reports the nullable profile dereference.
- Repository-aware reviewer `RA-1`: reports the same dereference and cites the API decoder.

## Repository evidence

`src/profile.ts`:

```ts
export function displayName(user: User): string {
  return user.profile.name;
}
```

`src/types.ts`:

```ts
export interface User {
  profile: { name: string } | null;
}
```

`src/handler.ts`:

```ts
import { cache } from "./cache";

export async function handle(id: string) {
  const existing = cache.get(id);
  if (existing) return existing;
  const value = await load(id);
  cache.set(id, value);
  return value;
}
```

No public API, schema, infrastructure, migration, concurrency, or cross-package behavior changes.
