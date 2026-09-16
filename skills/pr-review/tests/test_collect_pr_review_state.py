from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SCRIPT = Path(__file__).parents[1] / "scripts" / "collect_pr_review_state.py"
SPEC = importlib.util.spec_from_file_location("collect_pr_review_state", SCRIPT)
assert SPEC and SPEC.loader
collector = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = collector
SPEC.loader.exec_module(collector)


def comment(
    index: int,
    author: str | None = "reviewer",
    created_at: str = "2026-09-01T00:00:00Z",
) -> dict[str, object]:
    return {
        "id": f"C{index:03d}",
        "body": f"comment {index}",
        "author": None if author is None else {"login": author},
        "createdAt": created_at,
        "updatedAt": created_at,
        "url": f"https://github.com/acme/widgets/pull/7#discussion_r{index}",
    }


def connection(
    nodes: list[object],
    total: int | None = None,
    has_next: bool = False,
    cursor: str | None = None,
) -> dict[str, object]:
    return {
        "totalCount": len(nodes) if total is None else total,
        "pageInfo": {"hasNextPage": has_next, "endCursor": cursor},
        "nodes": nodes,
    }


def thread(
    index: int,
    comments: dict[str, object] | None = None,
    *,
    path: str | None = "src/app.py",
    line: int | None = 10,
    outdated: bool = False,
) -> dict[str, object]:
    return {
        "id": f"T{index:03d}",
        "isResolved": False,
        "isOutdated": outdated,
        "path": path,
        "line": line,
        "comments": comments or connection([]),
    }


def pull_request(
    threads: dict[str, object],
    *,
    head_oid: str = "head-1",
    base_oid: str = "base-1",
    updated_at: str = "2026-09-01T00:00:00Z",
) -> dict[str, object]:
    return {
        "id": "PR_node_7",
        "number": 7,
        "title": "Make reviews coherent",
        "state": "OPEN",
        "isDraft": False,
        "url": "https://github.com/acme/widgets/pull/7",
        "updatedAt": updated_at,
        "isCrossRepository": True,
        "baseRefName": "main",
        "baseRefOid": base_oid,
        "baseRepository": {"nameWithOwner": "acme/widgets", "isFork": False},
        "headRefName": "review-work",
        "headRefOid": head_oid,
        "headRepository": {"nameWithOwner": "contributor/widgets", "isFork": True},
        "reviewThreads": threads,
    }


def pr_payload(threads: dict[str, object], **kwargs: object) -> dict[str, object]:
    return {
        "data": {
            "repository": {
                "pullRequest": pull_request(threads, **kwargs),
            }
        }
    }


def comments_payload(thread_id: str, comments: dict[str, object]) -> dict[str, object]:
    return {"data": {"node": {"id": thread_id, "comments": comments}}}


def final_identity_payload(total: int, **kwargs: object) -> dict[str, object]:
    return pr_payload({"totalCount": total}, **kwargs)


class FakeRunner:
    def __init__(self, responses: list[object]) -> None:
        self.responses = list(responses)
        self.calls: list[list[str]] = []

    def __call__(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append(command)
        if not self.responses:
            raise AssertionError(f"unexpected command: {command}")
        response = self.responses.pop(0)
        if callable(response):
            response = response(command)
        if isinstance(response, subprocess.CompletedProcess):
            return response
        stdout = "" if response is None else json.dumps(response)
        return subprocess.CompletedProcess(command, 0, stdout=stdout, stderr="")

    def assert_exhausted(self) -> None:
        if self.responses:
            raise AssertionError(f"unused fake responses: {len(self.responses)}")


class CollectorTests(unittest.TestCase):
    def client(self, responses: list[object]) -> tuple[collector.GitHubClient, FakeRunner]:
        runner = FakeRunner([None, *responses])
        return collector.GitHubClient(runner=runner), runner

    def test_paginates_more_than_one_hundred_threads_and_comments(self) -> None:
        first_comments = connection(
            [comment(index) for index in range(100)],
            total=101,
            has_next=True,
            cursor="comments-page-2",
        )
        first_threads = [thread(0, first_comments)] + [thread(index) for index in range(1, 100)]
        first_page = pr_payload(
            connection(first_threads, total=101, has_next=True, cursor="threads-page-2")
        )
        comment_page = comments_payload("T000", connection([comment(100)], total=101))
        second_page = pr_payload(connection([thread(100)], total=101))
        client, runner = self.client(
            [first_page, comment_page, second_page, final_identity_payload(101)]
        )

        snapshot = collector.collect_pr_review_state(
            "https://github.com/acme/widgets/pull/7", client
        )

        self.assertEqual(101, len(snapshot["review_threads"]))
        self.assertEqual(101, len(snapshot["review_threads"][0]["comments"]))
        self.assertEqual("T100", snapshot["review_threads"][-1]["id"])
        self.assertEqual("C100", snapshot["review_threads"][0]["comments"][-1]["id"])
        self.assertIn("threadId=T000", runner.calls[2])
        self.assertIn("cursor=comments-page-2", runner.calls[2])
        self.assertIn("cursor=threads-page-2", runner.calls[3])
        self.assertIn("FinalPullRequestIdentity", " ".join(runner.calls[4]))
        self.assertEqual(
            ["gh", "auth", "status", "--hostname", "github.com"],
            runner.calls[0],
        )
        self.assertEqual(["gh", "api", "graphql", "--hostname", "github.com"], runner.calls[1][:5])
        self.assertTrue(all("mutation" not in " ".join(call).lower() for call in runner.calls))
        runner.assert_exhausted()

    def test_preserves_chronological_comment_conversation(self) -> None:
        raw_comments = connection(
            [
                comment(2, created_at="2026-09-01T00:00:02Z"),
                comment(1, created_at="2026-09-01T00:00:01Z"),
            ]
        )
        client, _ = self.client(
            [
                pr_payload(connection([thread(1, raw_comments)])),
                final_identity_payload(1),
            ]
        )

        snapshot = collector.collect_pr_review_state(
            "https://github.com/acme/widgets/pull/7", client
        )

        self.assertEqual(
            ["C001", "C002"],
            [item["id"] for item in snapshot["review_threads"][0]["comments"]],
        )

    def test_normalizes_nullable_thread_location_and_author(self) -> None:
        nullable_thread = thread(
            1,
            connection([comment(1, author=None)]),
            path=None,
            line=None,
            outdated=True,
        )
        payload = pr_payload(connection([nullable_thread]))
        client, runner = self.client([payload, final_identity_payload(1)])

        snapshot = collector.collect_pr_review_state(
            "https://github.com/acme/widgets/pull/7/files", client
        )

        normalized = snapshot["review_threads"][0]
        self.assertIsNone(normalized["path"])
        self.assertIsNone(normalized["line"])
        self.assertTrue(normalized["is_outdated"])
        self.assertIsNone(normalized["comments"][0]["author"])
        self.assertTrue(snapshot["pull_request"]["head"]["repository"]["is_fork"])
        self.assertEqual(
            "2026-09-01T00:00:00Z",
            snapshot["pull_request"]["updated_at"],
        )
        runner.assert_exhausted()

    def test_allows_deleted_head_repository(self) -> None:
        payload = pr_payload(connection([]))
        payload["data"]["repository"]["pullRequest"]["headRepository"] = None
        final_payload = final_identity_payload(0)
        final_payload["data"]["repository"]["pullRequest"]["headRepository"] = None
        client, _ = self.client([payload, final_payload])

        snapshot = collector.collect_pr_review_state(
            "https://github.com/acme/widgets/pull/7", client
        )

        self.assertIsNone(snapshot["pull_request"]["head"]["repository"])

    def test_final_identity_guard_catches_head_change_after_nested_comments(self) -> None:
        first_comments = connection(
            [comment(index) for index in range(100)],
            total=101,
            has_next=True,
            cursor="comments-page-2",
        )
        initial = pr_payload(connection([thread(1, first_comments)]), head_oid="head-1")
        nested = comments_payload("T001", connection([comment(100)], total=101))
        changed_final = final_identity_payload(1, head_oid="head-2")
        client, runner = self.client([initial, nested, changed_final])

        with self.assertRaisesRegex(
            collector.CollectorError,
            "identity changed during final coherence check",
        ):
            collector.collect_pr_review_state(
                "https://github.com/acme/widgets/pull/7", client
            )

        self.assertIn("ReviewThreadCommentsPage", " ".join(runner.calls[2]))
        self.assertIn("FinalPullRequestIdentity", " ".join(runner.calls[3]))
        runner.assert_exhausted()

    def test_snapshot_delta_uses_node_ids_and_oids(self) -> None:
        previous = snapshot_fixture(
            base_oid="base-1",
            head_oid="head-1",
            thread_comments={"T001": ["C001", "C002"], "T002": ["C003"]},
        )
        current = snapshot_fixture(
            base_oid="base-2",
            head_oid="head-2",
            thread_comments={"T001": ["C002", "C004"], "T003": ["C005"]},
        )

        delta = collector.compare_snapshots(previous, current)

        self.assertTrue(delta["base_oid_changed"])
        self.assertTrue(delta["head_oid_changed"])
        self.assertEqual(["T003"], delta["new_thread_ids"])
        self.assertEqual(["T002"], delta["removed_thread_ids"])
        self.assertEqual(["C004", "C005"], delta["new_comment_ids"])
        self.assertEqual(["C001", "C003"], delta["removed_comment_ids"])

    def test_compare_rejects_a_different_pull_request(self) -> None:
        previous = snapshot_fixture(thread_comments={})
        current = snapshot_fixture(thread_comments={})
        current["pull_request"]["id"] = "another-pr"

        with self.assertRaisesRegex(collector.CollectorError, "different pull request"):
            collector.compare_snapshots(previous, current)

    def test_authentication_failure_is_nonzero_at_cli_boundary(self) -> None:
        failed = subprocess.CompletedProcess(
            ["gh", "auth", "status"], 1, stdout="", stderr="not authenticated"
        )
        runner = FakeRunner([failed])

        with mock.patch.object(collector.subprocess, "run", runner), mock.patch.object(
            sys, "stderr", io.StringIO()
        ) as stderr:
            exit_code = collector.main(["https://github.com/acme/widgets/pull/7"])

        self.assertEqual(1, exit_code)
        self.assertIn("not authenticated", stderr.getvalue())

    def test_subprocess_timeout_becomes_collector_error(self) -> None:
        def timeout_runner(
            command: list[str], **kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            self.assertEqual(7, kwargs["timeout"])
            raise subprocess.TimeoutExpired(command, timeout=7)

        client = collector.GitHubClient(runner=timeout_runner, timeout_seconds=7)

        with self.assertRaisesRegex(collector.CollectorError, "timed out after 7 seconds"):
            client.authenticate()

    def test_graphql_errors_are_not_treated_as_a_snapshot(self) -> None:
        client, _ = self.client([{"data": {}, "errors": [{"message": "rate limit"}]}])

        with self.assertRaisesRegex(collector.CollectorError, "rate limit"):
            collector.collect_pr_review_state(
                "https://github.com/acme/widgets/pull/7", client
            )

    def test_malformed_json_fails(self) -> None:
        malformed = subprocess.CompletedProcess(
            ["gh", "api", "graphql"], 0, stdout="not-json", stderr=""
        )
        client, _ = self.client([malformed])

        with self.assertRaisesRegex(collector.CollectorError, "malformed JSON"):
            collector.collect_pr_review_state(
                "https://github.com/acme/widgets/pull/7", client
            )

    def test_missing_pagination_cursor_fails(self) -> None:
        payload = pr_payload(connection([thread(1)], total=2, has_next=True, cursor=None))
        client, _ = self.client([payload])

        with self.assertRaisesRegex(collector.CollectorError, "no endCursor"):
            collector.collect_pr_review_state(
                "https://github.com/acme/widgets/pull/7", client
            )

    def test_incomplete_pagination_count_fails(self) -> None:
        payload = pr_payload(connection([thread(1)], total=2, has_next=False))
        client, _ = self.client([payload])

        with self.assertRaisesRegex(collector.CollectorError, "incomplete review thread"):
            collector.collect_pr_review_state(
                "https://github.com/acme/widgets/pull/7", client
            )

    def test_incomplete_nested_comment_pagination_fails(self) -> None:
        raw_comments = connection([comment(1)], total=2, has_next=False)
        payload = pr_payload(connection([thread(1, raw_comments)]))
        client, _ = self.client([payload])

        with self.assertRaisesRegex(collector.CollectorError, "incomplete comment pagination"):
            collector.collect_pr_review_state(
                "https://github.com/acme/widgets/pull/7", client
            )

    def test_output_is_deterministic_and_atomic(self) -> None:
        snapshot = snapshot_fixture(
            thread_comments={"T002": ["C002"], "T001": ["C001"]}
        )
        first = collector.render_snapshot(snapshot)
        second = collector.render_snapshot(snapshot)
        self.assertEqual(first, second)
        self.assertTrue(first.endswith("\n"))

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "snapshot.json"
            collector.write_snapshot(output, first)
            self.assertEqual(first, output.read_text(encoding="utf-8"))
            self.assertEqual([], list(output.parent.glob(".snapshot.json.*.tmp")))


def snapshot_fixture(
    *,
    base_oid: str = "base-1",
    head_oid: str = "head-1",
    thread_comments: dict[str, list[str]],
) -> dict[str, object]:
    return {
        "schema_version": 1,
        "pull_request": {
            "id": "PR_node_7",
            "number": 7,
            "title": "title",
            "state": "OPEN",
            "is_draft": False,
            "url": "https://github.com/acme/widgets/pull/7",
            "is_cross_repository": False,
            "base": {
                "oid": base_oid,
                "ref": "main",
                "repository": {"name_with_owner": "acme/widgets", "is_fork": False},
            },
            "head": {
                "oid": head_oid,
                "ref": "feature",
                "repository": {"name_with_owner": "acme/widgets", "is_fork": False},
            },
        },
        "review_threads": [
            {
                "id": thread_id,
                "comments": [{"id": comment_id} for comment_id in comment_ids],
            }
            for thread_id, comment_ids in thread_comments.items()
        ],
    }


if __name__ == "__main__":
    unittest.main()
