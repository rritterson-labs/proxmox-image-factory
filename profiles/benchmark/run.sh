#!/bin/bash
set -euo pipefail
set -C
date -u > started
exec >progress.log 2>&1
cd /opt/benchmark
sha256sum -c SHA256SUMS
cd /var/lib/benchmark
cp -r /opt/benchmark/qualification .
tar -xzf /opt/benchmark/guest.tar.gz candidate/Image candidate/initrd.gz bench.raw tcg.jsonl
qemu-system-aarch64 --version
python3 -EBs -m qualification.benchmark tcg | tee x86.jsonl
python3 -EBs -m qualification.compare
mv x86.jsonl results.jsonl
