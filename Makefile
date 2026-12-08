#===============================================================================
#
# Makefile
#
#===============================================================================

SHELL := /bin/bash
.SHELLFLAGS := -o pipefail -c

.PHONY: __git_sync_run check-git-sync omp-update-daily-driver check check-plugin check-skills check-agents check-scripts \
	check-manifests check-release-paths check-constitution check-ask-in-chat check-title-gate \
	check-omp-extension check-omp-guard-differential check-omp-plugin check-model-class-roles check-antigravity-install \
	check-omp-cache-clean check-omp-embark-title-live check-omp-routing-live \
	check-worktrunk-install check-labels check-infra check-plugin-validity check-runtime check-pr-keep-current \
	check-issue-infra check-model-telemetry model-telemetry check-checkov check-zizmor check-ci-select \
	check-evals-judge-runtime \
	evals-install evals-setup-claude evals-setup-omp evals-plan evals-judge-preflight evals-judge-calibrate \
	evals-variants evals-preflight evals-record evals-render-routes evals-render-results evals-leaks check-evals-leaks evals-run evals-run-omp \
	evals-campaign-preflight evals-check-omp-gateway-mapping \
	evals-run-omp-glm-5-3 evals-run-omp-glm-5-3-flash evals-run-omp-deepseek-v4-pro evals-run-omp-deepseek-v4-1-flash \
	check-claude-dependency evals-run-omp-gpt-5-6-sol evals-run-omp-gpt-6-sol evals-run-omp-gpt-6-luna \
	evals-run-codex evals-run-comparison evals-run-classes evals-run-haiku-5-5

# The `coder_eval` release the eval suites are written against. Pinned on
# purpose: being able to hold a version back is the whole reason the suites are
# not written for `claude plugin eval`, which ships inside the CLI and moves
# when it does. See docs/notes/0002-eval-harness.md.
CODER_EVAL_VERSION := 0.11.6

# Usage telemetry is ON by default in `coder_eval`, to a UiPath-controlled
# Application Insights endpoint, via a connection string baked into the
# package. It is ingestion-only and documented, and it is still not something a
# tool that may one day gate a merge should do without being asked. The
# decision here is OFF, and it is made in the one place both eval targets go
# through so it cannot be forgotten at a prompt.
#
# CREDENTIALS: Claude arms and judges inherit this shell's subscription auth.
# Never run an Anthropic model through the API or the Vercel AI Gateway, and
# set no ANTHROPIC_* variable. See "Credentials" in evals/README.md.
# Resolve adapters from this checkout, not another worktree's shared tool install.
CODER_EVAL := TELEMETRY_ENABLED=false uv tool run --isolated --python 3.13 \
	--from coder-eval==$(CODER_EVAL_VERSION) \
	--with typer==0.24.1 \
	--with-editable "$(CURDIR)/evals/coder-eval-omp" \
	--with-editable "$(CURDIR)/evals/coder-eval-codex" coder-eval

# The Omp arms' environment, for every target. Omp reads the Vercel AI Gateway
# key from AI_GATEWAY_API_KEY; a Claude Code cloud container exports it as
# VERCEL_AI_GATEWAY_API_KEY, so the second name fills the first when it is
# unset. Omp's installer puts `omp` in ~/.local/bin, or in ~/.bun/bin when it
# installs through Bun; both are appended, so they shadow nothing. See
# scripts/evals-setup-omp.sh for the source of the key name.
AI_GATEWAY_API_KEY ?= $(VERCEL_AI_GATEWAY_API_KEY)
ifneq ($(AI_GATEWAY_API_KEY),)
export AI_GATEWAY_API_KEY
endif
export PATH := $(PATH):$(HOME)/.local/bin:$(HOME)/.bun/bin

# Dev dependencies of the Python legs, managed with uv. The repository has no
# Python packaging -- the root `pyproject.toml` declares no package, only the
# dev dependency group the legs read from -- and the legs that import nothing
# third-party stay that way. PyYAML is the one declared exception: the dev
# group names it, and the two scripts that read YAML import it
# (`scripts/evals-preflight.py`, `scripts/evals-variants.py`).
#
# The legs run under `uv run --frozen`: uv syncs the environment from
# `uv.lock` into `.venv/` at the repository root before the script starts.
# A venv interpreter's imports resolve from its own site-packages, not from
# the user site. This keeps PyYAML available to each YAML-reading script.
# `--frozen` refuses to run against a `uv.lock` that disagrees with
# `pyproject.toml` rather than re-resolving it: a drift is a loud failure
# for whoever edits the declaration next, not a silent environment change.
#
# CI installs uv itself -- one step in ci.yml, before `make check` -- and
# installs nothing else Python: the legs sync their own environment, so the
# laptop and CI get PyYAML from the same lock and cannot drift apart.

# __git_sync_run: implementation for the `wt sync` alias, which switches to
# master's worktree before invoking this target. Pull the remote, prune
# references, then let Worktrunk remove every branch and worktree it finds
# integrated into master, including squash-merged ones. Dirty or locked
# worktrees remain untouched.
__git_sync_run:
	git pull
	git fetch --prune
	@remote=$$(git config --get branch.master.remote); \
	if [ -z "$$remote" ]; then \
		printf 'WARN: master has no remote; skipping branch cleanup\n' >&2; \
		exit 0; \
	fi; \
	if ! wt step prune --foreground --min-age 0; then \
		printf 'WARN: worktree cleanup failed\n' >&2; \
	fi

# omp-update-daily-driver: refresh this repository's installed Omp plugin
# without deleting Omp's shared plugin state. Updating the marketplace replaces
# its cached clone; upgrading force-reinstalls the plugin's cached bytes.
omp-update-daily-driver:
	omp plugin marketplace update daily-driver
	omp plugin upgrade daily-driver@daily-driver
# Switch OCR between the Vercel AI Gateway and the saved ChatGPT subscription.
# Usage:
#   make ocr-set-vercel-model MODEL=deepseek/deepseek-v4.1-flash-1017
#   make ocr-set-openai-codex
# First-time ChatGPT subscription setup: ocr auth login --provider chatgpt
# The Vercel API key stays in the environment and is read by OCR at request time.
.PHONY: ocr-set-vercel-model ocr-set-openai-codex
ocr-set-vercel-model: export OCR_MODEL = $(MODEL)
ocr-set-vercel-model:
	@scripts/ocr-model.sh vercel "$$OCR_MODEL"

ocr-set-openai-codex:
	@scripts/ocr-model.sh openai-codex



# `check` remains the local all-groups convenience target. CI selects leaf
# checks from changed inputs and runs each selected check as a named step.
check: check-release-paths check-plugin-validity check-runtime check-issue-infra check-model-telemetry check-ci-select

check-plugin-validity: check-plugin check-skills check-agents \
	check-manifests check-claude-dependency

check-runtime: check-constitution check-ask-in-chat check-title-gate check-omp-extension check-model-class-roles \
	check-omp-guard-differential check-omp-cache-clean check-git-sync \
	check-worktrunk-install check-scripts check-pr-keep-current check-evals-judge-runtime

# Exercise the shell-integrated alias in isolated Git repositories only.
check-git-sync:
	python3 scripts/check-git-sync.py


check-issue-infra: check-labels

# `claude plugin validate --strict` reads one manifest at a time and picks the
# marketplace when handed a directory, so the plugin manifest is named
# separately. --strict is what turns its warnings — unrecognized fields, a
# marketplace entry whose version disagrees with plugin.json — into failures.
check-plugin:
	claude --version
	claude plugin validate --strict .
	claude plugin validate --strict .claude-plugin/plugin.json
	@echo 'Strict plugin and marketplace validation passed'

check-skills:
	claude plugin validate --strict skills

# `validate` reads one directory at a time, and skills and agents are separate
# component kinds, so the agent panel needs its own invocation or it is never
# checked at all.
#
# The guard validates `agents/` when it holds a component. Handed a directory
# with no components, `validate` falls back to looking for a manifest, finds
# none, and fails; the guard keeps that case out. Deleting the leg instead would
# mean an agent revived by `git mv` comes back unvalidated and nothing says so,
# which is exactly the silent failure the attic's cheap-move promise must not
# buy.
check-agents:
	@if compgen -G 'agents/*.md' > /dev/null; then \
		claude plugin validate --strict agents; \
	else \
		echo 'no agents/ to validate'; \
	fi

# `validate --strict` is a floor, not a ceiling: measured against the CLI, it
# passes an agent with an empty description, one whose name disagrees with its
# filename, and two agents claiming the same name — the last of which makes one
# of them permanently unreachable. This is the leg that catches those, for
# skills and agents alike.
#
# It is also the leg that holds `0011`'s split: no SKILL.md description or
# body names a harness's own tool routes, every reference file is linked from
# the body, and every reference link resolves. A route written back into a
# description or a body reads correctly on the harness it was written for, so
# nothing else catches it. See the docstring in the script.
check-manifests:
	python3 scripts/check-manifests.py
	python3 skills/undertake/references/test-skill-extraction.py

# Conversion validation needs the Antigravity CLI but does not run inference.
check-antigravity-install:
	python3 scripts/check-antigravity-install.py

# check-release-paths: every tracked top-level directory is either shipped or
# named in release-please's `exclude-paths`, and every excluded entry is a real
# top-level directory. The list is a denylist, so this is what makes a new
# directory's release status a decision rather than a default. See the
# docstring in the script. It runs in CI's always-on repository-wide job, since
# deleting a top-level directory selects no path-filtered job.
check-release-paths:
	python3 scripts/check-release-paths.py

# Catch a plugin marketplace install that returns success without installing
# its dependency, and a migration that leaves both Worktrunk identities enabled.
check-claude-dependency:
	bash scripts/check-claude-dependency.sh

# The credential-free half of the constitution's acceptance test: run both
# delivery hooks against synthetic event JSON and assert the constitution's
# body comes back, identically, from each — with the Omp `alwaysApply`
# frontmatter validated and stripped. The live half needs a model and therefore
# credentials, so it is `make evals-run TASKS='tasks/constitution/*.yaml'`
# rather than a leg here -- see the script's docstring for where the seam is
# and why.
check-constitution:
	python3 scripts/check-constitution.py

# The acceptance test for the other hook: run `hooks/ask-in-chat.py` against
# synthetic event JSON and assert the AskUserQuestion widget is denied, with a
# reason that sends the question to the chat reply. Credential-free like
# check-constitution, and needed for the same reason -- a hook that stops
# firing does not fail, it just quietly gives the widget back. Unlike the
# constitution there is no live half: a denial is enforced by the harness
# rather than believed by a session. See the script's docstring.
check-ask-in-chat:
	python3 scripts/check-ask-in-chat.py

# The acceptance test for the title gate: run `hooks/title-gate.py` against
# synthetic event JSON in both modes and assert the session's first issue
# comment and first dispatch are denied until it is titled. Credential-free
# like check-ask-in-chat, and needed for the same reason -- a gate that stops
# firing does not fail, it just gives the step back to the prose. See the
# script's docstring.
check-title-gate:
	python3 scripts/check-title-gate.py

# The acceptance test for the Omp runtime adapter: import extensions/
# daily-driver.js with a fake ExtensionAPI and assert the `ask` deny, the
# primary-worktree mutation guard, the four tools, and package wiring.
# Credential-free like the other script legs, so it runs on a laptop and CI.
# Node ships with the harness; no package install is involved.
check-omp-extension:
	node scripts/check-omp-extension.mjs

check-model-class-roles:
	node scripts/check-model-class-role-defaults.mjs

# check-omp-guard-differential: the worktree guard measured against bash rather
# than against what somebody thought of. Each command shape is run for real in
# a throwaway repository, and the guard's verdict is checked against whether
# the primary checkout actually moved. Credential-free and network-free, but it
# runs git and bash dozens of times, so it is its own leg.
check-omp-guard-differential:
	node scripts/check-omp-guard-differential.mjs

# check-omp-plugin: the discovery half of the Omp story, which
# check-omp-extension cannot reach. It starts a real `omp --mode rpc` and asks
# the running agent what it got -- the skills on both the `--plugin-dir` and
# the installed-plugin routes, and the extension on the one route that loads
# it. Credential-free, against a throwaway HOME. See the script's docstring.
#
# Not part of `check`, for the reason check-infra is not: it needs a toolchain
# -- here a whole second harness -- and `check` must not start requiring Omp on
# a laptop that is only editing a skill. The `Checks` job runs it when the
# component filter selects Omp integration, so a break blocks a merge.
#
# No guard on `omp` either, and that is the same decision as check-infra's. A
# target nobody runs by accident should fail loudly when its toolchain is
# absent; a target inside `check` would have needed the guard, and the guard is
# what would have let it silently check nothing.
# The actual-tool worktree fixture uses the locked pytest dev dependency.
check-omp-plugin:
	python3 scripts/check-omp-plugin.py
	uv run --frozen python scripts/check-omp-worktree-live.py

# The cache refresh target changes user state in a real run. This check puts a
# fake `omp` first on PATH and asserts the command order and fail-fast behavior.
check-omp-cache-clean:
	python3 scripts/check-omp-cache-clean.py

# check-scripts: ShellCheck the shell under skills, scripts, and eval fixtures.
# It belongs to check-runtime because eval-fixture scripts are runtime inputs;
# skills and top-level scripts select that group as well.
#
# `-x` follows `source` directives so the eval fixtures' shared `lib.sh` is
# actually read rather than warned about; `--source-path=SCRIPTDIR` is what
# makes the `# shellcheck source=./lib.sh` annotations resolve beside the
# script rather than beside the caller's working directory.
check-scripts:
	shellcheck -x --source-path=SCRIPTDIR \
		skills/*/scripts/*.sh scripts/*.sh \
		evals/fixtures/*/shared/*.sh
check-evals-judge-runtime:
	uv run --project . --frozen python3 scripts/test-evals-judge-runtime.py

# Run the selector's offline planner tests.
check-ci-select:
	node scripts/test-ci-select.mjs

# Exercise the real Omp keep-current loop against an offline GitHub client.
check-pr-keep-current:
	python3 scripts/test-pr-keep-current.py
	python3 scripts/test-pr-supervisor.py
	python3 scripts/test-watch-embark-observer.py
	python3 scripts/test-pr-inbox.py
	python3 scripts/test-pr-active-supervisor.py
	node scripts/test-pr-supervisor-tools.mjs
	node scripts/test-pr-recovery.mjs

# Exercise the live Omp title barrier with a local provider.
# The title barrier needs native issue:// access rather than the eval guard.
check-omp-embark-title-live:
	python3 scripts/check-omp-embark-title-live.py

# Exercise live undertaking routing with a local provider.
check-omp-routing-live:
	python3 scripts/check-omp-routing-live.py



# Conditional user-scope installation is tested with stub package managers;
# the fixtures never invoke a real installer or access the network.
check-worktrunk-install:
	scripts/check-worktrunk-install.sh


# check-model-telemetry: claim, readiness and
# review-verification comment parsers, checked against fixture text -- no
# credentials, no network. `model-telemetry.py` itself imports nothing beyond
# the standard library, so unlike its `uv run --frozen` neighbours above it
# runs under plain `python3`. See the script's docstring.
check-model-telemetry:
	python3 scripts/check-model-pr-metrics.py

# check-labels: the issue-label standard is written twice -- the table in
# `issue-labels` and the resources in infra/github/labels.tf -- and this leg
# asserts the two say the same thing. Part of `check` because it needs nothing
# but Python, and because neither half's own tooling reads the other: `claude
# plugin validate` never opens a .tf file and `tofu validate` never opens a
# skill, so a row that has fallen behind reads exactly like one that has not.
# See the script's docstring.
check-labels:
	python3 scripts/check-labels.py


# check-infra: parse the OpenTofu stack without credentials. Not part of
# `check`, which must not start requiring OpenTofu on a laptop that is only
# editing a skill.
check-infra:
	$(MAKE) -C infra/github check-fmt validate

# check-checkov: policy scan of the OpenTofu stack. Not part of `check`, which
# must not require Checkov on a laptop that is only editing unrelated files.
check-checkov:
	checkov --config-file .checkov.yaml

# check-zizmor: audit of the GitHub Actions workflows. Not part of `check`, for
# the same reason as check-checkov. The version pin is checked rather than
# trusted, so a laptop or CI install of another version fails loudly. With
# GH_TOKEN set, zizmor also runs its online audits; without it they would
# fail on an unauthenticated request, so the scan runs offline.
ZIZMOR_VERSION := 1.33.1
check-zizmor:
	@test "$$(zizmor --version)" = "zizmor $(ZIZMOR_VERSION)" || { echo "zizmor $(ZIZMOR_VERSION) is required; found: $$(zizmor --version 2>&1)" >&2; exit 1; }
	@[ -n "$$GH_TOKEN" ] || echo 'GH_TOKEN is unset: running the offline audits only; CI also runs the online ones.'
	zizmor $$([ -n "$$GH_TOKEN" ] || echo --offline) --config .github/zizmor.yml .github/workflows

# evals-install: the pinned harness, from PyPI. `uv` fetches Python 3.13 itself,
# so this is the whole setup.
# Each `--with` puts an agent kind in the same environment as the pinned
# `coder-eval`, which is where `coder_eval` looks for its plugin entry points.
# Without them `agent: {type: omp}` and `agent: {type: codex-daily-driver}` do
# not resolve, and `plan` says so and exits 0 anyway -- which is what
# `evals-variants` is for.
#
# `coder-eval-codex` declares `coder-eval[codex]`, so the Codex SDK arrives with
# it. The pin above stays extras-free on purpose: the extra belongs to the one
# arm that needs it, not to the two that do not.
#
# Both local agents keep one version, so uv would reuse its cached build and an
# edit to either would never reach the harness. `--reinstall-package` rebuilds
# them from the working tree every time.
evals-install: evals-setup-claude
	uv tool install --python 3.13 coder-eval==$(CODER_EVAL_VERSION) \
		--with ./evals/coder-eval-omp \
		--with ./evals/coder-eval-codex \
		--reinstall-package coder-eval-omp \
		--reinstall-package coder-eval-codex

# Explicit local plugins do not resolve marketplace dependencies. Initialize the
# recorded revision, never the dependency's moving default branch.
evals-setup-claude:
	git submodule update --init -- evals/dependencies/worktrunk

# evals-setup-omp: everything a gateway-routed `evals-run-omp-*` target needs
# beyond evals-install -- `omp` installed with CI's command when missing, the
# gateway key resolved, and each arm's pinned model proven listed by Omp. Run
# `make evals-install && make evals-setup-omp` in a cloud session or on a fresh
# laptop. Idempotent, free, and writes no credential. The openai-codex arm
# needs Omp's own Codex login and is reported, not failed.
evals-setup-omp:
	scripts/evals-setup-omp.sh evals/experiments/omp-*.yaml

# evals-plan: validate the REQUIRED Omp eval arms without calling a model. It
# catches config errors before they consume subscription allowance or metered
# spend. Run it before every `evals-run-omp*`.
#
# Claude Code, Codex and model-classes arms are manual and are deliberately not
# planned here: nothing plans an arm nobody intends to run. `evals-run-classes`
# plans the one classes arm its MODEL selects; for any other manual arm, run
# `cd evals && $(CODER_EVAL) plan -e experiments/<arm>.yaml tasks/*/*.yaml`.
#
# Both eval targets `cd evals` first, and that is load-bearing twice over. The
# plugin path in the experiment is relative and resolves against the process
# working directory, and `-e` must be passed explicitly because a wheel install
# of `coder-eval` resolves its default experiment to the one packaged inside
# the wheel and never looks in the working directory. Get either wrong and the
# suite runs -- against no plugin, or as a single unlabelled arm.
#
# Laptop-only, unlike check-git-sync: the cases need a live model, and this
# repository's CI is deliberately credential-free.
evals-plan: evals-setup-claude evals-variants
	cd evals && $(CODER_EVAL) plan -e experiments/omp-glm-5.3.yaml tasks/*/*.yaml
	cd evals && $(CODER_EVAL) plan -e experiments/omp-glm-5.3-flash.yaml tasks/*/*.yaml
	cd evals && $(CODER_EVAL) plan -e experiments/omp-deepseek-v4-pro.yaml tasks/*/*.yaml
	cd evals && $(CODER_EVAL) plan -e experiments/omp-deepseek-v4.1-flash.yaml tasks/*/*.yaml
	cd evals && $(CODER_EVAL) plan -e experiments/omp-gpt-5.6-sol.yaml tasks/*/*.yaml
	cd evals && $(CODER_EVAL) plan -e experiments/omp-gpt-6-sol.yaml tasks/*/*.yaml
	cd evals && $(CODER_EVAL) plan -e experiments/omp-gpt-6-luna.yaml tasks/*/*.yaml
	cd evals && $(CODER_EVAL) plan -e experiments/omp-gemini-3.8-flash.yaml tasks/*/*.yaml
	cd evals && $(CODER_EVAL) plan -e experiments/omp-gemini-3.1-pro.yaml tasks/*/*.yaml
	cd evals && $(CODER_EVAL) plan -e experiments/omp-gpt-6.1-sol-workflow.yaml tasks/*/*.yaml
	cd evals && $(CODER_EVAL) plan -e experiments/omp-gpt-6.1-sol.yaml tasks/*/*.yaml

# The reviewer-quality cohort is opt-in and does not run workflow ablations.
# The OpenCode Go, Vercel, and Kimi Code arms are validated and planned
# together. Every Gateway selector is restricted; a non-Gateway parent can
# use a Gateway reviewer route without a Gateway restriction on the parent.
REVIEWER_EXPERIMENTS := \
	evals/experiments/omp-reviewer-glm-5.3-go.yaml \
	evals/experiments/omp-reviewer-deepseek-v4-pro-go.yaml \
	evals/experiments/omp-reviewer-deepseek-v4-pro-vercel.yaml \
	evals/experiments/omp-reviewer-luna-vercel.yaml \
	evals/experiments/omp-reviewer-kimi-vercel.yaml \
	evals/experiments/omp-reviewer-glm-5.3-vercel.yaml \
	evals/experiments/omp-reviewer-glm-5.3-flash-vercel.yaml \
	evals/experiments/omp-reviewer-qwen4-max-vercel.yaml \
	evals/experiments/omp-reviewer-mimo-v2.6-pro-vercel.yaml \
	evals/experiments/omp-reviewer-mistral-large-4-vercel.yaml \
	evals/experiments/omp-reviewer-inkling-2-small-vercel.yaml \
	evals/experiments/omp-reviewer-hy4-flash-vercel.yaml \
	evals/experiments/omp-reviewer-minimax-m4-vercel.yaml
# evals-campaign-preflight: refuse a paid reviewer campaign whose inputs are
# incomplete. Read-only: it checks omp, provider balance, judge calibration
# freshness, price cards, materialized tasks and route/arm agreement. The
# ordered procedure and the terminal-state table are in evals/RUNBOOK.md.
# EXPERIMENT names every arm of ONE matched cohort.
#   make evals-campaign-preflight JUDGE=omp-gpt-6.1-sol \
#     EXPERIMENT='evals/experiments/a.yaml evals/experiments/b.yaml'
evals-campaign-preflight:
	test -n "$(JUDGE)"
	test -n "$(EXPERIMENT)"
	uv run --frozen python3 scripts/evals-campaign-preflight.py \
		--judge "$(JUDGE)" \
		$(foreach experiment,$(EXPERIMENT),--experiment $(experiment)) \
		$(if $(EXPECT_ARMS),--expect-arms $(EXPECT_ARMS),)

evals-check-omp-gateway-mapping:
	uv tool run --isolated --python 3.13 \
		--with coder-eval==$(CODER_EVAL_VERSION) \
		--with ./evals/coder-eval-omp \
		python scripts/test-evals-omp-gateway-mapping.py

.PHONY: evals-plan-reviewer-quality
evals-plan-reviewer-quality: evals-setup-claude
	uv run --frozen python3 scripts/evals-variants.py $(REVIEWER_EXPERIMENTS)
	@set -e; for experiment in $(REVIEWER_EXPERIMENTS); do \
		echo "plan $$experiment"; \
		cd evals && $(CODER_EVAL) plan -e "$${experiment#evals/}" tasks/reviewer-quality/*.yaml; \
		cd ..; \
	done

# evals-variants: refuse to start when an arm's agent kind is not registered.
# `coder-eval plan` PRINTS "Variant 'omp': resolution failed" and then exits 0,
# so plan alone cannot catch an arm that will measure nothing -- measured, and
# the reason this target exists (issue #173). Free: no model, no task file.
# Wired in front of `evals-plan` rather than beside it, so the cheapest command
# anyone runs is the one that catches it. See the script's docstring and
# docs/notes/0013-the-omp-arm.md.
evals-variants:
	uv run --frozen python3 scripts/evals-variants.py evals/experiments/*.yaml

# evals-run: the whole suite on the Claude Code subscription, both variants.
# See evals/README.md for credential and authorization boundaries. Narrow it
# with TASKS=, e.g. make evals-run TASKS='tasks/pr/*.yaml'.
TASKS ?= tasks/*/*.yaml

# JOBS: max concurrent subject or judge replicates. Subject runs use `coder-eval
# --max-parallel`; `evals-record` passes this to `judge-run`. Defaults to one.
JOBS ?= 1

# Optional replicate-count override, used to keep the two-repeat smoke distinct.
REPEATS ?=

# JUDGE= selects the judge of the semantic (`agent_judge`) criteria, apart from
# the subject; see scripts/evals-judge.py and "Choosing the judge" in
# evals/README.md. Unset, nothing changes: each task's pinned Claude Code
# `agent_judge` runs inside `coder_eval`, from a Claude Code session.
#
#   make evals-run-omp-gpt-5-6-sol JUDGE=omp-glm-5.3     # a non-Claude judge, no Claude session
#   make evals-run JUDGE=claude-code-sonnet-5            # the pinned route, named
#
# A non-Claude judge runs the subject over `tasks-judged/` (the same tasks with
# `agent_judge` disabled -- the preflight writes it), and `evals-record` then
# grades the preserved transcripts with that judge before it records the run.
# An unavailable judge fails in `evals-judge-preflight`, ahead of the subject.
JUDGE ?=
JUDGE_ROUTE := $(if $(JUDGE),$(shell uv run --frozen python3 scripts/evals-judge.py route $(JUDGE)))
RUN_TASKS = $(if $(filter omp,$(JUDGE_ROUTE)),$(patsubst tasks/%,tasks-judged/%,$(TASKS)),$(TASKS))

# evals-judge-preflight: with JUDGE= set, refuse a judge that cannot run here
# (no omp, a model omp does not list, a Claude judge outside a Claude Code
# session, a task pinning a different Claude judge) before any subject runs, and
# write the `tasks-judged/` tree for a non-Claude judge. A no-op without JUDGE=.
evals-judge-preflight:
	$(if $(JUDGE),uv run --frozen python3 scripts/evals-judge.py preflight --judge $(JUDGE),@true)

# evals-judge-calibrate: measure a judge against the committed labelled
# transcripts (evals/judges/calibration/labels.yaml) and write the observed
# outcome beside them. Needs the judge's route; costs a few cents on omp.
#   make evals-judge-calibrate JUDGE=omp-glm-5.3
evals-judge-calibrate:
	test -n "$(JUDGE)"
	uv run --frozen python3 scripts/evals-judge.py calibrate --judge $(JUDGE) --stop-on-transport-error

# evals-preflight: refuse every enabled `llm_judge` criterion. `llm_judge`
# calls Anthropic's metered API, which this project does not use even when a
# key or alternate transport is present. Claude judges use `agent_judge` from
# a Claude Code web or CLI session; see evals/README.md for the route.
# This is not a `check` leg: it needs task YAML in hand, while `make check`
# runs with none.
#
# Runs from `evals/`, same as the model call below, so `$(TASKS)`'s default
# glob and any override resolve identically in both places.
evals-preflight:
	cd evals && uv run --project $(CURDIR) --frozen python3 ../scripts/evals-preflight.py $(TASKS)

# evals-record: commit provenance for an existing run. Pass its experiment
# explicitly so a record cannot pair one run's scores with another model pin.
RUN ?= evals/runs/latest
JUDGE_TASKS_DIR ?= evals/tasks
evals-record:
	test -n "$(EXPERIMENT)"
	$(if $(filter omp,$(JUDGE_ROUTE)),uv run --frozen python3 scripts/evals-judge.py judge-run "$(RUN)" --judge $(JUDGE) --tasks-dir "$(JUDGE_TASKS_DIR)" --max-parallel $(JOBS) --resume)
	uv run --frozen python3 scripts/evals-record.py "$(RUN)" \
		--experiment "$(EXPERIMENT)" --output evals/provenance \
		$(if $(filter 1,$(POST_COMMENTS)),--post-comments)

# evals-render-routes: rewrite the measured-routes table in evals/ROUTES.md
# from every committed record under evals/provenance/. Reads no run directory.
evals-render-routes:
	uv run --frozen python3 scripts/evals-render-routes.py

# evals-render-results: rewrite `evals/RESULTS.md`, one row per committed
# record under evals/provenance/. Reads no run directory.
evals-render-results:
	python3 scripts/evals-render-results.py

# evals-leaks: report bare-pass candidates and failures from every committed record.
evals-leaks:
	python3 scripts/check-evals-leaks.py

# check-evals-leaks: exercise the bare-pass classifier. Eval results gate no CI job.
check-evals-leaks:
	python3 scripts/check-evals-leaks.py --selftest

# Support tier for these arms. The `omp-*.yaml` experiments run by
# `make evals-run-omp` are the REQUIRED arms: they are the eval evidence Omp's
# support rests on. The Claude Code arms
# (`with-without.yaml`, `with-without-haiku-5.5.yaml`, `base-vs-candidate.yaml`)
# and the Codex arm (`codex.yaml`) stay runnable by hand but are not required:
# Claude Code and Codex are best effort. A fix for a Claude Code or Codex bug
# gets a targeted eval kept in `evals/experiments/`, never a required gate.
#
# Each arm excludes the other two arms' forks, plus any row tagged out of it
# with `skip:<arm>`. The tags on eval tasks and each runner's exclusion list
# determine which arm runs each row.
#
# ONE COMMA-SEPARATED VALUE, never a repeated flag. `--exclude-tags` is a single
# `str` option that `coder_eval` splits on commas, so a second `--exclude-tags`
# replaces the first rather than adding to it -- and the exclusions it dropped
# come back as rows run in the wrong arm, silently, at full price.
#
# MANUAL ONLY: Claude Code arm. Not a required gate.
evals-run: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(if $(REPEATS),--repeats $(REPEATS)) -e experiments/with-without.yaml \
		--exclude-tags omp-only,codex-only,skip:claude,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/with-without.yaml; \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

# evals-run-haiku-5-5: the same ablation on Claude Haiku 5.5. Same exclusions as
# `evals-run`; only the experiment, and so the model pin, differs.
evals-run-haiku-5-5: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(if $(REPEATS),--repeats $(REPEATS)) -e experiments/with-without-haiku-5.5.yaml \
		--exclude-tags omp-only,codex-only,skip:claude,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/with-without-haiku-5.5.yaml; \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

# evals-run-omp: run every registered Omp experiment. These are the REQUIRED
# arms. Ablation targets compare bare and treated variants; the focused
# acceptance target measures with-plugin only.
evals-run-omp: evals-run-omp-glm-5-3 evals-run-omp-glm-5-3-flash evals-run-omp-deepseek-v4-pro evals-run-omp-deepseek-v4-1-flash evals-run-omp-gpt-5-6-sol evals-run-omp-gpt-6-sol evals-run-omp-gpt-6-luna evals-run-omp-gpt-6-1-sol evals-run-omp-gemini-3-8-flash evals-run-omp-gemini-3-1-pro evals-run-omp-gpt-6-1-sol-workflow

# evals-run-omp-*: the same suites on Oh My Pi, per configured model. Needs
# `omp` on PATH and the provider's credentials -- `make evals-setup-omp` sets up
# and checks both for the gateway arms. The agent borrows the caller's
# `~/.omp/agent/` rather than copies it -- see evals/coder-eval-omp/README.md.
# Costs real money, like its siblings, and narrows the same way with TASKS=.
#
# OMP_RUN_LIMITS overrides every row's turn cap and turn timeout on this arm.
# Omp's agent takes more turns than the Claude Code arm to reach the same
# reply, and the caps sized for that arm (5 to 10) cut it off before its
# reply. A 30-turn calibration of GPT 6 Luna on the judged
# `undertake` rows finished 97 of 100 replicates on their own: 11 turns at the
# median, 27 at the 95th percentile, 358 s at the slowest.
OMP_RUN_LIMITS := -D run_limits.max_turns=30 -D run_limits.turn_timeout=600 -D run_limits.task_timeout=1200
evals-run-omp-glm-5-3: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(OMP_RUN_LIMITS) -e experiments/omp-glm-5.3.yaml \
		--exclude-tags claude-only,codex-only,skip:omp,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/omp-glm-5.3.yaml; \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

evals-run-omp-glm-5-3-flash: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(OMP_RUN_LIMITS) -e experiments/omp-glm-5.3-flash.yaml \
		--exclude-tags claude-only,codex-only,skip:omp,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/omp-glm-5.3-flash.yaml; \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

evals-run-omp-deepseek-v4-pro: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(OMP_RUN_LIMITS) -e experiments/omp-deepseek-v4-pro.yaml \
		--exclude-tags claude-only,codex-only,skip:omp,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/omp-deepseek-v4-pro.yaml; \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

evals-run-omp-deepseek-v4-1-flash: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(OMP_RUN_LIMITS) -e experiments/omp-deepseek-v4.1-flash.yaml \
		--exclude-tags claude-only,codex-only,skip:omp,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/omp-deepseek-v4.1-flash.yaml; \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

evals-run-omp-gpt-5-6-sol: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(OMP_RUN_LIMITS) -e experiments/omp-gpt-5.6-sol.yaml \
		--exclude-tags claude-only,codex-only,skip:omp,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/omp-gpt-5.6-sol.yaml; \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

evals-run-omp-gpt-6-sol: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(OMP_RUN_LIMITS) -e experiments/omp-gpt-6-sol.yaml \
		--exclude-tags claude-only,codex-only,skip:omp,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/omp-gpt-6-sol.yaml; \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

evals-run-omp-gpt-6-luna: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(if $(REPEATS),--repeats $(REPEATS)) $(OMP_RUN_LIMITS) -e experiments/omp-gpt-6-luna.yaml \
		--exclude-tags claude-only,codex-only,skip:omp,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/omp-gpt-6-luna.yaml; \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

evals-run-omp-gpt-6-1-sol: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(OMP_RUN_LIMITS) -e experiments/omp-gpt-6.1-sol.yaml \
		--exclude-tags claude-only,codex-only,skip:omp,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/omp-gpt-6.1-sol.yaml; \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status
WORKFLOW_TASKS = tasks/task-worktree/01-isolate-new-task-omp.yaml \
	tasks/task-worktree/02-neg-read-only-review.yaml \
	tasks/task-worktree/03-neg-existing-task-worktree.yaml \
	tasks/session-title/07-one-call-sets-the-title-omp.yaml \
	tasks/session-title/05-neg-pr-title.yaml \
	tasks/judgement-call/01-ask-in-chat-extension-omp.yaml \
	tasks/constitution/active-harness-is-not-model-omp.yaml \
	tasks/undertake/17-access-gap-without-handoff.yaml \
	tasks/undertake/17-actual-human-auth-contribution.yaml \
	tasks/undertake/17-authorized-agent-handoff.yaml

evals-run-omp-gemini-3-8-flash: TASKS = $(WORKFLOW_TASKS)
evals-run-omp-gemini-3-8-flash: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(if $(REPEATS),--repeats $(REPEATS)) $(OMP_RUN_LIMITS) -e experiments/omp-gemini-3.8-flash.yaml \
		--exclude-tags claude-only,codex-only,skip:omp,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/omp-gemini-3.8-flash.yaml JUDGE=$(JUDGE); \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

evals-run-omp-gemini-3-1-pro: TASKS = $(WORKFLOW_TASKS)
evals-run-omp-gemini-3-1-pro: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(if $(REPEATS),--repeats $(REPEATS)) $(OMP_RUN_LIMITS) -e experiments/omp-gemini-3.1-pro.yaml \
		--exclude-tags claude-only,codex-only,skip:omp,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/omp-gemini-3.1-pro.yaml JUDGE=$(JUDGE); \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

evals-run-omp-gpt-6-1-sol-workflow: TASKS = $(WORKFLOW_TASKS)
evals-run-omp-gpt-6-1-sol-workflow: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(if $(REPEATS),--repeats $(REPEATS)) $(OMP_RUN_LIMITS) -e experiments/omp-gpt-6.1-sol-workflow.yaml \
		--exclude-tags claude-only,codex-only,skip:omp,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/omp-gpt-6.1-sol-workflow.yaml JUDGE=$(JUDGE); \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

# evals-run-codex: the same suites on Codex. Needs the Codex SDK, which
# `evals-install` brings in with `coder-eval-codex`, and OpenAI credentials the
# SDK can authenticate with. Costs real money, like its siblings, and narrows
# the same way with TASKS=.
#
# `skip:codex` is not a spare exclusion: `tasks/constitution/*` carries it,
# because `coder_eval`'s Codex agent links skills and installs no hooks, so no
# constitution reaches that arm and every row there would score 0 for the wrong
# reason. See docs/notes/0015-the-codex-arm.md.
#
# MANUAL ONLY: Codex arm. Not a required gate.
evals-run-codex: evals-judge-preflight evals-plan evals-preflight
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) -e experiments/codex.yaml \
		--exclude-tags claude-only,omp-only,skip:codex,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/codex.yaml; \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

# evals-run-comparison: the same suites with the plugin at a base revision and at
# this checkout, both loaded. Use it when the question is whether a change to the
# constitution text changed behaviour once a constitution is already delivered;
# `evals-run`'s ablation cannot answer that, because its control carries no
# constitution. Needs a sibling checkout the experiment cannot create:
#
#   git worktree add ../daily-driver-base <base-revision>
#
# Costs real money, like its siblings, and narrows the same way with TASKS=.
# Both arms are Claude sessions, so it excludes what `evals-run` excludes.
# Record both revisions with the results -- see evals/README.md.
# The sibling is asserted here because this is the ONLY place that can: the
# plugin path is resolved in the agent at run time, so without the checkout the
# run pays for both arms and measures plugin-versus-nothing.
# Runs 16 tasks at once (`coder-eval run -j`); override with JOBS=. The 16 is
# this target's own default, so it applies unless JOBS= is given.
#
# MANUAL ONLY: Claude Code comparison arm. Not a required gate.

evals-run-comparison: evals-judge-preflight evals-plan evals-preflight
	@test -d ../daily-driver-base/skills || { \
		echo "error: ../daily-driver-base is missing or is not a plugin root;" >&2; \
		echo "  run: git worktree add ../daily-driver-base <base-revision>" >&2; \
		exit 1; }
	cd evals && $(CODER_EVAL) run -e experiments/base-vs-candidate.yaml -j $(if $(filter file,$(origin JOBS)),16,$(JOBS)) \
		--exclude-tags omp-only,codex-only,skip:claude,model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/base-vs-candidate.yaml; \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

# evals-run-classes: the model-class capability suite, built from real merged
# pull requests (scripts/evals-cases-from-prs.py) and run on one Omp model at
# a time -- MODEL= names the eval experiment stem, e.g.
#   make evals-run-classes MODEL=glm
# Each evals/experiments/classes-*.yaml file pins its own model, independent
# of the personal omp_configs/ overlays. One Make target selects the matching
# filename instead of maintaining one target per model.
# `TASKS` is overridden here, not narrowed with the usual TASKS= override
# -- the default `tasks/*/*.yaml` would also hand every other arm's rows to
# this one, and `--exclude-tags` only screens out three of the four arms this
# repository actually runs (`claude-only`, `omp-only`, `codex-only`); the
# suite's own rows carry no arm tag of that shape to exclude BY, only
# `model-classes` itself, which every other arm already excludes. Still
# `REPEATS=2` keeps the compatibility smoke separate from the full suite, whose
# repeat count each experiment file declares.
#
# The selected arm is planned here, after MODEL is known: `evals-plan` covers
# the required Omp arms only, and a manual arm nobody has named is not planned.
evals-run-classes: TASKS = tasks/model-classes/*.yaml
evals-run-classes: evals-judge-preflight evals-plan evals-preflight
	@if [ -z "$(MODEL)" ]; then \
		echo "evals-run-classes: set MODEL=<classes experiment stem>, e.g. MODEL=glm" >&2; \
		exit 1; \
	fi
	cd evals && $(CODER_EVAL) plan -e experiments/classes-$(MODEL).yaml $(TASKS)
	cd evals && $(CODER_EVAL) run --max-parallel $(JOBS) $(if $(REPEATS),--repeats $(REPEATS)) -e experiments/classes-$(MODEL).yaml \
		--exclude-tags claude-only,omp-only,codex-only,skip:model-classes $(RUN_TASKS); status=$$?; \
	$(MAKE) -C .. evals-record RUN=evals/runs/latest EXPERIMENT=evals/experiments/classes-$(MODEL).yaml; \
	record_status=$$?; test $$status -ne 0 && exit $$status; exit $$record_status

# model-telemetry: mine `undertake` claims, readiness reports and
# `review-cycle`'s `Review verification` comments for one repository's
# production rework, and re-render evals/provenance/production/README.md
# over every repository's records on disk. Needs GITHUB_TOKEN or GH_TOKEN,
# so like the retired `mcp-usage` target it is laptop-only and deliberately not
# part of `check`.
#   make model-telemetry REPO=owner/repo
#   make model-telemetry REPO=owner/repo REFRESH=1
model-telemetry:
	@if [ -z "$(REPO)" ]; then \
		echo "model-telemetry: set REPO=owner/repo, e.g. REPO=jmcvetta/daily-driver" >&2; \
		exit 1; \
	fi
	python3 scripts/model-telemetry.py $(REPO) $(if $(REFRESH),--refresh,) $(if $(SINCE),--since $(SINCE),)

# The serial runner and coder-eval share this isolated Omp-only tool environment.
COHORT_695_RUNNER := TELEMETRY_ENABLED=false uv tool run --isolated --python 3.13 \
	--from coder-eval==$(CODER_EVAL_VERSION) \
	--with typer==0.24.1 \
	--with-editable "$(CURDIR)/evals/coder-eval-omp" python3

COHORT_695_TASKS := \
	tasks/issue/01-open-a-task-issue.yaml \
	tasks/issue-deps/02-write-the-edge-without-asking.yaml \
	tasks/issue-labels/02-what-label-does-this-get.yaml \
	tasks/epic/02-too-big-for-one-pr.yaml \
	tasks/undertake/10-ready-is-marked-not-asked.yaml \
	tasks/pr/08-omp-draft-currency.yaml \
	tasks/pr-title/01-fix-the-title.yaml \
	tasks/pr-body/01-rewrite-the-description.yaml \
	tasks/review-cycle/06-neg-what-did-the-reviewer-say.yaml \
	tasks/embark/01-slash-embark.yaml \
	tasks/task-worktree/01-isolate-new-task-omp.yaml \
	tasks/session-title/04-starting-an-issue.yaml
COHORT_695_EXPERIMENTS := \
	evals/experiments/omp-gpt-6-luna.yaml \
	evals/experiments/omp-gpt-6.1-sol-ablation.yaml \
	evals/experiments/omp-gpt-6.1-terra.yaml \
	evals/experiments/omp-glm-5.3-flash.yaml \
	evals/experiments/omp-deepseek-v4.1-flash.yaml \
	evals/experiments/omp-minimax-m4.yaml \
	evals/experiments/omp-hy4-flash.yaml \
	evals/experiments/omp-inkling-2-small.yaml \
	evals/experiments/omp-kimi-k3.1-pro-code.yaml
COHORT_695_SMOKE_EXPERIMENTS := \
	evals/experiments/smoke-695-gpt-6-luna.yaml \
	evals/experiments/smoke-695-gpt-6.1-sol.yaml \
	evals/experiments/smoke-695-gpt-6.1-terra.yaml \
	evals/experiments/smoke-695-glm-5.3-flash.yaml \
	evals/experiments/smoke-695-deepseek-v4.1-flash.yaml \
	evals/experiments/smoke-695-minimax-m4.yaml \
	evals/experiments/smoke-695-hy4-flash.yaml \
	evals/experiments/smoke-695-inkling-2-small.yaml \
	evals/experiments/smoke-695-k3.1-pro.yaml
COHORT_695_EXPERIMENTS_ALL := $(COHORT_695_EXPERIMENTS) $(COHORT_695_SMOKE_EXPERIMENTS)
COHORT_695_SMOKE_TASK := tasks/task-worktree/01-isolate-new-task-omp.yaml
COHORT_695_TASKS_FOR = $(subst tasks/,tasks-judged/,$(if $(filter $(1),$(COHORT_695_SMOKE_EXPERIMENTS)),$(COHORT_695_SMOKE_TASK),$(COHORT_695_TASKS)))
COHORT_695_SELECTED_TASKS = $(call COHORT_695_TASKS_FOR,$(EXPERIMENT))

.PHONY: evals-validate-cohort-695 evals-preflight-cohort-695 evals-run-cohort-695
evals-validate-cohort-695:
	uv run --frozen python3 scripts/evals-variants.py $(COHORT_695_EXPERIMENTS_ALL)
	uv run --frozen python3 scripts/evals-snapshot.py
	uv run --frozen python3 scripts/evals-judge.py preflight --judge omp-gpt-6.1-sol
	$(MAKE) evals-preflight-cohort-695
	$(COHORT_695_RUNNER) scripts/test-evals-cohort-695.py
	@set -e; $(foreach experiment,$(COHORT_695_EXPERIMENTS_ALL), \
		$(COHORT_695_RUNNER) scripts/evals-cohort-run.py --dry-run --experiment "$(experiment)" --judge omp-gpt-6.1-sol \
			$(call COHORT_695_TASKS_FOR,$(experiment));)

evals-preflight-cohort-695:
	cd evals && uv run --project $(CURDIR) --frozen python3 ../scripts/evals-preflight.py --require-agent-judges-disabled $(subst tasks/,tasks-judged/,$(COHORT_695_TASKS))

# One explicit route at a time. This target avoids the generic planner and
# broad experiment discovery; the manifest pins every permitted experiment.
evals-run-cohort-695:
	@test -n "$(EXPERIMENT)" || { echo "Set EXPERIMENT to one manifest route" >&2; exit 1; }
	@case " $(COHORT_695_EXPERIMENTS_ALL) " in *" $(EXPERIMENT) "*) ;; *) echo "EXPERIMENT is not listed in cohort-695.yaml" >&2; exit 1;; esac
	@test -n "$(RUN)" && test "$(RUN)" != "evals/runs/latest" || { echo "Set RUN to a unique explicit run directory" >&2; exit 1; }
	@case "$(RESUME)" in 1) test -d "$(RUN)" ;; "") test ! -e "$(RUN)" ;; *) false ;; esac || { echo "Use a fresh RUN, or RESUME=1 with an existing run directory" >&2; exit 1; }
	@test "$(JUDGE)" = "omp-gpt-6.1-sol" || { echo "JUDGE must be omp-gpt-6.1-sol" >&2; exit 1; }
	uv run --frozen python3 scripts/evals-variants.py "$(EXPERIMENT)"
	uv run --frozen python3 scripts/evals-snapshot.py
	uv run --frozen python3 scripts/evals-judge.py preflight --judge "$(JUDGE)"
	cd evals && uv run --project $(CURDIR) --frozen python3 ../scripts/evals-preflight.py --require-agent-judges-disabled $(COHORT_695_SELECTED_TASKS)
	$(COHORT_695_RUNNER) scripts/evals-cohort-run.py --experiment "$(EXPERIMENT)" --run-root "$(RUN)" --judge "$(JUDGE)" $(if $(filter 1,$(RESUME)),--resume) $(COHORT_695_SELECTED_TASKS)

.PHONY: evals-validate-benchmark-v2 evals-run-benchmark-v2
evals-validate-benchmark-v2:
	$(COHORT_695_RUNNER) scripts/evals-benchmark-v2-validate.py $(if $(BATCH),--batch "$(BATCH)") $(if $(PHASE),--phase "$(PHASE)")

evals-run-benchmark-v2:
	@test -n "$(BATCH)" && test -n "$(ROUTE)" && test -n "$(PHASE)" || { echo "Set BATCH, ROUTE and PHASE" >&2; exit 1; }
	@test -n "$(RUN)" && test "$(RUN)" != "evals/runs/latest" || { echo "Set RUN to a unique explicit run directory" >&2; exit 1; }
	@test "$(JUDGE)" = "omp-gpt-6.1-sol" || { echo "JUDGE must be omp-gpt-6.1-sol" >&2; exit 1; }
	@case "$(RESUME)" in ""|1) ;; *) echo "RESUME must be unset or 1" >&2; exit 1;; esac
	$(COHORT_695_RUNNER) scripts/evals-benchmark-v2.py --batch "$(BATCH)" --route "$(ROUTE)" --phase "$(PHASE)" --run "$(RUN)" --judge "$(JUDGE)" $(if $(filter 1,$(RESUME)),--resume) $(if $(filter 1,$(DRY_RUN)),--dry-run)
