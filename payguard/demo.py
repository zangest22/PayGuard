"""One-command local demo: fresh database, ML model, simulated traffic, API and dashboard.

    python -m payguard.demo            # opens the dashboard in your browser
    python -m payguard.demo --no-browser

Demo only: it pre-fills the dashboard with demo API keys and uses a high rate limit. Never do that in production.
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

from .demo_feed import feed
from .manage import create_key
from .train import train_and_save

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api-port", type=int, default=8000)
    ap.add_argument("--dashboard-port", type=int, default=8501)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-ml", action="store_true", help="skip training the anomaly model")
    ap.add_argument("--ui", choices=["react", "streamlit"], default="react",
                    help="react: the web/ dashboard served by the API at /app (build it first); streamlit: the older dashboard")
    args = ap.parse_args()

    if args.ui == "react" and not (ROOT / "web" / "dist" / "index.html").exists():
        print("The React dashboard is not built yet. Run:  cd web && npm install && npm run build\n"
              "Falling back to the Streamlit dashboard.\n")
        args.ui = "streamlit"

    os.chdir(ROOT)
    db_file = ROOT / "demo.db"
    db_file.unlink(missing_ok=True)
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    env["PAYGUARD_RATE_LIMIT_PER_MIN"] = "100000"            # demo only

    if not args.no_ml:
        env["PAYGUARD_MODEL"] = "models/demo.joblib"
        env["PAYGUARD_MODEL_SHA256"] = train_and_save("models/demo.joblib")

    provider = create_key(env["DATABASE_URL"], "demo-feed", "provider")
    analyst = create_key(env["DATABASE_URL"], "analyst-demo", "analyst")

    api = f"http://127.0.0.1:{args.api_port}"
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "payguard.api:app", "--host", "127.0.0.1",
                               "--port", str(args.api_port), "--log-level", "warning"], env=env)
    try:
        for _ in range(60):
            try:
                if httpx.get(f"{api}/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        else:
            raise SystemExit("API did not start")

        print("Feeding simulated traffic...")
        c = feed(api, provider)
        print(f"Loaded: {c['allow']} allowed, {c['step_up']} step-up, {c['hold']} held")
        if args.ui == "react":
            # Demo only: printing keys is fine for synthetic data on your own machine, never in production.
            print(f"\nDashboard: {api}/app/\nAPI docs:  {api}/docs\n\nSign in with:\n"
                  f"  Analyst key:  {analyst}\n  Provider key: {provider}   (optional, for the customer alert simulator)\n\n"
                  f"Live attack for the audience (in a second terminal):\n"
                  f"  python -m payguard.live_attack --key {provider}\n\n"
                  "Press Ctrl+C to stop.\n")
            if not args.no_browser:
                import webbrowser
                webbrowser.open(f"{api}/app/")
            server.wait()
            return

        print(f"\nAPI docs:  {api}/docs\nDashboard: http://localhost:{args.dashboard_port}  (keys are pre-filled for this demo)\n"
              "Press Ctrl+C to stop.\n")

        env.update(PAYGUARD_API=api, PAYGUARD_ANALYST_KEY=analyst, PAYGUARD_PROVIDER_KEY=provider)
        cmd = [sys.executable, "-m", "streamlit", "run", str(ROOT / "dashboard" / "app.py"),
               "--server.port", str(args.dashboard_port), "--server.address", "127.0.0.1"]   # this computer only
        if args.no_browser:
            cmd += ["--server.headless", "true"]
        subprocess.run(cmd, env=env)
    except KeyboardInterrupt:
        pass
    finally:
        server.terminate()


if __name__ == "__main__":
    main()
