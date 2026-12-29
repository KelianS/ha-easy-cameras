#!/usr/bin/env bash
# Keeps the screens of a run on the branch "screens": those of main under main/, and those a
# pull request changes under pr/<number>/, which one comment shows before and after.
set -euo pipefail

screens=$GITHUB_WORKSPACE/screens
git init --quiet "$RUNNER_TEMP/screens"
cd "$RUNNER_TEMP/screens"
gh auth setup-git
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git remote add origin "$GITHUB_SERVER_URL/$GITHUB_REPOSITORY"
if git fetch --quiet --depth 1 origin screens; then git checkout --quiet FETCH_HEAD; fi

if [[ $GITHUB_EVENT_NAME == push ]]; then
  to=main
  for kept in pr/*; do
    if [[ -d $kept && $(gh pr view "${kept#pr/}" --repo "$GITHUB_REPOSITORY" --json state --jq .state) == @(CLOSED|MERGED) ]]; then
      rm -r "$kept"
    fi
  done
  mkdir -p main
  echo "$GITHUB_SHA" >main/commit
elif [[ -d main ]]; then
  to=pr/$PR
  rm -rf "$to"
else
  echo "No screens of main yet: nothing to compare with." >>"$GITHUB_STEP_SUMMARY"
  exit
fi

# A screen changed when its picture without what moves did.
mapfile -t changed < <(
  find main "$screens" -name "*.still.png" -printf "%P\n" 2>/dev/null | sort -u |
    while read -r still; do
      cmp --silent "main/$still" "$screens/$still" 2>/dev/null || echo "${still%.still.png}"
    done
)
for screen in "${changed[@]}"; do
  if [[ -f $screens/$screen.png ]]; then
    mkdir -p "$to/${screen%/*}"
    cp "$screens/$screen.png" "$to/${screen%/*}"
    if [[ $to == main ]]; then cp "$screens/$screen.still.png" "$to/${screen%/*}"; fi
  else
    rm -f "$to/$screen".{png,still.png}
  fi
done

git add --all
if ! git diff --cached --quiet; then
  git commit --quiet --message "$to, by run $GITHUB_RUN_ID"
  git push --quiet origin HEAD:screens || {
    # Another run pushed meanwhile, other pictures.
    git fetch --quiet origin screens
    git rebase --quiet FETCH_HEAD
    git push --quiet origin HEAD:screens
  }
fi
if [[ $to == main ]]; then exit; fi

comments=repos/$GITHUB_REPOSITORY/issues
comment=$(gh api "$comments/$PR/comments" --paginate \
  --jq '.[] | select(.user.login == "github-actions[bot]" and (.body | startswith("<!-- screens -->"))) | .id' | head -n 1)
if [[ ${#changed[@]} == 0 ]]; then
  echo "No screen changed." >>"$GITHUB_STEP_SUMMARY"
  if [[ -n $comment ]]; then gh api --silent --method DELETE "$comments/comments/$comment"; fi
  exit
fi

at=https://raw.githubusercontent.com/$GITHUB_REPOSITORY/$(git rev-parse HEAD)
picture() { if [[ -f $1 ]]; then echo "<img width=\"300\" src=\"$at/$1\">"; fi; }
body="<!-- screens -->
| Écran | Avant $(cat main/commit || true) | Après |
|---|---|---|"
for screen in "${changed[@]}"; do
  # In French, unless only the English one changed.
  if [[ $screen == en/* && " ${changed[*]} " == *" fr/${screen#en/} "* ]]; then continue; fi
  body+=$'\n'"| \`$screen\` | $(picture "main/$screen.png") | $(picture "$to/$screen.png") |"
done
echo "$body" >>"$GITHUB_STEP_SUMMARY"
if [[ -n $comment ]]; then
  gh api --silent --method PATCH "$comments/comments/$comment" --raw-field body="$body"
else
  gh api --silent "$comments/$PR/comments" --raw-field body="$body"
fi
