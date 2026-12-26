#!/usr/bin/env bash
# Install the pinned Rust toolchain, Tokei and rust-code-analysis-cli used by
# `make check-rust-quality`. Downloads are verified by SHA-256 before install.
set -euo pipefail

RUST_VERSION="1.101.0"
TOKEI_VERSION="12.1.2"
TOKEI_SHA256="c8c5c4ab9e1ff47e745de70f4af3214078657399fa7a0da0b5f209d780e49978"
RCA_VERSION="0.0.25"
RCA_SHA256="9ec2a217b8ff191e02dab5d5f2eee6158b63fd975c532b2c5d67c2e6c7249894"

BIN_DIR="${RUST_QUALITY_BIN_DIR:-$HOME/.local/bin}"

if ! command -v rustup >/dev/null 2>&1; then
  printf 'install-rust-quality-tools: rustup is required to install Rust %s\n' "$RUST_VERSION" >&2
  exit 1
fi
if [ "$(uname -s)" != "Linux" ] || [ "$(uname -m)" != "x86_64" ]; then
  printf 'install-rust-quality-tools: prebuilt binary install supports Linux x86_64 only; install tokei %s and rust-code-analysis-cli %s manually\n' "$TOKEI_VERSION" "$RCA_VERSION" >&2
  exit 1
fi

if ! rustup toolchain list | grep -q "^${RUST_VERSION}"; then
  rustup toolchain install "$RUST_VERSION" --profile minimal --no-self-update --component clippy
fi

mkdir -p "$BIN_DIR"
workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT

if [ -x "$BIN_DIR/tokei" ] && "$BIN_DIR/tokei" --version 2>/dev/null | grep -q "^tokei ${TOKEI_VERSION} "; then
  printf 'tokei %s already installed in %s\n' "$TOKEI_VERSION" "$BIN_DIR"
else
  curl -fL --retry 3 --retry-all-errors -o "$workdir/tokei.tar.gz" \
    "https://github.com/XAMPPRocky/tokei/releases/download/v${TOKEI_VERSION}/tokei-x86_64-unknown-linux-gnu.tar.gz"
  printf '%s  %s\n' "$TOKEI_SHA256" "$workdir/tokei.tar.gz" | sha256sum --check - >/dev/null
  mkdir "$workdir/tokei"
  tar -xzf "$workdir/tokei.tar.gz" -C "$workdir/tokei"
  tokei_bin="$(find "$workdir/tokei" -type f -name tokei | head -n 1)"
  install -m 0755 "$tokei_bin" "$BIN_DIR/tokei"
fi

if [ -x "$BIN_DIR/rust-code-analysis-cli" ] && [ "$("$BIN_DIR/rust-code-analysis-cli" --version 2>/dev/null)" = "rust-code-analysis-cli ${RCA_VERSION}" ]; then
  printf 'rust-code-analysis-cli %s already installed in %s\n' "$RCA_VERSION" "$BIN_DIR"
else
  curl -fL --retry 3 --retry-all-errors -o "$workdir/rca.tar.gz" \
    "https://github.com/mozilla/rust-code-analysis/releases/download/v${RCA_VERSION}/rust-code-analysis-linux-cli-x86_64.tar.gz"
  printf '%s  %s\n' "$RCA_SHA256" "$workdir/rca.tar.gz" | sha256sum --check - >/dev/null
  mkdir "$workdir/rca"
  tar -xzf "$workdir/rca.tar.gz" -C "$workdir/rca"
  install -m 0755 "$workdir/rca/rust-code-analysis-cli" "$BIN_DIR/rust-code-analysis-cli"
fi

printf 'Rust %s, tokei %s and rust-code-analysis-cli %s are ready.\n' "$RUST_VERSION" "$TOKEI_VERSION" "$RCA_VERSION"
