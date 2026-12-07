#!/usr/bin/env bash
# Update Ashito on a server that runs the published images (a folder with
# docker-compose.yml and .env, no clone).
#
#   scripts/update.sh            # newest build of the version .env names
#   scripts/update.sh 0.0.2      # move to that version (sets ASHITO_VERSION)
#   scripts/update.sh --check    # only show what would change
#
# What it does:
#   1. downloads that version's docker-compose.yml (the old one is kept as
#      docker-compose.yml.bak) and example.env, for reference;
#   2. with a version given, sets ASHITO_VERSION in .env (old file: .env.bak).
#      Nothing else in .env is ever changed;
#   3. lists the settings example.env has that your .env doesn't mention. All
#      of them have defaults, so this is a "you may want these" list;
#   4. docker compose pull && docker compose up -d. Database migrations run
#      on start; last night's database dump is in DATA_LOCATION/backups.
# Started as "sh update.sh"? It needs bash: start again with it.
if [ -z "${BASH_VERSION:-}" ]; then exec bash "$0" "$@"; fi
set -euo pipefail

usage() { sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

version="" check=""
while [ $# -gt 0 ]; do
  case "$1" in
    --check) check=1; shift ;;
    -h|--help) usage ;;
    -*) echo "Unknown option: $1" >&2; usage 1 ;;
    *) version="${1#v}"; shift ;;
  esac
done
if [ -n "$version" ] && ! printf '%s' "$version" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
  echo "A version looks like 0.0.2 (got: $version)" >&2
  exit 1
fi

cd "$(dirname "$0")/.."
if [ ! -f docker-compose.yml ] || [ ! -f .env ]; then
  echo "No docker-compose.yml and .env in $(pwd). Put this script in a 'scripts' folder next to them." >&2
  exit 1
fi
if [ -d .git ]; then
  echo "This is a git checkout: update it with 'git pull' (then docker compose up -d --build)." >&2
  exit 1
fi

# The value of KEY in .env (the last one wins, as in docker compose).
setting() { sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" .env | tail -n 1 | tr -d "\r\"'"; }
# The settings a file mentions, set or commented out (#KEY=...).
keys() { sed -n 's/^#\{0,1\}[[:space:]]*\([A-Z][A-Z0-9_]*\)=.*/\1/p' "$1" | sort -u; }

current="$(setting ASHITO_VERSION)"
target="${version:-${current:-latest}}"
# Files come from the release's tag; "latest" (and anything else) from main.
if printf '%s' "$target" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then ref="v$target"; else ref="main"; fi
source_url="${ASHITO_SOURCE:-https://raw.githubusercontent.com/Swagarot/ashito}/$ref"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
for file in docker-compose.yml example.env; do
  if ! curl -fsSL -o "$tmp/$file" "$source_url/$file"; then
    echo "Can't download $file for $target ($source_url/$file). Does that version exist?" >&2
    exit 1
  fi
done

echo "Ashito: ${current:-latest} -> $target"
compose_changed=""
cmp -s docker-compose.yml "$tmp/docker-compose.yml" || compose_changed=1
if [ -n "$compose_changed" ]; then echo "docker-compose.yml: changed in this version"; else echo "docker-compose.yml: no change"; fi

keys .env > "$tmp/have"
keys "$tmp/example.env" > "$tmp/known"
missing="$(comm -13 "$tmp/have" "$tmp/known")"
if [ -n "$missing" ]; then
  echo "Settings your .env doesn't mention (optional; described in example.env):"
  printf '%s\n' "$missing" | sed 's/^/  /'
else
  echo ".env: mentions every setting"
fi

if [ -n "$check" ]; then
  echo "Nothing was changed (--check)."
  exit 0
fi

if [ -n "$compose_changed" ]; then
  cp -p docker-compose.yml docker-compose.yml.bak
  cat "$tmp/docker-compose.yml" > docker-compose.yml
fi
cat "$tmp/example.env" > example.env

if [ -n "$version" ] && [ "$version" != "$current" ]; then
  cp -p .env .env.bak
  if grep -q '^[[:space:]]*ASHITO_VERSION[[:space:]]*=' .env; then
    # Written through cat so .env keeps its owner and permissions.
    sed "s/^[[:space:]]*ASHITO_VERSION[[:space:]]*=.*/ASHITO_VERSION=$version/" .env.bak > "$tmp/env"
    cat "$tmp/env" > .env
  else
    printf '\nASHITO_VERSION=%s\n' "$version" >> .env
  fi
  echo ".env: ASHITO_VERSION=$version (the old file is .env.bak)"
fi

docker compose pull
docker compose up -d
echo "Updated. The version is in the app's menu; logs: docker compose logs -f server"
