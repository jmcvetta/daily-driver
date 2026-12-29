#!/usr/bin/env bash
# Build and smoke-test one native release target without release credentials.
set -euo pipefail
: "${TARGET:?target required}" "${FORMAT:?file format pattern required}"
export CARGO_BUILD_JOBS=1 PYTHONNOUSERSITE=1
rustup target add "$TARGET"
cargo build --locked --release --manifest-path rmb/Cargo.toml --target "$TARGET"
binary="rmb/target/$TARGET/release/rmb"
file "$binary" | grep -E "$FORMAT"
python3 -c 'import pathlib,runpy,sys; runpy.run_path("scripts/setup-omp-daily-driver.py")["verify_rmb"](pathlib.Path(sys.argv[1]).resolve())' "$binary"
mkdir -p dist
cp "$binary" "dist/rmb-$TARGET"
python3 -c 'import hashlib,pathlib,sys; p=pathlib.Path(sys.argv[1]); p.with_name(p.name+".sha256").write_text(hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n")' "dist/rmb-$TARGET"
