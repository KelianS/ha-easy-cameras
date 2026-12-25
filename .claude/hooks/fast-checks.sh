#!/usr/bin/env bash
# Runs the fast checks when the assistant ends its turn, unless nothing moved since they last passed.
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0

docker=(docker)
[[ $OSTYPE == msys* || $OSTYPE == cygwin* ]] && docker=(wsl docker)
command -v task >/dev/null && "${docker[@]}" info >/dev/null 2>&1 || exit 0

passed=$(git rev-parse --git-path fast-checks-passed)
now=$({
  git diff HEAD
  git ls-files -z --others --exclude-standard | xargs -0 -r sha1sum
  git rev-parse HEAD
} 2>/dev/null | git hash-object --stdin)
[[ $now == "$(cat "$passed" 2>/dev/null)" ]] && exit 0

if report=$(task lint 2>&1); then
  echo "$now" >"$passed"
  exit 0
fi
echo "task lint is red. Fix the cause, never the check:" >&2
grep -v '^#[0-9]' <<<"$report" | tail -40 >&2
exit 2
