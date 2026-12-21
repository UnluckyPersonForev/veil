"""Run elevated without a UAC prompt on every start.

Veil.exe is built asInvoker. Started without admin rights, it asks Task Scheduler to start the
"Veil VPN" task (run with highest privileges; Task Scheduler does not prompt) and exits. The
elevated copy keeps that task, and the "Veil VPN (startup)" logon task, pointed at its own exe.
No task yet (first run of a copy) or it fails -> the normal UAC prompt, once.
"""
import ctypes
import logging
import os
import subprocess
import sys
import tempfile
from xml.sax.saxutils import escape

log = logging.getLogger("elevation")

TASK = "Veil VPN"
STARTUP_TASK = "Veil VPN (startup)"
RUN_KEY = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"
NO_WINDOW = 0x08000000


def frozen():
    return bool(getattr(sys, "frozen", False))


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _schtasks(*args):
    try:
        return subprocess.run(["schtasks", *args], capture_output=True, text=True,
                              creationflags=NO_WINDOW, timeout=20).returncode == 0
    except Exception:
        log.exception("schtasks %s", args[:1])
        return False


def relaunch_elevated():
    """Called by a copy without admin rights. Starts the elevated copy and returns; the caller exits.
    The elevated copy handles single instance (it shows the running window if there is one)."""
    # loop guard: if the task itself started us without admin rights (standard account), its
    # next /run would do the same forever - fall back to the prompt within 15 s of the last try
    import store, time
    mark = store.path("task_launch.txt")
    try:
        recent = time.time() - os.path.getmtime(mark) < 15
    except OSError:
        recent = False
    if not recent and _task_exe(TASK) == os.path.normcase(sys.executable):
        try:
            open(mark, "w").close()
        except OSError:
            pass
        if _schtasks("/run", "/tn", TASK):
            return
    params = subprocess.list2cmdline(sys.argv[1:])
    ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)


def _task_exe(name):
    try:
        out = subprocess.run(["schtasks", "/query", "/tn", name, "/xml"], capture_output=True,
                             creationflags=NO_WINDOW, timeout=20)
        if out.returncode:
            return None
        xml = out.stdout.decode("utf-16", "ignore") if out.stdout[:2] in (b"\xff\xfe", b"\xfe\xff") else out.stdout.decode("utf-8", "ignore")
        i = xml.find("<Command>"); j = xml.find("</Command>")
        return os.path.normcase(xml[i + 9:j].strip().strip('"')) if 0 <= i < j else None
    except Exception:
        return None


def _user():
    return f'{os.environ.get("USERDOMAIN", "")}\\{os.environ.get("USERNAME", "")}'.lstrip("\\")


def _task_xml(args="", logon=False):
    user = escape(_user())
    trigger = (f"<Triggers><LogonTrigger><Enabled>true</Enabled><UserId>{user}</UserId>"
               f"<Delay>PT5S</Delay></LogonTrigger></Triggers>") if logon else "<Triggers/>"
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Starts Veil VPN with admin rights without a UAC prompt.</Description></RegistrationInfo>
  {trigger}
  <Principals><Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>HighestAvailable</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>Parallel</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>false</AllowHardTerminate>
    <StartWhenAvailable>false</StartWhenAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>4</Priority>
  </Settings>
  <Actions Context="Author"><Exec>
    <Command>"{escape(sys.executable)}"</Command>{f"<Arguments>{escape(args)}</Arguments>" if args else ""}
    <WorkingDirectory>{escape(os.path.dirname(sys.executable))}</WorkingDirectory>
  </Exec></Actions>
</Task>
"""


def _register(name, xml):
    fd, path = tempfile.mkstemp(suffix=".xml")
    try:
        with os.fdopen(fd, "w", encoding="utf-16") as f:
            f.write(xml)
        return _schtasks("/create", "/tn", name, "/xml", path, "/f")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def ensure_tasks(start_with_windows):
    """Elevated copy only: (re)register the launch task for this exe; sync the startup task."""
    if not (frozen() and is_admin()):
        return
    import store
    try:
        os.remove(store.path("task_launch.txt"))   # the task worked: clear the loop guard
    except OSError:
        pass
    if _task_exe(TASK) != os.path.normcase(sys.executable):
        log.info("launch task %s", "registered" if _register(TASK, _task_xml()) else "NOT registered")
    set_autostart(start_with_windows)


def set_autostart(on):
    if not frozen():
        return
    # the old Run-key entry never worked for an admin-only exe (Windows skips those at logon)
    subprocess.run(["reg", "delete", RUN_KEY, "/v", "Veil", "/f"], capture_output=True, creationflags=NO_WINDOW)
    if on:
        _register(STARTUP_TASK, _task_xml("--minimized", logon=True))
    else:
        _schtasks("/delete", "/tn", STARTUP_TASK, "/f")


def remove_tasks():
    _schtasks("/delete", "/tn", STARTUP_TASK, "/f")
    _schtasks("/delete", "/tn", TASK, "/f")
