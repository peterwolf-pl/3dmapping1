"""Persistent local session and scoped OS idle prevention."""
import json
import os
import sys
import subprocess
import tempfile
from pathlib import Path

def session_path():
    if os.environ.get("MAPPING_SESSION_PATH"):
        return Path(os.environ["MAPPING_SESSION_PATH"]).expanduser()
    if sys.platform=="darwin":
        root=Path.home()/"Library"/"Application Support"
    elif sys.platform=="win32":
        root=Path(os.environ.get("APPDATA",str(Path.home())))
    else:
        root=Path(os.environ.get("XDG_CONFIG_HOME",str(Path.home()/".config")))
    return root/"3DMappingStudio"/"session.json"

def profile_key(screen):
    return json.dumps(screen,ensure_ascii=False,separators=(",",":"))

class SessionStore:
    def __init__(self,path):
        self.path=Path(path)
    def load(self):
        if not self.path.exists(): return {}
        state=json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(state,dict) or state.get("version")!=1:
            raise ValueError("Nieobsługiwana wersja sesji.")
        outputs=state.get("outputs",[])
        if not isinstance(outputs,list) or any(not isinstance(p,dict) or not isinstance(p.get("screen_key"),list) for p in outputs):
            raise ValueError("Nieprawidłowa lista wyjść.")
        return state
    def save(self,state):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        fd,name=tempfile.mkstemp(prefix=".session-",suffix=".tmp",dir=self.path.parent)
        try:
            with os.fdopen(fd,"w",encoding="utf-8") as f:
                json.dump(state,f,ensure_ascii=False,indent=2,allow_nan=False)
                f.flush(); os.fsync(f.fileno())
            os.replace(name,self.path)
        finally:
            if os.path.exists(name): os.unlink(name)

class KeepAwake:
    """No permanent system preference changes. Child holds expire with app PID."""
    def __init__(self):
        self.process=None
        self.activity=None
        self.win_active=False
    def ensure(self):
        try:
            if sys.platform=="darwin":
                if self.process is None or self.process.poll() is not None:
                    self.process=subprocess.Popen(["/usr/bin/caffeinate","-di","-w",str(os.getpid())],
                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                # Supplement display-idle assertion with a short, refreshed user-active assertion.
                # Timeout bounds the lifetime even if the Python process crashes.
                previous=self.activity
                self.activity=subprocess.Popen(["/usr/bin/caffeinate","-u","-t","20"],
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                if previous is not None and previous.poll() is None:
                    previous.terminate()
                    try: previous.wait(timeout=.2)
                    except subprocess.TimeoutExpired: previous.kill()
                if self.process.poll() is not None:
                    return "Nie udało się aktywować caffeinate."
                return "Ochrona macOS: aktywna (uśpienie / ekran; wygaszacz zależy od polityki systemu)."
            if sys.platform=="win32":
                import ctypes
                self.win_active=bool(ctypes.windll.kernel32.SetThreadExecutionState(0x80000000|0x00000001|0x00000002))
                return "Ochrona Windows: aktywna." if self.win_active else "Nie udało się zablokować uśpienia."
            return "Ochrona przed uśpieniem: brak implementacji na tym systemie."
        except (OSError,AttributeError) as e:
            return f"Nie udało się zablokować uśpienia: {e}"
    def stop(self):
        for p in (self.process,self.activity):
            if p is not None and p.poll() is None:
                try:
                    p.terminate()
                    try: p.wait(timeout=.5)
                    except subprocess.TimeoutExpired: p.kill()
                except OSError: pass
        self.process=self.activity=None
        if self.win_active and sys.platform=="win32":
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        self.win_active=False
