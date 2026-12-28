"""One isolated RichEZFast operation, using the verified NAS installation."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import subprocess
import sys
import time
from decimal import Decimal

ROOT = Path(__file__).resolve().parent
LOCK_BAR = "4ea5c011b69062e12d9f"
LOCK_DIALOG = "da849cbfa1521f3e17bb"
CLEARING = "4f6ce5fff9aae908643f"


def ensure(value):
    if not value:
        raise ValueError("unverified")


def message(status):
    return {"source": "fuyi", "status": status}


def ensure_client(fy):
    try:
        fy.x("search", "--class", "^RichEZFast$")
        return False
    except Exception:
        # The installation already provides a user-only X server and client launcher.
        # Exclude the physical display viewer, which is only for interactive verification.
        script = ROOT/"open.sh"
        lines = script.read_text().splitlines()
        ensure(lines[-1] == "bash show.sh")
        runtime = "/run/user/" + str(os.getuid())
        env = dict(HOME=str(Path.home()), PATH="/usr/bin:/bin", LANG="C.UTF-8",
                   XDG_RUNTIME_DIR=runtime, DBUS_SESSION_BUS_ADDRESS="unix:path="+runtime+"/bus")
        subprocess.run(["/bin/bash", "-c", "\n".join(lines[:-1]), str(script)],
                       env=env, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=9, check=True)
        fy.x("search", "--class", "^RichEZFast$")
        return True


def check_dialog(fy):
    wid = fy.x("getwindowfocus")
    fy.client(wid)
    geo = fy.x("getwindowgeometry", wid)
    ensure("Position: 566,299 " in geo and "Geometry: 234x302" in geo)
    ensure(fy.match((586,311,786,367), (602,405,766,438), (595,521,770,558)) == LOCK_DIALOG)
    return wid


def unlock(fy, gate):
    """One attempt per lock event, only for the previously verified account."""
    if gate.exists() and gate.read_text() != "ready":
        return False
    windows = fy.x("search", "--onlyvisible", "--class", "^RichEZFast$").splitlines()
    if len(windows) == 1:
        wid = windows[0]
        fy.client(wid)
        geo = fy.x("getwindowgeometry", wid)
        ensure("Position: 0,0 " in geo and "Geometry: 1067x800" in geo)
        ensure(fy.match((354,740,697,758)) == LOCK_BAR)
        fy.x("mousemove", 668, 750, "click", 1)
        time.sleep(1)
    wid = check_dialog(fy)
    _, password = credentials(fy)
    ensure(check_dialog(fy) == wid)
    gate.write_text("pending")
    fy.x("mousemove", "--window", wid, 117, 175, "click", 1)
    enter(fy, wid, password, check_dialog)
    fy.x("key", "Return")
    time.sleep(3)
    return fy.match((354,740,697,758)) != LOCK_BAR


def credentials(fy):
    path = Path.home()/"my-info"/(Path.home().name+".txt")
    ensure(path.is_file() and not path.is_symlink() and path.stat().st_uid == os.getuid())
    found = [s.split() for s in path.read_text().splitlines()
             if s.strip().lower().startswith("guotaijunan")]
    ensure(len(found) == 1 and len(found[0]) == 4)
    label, account, _, password = found[0]
    ensure(label.lower().rstrip(":：") == "guotaijunan")
    ensure(account == fy.rows(ROOT/"verify.xlsx")[2][1] and re.fullmatch("[0-9]{6}", password))
    ensure(re.fullmatch("[0-9]{9}", account))
    return account, password


def enter(fy, wid, value, verify):
    ensure(verify(fy) == wid)
    subprocess.run([fy.libs/"usr/bin/xdotool", "type", "--delay", "110", "--file", "-"],
                   input=value.encode(), check=True, env=fy.env, timeout=4,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ensure(verify(fy) == wid)


def login_box(fy):
    wid = fy.x("getwindowfocus")
    fy.client(wid)
    geo = fy.x("getwindowgeometry", wid)
    ensure("Position: 307,184 " in geo and "Geometry: 729x448" in geo)
    ensure(fy.match((612,220,938,271),(688,553,914,590)) == "0d9d5672bc1b18a6e12a")
    ensure(fy.match((610,594,667,612)) == "01d8c2b00108cd407987")
    return wid


def login(fy, gate, started):
    """Only after a confirmed switch from the market tab, or a fresh launch."""
    if gate.exists() and gate.read_text() != "ready":
        return
    if fy.match((5,6,224,37),(238,9,357,31)) == "52cbe202730526ee9288":
        win = fy.x("search","--onlyvisible","--class","^RichEZFast$")
        fy.client(win)
        geo = fy.x("getwindowgeometry",win)
        ensure("Position: 0,0 " in geo and "Geometry: 1067x800" in geo)
        fy.x("mousemove",330,20,"click",1,"mousemove",1100,85)
        time.sleep(2)
        if fy.x("search","--onlyvisible","--class","^RichEZFast$") == win:
            return
    elif not started:
        return
    wid = login_box(fy)
    ensure(fy.match((638,343,890,368)) == "c2505768f64452e9fe8b")
    if fy.match((612,519,634,534)) == "da8bd87b411e3e939939":
        fy.x("mousemove",619,526,"click",1,"mousemove",1100,85)
        time.sleep(.4)
    ensure(fy.match((612,519,634,534)) == "0b2857826ab4d6844b21")
    account,password = credentials(fy)
    gate.write_text("pending")
    fy.x("mousemove",729,355,"click",1)
    enter(fy, wid, account, login_box)
    fy.x("mousemove",729,402,"click",1)
    time.sleep(.5)
    ensure(fy.match((623,395,676,410)) == "8262bda9c4b8a7311c2e")
    enter(fy, wid, password, login_box)
    ensure(fy.match((612,519,634,534)) == "0b2857826ab4d6844b21")
    fy.x("mousemove",770,571,"click",1,"mousemove",1100,85)
    time.sleep(3)


def settlement(fy, gate):
    if gate.exists() and gate.read_text() == "pending" and fy.match(
            (213,425,284,443),(918,427,986,444),(450,520,900,532)) == "fb2669259e1ab8d31654":
        fy.client(fy.x("search","--onlyvisible","--class","^RichEZFast$"))
        gate.write_text("ready")
    return message("settlement")


def independent_fields(sheet, rows):
    # Keep the two observations in memory until the position lists agree.
    cash, assets, market = map(Decimal, (sheet[5][1], sheet[5][4], sheet[5][5]))
    funds = cash if (all(x.is_finite() and x >= 0 for x in (cash,assets,market))
                     and cash + market == assets) else None
    return funds, {r[0].strip(): Decimal(r[5]) for r in rows}


def confirm_fields(result, observations):
    if len(observations) != 2:
        return
    (cash, costs), (again, latest) = observations
    if cash is not None and cash == again:
        result["confirmed_cash"] = str(cash)
    for row in result["positions"]:
        code = row["code"]
        cost = latest[code]
        if cost.is_finite() and costs[code] == cost:
            row["confirmed_cost"] = str(cost)


def run(fy, opts):
    if fy.match((205,741,485,765)) == CLEARING:
        return settlement(fy, ROOT/"unlock.state")
    gate = ROOT/"unlock.state"
    if fy.match((354,740,697,758)) == LOCK_BAR:
        if opts.get("unlock") is not True:
            return message("auth")
        try:
            if not unlock(fy, gate):
                return message("auth")
        except Exception:
            return message("auth")
    if fy.match((205,741,485,765)) == CLEARING:
        return settlement(fy, ROOT/"unlock.state")
    try:
        fy.page()
    except Exception:
        return message("auth")
    if len(list(fy.rt.glob("*.xlsx"))) >= 2000:
        return message("capacity")
    # fy.query chooses the export path and calls parse only after verifying the screen again.
    original = fy.parse
    observations = []

    def parse(path, start):
        result = original(path, start)
        ensure(fy.match((205,741,485,765)) != CLEARING)
        sheet = fy.rows(path)
        rows = fy.position_rows(sheet)
        ensure(len(rows) == len(result["positions"]))
        for r, raw in zip(result["positions"], rows):
            ensure(raw[0].strip() == r["code"])
            suffix = {"沪A": ".SH", "深A": ".SZ"}.get(raw[18].strip())
            if suffix and re.fullmatch("6[0-9]{5}" if suffix==".SH" else "[03][0-9]{5}", r["code"]):
                r["symbol"] = r["code"]+suffix
        if result.get("quantity_only"):
            observations.append(independent_fields(sheet, rows))
        if (opts.get("cleanup") is True and path.parent == fy.rt and not path.is_symlink()
                and re.fullmatch(r"[a-f0-9]{20}\.xlsx", path.name) and path.stat().st_uid == os.getuid()):
            path.unlink()
        return result

    fy.parse = parse
    try:
        result = fy.query()
        if result.get("quantity_only"):
            first = result
            result = fy.query()
            if "positions" not in result:
                return result
            def quantities(data):
                return sorted((r["code"], r.get("symbol"), r["name"], r["shares"], r["available"])
                              for r in data["positions"])
            ensure(first["asof"] < result["asof"] and quantities(first) == quantities(result))
            if result.get("quantity_only"):
                result["confirmed_from"] = first["asof"]
                confirm_fields(result, observations)
        if "positions" in result:
            result["positions"] = [r for r in result["positions"] if r["shares"] > 0]
            if gate.exists():
                gate.write_text("ready")
        return result
    finally:
        fy.parse = original


def main():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    ensure(ROOT.stat().st_uid == os.getuid() and not ROOT.stat().st_mode & 0o077)
    ensure(hashlib.sha256((ROOT/"fy.py").read_bytes()).hexdigest() ==
           "59379eb99c4a01d4c99371e9cf7284655ba1ab4161d3b4feeef1f8c11897daac")
    sys.path.insert(0, str(ROOT))
    import fy
    with (ROOT/"sync.lock").open("a") as exclusive:
        fcntl.flock(exclusive, fcntl.LOCK_EX | fcntl.LOCK_NB)
        opts = json.loads((ROOT/"options.json").read_text())
        try:
            started = ensure_client(fy)
        except Exception:
            return message("offline")
        if opts.get("unlock") is True:
            try:
                login(fy, ROOT/"unlock.state", started)
            except Exception:
                return message("auth")
        return run(fy, opts)


if __name__ == "__main__":
    try:
        result = main()
    except Exception:
        result = message("invalid")
    print(json.dumps(result, allow_nan=False))
