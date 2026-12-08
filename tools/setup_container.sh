#!/usr/bin/env bash
# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tools/setup_container.sh, Version: 0.0.5 (2026-12-08)
#
# Rebuild the whole test environment in a fresh build container
# (rule CODE-10).
#
# A build container starts empty, and the three harnesses are slow to
# rebuild by hand and easy to get wrong. This script is the record of
# what the environment is, in one file.
#
# Run it from the repository root. It reads the three pin files that
# live there, so the environment always matches the tree it was cloned
# from rather than a version written down somewhere else.
#
#   git clone https://github.com/TheThinkingHome/latency_sentinel.git w1
#   cd w1 && ./tools/setup_container.sh
#
# It is safe to run again. An environment that already exists is
# brought up to its pins, so a second run costs seconds.

set -uo pipefail

PREFIX="${LATENCY_SENTINEL_ENV_PREFIX:-/home/claude}"
TREE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

PYTHON_VERSION="3.14.6"
UV_VERSION="0.12.17"
# The SHA-256 uv publishes beside that release's archive. A download that
# does not match is never unpacked. Change it with UV_VERSION.
UV_SHA256="fa82fd8dde8e8eefdecada6aa0889666556cfceb690d06e0c3bca49eb3070a63"
UV="/usr/local/bin/uv"
RUFF_PIN="0.15.22"
BANDIT_PIN="1.9.4"
MYPY_PIN="2.3.1"

FLOOR_ENV="$PREFIX/venv_floor"       # the minimum hacs.json declares
CURRENT_ENV="$PREFIX/venv_current"   # the newest release the testers can install
NEXT_ENV="$PREFIX/venv_next"         # the newest Home Assistant, a beta before it ships
TOOLS_ENV="$PREFIX/venv_tools"       # ruff and bandit, pinned

say() { printf '\n== %s\n' "$*"; }
note() { printf '   %s\n' "$*"; }
die() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }

cd "$TREE" || die "cannot reach the repository root"
for pins in requirements_test_floor.txt requirements_test.txt requirements_test_next.txt; do
  [ -f "$pins" ] || die "$pins is not here; run this from the repository root"
done

# ------------------------------------------------------------------ uv
#
# The container ships an older uv in ~/.local/bin, first on the path,
# that cannot find Python 3.14.6. A current uv installed to
# /usr/local/bin knows it. Calling uv by its full path everywhere below
# is deliberate, so the older one can never be used by accident.

say "uv"
if [ -x "$UV" ] && "$UV" --version 2>/dev/null | grep -q " $UV_VERSION "; then
  note "already here: $("$UV" --version)"
else
  ARCHIVE="uv-x86_64-unknown-linux-gnu.tar.gz"
  URL="https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/${ARCHIVE}"
  TMP="$(mktemp -d)"
  curl -sSL -o "$TMP/$ARCHIVE" "$URL" || die "cannot download uv from $URL"
  echo "$UV_SHA256  $TMP/$ARCHIVE" | sha256sum -c --status \
    || die "uv from $URL does not match its pinned SHA-256; not installed"
  tar xzf "$TMP/$ARCHIVE" -C "$TMP" || die "cannot unpack uv"
  cp "$TMP"/uv-x86_64-unknown-linux-gnu/uv "$TMP"/uv-x86_64-unknown-linux-gnu/uvx /usr/local/bin/ \
    || die "cannot install uv to /usr/local/bin"
  rm -rf "$TMP"
  note "installed: $("$UV" --version)"
fi

# ------------------------------------------------------- the harnesses
#
# Three, so the suite runs on the whole range a user can install on
# (rule REL-01). From 2026.11 Home Assistant's own harness is installed
# from the release tag; the root conftest.py lets the tests import it
# under the older name.

build_env() {  # $1 path  $2 label  $3.. install arguments
  local path="$1" label="$2"; shift 2
  if [ -x "$path/bin/python" ]; then
    note "$label already built"
  else
    "$UV" venv --python "$PYTHON_VERSION" "$path" >/dev/null 2>&1 \
      || die "cannot create $label at $path on Python $PYTHON_VERSION"
  fi
  "$UV" pip install --quiet --python "$path/bin/python" "$@" \
    || die "cannot install into $label"
}

ha_version() {  # $1 environment
  "$1/bin/python" -c 'from homeassistant.const import __version__ as v; import sys; print("Home Assistant", v, "on Python", sys.version.split()[0])'
}

say "floor harness"
build_env "$FLOOR_ENV" "venv_floor" -r requirements_test_floor.txt
note "$(ha_version "$FLOOR_ENV")"

say "current harness"
# mypy goes in beside this harness rather than with the other linters,
# so it type-checks against the Home Assistant the testers run
# (rule CODE-04).
build_env "$CURRENT_ENV" "venv_current" -r requirements_test.txt "mypy==$MYPY_PIN"
note "$(ha_version "$CURRENT_ENV")"

say "next harness"
build_env "$NEXT_ENV" "venv_next" -r requirements_test_next.txt
note "$(ha_version "$NEXT_ENV")"

# ------------------------------------------------------------- linters
#
# Pinned. A release is judged on whether it adds findings rather than on
# a clean bill, and an unpinned linter makes that comparison meaningless
# (rule CODE-04).

say "linters"
build_env "$TOOLS_ENV" "venv_tools" "ruff==$RUFF_PIN" "bandit==$BANDIT_PIN"
note "$("$TOOLS_ENV/bin/ruff" --version)"
note "bandit $("$TOOLS_ENV/bin/bandit" --version 2>&1 | head -1 | awk '{print $2}')"
note "$("$CURRENT_ENV/bin/mypy" --version)"

# ------------------------------------------------------- panel checks
#
# The dashboard's own checks run its JavaScript in a simulated browser
# (rule CODE-15). Node.js comes with the container; jsdom is installed
# from the lock file beside the checks, so it is the same each time.

say "panel checks"
if command -v node >/dev/null 2>&1; then
  (cd tools/panel_checks && npm ci --no-audit --no-fund --silent)
  note "node $(node --version), jsdom $(node -p "require('./tools/panel_checks/node_modules/jsdom/package.json').version")"
else
  note "no Node.js: the panel checks cannot run here"
fi

# ------------------------------------------------------------- the gate
#
# A standard gate runs the suite once on each harness; GATE_RUNS=2 makes
# it a double gate. Then the linters. One line per run in the summary
# file (rule REL-02).
#
# Two runs must never overlap. A second run loads the processor, and the
# timing tests then fail on the load rather than on their merits
# (rule CODE-06). The gate refuses to start beside a run already going.

say "gate script"
cat > "$PREFIX/gate.sh" <<GATE
#!/usr/bin/env bash
# Written by tools/setup_container.sh. Run it detached:
#   cd $PREFIX && setsid nohup ./gate.sh >/dev/null 2>&1 < /dev/null &
# GATE_RUNS=2 for a double gate.
TREE="\${1:-$TREE}"
RUNS="\${GATE_RUNS:-1}"
SUM="$PREFIX/gate_summary.txt"
cd "\$TREE" || exit 1

# Count python processes running pytest, not every command line that
# mentions it: a shell invoking the gate carries the words in its own
# arguments and would otherwise look like a run in progress.
running=\$(ps -eo comm,args | awk '\$1 ~ /^python/ && /-m pytest/ {n++} END {print n+0}')
if [ "\$running" -gt 0 ]; then
  echo "a suite run is already going; stop it by process number first" >&2
  ps -eo pid,etimes,comm,args | awk '\$3 ~ /^python/ && /-m pytest/' >&2
  exit 1
fi

scratch=\$(ls tests/ | grep -vE '^(__init__|conftest|helpers|test_[a-z0-9_]+)\.py\$|^(fixtures|recordings|__pycache__)\$')
if [ -n "\$scratch" ]; then
  echo "files in tests/ that are not part of the suite: \$scratch" >&2
  exit 1
fi

echo "=== gate start \$(date -u) tree=\$TREE runs=\$RUNS ===" >> "\$SUM"
run() {  # \$1 label  \$2 python
  local label="\$1" py="\$2" out start rc el
  out=\$(mktemp); start=\$SECONDS
  "\$py" -m pytest tests -q -p no:sugar -p no:respx -rfExXs --timeout=120 > "\$out" 2>&1
  rc=\$?; el=\$((SECONDS-start))
  echo "\$label rc=\$rc \${el}s :: \$(tail -1 "\$out")" >> "\$SUM"
  cp "\$out" "$PREFIX/gate_\${label}.log"; rm -f "\$out"
}
for pass in \$(seq 1 "\$RUNS"); do
  run floor_\$pass   $FLOOR_ENV/bin/python
  run current_\$pass $CURRENT_ENV/bin/python
  run next_\$pass    $NEXT_ENV/bin/python
done
{
  printf 'ruff: ';   $TOOLS_ENV/bin/ruff check custom_components/ tests/ tools/ conftest.py 2>&1 | tail -1
  printf 'bandit issues: '; $TOOLS_ENV/bin/bandit -q -r custom_components 2>&1 | grep -c "Issue:"
  printf 'mypy errors: ';  $CURRENT_ENV/bin/mypy custom_components/latency_sentinel 2>&1 | grep -c "error:"
  printf 'comments: '; python3 tools/check_comments.py . 2>&1 | tail -1
  printf 'panel checks: '
  failed=0; passed=0
  for check in tools/panel_checks/check_*.js; do
    line=\$(LC_ALL=en_US.UTF-8 node "\$check" 2>&1 | tail -1)
    # A check that stopped before its summary line counts as a failure.
    case "\$line" in
      *" passed, "*" failed") ;;
      *) line="0 passed, 1 failed" ;;
    esac
    passed=\$((passed + \$(echo "\$line" | awk '{print \$1+0}')))
    failed=\$((failed + \$(echo "\$line" | awk '{print \$3+0}')))
  done
  echo "\$passed passed, \$failed failed"
  # The page on a phone, in a real browser, where Chrome is installed.
  printf 'words whole: '
  python3 tools/panel_checks/check_words_whole.py 2>&1 | tail -1
  echo "=== gate done \$(date -u) ==="
} >> "\$SUM"
GATE
chmod +x "$PREFIX/gate.sh"
note "written to $PREFIX/gate.sh"

cat <<DONE

== ready

  the suite   $CURRENT_ENV/bin/python -m pytest tests -q -p no:sugar -p no:respx --timeout=120
  the gate    cd $PREFIX && setsid nohup ./gate.sh >/dev/null 2>&1 < /dev/null &
              then read $PREFIX/gate_summary.txt
DONE
