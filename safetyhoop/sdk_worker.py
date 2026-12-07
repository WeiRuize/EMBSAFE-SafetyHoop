import json
import sys
from dataclasses import asdict

from .adapters import StopOutcome, stop_go2
from .piper_control import stop_piper


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    action = {"go2": stop_go2, "piper": stop_piper}[config["model"]]
    try:
        outcome = action(config)
    except ImportError as exc:
        outcome = StopOutcome("failed", f"SDK 无法加载 · {exc}")
    except Exception as exc:
        outcome = StopOutcome("unknown", f"SDK 调用异常 · {type(exc).__name__}: {str(exc)[:140]}")
    print("STOP_OUTCOME " + json.dumps(asdict(outcome)), flush=True)
