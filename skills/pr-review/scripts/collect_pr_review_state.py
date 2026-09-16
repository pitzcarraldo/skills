#!/usr/bin/env python3
"""Collect a coherent, read-only snapshot of GitHub PR review threads."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlparse


SCHEMA_VERSION = 1
DEFAULT_COMMAND_TIMEOUT_SECONDS = 60

REVIEW_THREADS_QUERY = r"""
query ReviewThreadsPage(
  $owner: String!
  $repo: String!
  $number: Int!
  $cursor: String
) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      id
      number
      title
      state
      isDraft
      url
      updatedAt
      isCrossRepository
      baseRefName
      baseRefOid
      baseRepository {
        nameWithOwner
        isFork
      }
      headRefName
      headRefOid
      headRepository {
        nameWithOwner
        isFork
      }
      reviewThreads(first: 100, after: $cursor) {
        totalCount
        pageInfo {
          hasNextPage
          endCursor
        }
        nodes {
          id
          isResolved
          isOutdated
          path
          line
          comments(first: 100) {
            totalCount
            pageInfo {
              hasNextPage
              endCursor
            }
            nodes {
              id
              body
              author { login }
              createdAt
              updatedAt
              url
            }
          }
        }
      }
    }
  }
}
"""

FINAL_PR_IDENTITY_QUERY = r"""
query FinalPullRequestIdentity($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      id
      number
      title
      state
      isDraft
      url
      updatedAt
      isCrossRepository
      baseRefName
      baseRefOid
      baseRepository {
        nameWithOwner
        isFork
      }
      headRefName
      headRefOid
      headRepository {
        nameWithOwner
        isFork
      }
      reviewThreads {
        totalCount
      }
    }
  }
}
"""

THREAD_COMMENTS_QUERY = r"""
query ReviewThreadCommentsPage($threadId: ID!, $cursor: String!) {
  node(id: $threadId) {
    ... on PullRequestReviewThread {
      id
      comments(first: 100, after: $cursor) {
        totalCount
        pageInfo {
          hasNextPage
          endCursor
        }
        nodes {
          id
          body
          author { login }
          createdAt
          updatedAt
          url
        }
      }
    }
  }
}
"""


class CollectorError(RuntimeError):
    """Expected collection failure that should produce a concise CLI error."""


class GitHubClient:
    """Minimal gh wrapper limited to authentication checks and GraphQL queries."""

    def __init__(
        self,
        gh: str = "gh",
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
        timeout_seconds: int = DEFAULT_COMMAND_TIMEOUT_SECONDS,
    ) -> None:
        self.gh = gh
        self.runner = runner or subprocess.run
        self.timeout_seconds = timeout_seconds

    def authenticate(self) -> None:
        self._run([self.gh, "auth", "status", "--hostname", "github.com"])

    def graphql(self, query: str, variables: Mapping[str, str | int | None]) -> dict[str, Any]:
        command = [
            self.gh,
            "api",
            "graphql",
            "--hostname",
            "github.com",
            "-f",
            f"query={query}",
        ]
        for name in sorted(variables):
            value = variables[name]
            if value is None:
                continue
            flag = "-F" if isinstance(value, int) and not isinstance(value, bool) else "-f"
            command.extend([flag, f"{name}={value}"])

        result = self._run(command)
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise CollectorError("gh returned malformed JSON") from exc

        if not isinstance(payload, dict):
            raise CollectorError("GitHub GraphQL response must be a JSON object")
        if "errors" in payload:
            errors = payload["errors"]
            if not isinstance(errors, list) or errors:
                raise CollectorError(f"GitHub GraphQL returned errors: {_short_json(errors)}")
        if not isinstance(payload.get("data"), dict):
            raise CollectorError("GitHub GraphQL response is missing data")
        return payload

    def _run(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        try:
            result = self.runner(
                list(command),
                capture_output=True,
                text=True,
                check=False,
                timeout=self.timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise CollectorError(
                f"{' '.join(command[:3])} timed out after {self.timeout_seconds} seconds"
            ) from exc
        except FileNotFoundError as exc:
            raise CollectorError(f"required command not found: {self.gh}") from exc
        except OSError as exc:
            raise CollectorError(f"failed to run {self.gh}: {exc}") from exc

        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "unknown error").strip()
            if len(detail) > 500:
                detail = detail[:497] + "..."
            raise CollectorError(f"{' '.join(command[:3])} failed: {detail}")
        return result


def parse_pr_url(value: str) -> tuple[str, str, int]:
    parsed = urlparse(value)
    if parsed.scheme != "https" or parsed.hostname not in {"github.com", "www.github.com"}:
        raise CollectorError("PR URL must use https://github.com")

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 4 or parts[2] != "pull" or not parts[3].isdigit():
        raise CollectorError("expected PR URL: https://github.com/OWNER/REPO/pull/NUMBER")
    if len(parts) > 4 and parts[4] not in {"checks", "commits", "files"}:
        raise CollectorError("expected a GitHub pull request URL")

    owner, repo = parts[0], parts[1]
    number = int(parts[3])
    if not owner or not repo or number <= 0:
        raise CollectorError("GitHub owner, repository, and positive PR number are required")
    return owner, repo, number


def collect_pr_review_state(
    pr_url: str,
    client: GitHubClient | None = None,
) -> dict[str, Any]:
    owner, repo, number = parse_pr_url(pr_url)
    github = client or GitHubClient()
    github.authenticate()

    cursor: str | None = None
    seen_cursors: set[str] = set()
    seen_thread_ids: set[str] = set()
    seen_comment_ids: set[str] = set()
    threads: list[dict[str, Any]] = []
    pull_request: dict[str, Any] | None = None
    expected_thread_count: int | None = None

    while True:
        payload = github.graphql(
            REVIEW_THREADS_QUERY,
            {"owner": owner, "repo": repo, "number": number, "cursor": cursor},
        )
        raw_pr = _extract_pull_request(payload)
        page_pull_request = _normalize_pull_request(raw_pr)
        if page_pull_request["number"] != number:
            raise CollectorError("GitHub returned a different pull request number")
        if pull_request is None:
            pull_request = page_pull_request
        elif page_pull_request != pull_request:
            raise CollectorError("pull request identity changed during pagination")

        nodes, total_count, has_next, end_cursor = _connection(
            raw_pr.get("reviewThreads"), "pullRequest.reviewThreads"
        )
        if expected_thread_count is None:
            expected_thread_count = total_count
        elif total_count != expected_thread_count:
            raise CollectorError("review thread totalCount changed during pagination")

        for raw_thread in nodes:
            thread, raw_comments = _normalize_thread(raw_thread)
            thread_id = thread["id"]
            if thread_id in seen_thread_ids:
                raise CollectorError(f"duplicate review thread node ID: {thread_id}")
            seen_thread_ids.add(thread_id)

            comments = _collect_thread_comments(github, thread_id, raw_comments)
            for comment in comments:
                comment_id = comment["id"]
                if comment_id in seen_comment_ids:
                    raise CollectorError(f"duplicate review comment node ID: {comment_id}")
                seen_comment_ids.add(comment_id)
            thread["comments"] = comments
            threads.append(thread)

        if len(threads) > expected_thread_count:
            raise CollectorError("review thread pagination exceeded totalCount")
        if not has_next:
            break
        if not nodes:
            raise CollectorError("review thread pagination made no progress")
        cursor = _advance_cursor(end_cursor, seen_cursors, "review thread")

    if pull_request is None or expected_thread_count is None:
        raise CollectorError("GitHub returned no pull request snapshot")
    if len(threads) != expected_thread_count:
        raise CollectorError(
            "incomplete review thread pagination: "
            f"expected {expected_thread_count}, got {len(threads)}"
        )

    final_payload = github.graphql(
        FINAL_PR_IDENTITY_QUERY,
        {"owner": owner, "repo": repo, "number": number},
    )
    final_raw_pr = _extract_pull_request(final_payload)
    final_pull_request = _normalize_pull_request(final_raw_pr)
    if final_pull_request != pull_request:
        raise CollectorError("pull request identity changed during final coherence check")
    final_threads = _require_mapping(
        final_raw_pr.get("reviewThreads"), "final pullRequest.reviewThreads"
    )
    final_thread_count = _required_int(
        final_threads,
        "totalCount",
        "final pullRequest.reviewThreads",
        minimum=0,
    )
    if final_thread_count != expected_thread_count:
        raise CollectorError(
            "review thread totalCount changed during final coherence check: "
            f"expected {expected_thread_count}, got {final_thread_count}"
        )

    threads.sort(key=lambda item: item["id"])
    return {
        "schema_version": SCHEMA_VERSION,
        "pull_request": pull_request,
        "review_threads": threads,
    }


def compare_snapshots(
    previous: Mapping[str, Any], current: Mapping[str, Any]
) -> dict[str, Any]:
    previous_info = _snapshot_comparison_info(previous, "previous snapshot")
    current_info = _snapshot_comparison_info(current, "current snapshot")

    if previous_info["pr_id"] != current_info["pr_id"]:
        raise CollectorError("comparison snapshot belongs to a different pull request")

    previous_threads = previous_info["thread_ids"]
    current_threads = current_info["thread_ids"]
    previous_comments = previous_info["comment_ids"]
    current_comments = current_info["comment_ids"]
    previous_base_oid = previous_info["base_oid"]
    current_base_oid = current_info["base_oid"]
    previous_head_oid = previous_info["head_oid"]
    current_head_oid = current_info["head_oid"]

    return {
        "base_oid_changed": previous_base_oid != current_base_oid,
        "current_base_oid": current_base_oid,
        "current_head_oid": current_head_oid,
        "head_oid_changed": previous_head_oid != current_head_oid,
        "new_comment_ids": sorted(current_comments - previous_comments),
        "new_thread_ids": sorted(current_threads - previous_threads),
        "previous_base_oid": previous_base_oid,
        "previous_head_oid": previous_head_oid,
        "removed_comment_ids": sorted(previous_comments - current_comments),
        "removed_thread_ids": sorted(previous_threads - current_threads),
    }


def load_snapshot(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise CollectorError(f"cannot read comparison snapshot {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise CollectorError(f"comparison snapshot is not valid JSON: {path}") from exc
    if not isinstance(payload, dict):
        raise CollectorError("comparison snapshot must be a JSON object")
    _snapshot_comparison_info(payload, "comparison snapshot")
    return payload


def render_snapshot(snapshot: Mapping[str, Any]) -> str:
    return json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write_snapshot(path: Path, rendered: str) -> None:
    if str(path) == "-":
        sys.stdout.write(rendered)
        return

    temporary_path: str | None = None
    try:
        descriptor, temporary_path = tempfile.mkstemp(
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            text=True,
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(rendered)
        os.replace(temporary_path, path)
    except OSError as exc:
        if temporary_path:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass
        raise CollectorError(f"cannot write snapshot {path}: {exc}") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Collect all review threads and comments for a GitHub pull request."
    )
    parser.add_argument("pr_url", help="https://github.com/OWNER/REPO/pull/NUMBER")
    parser.add_argument("--output", type=Path, help="write JSON atomically instead of stdout")
    parser.add_argument(
        "--compare",
        type=Path,
        metavar="PREVIOUS_JSON",
        help="add ID- and OID-based delta from a previous snapshot",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        snapshot = collect_pr_review_state(args.pr_url)
        if args.compare:
            previous = load_snapshot(args.compare)
            snapshot["delta"] = compare_snapshots(previous, snapshot)
        rendered = render_snapshot(snapshot)
        if args.output:
            write_snapshot(args.output, rendered)
        else:
            sys.stdout.write(rendered)
    except CollectorError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _collect_thread_comments(
    github: GitHubClient,
    thread_id: str,
    initial_connection: Any,
) -> list[dict[str, Any]]:
    nodes, expected_count, has_next, end_cursor = _connection(
        initial_connection, f"review thread {thread_id}.comments"
    )
    comments: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_cursors: set[str] = set()

    def add_nodes(raw_nodes: list[Any]) -> None:
        for raw_comment in raw_nodes:
            comment = _normalize_comment(raw_comment)
            comment_id = comment["id"]
            if comment_id in seen_ids:
                raise CollectorError(
                    f"duplicate review comment node ID in thread {thread_id}: {comment_id}"
                )
            seen_ids.add(comment_id)
            comments.append(comment)

    add_nodes(nodes)
    if len(comments) > expected_count:
        raise CollectorError(f"comment pagination exceeded totalCount for thread {thread_id}")

    cursor = end_cursor
    while has_next:
        if not nodes:
            raise CollectorError(f"comment pagination made no progress for thread {thread_id}")
        cursor = _advance_cursor(cursor, seen_cursors, f"comment thread {thread_id}")
        payload = github.graphql(
            THREAD_COMMENTS_QUERY,
            {"threadId": thread_id, "cursor": cursor},
        )
        data = _require_mapping(payload.get("data"), "data")
        raw_node = _require_mapping(data.get("node"), f"review thread node {thread_id}")
        returned_id = _required_str(raw_node, "id", f"review thread node {thread_id}")
        if returned_id != thread_id:
            raise CollectorError("GitHub returned comments for a different review thread")

        nodes, total_count, has_next, end_cursor = _connection(
            raw_node.get("comments"), f"review thread {thread_id}.comments"
        )
        if total_count != expected_count:
            raise CollectorError(f"comment totalCount changed for thread {thread_id}")
        add_nodes(nodes)
        if len(comments) > expected_count:
            raise CollectorError(f"comment pagination exceeded totalCount for thread {thread_id}")
        cursor = end_cursor

    if len(comments) != expected_count:
        raise CollectorError(
            f"incomplete comment pagination for thread {thread_id}: "
            f"expected {expected_count}, got {len(comments)}"
        )
    comments.sort(key=lambda item: (item["created_at"], item["id"]))
    return comments


def _extract_pull_request(payload: Mapping[str, Any]) -> dict[str, Any]:
    data = _require_mapping(payload.get("data"), "data")
    repository = _require_mapping(data.get("repository"), "data.repository")
    return _require_mapping(repository.get("pullRequest"), "data.repository.pullRequest")


def _normalize_pull_request(raw: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "base": {
            "oid": _required_str(raw, "baseRefOid", "pull request"),
            "ref": _required_str(raw, "baseRefName", "pull request"),
            "repository": _normalize_repository(raw.get("baseRepository"), "baseRepository"),
        },
        "head": {
            "oid": _required_str(raw, "headRefOid", "pull request"),
            "ref": _required_str(raw, "headRefName", "pull request"),
            "repository": _normalize_repository(
                raw.get("headRepository"), "headRepository", allow_none=True
            ),
        },
        "id": _required_str(raw, "id", "pull request"),
        "is_cross_repository": _required_bool(raw, "isCrossRepository", "pull request"),
        "is_draft": _required_bool(raw, "isDraft", "pull request"),
        "number": _required_int(raw, "number", "pull request", minimum=1),
        "state": _required_str(raw, "state", "pull request"),
        "title": _required_str(raw, "title", "pull request", allow_empty=True),
        "updated_at": _required_str(raw, "updatedAt", "pull request"),
        "url": _required_str(raw, "url", "pull request"),
    }


def _normalize_repository(raw: Any, label: str, allow_none: bool = False) -> dict[str, Any] | None:
    if raw is None and allow_none:
        return None
    repository = _require_mapping(raw, label)
    return {
        "is_fork": _required_bool(repository, "isFork", label),
        "name_with_owner": _required_str(repository, "nameWithOwner", label),
    }


def _normalize_thread(raw: Any) -> tuple[dict[str, Any], Any]:
    thread = _require_mapping(raw, "review thread")
    path = thread.get("path")
    if path is not None and not isinstance(path, str):
        raise CollectorError("review thread path must be a string or null")
    line = thread.get("line")
    if line is not None and (not isinstance(line, int) or isinstance(line, bool) or line < 1):
        raise CollectorError("review thread line must be a positive integer or null")
    return (
        {
            "id": _required_str(thread, "id", "review thread"),
            "is_outdated": _required_bool(thread, "isOutdated", "review thread"),
            "is_resolved": _required_bool(thread, "isResolved", "review thread"),
            "line": line,
            "path": path,
        },
        thread.get("comments"),
    )


def _normalize_comment(raw: Any) -> dict[str, Any]:
    comment = _require_mapping(raw, "review comment")
    raw_author = comment.get("author")
    author: str | None
    if raw_author is None:
        author = None
    else:
        author_object = _require_mapping(raw_author, "review comment author")
        login = author_object.get("login")
        if login is not None and not isinstance(login, str):
            raise CollectorError("review comment author login must be a string or null")
        author = login
    return {
        "author": author,
        "body": _required_str(comment, "body", "review comment", allow_empty=True),
        "created_at": _required_str(comment, "createdAt", "review comment"),
        "id": _required_str(comment, "id", "review comment"),
        "updated_at": _required_str(comment, "updatedAt", "review comment"),
        "url": _required_str(comment, "url", "review comment"),
    }


def _connection(raw: Any, label: str) -> tuple[list[Any], int, bool, str | None]:
    connection = _require_mapping(raw, label)
    nodes = connection.get("nodes")
    if not isinstance(nodes, list):
        raise CollectorError(f"{label}.nodes must be an array")
    total_count = _required_int(connection, "totalCount", label, minimum=0)
    page_info = _require_mapping(connection.get("pageInfo"), f"{label}.pageInfo")
    has_next = _required_bool(page_info, "hasNextPage", f"{label}.pageInfo")
    end_cursor = page_info.get("endCursor")
    if end_cursor is not None and not isinstance(end_cursor, str):
        raise CollectorError(f"{label}.pageInfo.endCursor must be a string or null")
    if has_next and not end_cursor:
        raise CollectorError(f"{label} has another page but no endCursor")
    return nodes, total_count, has_next, end_cursor


def _advance_cursor(cursor: str | None, seen: set[str], label: str) -> str:
    if not cursor:
        raise CollectorError(f"{label} pagination is missing a cursor")
    if cursor in seen:
        raise CollectorError(f"{label} pagination repeated cursor: {cursor}")
    seen.add(cursor)
    return cursor


def _snapshot_comparison_info(snapshot: Mapping[str, Any], label: str) -> dict[str, Any]:
    if not isinstance(snapshot, Mapping):
        raise CollectorError(f"{label} must be a JSON object")
    if snapshot.get("schema_version") != SCHEMA_VERSION:
        raise CollectorError(f"{label} has an unsupported schema_version")

    pull_request = _require_mapping(snapshot.get("pull_request"), f"{label}.pull_request")
    pr_id = _required_str(pull_request, "id", f"{label}.pull_request")
    base = _require_mapping(pull_request.get("base"), f"{label}.pull_request.base")
    head = _require_mapping(pull_request.get("head"), f"{label}.pull_request.head")
    base_oid = _required_str(base, "oid", f"{label}.pull_request.base")
    head_oid = _required_str(head, "oid", f"{label}.pull_request.head")

    raw_threads = snapshot.get("review_threads")
    if not isinstance(raw_threads, list):
        raise CollectorError(f"{label}.review_threads must be an array")
    thread_ids: set[str] = set()
    comment_ids: set[str] = set()
    for raw_thread in raw_threads:
        thread = _require_mapping(raw_thread, f"{label} review thread")
        thread_id = _required_str(thread, "id", f"{label} review thread")
        if thread_id in thread_ids:
            raise CollectorError(f"{label} contains duplicate thread ID: {thread_id}")
        thread_ids.add(thread_id)
        raw_comments = thread.get("comments")
        if not isinstance(raw_comments, list):
            raise CollectorError(f"{label} thread {thread_id}.comments must be an array")
        for raw_comment in raw_comments:
            comment = _require_mapping(raw_comment, f"{label} review comment")
            comment_id = _required_str(comment, "id", f"{label} review comment")
            if comment_id in comment_ids:
                raise CollectorError(f"{label} contains duplicate comment ID: {comment_id}")
            comment_ids.add(comment_id)

    return {
        "base_oid": base_oid,
        "comment_ids": comment_ids,
        "head_oid": head_oid,
        "pr_id": pr_id,
        "thread_ids": thread_ids,
    }


def _require_mapping(raw: Any, label: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise CollectorError(f"{label} must be an object")
    return raw


def _required_str(
    raw: Mapping[str, Any], key: str, label: str, allow_empty: bool = False
) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or (not allow_empty and not value):
        suffix = "a string" if allow_empty else "a non-empty string"
        raise CollectorError(f"{label}.{key} must be {suffix}")
    return value


def _required_bool(raw: Mapping[str, Any], key: str, label: str) -> bool:
    value = raw.get(key)
    if not isinstance(value, bool):
        raise CollectorError(f"{label}.{key} must be a boolean")
    return value


def _required_int(
    raw: Mapping[str, Any], key: str, label: str, minimum: int
) -> int:
    value = raw.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise CollectorError(f"{label}.{key} must be an integer >= {minimum}")
    return value


def _short_json(value: Any) -> str:
    rendered = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return rendered if len(rendered) <= 500 else rendered[:497] + "..."


if __name__ == "__main__":
    raise SystemExit(main())
