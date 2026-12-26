import {execFileSync} from 'node:child_process'
import {readFileSync} from 'node:fs'
import {dirname, resolve} from 'node:path'
import {fileURLToPath} from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const [yaml, {default: picomatch}] = await Promise.all([
  import('js-yaml'),
  import('picomatch'),
])
function assertFilterMap(value) {
  if (!value || Array.isArray(value) || typeof value !== 'object' || Object.keys(value).length === 0) {
    throw new Error('CI filter map must be a non-empty mapping of check targets to pattern lists')
  }
  for (const [name, patterns] of Object.entries(value)) {
    if (!/^check-[a-z0-9-]+$/.test(name) || !Array.isArray(patterns) || patterns.length === 0 ||
        patterns.some(pattern => typeof pattern !== 'string' || pattern.length === 0)) {
      throw new Error(`invalid CI filter entry: ${name}`)
    }
  }
}

function parseFilterMap(text) {
  const value = yaml.load(text)
  assertFilterMap(value)
  return value
}

function compileMatchers(filterMap) {
  return Object.fromEntries(Object.entries(filterMap).map(([name, patterns]) => [name,
    patterns.map(pattern => {
      const exclude = pattern.startsWith('!')
      return {exclude, matches: picomatch(exclude ? pattern.slice(1) : pattern, {dot: true})}
    })]))
}

const filters = parseFilterMap(readFileSync(resolve(root, '.github/ci-filters.yml'), 'utf8'))
const checkNames = Object.keys(filters)
const matchers = compileMatchers(filters)

/** Select checks for paths using a validated filter-map document. */
export function selectChecksForFilterMap(paths, filterText) {
  const filterMap = parseFilterMap(filterText)
  return selectChecksWithMatchers(paths, compileMatchers(filterMap), Object.keys(filterMap))
}

const workflowToolConsumers = {
  'Install Rust': ['check-rust-quality', 'check-rmb'],
  'Install Claude Code CLI': ['check-plugin', 'check-agents', 'check-claude-dependency'],
  'Ensure ShellCheck': ['check-scripts'],
  'Install Worktrunk': ['check-git-sync', 'check-worktrunk-install'],
  'Install OpenTofu': ['check-infra'],
  'Install Checkov': ['check-checkov'],
  'Install uv': ['check-checkov', 'check-zizmor', 'check-omp-plugin'],
  'Install zizmor': ['check-zizmor'],
  'Install Omp': ['check-omp-plugin', 'check-omp-embark-title-live', 'check-omp-routing-live'],
  'Install Antigravity CLI': ['check-antigravity-install'],
}


/** Select check consumers named by changed workflow steps. */
export function changedWorkflowChecks(beforeText, afterText) {
  const before = yaml.load(beforeText)
  const after = yaml.load(afterText)
  const beforeSteps = new Map(before.jobs['ci-success'].steps.map(step => [step.name ?? step.id ?? step.uses, step]))
  const afterSteps = new Map(after.jobs['ci-success'].steps.map(step => [step.name ?? step.id ?? step.uses, step]))
  const changed = new Set()
  for (const name of new Set([...beforeSteps.keys(), ...afterSteps.keys()])) {
    if (JSON.stringify(beforeSteps.get(name)) === JSON.stringify(afterSteps.get(name))) continue
    for (const consumer of workflowToolConsumers[name] ?? []) changed.add(consumer)
    for (const run of [beforeSteps.get(name)?.run, afterSteps.get(name)?.run].filter(Boolean)) {
      const commands = run.split(/[\r\n;&|]+/)
      for (const command of commands) {
        const make = command.search(/\bmake\b/)
        if (make < 0) continue
        for (const target of command.slice(make + 4).match(/\bcheck-[a-z0-9-]+\b/g) ?? []) {
          if (checkNames.includes(target)) changed.add(target)
        }
      }
    }
  }
  return checkNames.filter(name => changed.has(name))
}

/** Detect whether tracked files add or remove a top-level directory. */
export function hasTopLevelDirectoryChanges(beforeFiles, afterFiles) {
  const directories = files => new Set(files.filter(path => path.includes('/')).map(path => path.split('/')[0]))
  return !sameSet(directories(beforeFiles), directories(afterFiles))
}

/** Select checks for changed paths and add release validation when tracked roots change. */
export function selectChecksForDiff(paths, beforeFiles, afterFiles) {
  const selected = new Set(selectChecks(paths))
  if (hasTopLevelDirectoryChanges(beforeFiles, afterFiles)) selected.add('check-release-paths')
  return checkNames.filter(name => selected.has(name))
}

function trackedFiles(revision) {
  return git(['ls-tree', '-r', '--name-only', '-z', revision]).toString('utf8').split('\0').filter(Boolean)
}


/** Select checks whose configured path patterns match changed paths. */
export function selectChecks(paths) {
  return selectChecksWithMatchers(paths, matchers, checkNames)
}

function selectChecksWithMatchers(paths, compiledMatchers, names) {
  if (!Array.isArray(paths) || paths.some(path => typeof path !== 'string' || path.includes('\0'))) {
    throw new TypeError('changed paths must be an array of NUL-free strings')
  }
  return names.filter(name => {
    const patterns = compiledMatchers[name]
    return paths.some(path =>
      patterns.some(({exclude, matches}) => !exclude && matches(path)) &&
      !patterns.some(({exclude, matches}) => exclude && matches(path)))
  })
}

function git(args) {
  return execFileSync('git', args, {cwd: root, encoding: 'buffer', maxBuffer: 32 * 1024 * 1024})
}

/** Parse NUL-delimited Git name-status output, retaining both sides of renames. */
export function parseNameStatus(bytes) {
  const fields = bytes.toString('utf8').split('\0')
  const paths = []
  for (let index = 0; index < fields.length;) {
    const status = fields[index++]
    if (!status) continue
    const count = status.startsWith('R') || status.startsWith('C') ? 2 : 1
    for (let n = 0; n < count; n++) {
      const path = fields[index++]
      if (!path) throw new Error('malformed NUL-delimited git diff output')
      paths.push(path)
    }
  }
  return paths
}


function makeTargetBlocks(contents) {
  const blocks = new Map()
  let name = null
  let lines = []
  const save = () => {
    if (name) blocks.set(name, lines.filter(line => line.trim() && !line.trimStart().startsWith('#')).join('\n'))
  }
  for (const line of contents.split(/\r?\n/)) {
    const target = /^([A-Za-z0-9_.-]+):/.exec(line)
    if (target && !line.startsWith('\t')) {
      save()
      name = target[1]
      lines = [line]
    } else if (name && (line.startsWith('\t') || /\\\s*$/.test(lines.at(-1) ?? ''))) {
      lines.push(line)
    } else if (name && !line.trim()) {
      lines.push('')
    } else if (name && !line.startsWith('#')) {
      save()
      name = null
      lines = []
    }
  }
  save()
  return blocks
}

const aggregateConsumers = {
  'check': ['check-release-paths', 'check-plugin', 'check-skills', 'check-agents', 'check-manifests', 'check-claude-dependency', 'check-constitution', 'check-ask-in-chat', 'check-title-gate', 'check-omp-extension', 'check-model-class-roles', 'check-omp-guard-differential', 'check-omp-cache-clean', 'check-git-sync', 'check-worktrunk-install', 'check-scripts', 'check-pr-keep-current', 'check-labels', 'check-model-telemetry', 'check-ci-select'],
  'check-plugin-validity': ['check-plugin', 'check-skills', 'check-agents', 'check-manifests', 'check-claude-dependency'],
  'check-runtime': ['check-constitution', 'check-ask-in-chat', 'check-title-gate', 'check-omp-extension', 'check-model-class-roles', 'check-omp-guard-differential', 'check-omp-cache-clean', 'check-git-sync', 'check-worktrunk-install', 'check-scripts', 'check-pr-keep-current'],
  'check-issue-infra': ['check-labels'],
  '__git_sync_run': ['check-git-sync'],
  'omp-update-daily-driver': ['check-omp-cache-clean'],
}

/** Return declared checks whose validated pattern lists changed, in head order. */
export function changedFilterChecks(beforeText, afterText) {
  const before = parseFilterMap(beforeText)
  const after = parseFilterMap(afterText)
  return Object.keys(after).filter(name => JSON.stringify(before[name]) !== JSON.stringify(after[name]))
}

/** Select checks from changed inputs and their before/after planner configuration. */
export function selectChecksForPlan({
  paths, beforeFiles, afterFiles, beforeMakefile, afterMakefile,
  beforeWorkflow, afterWorkflow, beforeFilterMap, afterFilterMap,
}) {
  const selected = new Set(selectChecksForDiff(paths, beforeFiles, afterFiles))
  if (paths.includes('Makefile')) {
    for (const target of changedMakeTargets(beforeMakefile, afterMakefile)) selected.add(target)
  }
  if (paths.includes('.github/workflows/ci.yml')) {
    for (const target of changedWorkflowChecks(beforeWorkflow, afterWorkflow)) selected.add(target)
  }
  if (paths.includes('.github/ci-filters.yml')) {
    for (const target of changedFilterChecks(beforeFilterMap, afterFilterMap)) selected.add(target)
  }
  return checkNames.filter(name => selected.has(name))
}
/** Select CI checks affected by changed Makefile target blocks and shared variables. */
export function changedMakeTargets(beforeText, afterText) {
  const before = makeTargetBlocks(beforeText)
  const after = makeTargetBlocks(afterText)
  const changed = new Set()
  for (const target of new Set([...before.keys(), ...after.keys()])) {
    if (before.get(target) === after.get(target)) continue
    if (checkNames.includes(target)) changed.add(target)
    for (const consumer of aggregateConsumers[target] ?? []) changed.add(consumer)
  }
  const readVar = (text, name) => {
    const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    return text.match(new RegExp(`^${escaped}\\s*[:?+]?=\\s*.*$`, 'm'))?.[0] ?? ''
  }
  if (['SHELL', '.SHELLFLAGS'].some(name => readVar(beforeText, name) !== readVar(afterText, name))) {
    for (const name of checkNames) changed.add(name)
  }
  return checkNames.filter(name => changed.has(name))
}


/** Plan CI checks from a base revision and a checked-out head revision. */
export function planChecks({base, head}) {
  if (!base || !head) throw new Error('both base and head revisions are required')
  const paths = parseNameStatus(git(['diff', '--name-status', '-z', '--find-renames', base, head]))
  const inputs = {paths, beforeFiles: trackedFiles(base), afterFiles: trackedFiles(head)}
  if (paths.includes('Makefile')) {
    inputs.beforeMakefile = git(['show', `${base}:Makefile`]).toString('utf8')
    inputs.afterMakefile = git(['show', `${head}:Makefile`]).toString('utf8')
  }
  if (paths.includes('.github/workflows/ci.yml')) {
    inputs.beforeWorkflow = git(['show', `${base}:.github/workflows/ci.yml`]).toString('utf8')
    inputs.afterWorkflow = git(['show', `${head}:.github/workflows/ci.yml`]).toString('utf8')
  }
  if (paths.includes('.github/ci-filters.yml')) {
    inputs.beforeFilterMap = git(['show', `${base}:.github/ci-filters.yml`]).toString('utf8')
    inputs.afterFilterMap = git(['show', `${head}:.github/ci-filters.yml`]).toString('utf8')
  }
  return selectChecksForPlan(inputs)
}

/** Format the visible CI plan, including an explicit message for an empty plan. */
export function formatPlan(checks) {
  return `Selected CI checks: ${checks.length ? checks.join(', ') : '(none)'}`
}

function sameSet(a, b) {
  return a.size === b.size && [...a].every(value => b.has(value))
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const arg = (name) => {
    const index = process.argv.indexOf(name)
    return index < 0 ? undefined : process.argv[index + 1]
  }
  const base = arg('--base')
  const head = arg('--head')
  const checks = planChecks({base, head})
  const output = JSON.stringify(checks)
  console.log(formatPlan(checks))
  if (process.env.GITHUB_OUTPUT) {
    await import('node:fs').then(({appendFileSync}) => appendFileSync(process.env.GITHUB_OUTPUT, `checks=${output}\n`))
  }
}
