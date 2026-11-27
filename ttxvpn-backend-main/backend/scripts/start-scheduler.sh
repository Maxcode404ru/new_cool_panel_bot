#!/bin/sh
set -eu

python -m scripts.preflight
exec python -m scripts.scheduler
