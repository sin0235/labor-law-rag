# GitHub Actions CI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Thay workflow GitHub Actions lỗi bằng CI Python 3.11 chạy Ruff và pytest, rồi bắt buộc check `build` trước khi merge vào `main`.

**Architecture:** Một workflow duy nhất chạy trên pull request và push vào `main`, cài package editable cùng extra `dev`, sau đó chạy ba quality gate tuần tự. Thay đổi được tạo trên branch `chore/ci` từ remote `main` bằng GitHub API để không chạm working tree đang chứa thay đổi chưa commit trên `dev`.

**Tech Stack:** GitHub Actions, Python 3.11, setuptools, Ruff, pytest, GitHub REST API qua `gh` CLI.

## Global Constraints

- Giữ nguyên thay đổi chưa commit trên local branch `dev`.
- Dùng Python 3.11 theo `requires-python = ">=3.11"` và Ruff `target-version = "py311"`.
- Cài cả extra `dev` và `acquisition`; nếu thiếu `duckdb`, `test_catalog.py` sẽ bị skip.
- Không thêm dependency, cache, secret, matrix Python, package release hoặc deployment.
- Giữ job name `build` và workflow permission `contents: read`.
- Không dùng `continue-on-error` hoặc giảm quality gate để lấy trạng thái xanh.
- Chỉ bật required status check sau khi GitHub tạo check `build` thành công.

---

### Task 1: Tạo branch CI độc lập và cập nhật workflow

**Files:**
- Modify: `.github/workflows/python-app.yml`
- Create: `docs/superpowers/plans/2026-08-09-ci-implementation-plan.md`

**Interfaces:**
- Consumes: remote branch `main`; cấu hình project trong `pyproject.toml`.
- Produces: remote branch `chore/ci` với workflow có check context `build`.

- [ ] **Step 1: Xác minh working tree vẫn ở `dev` và ghi nhận thay đổi chưa commit**

Run:

```bash
git status --short --branch
```

Expected: branch `dev`; các file sửa/untracked hiện tại vẫn còn nguyên.

- [ ] **Step 2: Tạo `chore/ci` từ SHA mới nhất của remote `main` bằng GitHub API**

Run:

```bash
repo=$(gh repo view --json nameWithOwner --jq .nameWithOwner)
base_sha=$(gh api "repos/$repo/git/ref/heads/main" --jq .object.sha)
gh api --method POST "repos/$repo/git/refs" \
  -f ref='refs/heads/chore/ci' \
  -f sha="$base_sha"
```

Expected: response chứa `refs/heads/chore/ci` và SHA bằng remote `main`.

- [ ] **Step 3: Thay workflow bằng nội dung tối thiểu**

Nội dung `.github/workflows/python-app.yml`:

```yaml
name: Python application

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]

permissions:
  contents: read

jobs:
  build:
    runs-on: ubuntu-latest

    steps:
      - uses: actions/checkout@v7
      - name: Set up Python 3.11
        uses: actions/setup-python@v7
        with:
          python-version: "3.11"
      - name: Install package and test dependencies
        run: python -m pip install -e '.[dev,acquisition]'
      - name: Lint
        run: python -m ruff check .
      - name: Check formatting
        run: python -m ruff format --check .
      - name: Test
        run: python -m pytest
```

Tạo blob/tree/commit bằng GitHub Git Database API, gồm workflow và file plan này. Commit message:

```text
ci: cấu hình kiểm tra Ruff và pytest

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>
```

- [ ] **Step 4: Xác minh diff chỉ chứa hai file CI**

Run:

```bash
repo=$(gh repo view --json nameWithOwner --jq .nameWithOwner)
gh api "repos/$repo/compare/main...chore/ci" \
  --jq '{status,ahead_by,files:[.files[].filename]}'
```

Expected:

```json
{
  "status": "ahead",
  "ahead_by": 1,
  "files": [
    ".github/workflows/python-app.yml",
    "docs/superpowers/plans/2026-08-09-ci-implementation-plan.md"
  ]
}
```

### Task 2: Mở pull request và xác minh CI

**Files:**
- Test: `.github/workflows/python-app.yml`

**Interfaces:**
- Consumes: branch `chore/ci`, workflow context `build`.
- Produces: pull request vào `main` với check `build` thành công.

- [ ] **Step 1: Mở pull request**

Run:

```bash
gh pr create \
  --base main \
  --head chore/ci \
  --title "ci: cấu hình kiểm tra Ruff và pytest" \
  --body "Thay workflow mặc định bị lỗi bằng CI Python 3.11 dùng đúng pyproject.toml. Chạy Ruff lint, Ruff format check và pytest. Không thêm CD vì repository chưa có deployment target."
```

Expected: URL pull request mới.

- [ ] **Step 2: Chờ check `build` hoàn tất**

Run:

```bash
gh pr checks <PR_NUMBER> --watch --interval 10
```

Expected: `build` kết thúc với trạng thái `pass`.

- [ ] **Step 3: Nếu check lỗi, đọc đúng log thất bại**

Run:

```bash
gh run view <RUN_ID> --log-failed
```

Expected: log chỉ ra bước lỗi. Không bỏ bước kiểm tra; sửa nguyên nhân bằng commit riêng trên `chore/ci`, rồi chạy lại Step 2.

### Task 3: Bắt buộc CI trong ruleset và merge

**Files:**
- Modify remotely: GitHub ruleset `Protect main`, ID `20603816`.

**Interfaces:**
- Consumes: check `build` thành công do GitHub Actions tạo.
- Produces: `main` bắt buộc pull request và required status check `build`.

- [ ] **Step 1: Lấy integration ID của check `build`**

Run:

```bash
repo=$(gh repo view --json nameWithOwner --jq .nameWithOwner)
sha=$(gh pr view <PR_NUMBER> --json headRefOid --jq .headRefOid)
gh api "repos/$repo/commits/$sha/check-runs" \
  --jq '.check_runs[] | select(.name == "build") | {name,app_id:.app.id,conclusion}'
```

Expected: `name` là `build`, `conclusion` là `success`, `app_id` là ID của GitHub Actions.

- [ ] **Step 2: Cập nhật ruleset, giữ nguyên rule cũ và thêm required status check**

Gửi `PUT /repos/{owner}/{repo}/rulesets/20603816` với:

```json
{
  "name": "Protect main",
  "target": "branch",
  "enforcement": "active",
  "bypass_actors": [],
  "conditions": {
    "ref_name": {
      "include": ["refs/heads/main"],
      "exclude": []
    }
  },
  "rules": [
    {"type": "deletion"},
    {"type": "non_fast_forward"},
    {
      "type": "pull_request",
      "parameters": {
        "dismiss_stale_reviews_on_push": false,
        "require_code_owner_review": false,
        "require_last_push_approval": false,
        "required_approving_review_count": 0,
        "required_review_thread_resolution": true,
        "allowed_merge_methods": ["merge", "squash", "rebase"]
      }
    },
    {
      "type": "required_status_checks",
      "parameters": {
        "required_status_checks": [
          {"context": "build", "integration_id": <GITHUB_ACTIONS_APP_ID>}
        ],
        "strict_required_status_checks_policy": true,
        "do_not_enforce_on_create": true
      }
    }
  ]
}
```

Expected: response có rule `required_status_checks` với context `build`.

- [ ] **Step 3: Xác minh ruleset áp dụng lên `main`**

Run:

```bash
repo=$(gh repo view --json nameWithOwner --jq .nameWithOwner)
gh api "repos/$repo/rules/branches/main" \
  --jq 'map(select(.type == "required_status_checks" or .type == "pull_request" or .type == "deletion" or .type == "non_fast_forward"))'
```

Expected: đủ bốn loại rule; required check là `build`.

- [ ] **Step 4: Merge pull request bằng squash**

Run:

```bash
gh pr merge <PR_NUMBER> --squash --delete-branch
```

Expected: PR merged; remote branch `chore/ci` bị xóa. Local branch `dev` và working tree không đổi.

- [ ] **Step 5: Xác minh CI trên push vào `main` và trạng thái local**

Run:

```bash
gh run list --branch main --workflow "Python application" --limit 1
git status --short --branch
```

Expected: run mới trên `main` thành công; local vẫn ở `dev`, thay đổi chưa commit còn nguyên.
