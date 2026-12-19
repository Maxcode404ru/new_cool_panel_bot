"""Convert legacy Prisma files without ever printing values or modifying originals."""
import argparse
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
MERGE = ROOT / "scripts/env/merge-root-env.py"
legacy = runpy.run_path(str(MERGE))
RETIRED = set("""CAPTCHA_ATTEMPTS CAPTCHA_BLOCK_MINUTES CAPTCHA_ENABLED CAPTCHA_SPAM_THRESHOLD
CAPTCHA_TIMEOUT_SECONDS STARS_MIN_AMOUNT TELEGRAM_LOGIN_CODE_ONLY TELEGRAM_OIDC_CLIENT_ID
TELEGRAM_OIDC_CLIENT_SECRET TELEGRAM_OIDC_REDIRECT_URI TERMS_AGREEMENT_ENABLED WEB_APP_URL""".split())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("sources", type=Path, nargs=3)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    values = {}
    ignored = set()
    for path in args.sources:
        for key, raw in legacy["parse_source"](path).items():
            if key in RETIRED:
                if raw.strip(" '\""):
                    ignored.add(key)
                continue
            if key == "EXTERNAL_AUTH_REDIRECT_BASE_URL":
                key = "OAUTH_REDIRECT_BASE_URL"
            if key in values and values[key] != raw:
                raise SystemExit(f"Conflicting values for {key}")
            values[key] = raw
    print("Review retired settings before deployment:", ", ".join(sorted(ignored)), flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "filtered"
        source.write_text("".join(f"{key}={value}\n" for key, value in values.items()))
        cmd = [sys.executable, str(MERGE), "--template", str(ROOT / ".env.example"),
               "--source", str(source), "--output", str(args.output)]
        if args.dry_run:
            cmd.append("--dry-run")
        return subprocess.call(cmd)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except legacy["ConfigError"] as error:
        sys.exit(str(error))
