"""Exercise the actual QML components without touching the live user state or network."""

from pathlib import Path
import os
import re
import threading
from unittest.mock import patch
import quick_app as a

if os.name == "nt":
    import PySide6

    qt_libs = os.add_dll_directory(str(Path(PySide6.__file__).parent))
    testdir = Path(os.environ.get("DARE_QT_TEST_DIR", Path(__file__).resolve().parent))
    dll_dir = os.add_dll_directory(str(testdir))
    PySide6.__path__.append(str(testdir))
from PySide6.QtCore import QPoint, QPointF, Qt, QUrl
from PySide6.QtQuick import QQuickItem
from PySide6.QtGui import QFontDatabase, QRawFont
from PySide6.QtTest import QTest
from PySide6.QtQml import QQmlExpression

out = Path(os.environ["DARE_SNAPSHOT"])
assert a.STATE.is_relative_to(out)
a.STATE.mkdir(mode=0o700, parents=True)
a.save(a.STATE / "settings.json", dict(a.load(), zones=False))
app = a.QGuiApplication([])
for f in ("Roboto.ttf", "Symbols.ttf"):
    assert QFontDatabase.addApplicationFont(str(a.ROOT / "quick/fonts" / f)) >= 0
symbols = QRawFont(str(a.ROOT / "quick/fonts/Symbols.ttf"), 24)
qml = (a.ROOT / "quick/Main.qml").read_text(encoding="utf8")
for code in set(re.findall(r"\\u([eEfF][0-9a-fA-F]{3})", qml)):
    assert symbols.supportsCharacter(int(code, 16)), f"Missing Material symbol U+{code}"
b = a.Backend()
assert not b.timer.isActive()
engine = a.QQmlApplicationEngine()
engine.rootContext().setContextProperty("backend", b)
engine.load(QUrl.fromLocalFile(str(a.ROOT / "quick/Main.qml")))
(w,) = engine.rootObjects()


def evaluate(code):
    e = QQmlExpression(engine.contextForObject(w), w, code)
    result = e.evaluate()
    if e.hasError():
        raise ValueError(e.error().toString())
    return result[0]


w.resize(792, 620)
w.show()
QTest.qWait(150)
for i in range(6):
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, QPoint(44, 115 + 64 * i))
    QTest.qWait(120)
    assert w.property("page") == i, i
    assert w.grabWindow().save(str(out / f"nav-{i}.png"))
print("Logical size", w.width(), w.height(), "pixel ratio", w.devicePixelRatio())
print("Navigation rail: six real clicks OK")
evaluate("scroll.contentItem.contentY=Math.max(0,scroll.contentItem.contentHeight-scroll.height)")
QTest.qWait(180)
assert w.grabWindow().save(str(out / "settings-bottom.png"))


def visual_item(name, root=None):
    root = root or w.contentItem()
    for child in root.childItems():
        if child.objectName() == name:
            return child
        match = visual_item(name, child)
        if match is not None:
            return match


def click_item(name):
    item = visual_item(name)
    assert item and item.isVisible(), name
    center = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
    assert 0 < center.y() < w.height(), (name, center.y(), w.height())
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, center)
    QTest.qWait(250)


def button_radius(name):
    return next(child.property("radius") for child in visual_item(name).childItems()
                if child.metaObject().indexOfProperty("radius") >= 0)


original = a.load()
assert not b.previewRestore()
a.save(a.STATE / "working.json", dict(original, login=True, history=True))
a.save(a.STATE / "previous.json", dict(original, port=24990, login=True, history=True, tun=True))
click_item("restoreTile")
assert evaluate("restoreDialog.opened") and "24990" in evaluate("restoreDialog.summary")
assert w.grabWindow().save(str(out / "restore-dialog.png"))
QTest.keyClick(w, Qt.Key_Escape)
QTest.qWait(250)
assert not evaluate("restoreDialog.opened") and not b.restoreWorking() and a.load() == original
assert b.previewRestore()
a.save(a.STATE / "settings.json", dict(original, port=24991))
assert not b.restoreWorking() and a.load()["port"] == 24991
a.save(a.STATE / "settings.json", original)
click_item("restoreTile")
click_item("restoreConfirm")
assert a.load() == dict(original, port=24990)
a.save(a.STATE / "settings.json", original)
for name in ("working.json", "previous.json"):
    (a.STATE / name).unlink()
b.refresh()
print("Restore: previous settings, cancellation, stale rejection, login, history and TUN preserved")
if os.name == "nt":
    # No installed client or real shortcuts in this UI fixture.
    with patch.object(b.discord, "detect", return_value=("Drover 0.8", {})), \
            patch.object(b.discord, "apply", side_effect=lambda port: a.save(b.discord.file, {})) as attach, \
            patch.object(b.discord, "remove", side_effect=lambda: b.discord.file.unlink()):
        b.syncDiscord()
        evaluate("snack.close()")
        QTest.qWait(200)
        button = visual_item("discordBinding")
        button.forceActiveFocus()
        QTest.qWait(240)
        assert button.isEnabled() and "0.8" in b.visible["discord"]["detail"]
        click_item("discordBinding")
        attach.assert_called_with(a.load()["port"])
        assert b.visible["discord"]["bound"] and b.discordTimer.isActive()
        evaluate("snack.close()")
        QTest.qWait(220)
        assert w.grabWindow().save(str(out / "discord.png"))
        click_item("discordBinding")
        assert not b.visible["discord"]["bound"] and not b.discordTimer.isActive()
        evaluate("snack.close()")
    b.syncDiscord()
    print("D05 settings button, Drover, binding and detachment OK")
evaluate("scroll.contentItem.contentY=0")
evaluate("app.page=0")
status = dict(phase="online", routes={"Web": "Primary"},
              tests={"Proxy": dict(ok=True, ms=137), "Primary.tcp": dict(ok=True, ms=130),
                     "Tor.tcp": dict(ok=True, ms=450)})
progress = dict(stage="bootstrap", percent=61)
samples = {"status.json": status, "tor/progress.json": progress}
b.runner = threading.current_thread()
try:
    with patch.object(a.worker, "snapshot", side_effect=lambda path: samples.get(path, {})), \
            patch.dict(b.visible, profiles=[True, False], warp=True):
        b.poll()
        QTest.qWait(180)
        assert w.grabWindow().save(str(out / "tor-loading.png"))
        assert b.network["phase"] == "online" and not b.network["torMs"]
        assert b.network["heading"] == "Прокси работает" and b.network["warpMs"] == "130 мс"
        assert "Основной WARP" in b.network["detail"] and "61%" in b.network["detail"]
        progress.update(stage="verify", percent=100)
        status["tests"]["Tor.tcp"] = dict(ok=False)
        b.poll()
        assert "Проверяем выход через Tor" in b.network["detail"]
        status["tests"]["Tor.tcp"] = dict(ok=True, ms=1074)
        b.poll()
        assert b.network["heading"] == "Подключено" and b.network["torMs"] == "1074 мс"
finally:
    b.runner = None
    b.poll()
evaluate("app.page=5")
for d in (
    "addBridges",
    "checkOff",
    "registration",
    "exportPrompt",
    "fallbackDialog",
    "closeDialog",
    "logDialog",
    "modes",
    "countryDialog",
    "portsDialog",
    "editBridges",
    "importRules",
    "clearRules",
    "editRoute",
    "removeProfile",
    "resetDialog",
):
    evaluate(d + ".open()")
    QTest.qWait(180)
    print(d, evaluate(d + ".width"), evaluate(d + ".height"), flush=True)
    assert w.grabWindow().save(str(out / (d + ".png")))
    if not w.isActive():
        w.requestActivate()
        assert QTest.qWaitForWindowActive(w, 3000), (d, "window inactive")
    assert evaluate(d + ".opened"), (d, "not fully open")
    assert w.activeFocusItem() and w.activeFocusItem().activeFocusOnTab(), (d, "no initial control")
    if d in ("editBridges", "importRules"):
        editor = "bridgeInput" if d == "editBridges" else "listInput"
        before = evaluate(editor + ".value")
        evaluate(editor + '.value=""')
        QTest.qWait(80)
        assert not evaluate(editor + ".ScrollBar.vertical.visible"), d
        evaluate(editor + '.value="line\\n".repeat(80)')
        QTest.qWait(80)
        assert evaluate(editor + ".ScrollBar.vertical.visible"), d
        assert evaluate(editor + ".ScrollBar.vertical.rightPadding") >= 6
        evaluate(editor + '.value="line"')
        QTest.qWait(80)
        assert not evaluate(editor + ".ScrollBar.vertical.visible"), d
        evaluate(editor + ".value=" + repr(before))
        for _ in range(10):
            if evaluate(editor + ".activeFocus"):
                break
            QTest.keyClick(w, Qt.Key_Tab)
        assert evaluate(editor + ".activeFocus"), d
        QTest.keyClick(w, Qt.Key_Tab)
        assert not evaluate(editor + ".activeFocus") and evaluate(editor + ".value") == before
        QTest.keyClick(w, Qt.Key_Backtab, Qt.ShiftModifier)
        assert evaluate(editor + ".activeFocus") and evaluate(editor + ".value") == before
    QTest.keyClick(w, Qt.Key_Escape)
    for _ in range(20):
        QTest.qWait(40)
        if not evaluate(d + ".visible"):
            break
    assert not evaluate(d + ".visible"), (d, "Escape did not close dialog")
evaluate("countryDialog.open();picker.target=exclude;picker.open()")
QTest.qWait(120)
for _ in range(12):
    QTest.keyClick(w, Qt.Key_Down)
QTest.qWait(100)
assert evaluate("countryRows.currentIndex===11 && countryRows.contentY>0 && countryRows.currentItem.activeFocus")
selected_code = evaluate("countryRows.currentItem.modelData.code")
QTest.keyClick(w, Qt.Key_Space)
QTest.qWait(80)
assert evaluate("picker.draft") == selected_code
assert evaluate("countryRows.currentIndex===11 && countryRows.currentItem.activeFocus")
QTest.keyClick(w, Qt.Key_Up)
assert evaluate("countryRows.currentIndex===10")
QTest.keyClick(w, Qt.Key_Tab)
assert not evaluate("countryRows.activeFocus")
evaluate('picker.draft="";query.forceActiveFocus()')
evaluate('query.text="германия"')
QTest.qWait(90)
assert evaluate("countryRows.count") == 1
QTest.keyClick(w, Qt.Key_Return)
assert evaluate("picker.draft") == "de"
assert w.grabWindow().save(str(out / "picker.png"))
evaluate("picker.close();countryDialog.close()")
assert b.countryList("NL", "nl")[0]["chosen"]
assert b.toggleCountry("ExitNodes {de},{fr}", "de") == "fr"
assert b.geography("nl de", "", "ru", False)
assert not b.geography("ru", "", "ru", False)
b.resetTor()
assert a.load()["exit_nodes"] == a.countries.DEFAULT_EXITS
b.undo()
assert a.load()["exit_nodes"] == ["nl", "de"]
evaluate('app.inspectHost("example.org")')
assert evaluate("active.item.search") == "example.org"
b.fallback(0)
assert "TCP → Tor" in b.explain("example.org", 0)
b.undo()
assert a.load()["fallback"] == "AUTO"
b.rule("example.org", 0)
assert "TCP → Tor" in b.explain("sub.example.org", 0)
b.rule("example.org", -1)
for invalid in ("", "|", "builtin", "@temp", "a\nb"):
    assert not b.preview("*пример.рф", 1, invalid, 3)["ok"]
sample = out / "Мои сайты.list"
sample.write_text("*пример.рф", encoding="utf-8-sig")
evaluate("importRules.open()")
QTest.qWait(150)
evaluate('textFile.forBridges=false; textFile.loadText("' + sample.as_uri() + '")')
assert evaluate("sourceName.text") == sample.name
evaluate("listRoute.currentIndex=1; previewList.clicked()")
assert evaluate("addList.enabled")
evaluate("otherRoute.currentIndex=0")
assert not evaluate("addList.enabled")
evaluate("otherRoute.currentIndex=3; previewList.clicked()")
QTest.qWait(150)
assert w.grabWindow().save(str(out / "import-preview.png"))
assert not b.accept("*other.org", 1, sample.name, 3)
assert not b.accept("*пример.рф", 1, "Другой", 3)
assert not b.accept("*пример.рф", 1, sample.name, 0)
evaluate("addList.clicked()")
assert sample.name in a.load()["imports"]
report = b.preview("*пример.рф\n!ignored\n[Regexp]\n^foo$", 1, sample.name, 3)
assert report["ok"] and all(s in report["text"] for s in ("повторов 1", "Исключений 1", "пропущено 1"))
assert "замен 1" in b.preview("*пример.рф", 0, sample.name, 3)["text"]
assert "TCP → WARP" in b.explain("пример.рф", 0)
page = b.rulePage("пример", 1, 0, b.revision)
assert page["count"] == 1
entry = page["rows"][0]
assert entry["path"] == "WARP"
evaluate('editRoute.selectRule(backend.rulePage("пример",1,0,app.cfg.revision).rows[0])')
QTest.qWait(180)
assert evaluate("editHost.text") == entry["key"]
evaluate('editRoute.submit("toggle")')
assert not b.rulePage("", 1, 0, b.revision)["rows"][0]["active"]
assert not b.preview("*пример.рф", 0, sample.name, 3)["ok"]
assert not b.accept("*пример.рф", 0, sample.name, 3)
assert b.editRule(entry["group"], entry["key"], "=example.org", 0, "save", b.revision)
assert "TCP → Tor" in b.explain("example.org", 0)
assert "TCP → Tor" not in b.explain("sub.example.org", 0)
assert b.preview("*пример.рф\n*new.example", 1, sample.name, 0)["ok"]
assert b.accept("*пример.рф\n*new.example", 1, sample.name, 0)
assert a.load()["fallback"] == "Tor" and a.load()["rules"]["=example.org"] == "Tor"
assert not b.rulePage("пример", 1, 0, b.revision)["rows"][0]["active"]
b.undo()
assert a.load()["fallback"] == "AUTO"
print("R02 named UTF-8 file, preview, stale inputs, protected reimport and fallback undo OK")
assert b.resetRoutes(True, True)
assert not a.load()["imports"] and not a.load()["rules"]
b.undo()
assert a.load()["rules"] == {"=example.org": "Tor"} and a.load()["imports"]
QTest.qWait(200)
assert b.editRule("builtin", "=gemini.google.com", "", 1, "save", b.revision)
assert "TCP → WARP" in b.explain("gemini.google.com", 0)
assert b.editRule("builtin", "=gemini.google.com", "", 0, "delete", b.revision)
assert "TCP → Tor" in b.explain("gemini.google.com", 0)
print("IDNA search, edit, disable, exact matches, builtin override, reset and undo OK")
print("Countries, conflict rejection, reset/undo, rules, Switchy, stale import rejection OK")
assert b.saveBridges("obfs4 192.0.2.1:443 " + "A" * 40 + " cert=placeholder iat-mode=0")
assert not b.saveBridges("Bridge 192.0.2.1:443\nLog debug stdout")
assert not b.timer.isActive()
assert b.removedBridges("") == 1
assert b.removedBridges(b.bridgeText()) == 0
file = out / "bridge-sample.txt"
for prefix in ("manual\n", "\ufeffmanual\r\n", "automatic\r\n"):
    file.write_bytes((prefix + b.bridgeText()).encode())
    assert b.importText(QUrl.fromLocalFile(str(file)), True) == b.bridgeText()
evaluate("app.navigate(0)")
QTest.qWait(180)
assert button_radius("connect") == 20
idle_network = b.current
b.current = dict(idle_network, running=True)
b.networkChanged.emit()
QTest.qWait(180)
assert button_radius("connect") == 12
b.current = idle_network
b.networkChanged.emit()
click_item("portsShortcut")
assert button_radius("connect") == 20 and button_radius("portsShortcut") == 12
assert evaluate("general.selected && !torPort.selected && !warpPort.selected")
assert not visual_item("portToggle0").isEnabled() and visual_item("portField0").isEnabled()
assert not visual_item("savePorts").isEnabled()
saved_ports = a.load()
assert not any(b.portErrors("1024", "65535", "65534", True, True))
assert not any(b.portErrors("65525", "", "", False, False))
for value in ("", "abc", "1023", "65526", "999999"):
    assert b.portErrors(value, "", "", False, False)[0]
assert a.port_errors([24180, 9050, 2080], [True, True, True], 24181)[0]
assert a.port_errors([24180, 9050, 2080], [True, True, True], 9050)[1]
evaluate('general.text="65526"')
assert evaluate("!!general.problem && !portsDialog.valid")
evaluate('general.text="25000"')
click_item("portToggle1")
assert evaluate("torPort.selected && !warpPort.selected")
evaluate('torPort.text="25004"')
assert evaluate("!!torPort.problem && !portsDialog.valid")
QTest.qWait(80)
assert w.grabWindow().save(str(out / "port-error.png"))
evaluate('torPort.text="25006"')
click_item("portToggle2")
evaluate('warpPort.text="25006"')
assert evaluate("!!warpPort.problem && !portsDialog.valid")
QTest.keyClick(w, Qt.Key_Escape)
assert a.load() == saved_ports
QTest.qWait(180)
assert button_radius("portsShortcut") == 20
click_item("portsShortcut")
click_item("portToggle1")
for key in (Qt.Key_9, Qt.Key_0, Qt.Key_5, Qt.Key_0):
    QTest.keyClick(w, key)
assert evaluate('torPort.text==="9050" && portsDialog.valid')
assert w.grabWindow().save(str(out / "tor-port.png"))
QTest.keyClick(w, Qt.Key_Return)
assert a.load()["tor_port"] == 9050 and a.load()["tor_listener"] and not a.load()["warp_listener"]
b.undo()
assert a.load()["tor_port"] != 9050 and not a.load()["tor_listener"]
evaluate("snack.close();app.navigate(5)")
QTest.qWait(150)
with patch.object(a.QGuiApplication, "clipboard") as clipboard:
    for protocol in ("HTTP", "SOCKS5"):
        click_item("copy"+protocol+"0")
        clipboard.return_value.setText.assert_called_with(protocol.lower()+"://127.0.0.1:"+str(a.load()["port"]))
        evaluate("snack.close()")
print("S01 limits, conflicts, Escape, Enter and copy HTTP/SOCKS5 without touching clipboard OK")
b.mode(1)
saved = b.bridgeText()
assert b.stopsTor("")
evaluate("app.page=1")
for action in ("Отмена", "Удалить и выключить Tor"):
    evaluate('bridgeInput.value=""; removeBridges.amount=backend.removedBridges(""); removeBridges.open()')
    QTest.qWait(180)
    assert evaluate("removeBridges.opened && removeBridges.stopTor && removeBridges.amount===1")
    assert w.grabWindow().save(str(out / "removeBridges.png"))
    position = evaluate("""
        (function findButton(item) {
            if (item.text === '%s' && item.clicked)
                return item.mapToItem(app.contentItem, item.width / 2, item.height / 2)
            for (let child of item.children) {
                let hit = findButton(child)
                if (hit) return hit
            }
        })(removeBridges.contentItem)
    """ % action)
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, position.toPoint())
    QTest.qWait(180)
    assert not evaluate("removeBridges.visible")
    if action == "Отмена":
        assert b.bridgeText() == saved and a.load()["tor"]
assert not a.load()["tor"] and a.load()["mode"]=="manual" and not a.load()["bridges"]
assert not a.bridge_changes(a.load(), [saved], automatic=True)["bridges"]
b.undo()
assert b.bridgeText() == saved and a.load()["tor"]
assert len(b.network["timeline"])==6 and all(len(t["cells"])==96 for t in b.network["timeline"])
print("Bridge parsing, removal, tombstone, undo, timeline, Tor port 9050 and idle timer OK")
import time
from io import BytesIO

events = [[int(time.time()), "group", i] for i in range(300)]
a.save(a.STATE / "tor-events.json", events)
a.torlog.consume(BytesIO(b"192.0.2.1 dummy-key\nDARE failed 10 dummy-key\nDARE verify 0\n"))
evaluate("logDialog.open()")
QTest.qWait(250)
before = evaluate("logArea.text")
assert before == b.journal() and len(before.splitlines()) == 300
assert "192.0.2.1" not in before and "dummy-key" not in before
assert before.endswith("проверка выхода")
evaluate("follow.checked=false")
a.torlog.event("exit")
QTest.qWait(1200)
assert evaluate("logArea.text") == before
evaluate("follow.checked=true")
QTest.qWait(1250)
assert evaluate("logArea.text") == b.journal() and b.journal().endswith("IsTor")
evaluate("follow.checked=false; logDialog.close()")
QTest.qWait(150)
a.torlog.event("closed")
evaluate("logDialog.open()")
QTest.qWait(220)
assert evaluate("follow.checked") and evaluate("logArea.text") == b.journal()
assert b.journal().endswith("Сеанс Tor завершён")
print("Tor journal: 300 rows, untrusted lines discarded, pause, resume, reopen OK")
evaluate("logDialog.close()")
for count in (0, 1, 54, 61, 747, 30000):
    rules = {f"r{i}.example.org": "Tor" for i in range(count)}
    assert b.update(imports={"example": rules})
    last = b.rulePage("", 1, max(0, count - 1) // 25, b.revision)
    assert last["count"] == count and len(last["rows"]) <= 25
    if count:
        assert last["rows"][-1]["key"] == f"r{count - 1}.example.org"
assert b.rulePage("r29999.", 1, 0, b.revision)["count"] == 1
print("Rule lists 0/1/54/61/747/30000, bounded last page and search OK")
if os.name == "nt":
    from PySide6.QtCore import QMetaObject

    fixtures = [f"192.0.2.{n}:443 {n:040x}" for n in range(1, 26)]
    assert b.update(imports={}, bridges=fixtures, automatic=[], disabled=[fixtures[-1]],
                    background=False, pool_size=2, bridge_transport="obfs4", port=24960)
    saved = a.load()
    b.resetTor()
    assert a.load() == dict(saved, **a.countries.FACTORY, bridge_transport="auto")
    b.undo()
    assert a.load() == saved
    print("T07 reset and undo preserve all unrelated fields including 25 bridges")
    entered = threading.Event()
    calls = []

    def inspect(line, cancel, timeout):
        calls.append(line)
        entered.set()
        assert cancel.wait(8)
        return dict(at=0, ok=False)

    def batch_button():
        return visual_item("checkBridges")

    with patch.object(a.worker, "inspect_bridge", inspect):
        evaluate("app.navigate(1)")
        QTest.qWait(350)
        assert QMetaObject.invokeMethod(batch_button(), "click")
        assert entered.wait(2)
        b.poll()
        assert evaluate("app.net.batch").endswith("1 из 24")
        evaluate("app.navigate(4)")
        QTest.qWait(200)
        actions = []
        b.windowAction.connect(actions.append)
        w.close()
        assert actions == ["tray"]
        QTest.qWait(300)
        assert w.isVisible() and not evaluate("closeDialog.visible")
        evaluate("app.navigate(1)")
        QTest.qWait(300)
        assert QMetaObject.invokeMethod(batch_button(), "click")
        for _ in range(40):
            if not b.batch:
                break
            QTest.qWait(50)
        assert not b.batch and calls == [fixtures[0]]
        assert not (a.STATE / "testing.json").exists()
        print("T03 QML batch, page switch, tray request, return and cancel OK")
if os.name == "nt":
    from win_platform import wireguard_keypair
    private, public = wireguard_keypair()
    fixture = (f"[Interface]\nPrivateKey = {private.decode()}\nAddress = 192.0.2.2/32\n"
               f"Jc = 4\nJmin = 40\nJmax = 70\n[Peer]\nPublicKey = {public}\n"
               "Endpoint = 192.0.2.1:1234\nAllowedIPs = 0.0.0.0/0\n")
    saved = a.load()
    a.save(a.STATE / "settings.json", dict(saved, profiles={"Primary":fixture}, warp=False))
    b.refresh()
    assert b.network["warp"] == "Выключен"
    evaluate("snack.close();app.navigate(2)")
    QTest.qWait(200)
    assert w.grabWindow().save(str(out / "warp-pencil.png"))
    click_item("editWarp0")
    assert evaluate("warpEditor.opened") and evaluate("warpFields.count") == 6
    assert private.decode() not in str(b.profileFields(0))
    assert w.grabWindow().save(str(out / "warp-editor.png"))
    evaluate('warpFields.itemAt(1).value="50";warpEditor.submit()')
    assert evaluate("warpEditor.opened") and a.load()["profiles"]["Primary"] == fixture
    QTest.keyClick(w, Qt.Key_Escape)
    QTest.qWait(200)
    assert b.profile_edit is None
    click_item("editWarp0")
    with patch.object(a.actions, "inspect_warp", return_value={"tcp":{"ok":True},"udp":{"ok":True}}):
        evaluate('warpFields.itemAt(1).value="1300";warpEditor.submit()')
        for _ in range(60):
            QTest.qWait(50)
            if not b.profileBusy:
                break
        updated = a.load()
        node = a.wg(updated["profiles"]["Primary"], "Primary")
        assert node["mtu"] == 1300 and node["private-key"] == private.decode()
        assert not updated["warp"] and not b.profileBusy
    assert not evaluate("warpEditor.visible")
    evaluate("snack.close()")
    click_item("editWarp0")
    evaluate('warpFields.itemAt(0).value="[2001:db8::1]:1701"')
    click_item("warpMode")
    assert evaluate("warpEditor.textMode")
    raw_editor = visual_item("warpConfig")
    masked = raw_editor.property("text")
    assert raw_editor.hasActiveFocus()
    QTest.keyClick(w, Qt.Key_Tab)
    assert not raw_editor.hasActiveFocus() and raw_editor.property("text") == masked
    assert private.decode() not in masked and "PrivateKey = <скрыт>" in masked
    assert "[2001:db8::1]:1701" in masked
    raw_editor.setProperty("text", masked + "\n# <скрыт>\n")
    click_item("saveWarp")
    assert evaluate("!!warpEditor.error") and not b.profileBusy
    raw_editor.setProperty("text", "[Interface]\n[Peer]\n[Peer]")
    click_item("saveWarp")
    assert evaluate("!!warpEditor.error") and not b.profileBusy
    edited = masked.replace("Jc = 4", "Jc = 5\nS1 = 2\nDNS = 1.1.1.1").replace(
        "192.0.2.2/32", "192.0.2.3/32") + "\nReserved = 1,2,3\n# test comment\n"
    raw_editor.setProperty("text", edited)
    click_item("warpMode")
    assert evaluate("!warpEditor.textMode && warpFields.count===7")
    assert visual_item("warpFieldEndpoint").property("text") == "[2001:db8::1]:1701"
    click_item("warpMode")
    assert raw_editor.property("text") == edited
    # No test key material in the evidence screenshots.
    raw_editor.setProperty("text", edited.replace(public, "<публичный ключ>"))
    QTest.qWait(100)
    assert w.grabWindow().save(str(out / "warp-conf.png"))
    raw_editor.setProperty("text", edited)
    with patch.object(a.actions, "inspect_warp", return_value={"tcp":{"ok":False},"udp":{"ok":False}}):
        click_item("saveWarp")
        for _ in range(50):
            if not b.profileBusy:
                break
            QTest.qWait(50)
        assert not b.profileBusy and evaluate("warpEditor.opened && !!warpEditor.error")
        assert raw_editor.property("text") == edited and a.load() == updated
    with patch.object(a.actions, "inspect_warp", return_value={"tcp":{"ok":True},"udp":{"ok":True}}):
        click_item("saveWarp")
        for _ in range(50):
            if not b.profileBusy:
                break
            QTest.qWait(50)
        assert not b.profileBusy and not evaluate("warpEditor.visible")
        assert raw_editor.property("text") == ""
        assert a.load()["profiles"]["Primary"] == edited.replace("<скрыт>", private.decode())
        new_key, _ = wireguard_keypair()
        click_item("editWarp0")
        click_item("warpMode")
        raw_editor.setProperty("text", edited.replace("<скрыт>", new_key.decode()))
        click_item("saveWarp")
        for _ in range(50):
            if not b.profileBusy:
                break
            QTest.qWait(50)
        assert a.wg(a.load()["profiles"]["Primary"], "Primary")["private-key"] == new_key.decode()
    print("W01 .conf IPv6 endpoint, raw/form draft, hidden key, validation, failed test recovery, save and key replacement OK")
    a.save(a.STATE / "settings.json", saved)
    b.refresh()
    print("W01 pencil click, invalid MTU, escape, simulated HTTPS/UDP edit and preserved key OK")
    evaluate("snack.close();app.navigate(4)")
    QTest.qWait(220)
    evaluate("scroll.contentItem.contentY=Math.max(0,scroll.contentItem.contentHeight-scroll.height)")
    QTest.qWait(150)
    click_item("recentAction")
    assert w.grabWindow().save(str(out / "history-settings.png"))
    assert w.property("page") == 5 and visual_item("historyToggle").hasActiveFocus()
    click_item("historyToggle")
    assert a.load()["history"]
    evaluate("snack.close();app.navigate(4)")
    QTest.qWait(200)
    rows = [dict(host="sample.example", detail="12:00:00 · TCP · Открыто", path="Tor")]
    b.current = dict(b.current, recent=rows)
    b.networkChanged.emit()
    QTest.qWait(160)
    evaluate("scroll.contentItem.contentY=Math.max(0,scroll.contentItem.contentHeight-scroll.height)")
    QTest.qWait(180)
    assert w.grabWindow().save(str(out / "recent.png"))
    click_item("recent0")
    assert w.property("page") == 3 and evaluate("active.item.search") == "sample.example"
    print("D03 disabled history, settings focus, enable, recent row to domain inspector OK")
    from types import SimpleNamespace
    payloads = [b"claude.ai\nchatgpt.com", b"gemini.google.com\nchatgpt.com"]
    with patch.object(a.worker, "curl", side_effect=[SimpleNamespace(returncode=0, stdout=x) for x in payloads]):
        value = a.download_geoblock(23456)
    assert len(value.splitlines()) == 3
    evaluate('importRules.open();listInput.value="";importRules.loading=true')
    QTest.qWait(160)
    b.geoReady.emit(value)
    QTest.qWait(150)
    assert evaluate("addList.enabled && listRoute.currentIndex===0")
    assert w.grabWindow().save(str(out / "geoblock.png"))
    evaluate("addList.clicked()")
    assert a.routing.explain_route(a.load(),"www.claude.ai")["tcp"] == "Onion"
    assert a.routing.explain_route(a.load(),"badclaude.ai")["tcp"] != "Onion"
    assert a.routing.explain_route(a.load(),"www.claude.ai")["udp"] == "REJECT"
    a.save(a.STATE / "settings.json", saved)
    print("R02 GeoBlock and Google AI preview, deduplication and Tor-only import OK")
# D01. The real task controller and QML, with a local substitute for the network subprocess.
if os.name == "nt":
    from contextlib import contextmanager
    from types import SimpleNamespace

    complete = threading.Event()
    status.update(port=a.load()["port"], checked=1700000000)
    result = dict(n=1, total=2, lines=["Discord Gateway · HTTPS · 87 мс"], outcomes=["ok"])
    outcome = 0

    @contextmanager
    def local_check(command):
        assert command[-1] == "Discord"
        yield SimpleNamespace(poll=lambda: outcome if complete.is_set() else None, returncode=outcome)

    def wait_for(condition):
        for _ in range(100):
            QTest.qWait(50)
            if condition():
                return
        raise AssertionError("Diagnostic UI timeout")

    def local_snapshot(path):
        return dict(result) if Path(path).name == "result.json" else samples.get(path, {})

    with patch.object(a.worker, "snapshot", side_effect=local_snapshot), patch.object(a.worker, "child", local_check):
        b.runner = threading.current_thread()
        try:
            b.poll()
            evaluate("snack.close();app.navigate(4)")
            QTest.qWait(200)
            click_item("quickCheck")
            assert b.network["checking"]
            status["checked"] += 10
            b.poll()
            assert not b.network["checking"]
            click_item("probeService")
            QTest.keyClick(w, Qt.Key_Down)
            QTest.keyClick(w, Qt.Key_Down)
            QTest.keyClick(w, Qt.Key_Return)
            assert evaluate("app.probeServiceIndex") == 2
            click_item("probeRun")
            wait_for(lambda: b.network["probe"]["done"] == 1)
            evaluate("app.navigate(0);app.navigate(4)")
            QTest.qWait(150)
            assert visual_item("probeService").property("currentIndex") == 2
            assert not visual_item("probePath").isEnabled()
            assert w.grabWindow().save(str(out / "progress.png"))
            click_item("probeRun")
            wait_for(lambda: not b.task)
            assert b.network["probe"]["state"] == "cancelled" and "Gateway" in b.taskReport
            outcome = 1
            complete.set()
            click_item("probeRun")
            wait_for(lambda: not b.task)
            assert b.network["probe"]["state"] == "failed"
            assert w.grabWindow().save(str(out / "probe-failure.png"))
            outcome = 0
            click_item("probeRun")
            wait_for(lambda: not b.task)
            assert b.network["probe"]["state"] == "failed", "exit 0 with partial results"
            result.update(n=2, lines=[*result["lines"], "Discord API · HTTP 503 · 103 мс"],
                          outcomes=["ok", "failed"])
            click_item("probeRun")
            wait_for(lambda: not b.task)
            assert "сбоев 1" in visual_item("probeSummary").property("text")
            assert "Сбой · Discord API · HTTP 503" in b.network["report"]
            assert w.grabWindow().save(str(out / "probe-mixed.png"))
            result.update(lines=[result["lines"][0], "Discord API · HTTP 200 · 103 мс"],
                          outcomes=["ok", "ok"])
            click_item("probeRun")
            wait_for(lambda: not b.task)
            assert b.network["probe"]["state"] == "finished" and "HTTP 200" in b.network["report"]
            assert "Успешно 2" in b.network["report"] and "503" not in b.network["report"]
            assert w.grabWindow().save(str(out / "probe-result.png"))
            print("D01 simulated check, menu, progress, navigation, cancellation, partial result, error and retry OK")
        finally:
            b.runner = None
            b.poll()
def reveal_row(name, hover=False):
    QTest.qWait(120)
    item = visual_item(name)
    assert item and item.isVisible(), name
    y = item.mapToScene(QPointF(0, 0)).y()
    evaluate(f"scroll.contentItem.contentY=Math.max(0,Math.min(scroll.contentItem.contentHeight-scroll.height,scroll.contentItem.contentY+{y}-100))")
    QTest.qWait(120)
    if hover:
        pos = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
        QTest.mouseMove(w, pos)
        QTest.qWait(150)
        assert item.property("hovered"), name
        assert item.property("leftPadding") == item.property("rightPadding") == 16
    if w.width()>600:
        assert w.grabWindow().save(str(out / (name+".png")))


evaluate("snack.close();app.navigate(5)")
reveal_row("historyToggle", True)
evaluate("app.navigate(4)")
reveal_row("journalTile", True)
now = int(time.time())
routes = {"Web":"Primary", "UDP":"Primary", "YouTube":"Primary", "Discord":"Tor", "Telegram":"REJECT"}
rows = [[now-90,now-80,"on",{},dict(routes, Web="Tor", Discord="Primary", Telegram="Backup")],
        [now-60,now-60,"on",{},dict(routes, Discord="Primary")],
        [now-10,now,"on",{},routes]]
a.save(a.STATE / "history.json", rows)
b.timelineTime=0
status.update(routes=routes, services={path+"."+site:ok for path,checks in
    [("Primary",[True,False,False]),("Backup",[True,False,False]),("Tor",[False,True,True])]
    for site,ok in zip(a.worker.SERVICES, checks)})
with patch.object(a.worker, "snapshot", side_effect=lambda path:samples.get(path, {})):
    b.runner = threading.current_thread()
    try:
        b.poll()
        assert b.network["events"][0]["after"] == "Tor"
        assert len(b.network["servicePaths"]) == 3
        assert b.network["services"][0]["cells"][2]["ok"] is False
        reveal_row("siteStatus")
        reveal_row("routeChanges")
        reveal_row("historyBar0")
        bar = visual_item("historyBar0")
        click_item("historyBar0")
        assert 46 <= bar.property("cell") <= 49 and bar.hasActiveFocus()
        QTest.keyClick(w, Qt.Key_Home)
        assert bar.property("cell") == 0
        QTest.keyClick(w, Qt.Key_Right)
        assert bar.property("cell") == 1
        QTest.keyClick(w, Qt.Key_End)
        assert bar.property("cell") == 95
        assert "Нет данных" in visual_item("historyLabel0").property("text")
        assert w.grabWindow().save(str(out/"time-cell.png"))
        w.resize(600,480)
        QTest.qWait(160)
        reveal_row("siteStatus")
        assert w.grabWindow().save(str(out/"sites-small.png"))
        progress.update(stage="bootstrap",percent=30)
        b.poll()
        assert b.network["services"][0]["cells"][2]["ok"] is None
        status.update(services={})
        b.poll()
        assert not b.network["services"]
        reveal_row("clearAvailabilityButton")
        click_item("clearAvailabilityButton")
        assert evaluate("clearAvailability.visible")
        QTest.keyClick(w, Qt.Key_Escape)
        QTest.qWait(200)
        assert a.load("history.json") == rows
        click_item("clearAvailabilityButton")
        click_item("confirmClearAvailability")
        assert not b.network["events"] and not (a.STATE/"history.json").exists()
        print("D03 timeline by mouse and keyboard, cancel and confirm clearing OK")
    finally:
        b.runner=None
        b.poll()
print("G04 hover on privacy and journal, D03 service matrix, changing routes, empty state OK")
w.resize(600, 480)
evaluate("app.reduceMotion=true;app.navigate(0)")
QTest.qWait(120)
click_item("portsShortcut")
assert visual_item("portField0").hasActiveFocus()
QTest.keyClick(w, Qt.Key_Tab)
assert visual_item("portToggle1").hasActiveFocus()
QTest.keyClick(w, Qt.Key_Space)
assert visual_item("portField1").hasActiveFocus()
assert w.grabWindow().save(str(out / "ports-small.png"))
QTest.keyClick(w, Qt.Key_Escape)
assert not evaluate("portsDialog.visible")
print("G04 compact 600x480 keyboard and reduced motion OK")
evaluate("countryDialog.open()")
QTest.qWait(160)
for _ in range(14):
    if evaluate("strict.activeFocus"):
        break
    QTest.keyClick(w, Qt.Key_Tab)
QTest.qWait(60)
assert evaluate("strict.activeFocus && countryScroll.contentItem.contentY>0")
assert evaluate("strict.y+strict.height<=countryScroll.contentItem.contentY+countryScroll.availableHeight+1")
QTest.keyClick(w, Qt.Key_Escape)
QTest.qWait(150)
print("G04 dialog focus, editor Tab, country scrolling and keyboard selection OK")
if os.name == "nt":
    import win_tun
    assert not visual_item("tunButton").isEnabled()
    assert evaluate("app.versionLabel").startswith("0.6.0 dev")
    print("Packaged label", evaluate("app.versionLabel"))
    from types import SimpleNamespace
    b.runner = SimpleNamespace(is_alive=lambda: True)
    status = dict(phase="online", port=b.visible["port"], routes={"Web":"Primary"}, tests={})
    try:
        def fake_status(path):
            return status if path == "status.json" else {}
        with patch.object(a.worker, "snapshot", side_effect=fake_status), patch.object(
                win_tun, "spawn", side_effect=__import__("ctypes").WinError(1223)) as spawn:
            b.poll()
            QTest.qWait(160)
            click_item("tunButton")
            assert evaluate("tunDialog.opened")
            assert w.grabWindow().save(str(out/"tun-dialog.png"))
            click_item("tunCancel")
            assert not spawn.called
            click_item("tunButton")
            click_item("tunConfirm")
            b.poll()
            assert b.tunnel.code == 1223 and not b.tunnel.busy
            for _ in range(4):
                b.poll()
            assert spawn.call_count == 1 and not a.load()["tun"]
    finally:
        b.runner = None
        b.poll()
    print("N01 explicit click, cancel and rejected UAC, no auto-retry")
w.hide()
engine.deleteLater()
app.sendPostedEvents(engine, a.QEvent.DeferredDelete)
