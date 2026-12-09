#!/bin/sh
# Keep a pull request current with its base branch, unattended.
#
# Usage: pr-keep-current.sh <pull-request-number>
#
# Each tick compares the live base tip and head, then revalidates before
# the server-side update. It never checks out a worktree or judges a review.
#
# Exits 0 when the pull request is merged or closed, 3 on a merge conflict
# (the call fails and changes nothing; the conflict stop is the session's),
# 2 after thirty consecutive failed reads — a watch polling a repository
# it cannot read is noise, not a watch — and 5 when the installation that
# launched the watch was removed or superseded by an upgrade; restart it from
# the active plugin.
#
# `gh` resolves the repository from its working directory, so run this with
# its working directory set to a checkout of the repository the pull request
# lives in: any checkout without the supervisor configuration below, the
# registered task worktree with it. `skills/pr/SKILL.md`'s `Keep it current` states the
# rules; this script is the Omp route's actor.
#
# With `DAILY_DRIVER_PR_SUPERVISOR` set to the supervisor's absolute database
# path, register the PR first and run it from that registered task worktree.
# A configured but unregistered PR is refused, never sent through the
# in-memory route. Every tick then goes
# through `pr-active-supervisor.py`'s private legacy entry points, which
# retain an expected-head request durably across restart and never replay it
# until fresh evidence settles it. That route exits 4 when the registration
# cannot be verified or its shadow authority is stopped, held or superseded.

set -u

PR="${1:?usage: pr-keep-current.sh <pull-request-number>}"
INTERVAL="${KEEP_CURRENT_INTERVAL:-120}"
MAX_READ_FAILURES=30
UNSETTLED_ALERT=120
SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
SUPERVISOR="${DAILY_DRIVER_PR_SUPERVISOR:-}"
pending_head=

failures=0

# The detached service keeps the versioned installation directory it was
# started from. An upgrade removes that directory, so every later helper call
# would fail as an ordinary read and the watch would report ready while no
# currency check could run.
require_helper() {
    helper="$SCRIPT_DIR/$1"
    if [ ! -f "$helper" ] || [ ! -r "$helper" ]; then
        echo "pr-keep-current: installation helper $helper is missing or unreadable; the plugin installation was removed or superseded by an upgrade; restart the watch from the active plugin" >&2
        exit 5
    fi
}

read_failed() {
    failures=$((failures + 1))
    echo "pr-keep-current: read failed ($failures/$MAX_READ_FAILURES); retrying next tick"
    if [ "$failures" -ge "$MAX_READ_FAILURES" ]; then
        echo "pr-keep-current: giving up after $MAX_READ_FAILURES consecutive failed reads" >&2
        exit 2
    fi
    sleep "$INTERVAL"
}

# Configured route: the supervisor store admits, issues and accounts for every
# update. This branch has no PUT of its own.
supervised_watch() {
    require_helper pr-active-supervisor.py
    case "$SUPERVISOR" in
        /*) ;;
        *)
            echo "pr-keep-current: DAILY_DRIVER_PR_SUPERVISOR must be an absolute path; no update is permitted" >&2
            exit 4
            ;;
    esac
    if [ ! -f "$SUPERVISOR" ]; then
        echo "pr-keep-current: supervisor store $SUPERVISOR does not exist; register the PR first; no update is permitted" >&2
        exit 4
    fi
    backend="$SCRIPT_DIR/pr-active-supervisor.py"
    until pr_url=$(gh pr view "$PR" --json url --jq '.url'); do
        read_failed
    done
    require_helper pr-active-supervisor.py
    if ! binding=$(python3 "$backend" --database "$SUPERVISOR" legacy-bind --url "$pr_url" --worktree "$PWD"); then
        echo "pr-keep-current: supervisor registration for pull request $PR is unavailable or does not match this task worktree; no update is permitted" >&2
        exit 4
    fi
    if ! identity=$(printf '%s' "$binding" | jq -er '.identity') ||
        ! epoch=$(printf '%s' "$binding" | jq -er '.epoch'); then
        echo "pr-keep-current: supervisor binding is malformed; no update is permitted" >&2
        exit 4
    fi
    while :; do
        require_helper pr-active-supervisor.py
        if ! tick=$(python3 "$backend" --database "$SUPERVISOR" legacy-currency "$identity" --epoch "$epoch") ||
            ! result=$(printf '%s' "$tick" | jq -er '.result'); then
            read_failed
            continue
        fi
        case "$result" in
            unavailable)
                read_failed
                continue
                ;;
        esac
        failures=0
        case "$result" in
            terminal)
                echo "pr-keep-current: pull request $PR is $(printf '%s' "$tick" | jq -r '.state'); watch ends"
                exit 0
                ;;
            conflict)
                echo "pr-keep-current: pull request $PR conflicts with its base; watch ends for the conflict stop" >&2
                exit 3
                ;;
            fenced)
                echo "pr-keep-current: supervisor authority for pull request $PR was stopped, held or superseded; watch ends without update" >&2
                exit 4
                ;;
            pending)
                outcome=$(printf '%s' "$tick" | jq -r '.outcome')
                age=$(printf '%s' "$tick" | jq -r '.age | floor')
                if [ "$age" -gt "$UNSETTLED_ALERT" ]; then
                    echo "pr-keep-current: retained update request ($outcome) has not settled after ${age}s; diagnose before any retry; observing without replay" >&2
                else
                    echo "pr-keep-current: retained update request ($outcome) has not settled; observing without replay"
                fi
                ;;
            accepted)
                echo "pr-keep-current: proven stale; server-side update requested and retained until settled"
                ;;
            unknown)
                echo "pr-keep-current: update-branch outcome uncertain; retained and observing without replay" >&2
                ;;
            changed)
                echo "pr-keep-current: PR changed before update; reconciling next tick"
                ;;
        esac
        sleep "$INTERVAL"
    done
}

if [ -n "$SUPERVISOR" ]; then
    supervised_watch
fi

while :; do
    require_helper pr-supervisor.py
    if pr_url=$(gh pr view "$PR" --json url --jq '.url') &&
        observation=$(python3 "$SCRIPT_DIR/pr-supervisor.py" currency --url "$pr_url") &&
        pr_state=$(printf '%s' "$observation" | jq -er '.state') &&
        currency=$(printf '%s' "$observation" | jq -r '.currency') &&
        head=$(printf '%s' "$observation" | jq -er '.head'); then
        failures=0
    else
        failures=$((failures + 1))
        echo "pr-keep-current: read failed ($failures/$MAX_READ_FAILURES); retrying next tick"
        if [ "$failures" -ge "$MAX_READ_FAILURES" ]; then
            echo "pr-keep-current: giving up after $MAX_READ_FAILURES consecutive failed reads" >&2
            exit 2
        fi
        sleep "$INTERVAL"
        continue
    fi

    case "$pr_state" in
        MERGED | CLOSED)
            echo "pr-keep-current: pull request $PR is $pr_state; watch ends"
            exit 0
            ;;
    esac

    case "$currency" in
        conflict)
            echo "pr-keep-current: pull request $PR conflicts with its base; watch ends for the conflict stop" >&2
            exit 3
            ;;
        current)
            pending_head=
            ;;
        update_candidate)
            if [ -n "$pending_head" ]; then
                if [ "$pending_head" = "$head" ]; then
                    echo "pr-keep-current: accepted update has not settled; observing without replay"
                    sleep "$INTERVAL"
                    continue
                fi
                pending_head=
            fi
            require_helper pr-supervisor.py
            if ! latest=$(python3 "$SCRIPT_DIR/pr-supervisor.py" currency --url "$pr_url"); then
                echo "pr-keep-current: pre-update comparison failed; retrying next tick" >&2
                sleep "$INTERVAL"
                continue
            fi
            if [ "$observation" != "$latest" ]; then
                echo "pr-keep-current: PR changed before update; reconciling next tick"
                sleep "$INTERVAL"
                continue
            fi
            pending_head=$head
            endpoint=$(printf '%s' "$pr_url" | jq -Rr 'sub("^https://[^/]+/"; "") | sub("/pull/"; "/pulls/")')
            hostname=$(printf '%s' "$pr_url" | jq -Rr 'capture("^https://(?<host>[^/]+)/").host')
            echo "pr-keep-current: proven stale; requesting server-side update"
            if update_output=$(gh api --hostname "$hostname" --method PUT "repos/$endpoint/update-branch" -f "expected_head_sha=$head" 2>&1); then
                printf '%s\n' "$update_output"
            else
                printf '%s\n' "$update_output" >&2
                case "$update_output" in
                    *"Cannot update PR branch due to conflicts"*)
                        echo "pr-keep-current: pull request $PR conflicts with its base; watch ends for the conflict stop" >&2
                        exit 3
                        ;;
                esac
                echo "pr-keep-current: update-branch outcome uncertain; observing without replay" >&2
            fi
            ;;
    esac

    sleep "$INTERVAL"
done
