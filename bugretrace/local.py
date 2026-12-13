"""Launch only the bundled local Ollama instance for the duration of inference."""

import os
import socket
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

_active = ContextVar("active_ollama", default=None)


@contextmanager
def server(model):
    if model != "local":
        yield "http://127.0.0.1:11434", model
        return
    if _active.get():
        yield _active.get()
        return
    home = next(
        (
            p / ".ai"
            for p in (Path(__file__).resolve().parents[1], Path(sys.prefix).parent)
            if (p / ".ai/ollama.exe").is_file()
        ),
        None,
    )
    if home is None:
        raise ValueError(
            "Portable model unavailable. Use --model NAME with your Ollama server."
        )
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{s.getsockname()[1]}"
    env = dict(
        os.environ,
        OLLAMA_HOST=url,
        OLLAMA_MODELS=str(home / "models"),
        HOME=str(home),
        USERPROFILE=str(home),
        OLLAMA_NO_CLOUD="1",
        OLLAMA_KEEP_ALIVE="0",
        OLLAMA_NUM_PARALLEL="1",
    )
    with (home / "runtime.log").open("wb") as log:
        proc = subprocess.Popen(
            [str(home / "ollama.exe"), "serve"],
            cwd=home,
            env=env,
            stdout=log,
            stderr=log,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    raise ValueError("Ollama failed to start. Check .ai/runtime.log")
                try:
                    with urllib.request.urlopen(url + "/api/tags", timeout=0.5):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise ValueError("Ollama startup timed out")
            token = _active.set((url, "qwen2.5-coder:0.5b"))
            try:
                yield _active.get()
            finally:
                _active.reset(token)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
