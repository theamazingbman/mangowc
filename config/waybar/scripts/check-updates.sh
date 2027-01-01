#!/usr/bin/env bash
set -u

if ! command -v dnf >/dev/null 2>&1; then
    echo "N/A"
    exit 0
fi

output=$(dnf check-update -q 2>/dev/null)
rc=$?

# 0 = no updates, 100 = updates available, anything else = error
if [ "$rc" -ne 0 ] && [ "$rc" -ne 100 ]; then
    exit 0
fi

updates=$(printf '%s\n' "$output" | awk 'NF >= 3 && $1 ~ /\./ { count++ } END { print count + 0 }')

if [ "$updates" -gt 0 ]; then
    printf '%s\n' "$updates"
fi
