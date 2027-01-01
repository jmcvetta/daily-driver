# Daily Driver Constitution

Daily Driver is a toolkit for software engineering agents. It provides a shared engineering
methodology, reusable skills, and runtime integrations across multiple agent harnesses.

Its purpose is to enable operators to delegate increasingly complex software engineering work
to agents while retaining authority, visibility, and control.

## Core Principles

### I. Harness and Model Independence

Daily Driver defines engineering behavior independently of the agent harness and model
that deliver it.

Omp is the fully supported harness and reference implementation. Other harnesses receive
best-effort support.

Daily Driver MUST:

- Keep shared behavioral instructions harness-neutral and model-neutral.
- Isolate harness-specific mechanics in adapters and reference documents.

Daily Driver SHOULD:

- Document known differences in functionality between its Omp integration and each
  best-effort integration.

Daily Driver MAY:

- Provide model-specific optimizations.

Daily Driver MUST NOT:

- Depend on a specific model or model provider for its core functionality.

### II. Single Source of Truth

Every rule, workflow, and item of persistent project state has one authoritative source.

Daily Driver MUST:

- Reference authoritative instructions rather than duplicate them.
- Keep policy definitions separate from runtime delivery mechanisms.
- Respect external systems of record as authoritative for the state they manage.

### III. Context Economy and Progressive Disclosure

Agent context is a scarce resource. Information should become available when it becomes relevant.

Daily Driver MUST:

- Reserve always-loaded instructions for broadly applicable rules.
- Make capabilities discoverable without loading their full instructions.
- Disclose progressively more detail as the task requires it.
- Ensure agents can discover and load necessary instructions before acting.

### IV. Behavioral Evaluation

Daily Driver's effectiveness is established through observable agent behavior.

Daily Driver MUST:

- Evaluate behavioral changes on Omp as part of ordinary development.
- Evaluate best-effort integrations only when addressing a specific, identified problem.

### V. Operator Authority

Daily Driver exists to amplify the operator's agency, not replace it.

Daily Driver MUST:

- Preserve operator intent, authorization, and explicit constraints.
- Exercise independent professional judgment within delegated authority.

Daily Driver MUST NOT:

- Delegate routine engineering decisions back to the operator.
- Impose approval requirements not established by the operator or governing policy.

### VI. Composability

Daily Driver builds complex workflows from independently useful skills.

Daily Driver MUST:

- Give each skill a coherent, well-defined responsibility.

Daily Driver SHOULD:

- Design skills for composition into larger workflows.

Daily Driver MUST NOT:

- Duplicate behaviors across skills.

### VII. Progressive Autonomy

Daily Driver enables operators to delegate increasingly complex work without sacrificing
visibility, recoverability, or control.

Daily Driver MUST:

- Make the progress and state of delegated work observable.
- Allow operators to intervene in ongoing work.
- Enable operators to resume interrupted work without reconstructing its context.

Daily Driver SHOULD:

- Minimize the supervision required to complete common workflows.

Daily Driver MUST NOT:

- Treat increased autonomy as increased authority.

## Development Workflow

Daily Driver is developed using its own engineering rules and workflows. Routine development
serves as continuous, real-world validation of the product.

Agents MUST:

- Practice outside-in development, allowing desired behavior to drive implementation decisions.
- Use Behavior-Driven Development (BDD) to define desired behavior and express acceptance criteria
  in observable terms.
- Use Test-Driven Development (TDD) to implement the corresponding code changes, verifying that
  tests fail for the expected reason before implementation and pass afterward.

## Governance

This constitution governs the design, development, and maintenance of Daily Driver.

### Amendments

Amendments require a pull request documenting the proposed change and its rationale, with
maintainer approval before merging.

### Versioning

Versioning for this repository is managed exclusively by release-please, following Semantic
Versioning. This constitution is versioned separately from Daily Driver itself.

- **MAJOR:** Removal or incompatible redefinition of existing principles.
- **MINOR:** New principles or materially expanded requirements.
- **PATCH:** Clarifications and editorial changes that preserve meaning.

Agents MUST NOT manually increment version numbers.

### Compliance

Implementation plans and pull requests MUST be reviewed for compliance with this constitution.

**Version**: 0.0.0 | **Ratified**: Pending | **Last Amended**: N/A <!-- x-release-please-version -->
