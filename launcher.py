
import subprocess
import sys
import time
import signal
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

BOTS = {
    "RSS League Security": BASE_DIR / "bot1",
    "RSS Helper": BASE_DIR / "rss-helper",
}

processes = {}
running = True


def start_bot(name, folder):
    bot_file = folder / "bot.py"

    if not bot_file.exists():
        print(f"[ERROR] {name}: bot.py not found at {bot_file}")
        return None

    print(f"[STARTING] {name}")

    return subprocess.Popen(
        [sys.executable, "-u", str(bot_file)],
        cwd=str(folder)
    )


def stop_all():
    global running
    running = False

    for process in processes.values():
        if process and process.poll() is None:
            process.terminate()

    for process in processes.values():
        if process and process.poll() is None:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()


def handle_shutdown(signum, frame):
    stop_all()


signal.signal(signal.SIGTERM, handle_shutdown)
signal.signal(signal.SIGINT, handle_shutdown)

print("================================")
print("       RSS BOT LAUNCHER")
print("================================")

for name, folder in BOTS.items():
    processes[name] = start_bot(name, folder)

while running:
    for name, folder in BOTS.items():
        process = processes.get(name)

        if process is None:
            continue

        if process.poll() is not None and running:
            print(f"[RESTARTING] {name} stopped.")
            time.sleep(5)
            processes[name] = start_bot(name, folder)

    time.sleep(2)

stop_all()
print("Launcher stopped.")
