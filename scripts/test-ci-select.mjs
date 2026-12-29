#!/usr/bin/env node
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import * as yaml from 'js-yaml'
import {
  changedFilterChecks,
  changedMakeTargets,
  changedWorkflowChecks,
  hasTopLevelDirectoryChanges,
  parseNameStatus,
  selectChecks,
  selectChecksForFilterMap,
  selectChecksForPlan,
} from './ci-select.mjs'

const filters = yaml.load(readFileSync(new URL('../.github/ci-filters.yml', import.meta.url), 'utf8'))
const filterText = yaml.dump(filters)

assert.deepEqual(selectChecks(['scripts/ci-select.mjs']), ['check-ci-select'])
assert.deepEqual(selectChecks(['scripts/test-ci-select.mjs']), ['check-ci-select'])
assert.deepEqual(selectChecks(['scripts/test-pr-recovery.mjs']), ['check-pr-keep-current'])
assert.deepEqual(selectChecks([]), [])
assert.deepEqual(selectChecks(['.github/workflows/ci.yml']), ['check-zizmor'])
assert.throws(() => selectChecks([`bad\0path`]), /NUL-free/)

// Rust gates run for Rust sources and checker changes, and never for unrelated docs.
assert.deepEqual(selectChecks(['rmb/src/lib.rs']),
  ['check-rust-quality', 'check-rmb', 'check-omp-embark-title-live', 'check-omp-routing-live'])
assert.deepEqual(selectChecks(['scripts/check-rust-quality.py']), ['check-rust-quality'])
assert.deepEqual(selectChecks(['clippy.toml']), ['check-rust-quality'])
assert.deepEqual(selectChecks(['rust-toolchain.toml']), ['check-rust-quality'])
assert.deepEqual(selectChecks(['rmb/Cargo.lock']),
  ['check-rust-quality', 'check-rmb', 'check-omp-embark-title-live', 'check-omp-routing-live'])
for (const docPath of ['docs/shared-workflow-case-study.md', 'docs/architecture.md']) {
  assert.ok(!selectChecks([docPath]).includes('check-rust-quality'))
  assert.ok(!selectChecks([docPath]).includes('check-rmb'))
}
const rustInstallWorkflow = `jobs:\n  ci-success:\n    steps:\n      - name: Install Rust\n        run: bash scripts/install-rust-quality-tools.sh\n`
assert.deepEqual(changedWorkflowChecks(rustInstallWorkflow, rustInstallWorkflow.replace('bash scripts/', 'time bash scripts/')),
  ['check-rust-quality', 'check-rmb'])

const filterFixture = yaml.dump({
  'check-first': ['src/**', '!src/private/**'],
  'check-dotfiles': ['.github/**'],
})
assert.deepEqual(selectChecksForFilterMap(['src/public/a.js', 'src/private/key'], filterFixture), ['check-first'])
assert.deepEqual(selectChecksForFilterMap(['src/private/key'], filterFixture), [])
assert.deepEqual(selectChecksForFilterMap(['.github/config.yml'], filterFixture), ['check-dotfiles'])

assert.deepEqual(parseNameStatus(Buffer.from('M\0skills/changed file.md\0D\0scripts/removed.mjs\0')),
  ['skills/changed file.md', 'scripts/removed.mjs'])
assert.deepEqual(parseNameStatus(Buffer.from('R100\0old name.md\0skills/new name.md\0C100\0scripts/source.mjs\0scripts/copy.mjs\0')),
  ['old name.md', 'skills/new name.md', 'scripts/source.mjs', 'scripts/copy.mjs'])
assert.throws(() => parseNameStatus(Buffer.from('R100\0only-one-side\0')), /malformed/)

assert.equal(hasTopLevelDirectoryChanges(['src/a.js'], ['src/a.js', 'src/b.js']), false)
assert.equal(hasTopLevelDirectoryChanges(['src/a.js'], ['src/a.js', 'new-root/file.js']), true)
assert.equal(hasTopLevelDirectoryChanges(['src/a.js'], []), true)

const makefile = readFileSync(new URL('../Makefile', import.meta.url), 'utf8')
assert.deepEqual(changedMakeTargets(makefile, makefile), [])
assert.deepEqual(changedMakeTargets(makefile,
  makefile.replace('node scripts/test-ci-select.mjs', 'node scripts/test-ci-select.mjs --changed')), ['check-ci-select'])
assert.deepEqual(changedMakeTargets(makefile,
  makefile.replace('SHELL := /bin/bash', 'SHELL := /bin/sh')), Object.keys(filters))
assert.deepEqual(changedMakeTargets(makefile,
  makefile.replace('.SHELLFLAGS := -o pipefail -c', '.SHELLFLAGS := -c')), Object.keys(filters))
const aggregate = new Set([
  'check-ci-select', 'check-release-paths', 'check-plugin', 'check-skills', 'check-agents',
  'check-manifests', 'check-claude-dependency', 'check-constitution', 'check-ask-in-chat',
  'check-title-gate', 'check-omp-extension', 'check-model-class-roles', 'check-omp-guard-differential',
  'check-omp-cache-clean', 'check-git-sync', 'check-worktrunk-install', 'check-scripts',
  'check-pr-keep-current', 'check-labels', 'check-model-telemetry',
])
assert.deepEqual(changedMakeTargets(makefile,
  makefile.replace('check: check-release-paths', 'check: check-release-paths check-ci-select')),
  Object.keys(filters).filter(name => aggregate.has(name)))

const workflowBefore = `jobs:\n  ci-success:\n    steps:\n      - name: Install uv\n        run: uv --version\n      - name: Validate check\n        run: make check-zizmor\n`
const workflowAfter = workflowBefore.replace('uv --version', 'uv --version --quiet')
assert.deepEqual(changedWorkflowChecks(workflowBefore, workflowAfter), ['check-checkov', 'check-zizmor', 'check-omp-plugin'])
assert.deepEqual(changedWorkflowChecks(workflowBefore, workflowBefore.replace('make check-zizmor', 'make check-infra')),
  ['check-infra', 'check-zizmor'])
assert.deepEqual(changedWorkflowChecks(workflowBefore, workflowBefore), [])

const filtersBefore = {...filters}
const filtersAfter = {...filters, 'check-skills': [...filters['check-skills'], 'docs/skills/**']}
assert.deepEqual(changedFilterChecks(yaml.dump(filtersBefore), yaml.dump(filtersAfter)), ['check-skills'])
assert.deepEqual(changedFilterChecks(
  yaml.dump({'check-z': ['old/**'], 'check-a': ['old/**']}),
  yaml.dump({'check-z': ['new/**'], 'check-a': ['new/**']})), ['check-z', 'check-a'])
assert.deepEqual(changedFilterChecks(yaml.dump({'check-a': ['x/**']}),
  yaml.dump({'check-a': ['x/**'], 'check-b': ['y/**']})), ['check-b'])
const filtersWithoutSkills = {...filters}
delete filtersWithoutSkills['check-skills']
const removedFilter = {...filtersAfter}
delete removedFilter['check-skills']
assert.deepEqual(changedFilterChecks(yaml.dump(filtersAfter), yaml.dump(removedFilter)), [])
assert.throws(() => changedFilterChecks('not: [valid', yaml.dump(filtersAfter)))
assert.throws(() => changedFilterChecks(yaml.dump(filtersAfter), 'check-invalid: []'))

const plan = (overrides = {}) => selectChecksForPlan({
  paths: [],
  beforeFiles: ['scripts/existing.mjs'],
  afterFiles: ['scripts/existing.mjs'],
  beforeFilterMap: filterText,
  afterFilterMap: filterText,
  ...overrides,
})
assert.deepEqual(plan({paths: ['scripts/ci-select.mjs']}), ['check-ci-select'])
assert.deepEqual(plan({paths: ['scripts/test-ci-select.mjs']}), ['check-ci-select'])
assert.deepEqual(plan({
  paths: ['.github/ci-filters.yml'],
  beforeFilterMap: yaml.dump(filtersWithoutSkills),
  afterFilterMap: filterText,
}), ['check-skills', 'check-ci-select'])
assert.deepEqual(plan({
  paths: ['.github/ci-filters.yml'],
  beforeFilterMap: yaml.dump(filters),
  afterFilterMap: yaml.dump(filters),
}), ['check-ci-select'])
assert.deepEqual(plan({paths: ['scripts/test-pr-recovery.mjs']}), ['check-pr-keep-current'])

console.log('CI selector tests passed')
