"""Runs the Mac installer with stand-ins for the Mac-only and network-only commands."""
import os, plistlib, shutil, stat, subprocess, sys
from pathlib import Path
import pytest

ROOT = Path(__file__).parent.parent


def script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)


@pytest.fixture
def mac(tmp_path):
    home, fake = tmp_path / "home", tmp_path / "fake"
    repo = home / "Betting agents"
    repo.mkdir(parents=True)
    for name in ("setup_mac.sh", "run.sh"):
        shutil.copy(ROOT / name, repo / name)
    script(fake / "uname", "echo Darwin")
    script(fake / "launchctl", f'echo "$@" >> "{tmp_path}/launchctl.log"')
    script(fake / "caffeinate", 'shift; exec "$@"')
    script(fake / "python3.14", f'''if [ "$1 $2" = "-m venv" ]; then
  mkdir -p "$3/bin"
  printf '#!/bin/bash\\n[ "$2" = pip ] && exit 0\\nexec "{sys.executable}" "$@"\\n' > "$3/bin/python"
  printf '#!/bin/bash\\necho "ran $* key=$ODDS_API_KEY"\\n' > "$3/bin/betting"
  chmod +x "$3/bin/"*
else exec "{sys.executable}" "$@"; fi''')
    env = {"HOME": str(home), "PATH": f"{fake}:/usr/bin:/bin"}

    def run(where=repo, key="secret-key\n"):
        return subprocess.run(["bash", str(where / "setup_mac.sh")], input=key, env=env,
                              capture_output=True, text=True)
    return home, repo, run, env, tmp_path


def test_setup_schedules_jobs_and_keeps_the_key_private(mac):
    home, repo, run, env, tmp = mac
    r = run()
    assert r.returncode == 0, r.stderr
    assert "secret-key" not in r.stdout.replace("key=secret-key", "")
    assert stat.S_IMODE((repo / ".env").stat().st_mode) == 0o600
    jobs = {}
    for p in (home / "Library/LaunchAgents").glob("*.plist"):
        assert "secret-key" not in p.read_text()
        d = plistlib.loads(p.read_bytes())
        jobs[d["Label"].split(".")[-1]] = d
    assert set(jobs) == {"picks", "compare", "snapshot", "settle", "app"}
    assert jobs["picks"]["ProgramArguments"] == ["/bin/bash", str(repo / "run.sh"), "picks", "--no-research"]
    assert jobs["snapshot"]["StartCalendarInterval"] == [{"Minute": 0}, {"Minute": 30}]
    assert (tmp / "launchctl.log").read_text().count("bootstrap") == 5
    assert jobs["app"]["KeepAlive"] and "ANTHROPIC" not in (repo / ".env").read_text()


def test_claude_key_turns_on_research_near_game_time(mac):
    home, repo, run, env, _ = mac
    r = run(key="secret-key\nclaude-key\n")
    assert r.returncode == 0 and "claude-key" not in r.stdout
    agents = home / "Library/LaunchAgents"
    job = plistlib.loads((agents / "betting-agents.research.plist").read_bytes())
    assert job["StartCalendarInterval"] == [{"Hour": h, "Minute": 40} for h in (8, 11, 14, 17, 20)]
    picks = plistlib.loads((agents / "betting-agents.picks.plist").read_bytes())
    assert picks["ProgramArguments"][-4:] == ["--skip", "nhl", "--skip", "nfl"]  # its picks wait for the research
    subprocess.run(["bash", str(repo / "run.sh"), "research"], env=env, cwd="/", check=True)
    assert "ran picks --hours 3.5 --skip soccer --skip lol --skip cs2" in (repo / "logs/research.log").read_text()
    lines = (repo / ".env").read_text().splitlines()
    (repo / ".env").write_text(lines[0] + "\n")  # key removed: back to picks without research
    run(key="")
    assert not (agents / "betting-agents.research.plist").exists()


def test_running_setup_again_keeps_the_saved_key(mac):
    _, repo, run, _, _ = mac
    run()
    before = (repo / ".env").read_text()
    assert run(key="").returncode == 0
    assert (repo / ".env").read_text() == before


def test_scheduled_job_gets_the_key_and_writes_a_log(mac):
    _, repo, run, env, _ = mac
    run()
    subprocess.run(["bash", str(repo / "run.sh"), "compare"], env=env, cwd="/", check=True)
    assert "ran compare key=secret-key" in (repo / "logs/compare.log").read_text()


def test_setup_refuses_folders_the_mac_scheduler_cannot_read(mac):
    home, repo, run, _, _ = mac
    bad = home / "Documents/x"
    shutil.copytree(repo, bad)
    r = run(bad)
    assert r.returncode != 0 and "home folder" in r.stderr
