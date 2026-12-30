#!/usr/bin/env bash
# `task bench`: the scenarios on several benches at once, and one verdict.
# bench.sh [how many benches] [what pytest must play, on one bench]
cd "$(dirname "$0")" || exit

# A bench takes 1.5 GB and a core: 3 GB stay free, and CI's 8 parts are enough.
fit() {
  local free n
  free=$(awk '/MemAvailable/ { print int($2 / 1024) }' /proc/meminfo)
  n=$(((free - 3072) / 1536))
  n=$((n > 8 ? 8 : n))
  n=$((n > $(nproc) / 2 ? $(nproc) / 2 : n))
  echo $((n > 1 ? n : 1))
}

parts=$1
shift
((parts > 8)) && parts=8 # There are networks for 8.
if (($#)); then
  parts=1
else
  parts=${parts:-$(fit)}
  ((parts > 1)) || exec docker compose up --build --force-recreate --exit-code-from tests
fi

bench() {
  local n=$1
  shift
  PART=$n/$parts NET=$(((n - 1) * 32)) PROXY=$(((n - 1) * 32 + 16)) docker compose -p "${COMPOSE_PROJECT_NAME:-easy-cameras-bench}-$n" \
    -f compose.yml -f parts.yml "$@"
}
logs=$(mktemp -d)
pids=()
down() {
  trap '' INT TERM HUP
  ((${#pids[@]})) && kill "${pids[@]}" 2>/dev/null && wait
  for n in $(seq "$parts"); do bench "$n" down >/dev/null 2>&1 & done
  wait
  rm -rf "$logs"
}
trap down EXIT
trap 'exit 130' INT TERM HUP

# One after the other: the first builds, the others find it built.
for n in $(seq "$parts"); do
  bench "$n" down >/dev/null 2>&1
  bench "$n" build --quiet || bench "$n" build --quiet || exit
done

if (($#)); then
  bench 1 run --rm --use-aliases tests pytest -v "$@"
  exit
fi

echo "Playing on $parts benches."
for n in $(seq "$parts"); do
  bench "$n" up --exit-code-from tests </dev/null >"$logs/$n" 2>&1 &
  pids[n]=$!
done
red=0
for n in $(seq "$parts"); do
  if wait "${pids[n]}"; then
    echo "Part $n/$parts: green. $(grep -o '[0-9]* passed.* in [^=]*' "$logs/$n")"
  else
    red=1
    echo "Part $n/$parts: RED."
    # The failures of its tests; without any, what its containers said.
    sed -n '/=== \(FAILURES\|ERRORS\) ===/,$p' "$logs/$n" | grep . || {
      cat "$logs/$n"
      bench "$n" logs --tail 200
    }
  fi
done
exit $red
