# Common Init — Shared Utility Functions

## Error Output Truncation

```bash
# truncate_error_output <text> [max_head] [max_tail]
# Keeps first max_head (default 50) + last max_tail (default 150) lines.
truncate_error_output() {
  local text="$1" max_head="${2:-50}" max_tail="${3:-150}"
  local threshold=$((max_head + max_tail))
  local total=$(echo "$text" | wc -l)
  if [ "$total" -le "$threshold" ]; then
    echo "$text"
    return
  fi
  echo "$text" | head -n "$max_head"
  echo ""
  echo "... [$((total - max_head - max_tail)) lines truncated] ..."
  echo ""
  echo "$text" | tail -n "$max_tail"
}
```

## JSON Schema Validation

```bash
validate_antlia_json() {
  local file="$1"
  local schema_name="$2"
  local schema_path="${PLUGIN_DIR}/schemas/${schema_name}.schema.json"
  vpython3 ${PLUGIN_TOOLS}/scripts/validate_json.py \
    --file "$file" --schema "$schema_path"
}
```

If validation fails, return `{"status": "failed", "reason": "schema_validation_failed"}`.

### Batch Validation (Sheriff only)

```bash
validate_antlia_json_batch() {
  local schema_dir="${PLUGIN_DIR}/schemas"
  vpython3 ${PLUGIN_TOOLS}/scripts/validate_json_batch.py \
    --pairs "$@" --schema-dir "$schema_dir"
}
```

## Issue JSON Write & Load

```bash
write_issue_json() {
  local issue_key="$1" issue_slug="$2"
  local target="${REPO_ROOT}/.antlia/issue_${issue_slug}.json"
  vpython3 -c "
import json, sys
pr = json.load(open('${REPO_ROOT}/.antlia/pull_result.json'))
for section in ['build_breaks', 'test_failures']:
    for item in pr.get(section, []):
        if item.get('uniqueLookup') == sys.argv[1]:
            json.dump(item, open(sys.argv[2], 'w'), indent=2)
            sys.exit(0)
print(f'Warning: issue {sys.argv[1]} not found', file=sys.stderr)
sys.exit(1)
" "$issue_key" "$target"
}

load_issue_json() {
  local issue_slug="$1"
  local target="${REPO_ROOT}/.antlia/issue_${issue_slug}.json"
  if [ ! -f "$target" ]; then
    echo "error: Issue JSON not found at $target"
    return 1
  fi
  ISSUE_JSON=$(cat "$target")
}
```

## Investigation Data Loading

```bash
INVESTIGATION_FILE="${REPO_ROOT}/.antlia/investigation/${ISSUE_SLUG}.json"
if [ -f "$INVESTIGATION_FILE" ]; then
  INVESTIGATION_BLOCK=$(cat "$INVESTIGATION_FILE")
else
  INVESTIGATION_BLOCK=""
fi
```

## File Write Safety

Verify files match allowed extensions from config (`fixer.allowedFileExtensions`). **Never modify** files matching blocked patterns (`fixer.blockedFilePatterns`) or files outside `${REPO_ROOT}`. Return `{"status": "failed", "reason": "disallowed_file_type"}` if violated.

## Retry Context

For ATTEMPT_NUMBER > 1:

    REVIEWER_FEEDBACK_BLOCK = "Previous reviewer feedback:\n" + NOTES["reviewer_feedback"]
    PRIOR_NOTES_BLOCK = "Prior attempt notes:\n" + NOTES content

Both empty on first attempt.
