"""Offline checks. Run with python -B tests/hotfix.py."""
import base64
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

if os.name!='nt':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
import actions
import model

key = base64.b64encode(bytes(32)).decode()
raw = f"""[Interface]
PrivateKey = {key}
Address = 192.0.2.2/32
[Peer]
PublicKey = {key}
Reserved = 1,2,3
  Endpoint = 8.6.112.112:942
"""
# ConfigParser interprets deeper indentation as a continuation.
raw = raw.replace('  Endpoint','Endpoint').replace('\n','\r\n')
def result(tcp, udp):
    return dict(tcp=dict(ok=tcp), udp=dict(ok=udp, received=int(udp), sent=3))


class Hotfix(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module in (actions, model):
            self.enterContext(patch.object(module, 'STATE', self.home))
        self.inspect = self.enterContext(patch.object(actions, 'inspect_warp'))
        self.lookup = self.enterContext(patch.object(actions, 'warp_endpoints', return_value=[('192.0.2.1',2408)]))

    def test_first_success(self):
        self.inspect.return_value = result(True, True)
        actions.accept('Primary', raw, retry_ports=True)
        self.lookup.assert_not_called()
        self.assertEqual(model.load()['profiles']['Primary'], raw)

    def test_new_address(self):
        self.inspect.side_effect = [result(False, False)]*3 + [result(True, True)]
        actions.accept('Primary', raw, retry_ports=True)
        self.assertEqual(model.load()['profiles']['Primary'], raw.replace('8.6.112.112:942','192.0.2.1:2408'))

    def test_no_mixed_success(self):
        self.inspect.side_effect = [result(True,False),result(False,True),result(False,False)]
        self.lookup.side_effect = OSError()
        with self.assertRaisesRegex(actions.Problem,'0/3'):
            actions.accept('Primary', raw, retry_ports=True)
        self.assertFalse(model.load()['profiles'])

    def test_no_fake_count(self):
        self.inspect.return_value = dict(tcp=dict(ok=False),udp=dict(ok=False))
        with self.assertRaisesRegex(actions.Problem,'не завершена'):
            actions.accept('Primary', raw)
        self.inspect.assert_called_once()

    def test_discord(self):
        with patch.dict(sys.modules, win_platform=Mock(replace_state=os.replace)):
            import win_discord as d
        root = self.home/'Клиент Discord'
        app = root/'app-1.2.3'
        app.mkdir(parents=True)
        (app/'Discord.exe').touch()
        (root/'Update.exe').touch()
        link = self.home/'Discord.lnk'
        link.write_bytes(b'stock')
        with patch.object(d,'STATE',self.home), patch.object(d,'shortcuts',return_value={'desktop':link}), patch.object(d,'registry_roots',return_value=[root]), patch.object(d,'configure_link',return_value=b'bound'):
            client = d.Binding(self.home)
            self.assertEqual(client.root,root)
            client.select(app)
            client.apply(24180)
            with self.assertRaises(d.Conflict):
                client.select(root)
            with patch.object(d,'registry_roots',return_value=[]):
                restored = d.Binding(self.home)
                self.assertEqual(restored.root,root)
                restored.remove()
            self.assertEqual(link.read_bytes(),b'stock')

    def test_launcher(self):
        with patch.dict(os.environ,LOCALAPPDATA=str(self.home)):
            import launch_discord as launcher
        with patch.object(launcher,'check_proxy',side_effect=OSError), patch.object(launcher.subprocess,'Popen') as spawn:
            with self.assertRaises(OSError):
                launcher.launch(self.home,24180)
            spawn.assert_not_called()


if __name__ == '__main__':
    unittest.main()
