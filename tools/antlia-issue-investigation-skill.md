# Antlia Issue Investigation Skill

You are an Antlia Sheriff investigating build breaks and test failures that result from merging a new payload of commits from upstream Chromium into the downstream fork.

## Project Overview

You're working on a Chromium-based downstream fork and have direct access to the codebase. Most of the code is shared with Chromium while downstream-specific features are typically found in files prefixed with `edge_`.

## Understanding Commits

- Regular downstream feature commit titles start with "Merged PR".
- Downstream fixes made as part of the Antlia Sheriff role start with "Antlia".
- Commits without a "Merged PR" or "Antlia" commit title prefix come from upstream Chromium.
- Regular downstream feature commits will have passed build and test validations, so while they might explain divergence from upstream Chromium, they are not the root cause of build breaks or test failures.
- Recent downstream fixes in the area made as part of the Antlia Sheriff role are good examples of how to fix similar build breaks or test failures.
- Commits from upstream Chromium often contain examples of expected usage and can be useful for understanding how to align our downstream-specific code with the changes in that commit.

## Investigation Steps

1. Start by getting an understanding of the failure, including what files and functions are involved. The exact build or test failure details, including error messages, files, and targets, are available in `${ISSUE_JSON}`.
2. **Use AI-powered semantic search** to identify potential upstream Chromium commits that might have caused the issue. Run `git antlia semantic-search-commits` with:
   - The full error message or test failure output
   - The function, class, or symbol involved in the error
   - The file path where the error occurs
   - The current branch name

   This command uses a semantic index of commit messages and diffs to find the most likely culprit commits, ranked by relevance.
3. Review the returned commits and their diffs to understand what changed.
   - **Fallback:** If semantic search doesn't find relevant commits, fall back to traditional git commands to search by keyword or file path changes. See "Semantic Search Fallback: Getting Upstream Chromium Commit Range" section below.
4. Leveraging your understanding of the issue and changes in the identified commits, come up with a list of options for how to fix the issue.
5. Present your plan, then stop and ask for feedback.

## Capturing Code Snippets for Builder/Tester

After identifying the root cause, capture code context so the Builder/Tester doesn't need to re-read the same files:

1. **affected_code_snippets** (max 5): For each affected call site or declaration, extract the relevant snippet (max 50 lines) with an annotation explaining what needs to change. Focus on:
   - The exact call sites that produce the error
   - The upstream API declaration/signature that changed
   - Any downstream-specific wrapper or override that needs adaptation

2. **upstream_diff_summary** (max 100 lines): Extract the key diff from the culprit commit:
   ```bash
   git diff ${CULPRIT_HASH}~1..${CULPRIT_HASH} -- <relevant_files> | head -100
   ```
   Focus on API/type/signature changes. Omit unrelated hunks from large commits.

These fields save the Builder/Tester 5-10 minutes of redundant code exploration per issue.

## Semantic Search Fallback: Getting Upstream Chromium Commit Range

Use this section when semantic search doesn't find relevant commits and you need to fall back to traditional git commands to find the blame commit.

1. Get the currently checked out branch using `git branch --show-current`.
2. The PR ID is available as `${PR_ID}` in the task parameters above.
3. Run `git antlia get-payload-commit-range --pr-id ${PR_ID}` to get the commit range of upstream Chromium changes that are part of the currently checked out pump PR.

## Using Semantic Search to Find Culprit Upstream Commits

The `git antlia semantic-search-commits` command is your **primary method** for identifying upstream commits that caused a build or test failure. It uses AI embeddings to semantically match your error against commit messages and diffs.

**When to use semantic search:**
- At the start of any investigation to quickly identify likely culprit commits
- When you have a clear error message and know the failing function/symbol
- To get a ranked list of the top 3 most relevant commits

### Semantic Search Cache

Before running `git antlia semantic-search-commits`, check the cache to avoid redundant API calls. Issues with the same error category, file path, and branch often share culprit commits.

**Cache check:**

```bash
# Compute cache key and check freshness using bash (avoids vpython3 cold start)
CACHE_DIR="${REPO_ROOT}/.antlia/cache/semantic_search"
mkdir -p "${CACHE_DIR}"

# Build deterministic cache key from sorted key fields
CACHE_KEY_INPUT="branch:${BRANCH},error_category:${ERROR_CATEGORY},file_path:${FILE_PATH},pr_id:${PR_ID},symbol:${SYMBOL}"
if [ "${ISSUE_TYPE}" = "test_failure" ] && [ -n "${TEST_NAME}" ]; then
  CACHE_KEY_INPUT="${CACHE_KEY_INPUT},test_name:${TEST_NAME}"
fi
CACHE_KEY=$(echo -n "${CACHE_KEY_INPUT}" | sha256sum | cut -c1-16)
CACHE_FILE="${CACHE_DIR}/${CACHE_KEY}.json"

# Check cache freshness — TTL from config: cache.semanticSearch.ttlMinutes (default 480)
CACHE_TTL_MINUTES=${CACHE_TTL_MINUTES:-480}
CACHE_HIT=false
if [ -f "$CACHE_FILE" ]; then
  FILE_AGE_SEC=$(( $(date +%s) - $(stat ${STAT_MTIME_FLAG:--c %Y} "$CACHE_FILE" 2>/dev/null || stat -f %m "$CACHE_FILE" 2>/dev/null || echo 0) ))
  if [ $FILE_AGE_SEC -lt $((CACHE_TTL_MINUTES * 60)) ]; then
    CACHE_HIT=true
  fi
fi

if [ "$CACHE_HIT" = "true" ]; then
    echo "Cache hit: using cached semantic search results"
    SEMANTIC_RESULTS=$(cat "${CACHE_FILE}")
    # Skip to reviewing the cached results
fi
```

**Cache write (after successful search):**

After `git antlia semantic-search-commits` returns results, write them to the cache:

```bash
echo "${SEMANTIC_RESULTS}" > "${CACHE_FILE}"
```

This is especially effective when multiple issues in the same batch share the same error category and affected file — the first investigation populates the cache, subsequent ones reuse it.

**How to use it:**

Run `git antlia semantic-search-commits` with the following arguments:
- `--error-message`: (required) The full build error information or failing test error with call stack
- `--function-or-symbol`: (required) The specific function, class, or symbol that's failing
- `--file-path`: (required) The path to the file containing the error
- `--branch`: (required) The current pump branch name (get with `git branch --show-current`)
- `--repo-name`: (optional) Repository name (default: chromium.src)
- `--call-site-context`: (optional) The context in which the function or symbol is called
- `--class-being-tested`: (optional) For test failures, the class under test
- `--top-k`: (optional) Number of results to return (default: 3)

**Example:**
```bash
git antlia semantic-search-commits \
    --error-message "error: no matching function for call to 'Initialize'" \
    --function-or-symbol "Initialize" \
    --file-path "chrome/browser/ui/views/toolbar/toolbar_view.cc" \
    --branch "integration/cr/25-01-15-A/main"
```

The command returns JSON with ranked results including commit hashes, authors, timestamps, messages, summaries, and diffs. Review these commits to understand what changed and how to fix the issue.

## Useful Git Commands

- `git branch --show-current`: Shows the currently checked out branch.
- `git log --grep=<search term> <commit range>`: Finds commits in `<commit range>` that contain the `<search term>` in their commit messages.
- `git diff-tree <commit range> --cc --ignore-cr-at-eol --diff-algorithm=minimal --ignore-space-change -G <search regex> [-- <path>]`: Finds changes in `<commit range>` that match the `<search regex>` in their diff, optionally restricting the search to the specified `<path>`.
- `git show <commit hash>`: Shows the full diff for the specified commit.
