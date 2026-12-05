#!/usr/bin/env bash
# devenv.sh hands the container the caller's stdin only when it is a terminal. A script piped to a shell
# (`ssh box bash -s <<EOF`) keeps the lines after a devenv.sh call; on 2026-12-04 a `destroy` swallowed them.
# A stub `docker` on PATH reads all of stdin when given -i, as `docker exec -i` does. No container is touched.
set -euo pipefail
D="$(cd "$(dirname "$0")" && pwd)"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
cat > "$T/docker" <<'STUB'
#!/usr/bin/env bash
for a in "$@"; do [ "$a" = -i ] && { cat > /dev/null; break; }; done
exit 0
STUB
chmod +x "$T/docker"

out="$(printf 'the next line\n' | PATH="$T:$PATH" bash -c '"$1" template-drop > /dev/null 2>&1; read -r l || true; echo "$l"' _ "$D/devenv.sh")"
if [ "$out" = "the next line" ]; then
  echo "PASS a piped caller keeps its stdin after a devenv.sh call"
else
  echo "FAIL a piped caller lost its stdin to devenv.sh (read: '$out')"; exit 1
fi
