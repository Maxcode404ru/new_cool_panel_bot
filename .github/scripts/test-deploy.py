"""Exercise the actual Bash control flow without a daemon, SSH or credentials."""
import os
from pathlib import Path
import subprocess
import tempfile

source = Path(__file__).with_name("deploy.sh").read_text()
mock = r'''
flock() { :; }
sleep() { :; }
mv() { command mv "$2" "$3"; }
docker() {
  echo "$*" >> "$base/events"
  case "$*" in
    *"config --format json") echo '{"networks":{"cabinet":{"name":"cabinet"}}}';;
    *"ps -q postgres"|*".Id"*) echo db;;
    *".Mounts"*) echo ttxvpn_postgres_data_pg18;;
    *".State.Running"*) echo true;;
    *".Image"*) echo image;;
    *"psql "*)
      case "$(cat)" in
        *system_identifier*) echo identity;;
        *version_num*) echo "$REV";;
        *to_regclass*) echo t;;
        *autopay*) echo 0;;
        *) return 2;;
      esac;;
    *"backend python -"|*"backend python -I -")
      if grep -q 'asyncio.run(identity())'; then
        echo "$IDENTITY"
      else
        echo bridge >> "$base/events"
      fi;;
    *pg_dump*) echo archive;;
    *pg_restore*) [[ $FAIL != restore ]];;
    *"logs --no-color"*) echo 'Run polling for bot';;
  esac
}
'''
for scenario in ("legacy", "normal", "restore", "identity", "unprepared"):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        shared = base / "shared"
        shared.mkdir()
        (shared / "environment").write_text("dev")
        (shared / "managed-by-ci").touch()
        (shared / "monorepo.env").write_text("TEST=1")
        if scenario != "unprepared":
            (shared / "monorepo-ready").touch()
        release = base / "releases" / ("a"*40 + ".abcdefgh")
        (release / "scripts/migrations").mkdir(parents=True)
        (release / "scripts/migrations/prisma103.py").touch()
        script = source.replace("/opt/prisma", "$TEST_ROOT").replace("base=$TEST_ROOT", mock+"\nbase=$TEST_ROOT")
        result = subprocess.run(["bash", "-c", script, "deploy", str(release), "dev"],
            env=dict(os.environ, TEST_ROOT=tmp, REV="128" if scenario=="normal" else "103",
                     IDENTITY="different" if scenario=="identity" else "identity", FAIL=scenario),
            capture_output=True, timeout=10)
        events = (base/"events").read_text() if (base/"events").exists() else ""
        success = scenario in ("legacy", "normal")
        assert (result.returncode == 0) == success, (scenario, result.stderr, events)
        assert (base/"current").is_symlink() == success
        assert ("bridge" in events) == (scenario=="legacy")
        assert ("alembic upgrade head" in events) == (scenario=="normal")
        assert ("stop -t" in events) == (success or scenario=="restore")
        assert ("pg_restore" in events) == (success or scenario=="restore")
        print(scenario, "OK")

        if success:
            assert events.index(" live\n") < events.index("up -d --no-deps --no-build bot ") < events.index(" ready\n")
