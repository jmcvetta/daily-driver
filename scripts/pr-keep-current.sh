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
# it cannot read is noise, not a watch — 4 when checkout-local pending update
# state is unavailable, malformed or unsafe (no update is permitted), and 5
# when the installation that launched the watch was removed or superseded by
# an upgrade; restart it from the active plugin.
#
# `gh` resolves the repository from its working directory, so run this with
# its working directory set to a checkout of the repository the pull request
# lives in: any checkout without the supervisor configuration below, the
# registered task worktree with it. `skills/pr/SKILL.md`'s `Keep it current` states the
# rules; this script is the Omp route's actor.
#
# Without configuration, the expected head admitted for an update is retained
# below the checkout's Git common directory and protected by a per-PR process
# lock, so a detach or restart observes the result instead of replaying the
# same request. That state does not coordinate independent clones and does not
# retroactively account for requests made by older code.
#
# With `DAILY_DRIVER_PR_SUPERVISOR` set to the supervisor's absolute database
# path, register the PR first and run it from that registered task worktree.
# A configured but unregistered PR is refused, never sent through the local
# route. Every tick then goes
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

require_helper pr-supervisor.py
require_helper pr-local-currency.py
until pr_url=$(gh pr view "$PR" --json url --jq '.url'); do
    read_failed
done
failures=0

while :; do
    require_helper pr-supervisor.py
    require_helper pr-local-currency.py
    tick=$(python3 "$SCRIPT_DIR/pr-local-currency.py" --url "$pr_url" --worktree "$PWD")
    status=$?
    if [ "$status" -eq 4 ]; then
        exit 4
    elif [ "$status" -ne 0 ] || ! result=$(printf '%s' "$tick" | jq -er '.result'); then
        read_failed
        continue
    fi

    case "$result" in
        unavailable)
            read_failed
            continue
            ;;
        busy)
            echo "pr-keep-current: another watcher holds the local update lock; retrying next tick"
            sleep "$INTERVAL"
            continue
            ;;
    esac
    failures=0

    case "$result" in
        terminal)
            pr_state=$(printf '%s' "$tick" | jq -er '.state')
            echo "pr-keep-current: pull request $PR is $pr_state; watch ends"
            exit 0
            ;;
        conflict)
            output=$(printf '%s' "$tick" | jq -r '.output // empty')
            if [ -n "$output" ]; then
                printf '%s\n' "$output" >&2
            fi
            echo "pr-keep-current: pull request $PR conflicts with its base; watch ends for the conflict stop" >&2
            exit 3
            ;;
        current)
            ;;
        changed)
            echo "pr-keep-current: PR changed before update; reconciling next tick"
            ;;
        pending)
            echo "pr-keep-current: retained update request has not settled; observing without replay"
            ;;
        accepted)
            output=$(printf '%s' "$tick" | jq -r '.output // empty')
            if [ -n "$output" ]; then
                printf '%s\n' "$output"
            fi
            echo "pr-keep-current: proven stale; server-side update requested and retained until settled"
            ;;
        unknown)
            output=$(printf '%s' "$tick" | jq -r '.output // empty')
            if [ -n "$output" ]; then
                printf '%s\n' "$output" >&2
            fi
            echo "pr-keep-current: update-branch outcome uncertain; retained and observing without replay" >&2
            ;;
        precheck_failed)
            echo "pr-keep-current: pre-update comparison failed; retrying next tick" >&2
            ;;
        *)
            read_failed
            continue
            ;;
    esac

    sleep "$INTERVAL"
done
