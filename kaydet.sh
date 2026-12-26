#!/usr/bin/env bash
set -e
git add plan.json
git commit -qm "$1"
git push -q || { git pull -q --rebase && git push -q; }
