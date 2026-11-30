# Agent Skills

> My personal collection of agent skills for everyday development workflows.

Agent Skills are folders of instructions, scripts, and resources that AI coding agents can discover and use to perform specialized tasks. This repository contains skills I've built and curated for my own use—feel free to use them, fork them, or use them as inspiration for your own.

## Skills

| Skill | Description | Trigger |
|-------|-------------|---------|
| [`commit`](./skills/commit) | Conventional commit automation with intelligent type/scope detection | `/commit` |
| [`create-pull-request`](./skills/create-pull-request) | Create GitHub pull requests using repository conventions | `/create-pull-request` |
| [`rename-branch`](./skills/rename-branch) | Rename branches based on changes following conventions | `/rename-branch` |
| [`branch-review`](./skills/branch-review) | Compare working branch with origin/main for comprehensive code review | `/branch-review` |
| [`pr-review`](./skills/pr-review) | Process unresolved GitHub PR review discussions | `/pr-review [url]` |
| [`review-and-fix`](./skills/review-and-fix) | Autonomous CodeRabbit review-fix loop until clean | `/review-and-fix` |
| [`tech-spec-review`](./skills/tech-spec-review) | Review tech spec documents against Notion template format | `/tech-spec-review` |
| [`hwp`](./skills/hwp) | Read Korean HWP/HWPX word processor files | `/hwp [file]` |
| [`session-handoff`](./skills/session-handoff) | List and resume previous coding agent sessions | `/session-handoff` |
| [`ralph`](./skills/ralph) | Continuous self-referential AI loop for iterative development | `/ralph` |
| [`standup`](./skills/standup) | Draft daily standups from Slack, GitHub, Linear, and Google Calendar activity | `$standup` |
| [`natural-writing`](./skills/natural-writing) | Draft and edit long-form Korean, English, and mixed-language prose while preserving meaning and voice | `$natural-writing` |

## Installation

Install skills using [skills](https://skills.sh/):

```bash
# Install all skills from this repository
npx skills add pitzcarraldo/skills

# Install a specific skill
npx skills add pitzcarraldo/skills -s commit
npx skills add pitzcarraldo/skills -s create-pull-request
npx skills add pitzcarraldo/skills -s rename-branch
npx skills add pitzcarraldo/skills -s branch-review
npx skills add pitzcarraldo/skills -s pr-review
npx skills add pitzcarraldo/skills -s review-and-fix
npx skills add pitzcarraldo/skills -s tech-spec-review
npx skills add pitzcarraldo/skills -s hwp
npx skills add pitzcarraldo/skills -s session-handoff
npx skills add pitzcarraldo/skills -s ralph
npx skills add pitzcarraldo/skills -s standup
npx skills add pitzcarraldo/skills -s natural-writing
```

### Supported Agents

These skills work with any agent that follows the [Agent Skills specification](https://github.com/anthropics/agent-skill-spec):

- [Claude Code](https://claude.ai/code)
- [Codex](https://openai.com/codex)
- [Cursor](https://cursor.sh)
- And [more...](https://github.com/vercel-labs/add-skill#supported-agents)

### Skill-specific Dependencies

Some skills require additional tools:

**pr-review**, **branch-review**, **review-and-fix** require [GitHub CLI](https://cli.github.com/):
```bash
brew install gh && gh auth login
```

**review-and-fix** requires [CodeRabbit CLI](https://github.com/coderabbitai/coderabbit):
```bash
npm install -g coderabbit
```

**hwp** requires Python libraries:
```bash
pip install python-hwpx pyhwp
```

## What's Inside

### commit

Analyzes staged git changes and creates commits following [Conventional Commits](https://conventionalcommits.org/).

- Auto-detects commit type (`feat`, `fix`, `docs`, `refactor`, etc.)
- Extracts scope from file paths
- Generates imperative mood descriptions

### rename-branch

Renames branches to follow conventional naming patterns.

- Analyzes diff against base branch
- Generates `type/description` format names
- Handles edge cases (detached HEAD, protected branches)
- Provides remote update instructions

### branch-review

Compares working branch with origin/main for comprehensive code review.

- Analyzes all changes since branch divergence
- Reviews code quality, patterns, and potential issues

### pr-review

Processes unresolved GitHub PR review discussions.

- Fetches discussions via GitHub GraphQL API
- Validates feedback against current code state
- Creates todos for valid feedback
- Posts clarifying responses for misunderstandings
- Auto-resolves addressed discussions

### review-and-fix

Autonomous CodeRabbit review-fix loop.

- Runs CodeRabbit code review on changes
- Auto-fixes discovered issues
- Repeats review-fix cycle until clean

### tech-spec-review

Reviews tech spec documents against a structured template.

- Validates Summary, Background, Goals, Non-Goals, Plan sections
- Checks for completeness and clarity
- Provides actionable feedback before team sharing

### hwp

Reads Korean Hangul Word Processor files (.hwp, .hwpx).

- Supports legacy HWP 5.x and modern HWPX formats
- Extracts text with structure preservation
- Handles tables and complex formatting

### session-handoff

Lists and resumes previous coding agent sessions.

- Discovers past sessions for the current directory
- Loads full conversation context into current session
- Supports Claude Code and Codex sessions

### ralph

Continuous self-referential AI loop for iterative development.

- Runs the agent in a while-true loop with the same prompt
- Continues until task completion
- Useful for interactive iterative workflows

### standup

Drafts daily standups from the current user's connected work activity.

- Checks Slack, GitHub, Linear, and Google Calendar connector availability
- Uses KST date boundaries and defaults to the previous working day
- Merges lightweight updates into larger project-level work items
- Produces a Sup/Slack-ready standup with source coverage notes

### natural-writing

Drafts, edits, and reviews long-form Korean, English, and mixed-language prose.

- Preserves the author's meaning, voice, terminology, and document format
- Includes language-specific guidance and examples for drafting and editing

## Creating Your Own Skills

Each skill is a folder inside `skills/` containing a `SKILL.md` file:

```
skills/
└── skill-name/
    └── SKILL.md
```

The `SKILL.md` requires YAML frontmatter:

```yaml
---
name: skill-name
description: What this skill does and when to use it
user-invocable: true
---

# Skill Title

Instructions for the agent...
```

See the [Agent Skills specification](https://github.com/anthropics/agent-skill-spec) for details.

## Related Resources

- [anthropics/skills](https://github.com/anthropics/skills) — Official Anthropic skills collection
- [openai/skills](https://github.com/openai/skills) — OpenAI's skills catalog
- [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills) — Vercel's curated skills
- [skills.sh](https://skills.sh/) — Skills directory and CLI tool for installing skills

## License

MIT
