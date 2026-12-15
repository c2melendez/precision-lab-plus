#!/usr/bin/env bash
# Install only the existing QA browser tools in an isolated npm graph.
# The application must already have been installed from its own lockfile.
set -euo pipefail
if [[ $# -ne 1 ]]; then echo 'Usage: browser-tools.sh playwright|playwright-axe|playwright-rollup-axe' >&2; exit 64; fi
case "$1" in
  playwright) axe=false; rollup=false ;;
  playwright-axe) axe=true; rollup=false ;;
  playwright-rollup-axe) axe=true; rollup=true ;;
  *) echo 'Unsupported browser tool profile' >&2; exit 64 ;;
esac
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
cwd="$(pwd -P)"
if [[ "$cwd" != "$root/frontend" && "$cwd" != "$root/lite" ]]; then echo 'Unexpected browser application directory' >&2; exit 65; fi
if [[ ! -f package.json || ! -f package-lock.json || ! -d node_modules || ! -d "${RUNNER_TEMP:-/nonexistent}" ]]; then
  echo 'Run locked app install first; runner temp required' >&2; exit 66
fi
if [[ "$rollup" == true ]]; then
  node -e 'const a=require("./package-lock.json").packages["node_modules/rollup"],b=require("./node_modules/rollup/package.json"); if(a?.version!=="4.65.0"||b.version!==a.version) process.exit(1)'
fi
lock_before="$(sha256sum package-lock.json)"
packages=(playwright playwright-core @playwright/test)
if [[ "$axe" == true ]]; then packages+=(@axe-core/playwright); fi
# Never overwrite an application module, executable or an existing link.
for p in "${packages[@]}" .bin/playwright; do
  if [[ -e "node_modules/$p" || -L "node_modules/$p" ]]; then echo "Browser tool collision: $p" >&2; exit 67; fi
done
tools="$(mktemp -d "$RUNNER_TEMP/sci-browser-tools.XXXXXXXX")"
if [[ "$axe" == true ]]; then
  printf '%s\n' '{"private":true,"dependencies":{"@playwright/test":"1.63.0","playwright":"1.63.0","playwright-core":"1.63.0","@axe-core/playwright":"4.13.0"}}' > "$tools/package.json"
else
  printf '%s\n' '{"private":true,"dependencies":{"@playwright/test":"1.63.0","playwright":"1.63.0","playwright-core":"1.63.0"}}' > "$tools/package.json"
fi
# This npm invocation cannot re-resolve the application Babel dependency graph.
(cd "$tools" && npm install)
node - "$tools" <<'NODE'
const fs = require('node:fs');
const path = require('node:path');
const root = process.argv[2];
const dependencies = JSON.parse(fs.readFileSync(path.join(root, 'package.json'))).dependencies;
const lock = JSON.parse(fs.readFileSync(path.join(root, 'package-lock.json')));
for (const [name, version] of Object.entries(dependencies)) {
  const module = JSON.parse(fs.readFileSync(path.join(root, 'node_modules', name, 'package.json')));
  if (module.version !== version || lock.packages['node_modules/' + name]?.version !== version) throw new Error('Unexpected browser tool version: ' + name);
}
NODE
[[ -x "$tools/node_modules/.bin/playwright" ]]
[[ "$(sha256sum package-lock.json)" == "$lock_before" ]]
for p in "${packages[@]}" .bin/playwright; do
  mkdir -p "node_modules/$(dirname "$p")"
  ln -s "$tools/node_modules/$p" "node_modules/$p"
done
[[ "$(sha256sum package-lock.json)" == "$lock_before" ]]
printf 'SCI isolated browser tools profile=%s app lock unchanged: %s\n' "$1" "$lock_before"
printf 'Isolated tool lock SHA256: '
sha256sum "$tools/package-lock.json"
