"""Bounded operations tests do not contact Docker, providers or a VPS."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts.telefonia_vps import sip_drain


class DrainTests(unittest.TestCase):
    def test_sigterm_only_and_wait_for_container_exit(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root).resolve()
            with patch('scripts.telefonia_vps.DATA',path),patch('scripts.telefonia_vps.require_host'),patch('scripts.telefonia_vps.verify_resources'),patch('scripts.telefonia_vps.compose',return_value='a'*64),patch('scripts.telefonia_vps.command',side_effect=[None,'true','false']) as command,patch('scripts.telefonia_vps.time.sleep'):
                sip_drain(path)
                self.assertFalse((path/'sip-draining').exists())
                self.assertEqual(command.call_args_list[0].args[0],['docker','kill','--signal','SIGTERM','a'*64])
                self.assertNotIn('SIGKILL',repr(command.call_args_list));self.assertNotIn("'stop'",repr(command.call_args_list))
    def test_timeout_keeps_gate_and_never_forces_kill(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root).resolve()
            with patch('scripts.telefonia_vps.DATA',path),patch('scripts.telefonia_vps.require_host'),patch('scripts.telefonia_vps.verify_resources'),patch('scripts.telefonia_vps.compose',return_value='a'*64),patch('scripts.telefonia_vps.command') as command,patch('scripts.telefonia_vps.time.monotonic',side_effect=[0,2101]):
                with self.assertRaisesRegex(TimeoutError,'pending_no_force_kill'):sip_drain(path)
                self.assertTrue((path/'sip-draining').exists());self.assertEqual(command.call_count,1)
                self.assertNotIn('SIGKILL',repr(command.call_args_list))

    def test_success_without_container_removes_only_own_gate(self):
        for preexisting in (False,True):
            with self.subTest(preexisting=preexisting),tempfile.TemporaryDirectory() as root:
                path=Path(root).resolve();gate=path/'sip-draining'
                if preexisting:gate.write_text('rotation')
                with patch('scripts.telefonia_vps.DATA',path),patch('scripts.telefonia_vps.require_host'),patch('scripts.telefonia_vps.verify_resources'),patch('scripts.telefonia_vps.compose',return_value=''):
                    sip_drain(path)
                self.assertEqual(gate.exists(),preexisting)
                if preexisting:self.assertEqual(gate.read_text(),'rotation')

    def test_normal_stop_preserves_preexisting_rotation_gate(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root).resolve();gate=path/'sip-draining';gate.write_text('rotation')
            with patch('scripts.telefonia_vps.DATA',path),patch('scripts.telefonia_vps.require_host'),patch('scripts.telefonia_vps.verify_resources'),patch('scripts.telefonia_vps.compose',return_value='a'*64),patch('scripts.telefonia_vps.command',side_effect=[None,'false']):sip_drain(path)
            self.assertEqual(gate.read_text(),'rotation')

    def test_failed_stop_preserves_new_gate(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root).resolve()
            with patch('scripts.telefonia_vps.DATA',path),patch('scripts.telefonia_vps.require_host'),patch('scripts.telefonia_vps.verify_resources'),patch('scripts.telefonia_vps.compose',return_value='a'*64),patch('scripts.telefonia_vps.command',side_effect=RuntimeError('failed')):
                with self.assertRaises(RuntimeError):sip_drain(path)
            self.assertTrue((path/'sip-draining').exists())


class ServiceExecution(unittest.TestCase):
    def test_every_python_module_unit_and_hook_has_project_directory(self):
        root=Path(__file__).resolve().parents[1]/'deploy/telefonia'
        for unit in root.glob('*.service'):
            text=unit.read_text()
            if ' -m ' in text:
                with self.subTest(unit=unit.name):self.assertIn('WorkingDirectory=/opt/anita-voz',text)
        hook=(root/'cert-deploy-hook').read_text()
        self.assertLess(hook.index('cd /opt/anita-voz'),hook.index('exec /opt/anita-voz/.venv/bin/python -m '))

    def test_agentserver_monitor_binds_loopback_in_both_entrypoints(self):
        import ast
        root=Path(__file__).resolve().parents[1]
        for name in ('agent.py','scripts/servir_salas_prueba.py'):
            calls=[node for node in ast.walk(ast.parse((root/name).read_text())) if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='AgentServer']
            self.assertEqual(len(calls),1)
            host=next(keyword.value for keyword in calls[0].keywords if keyword.arg=='host')
            self.assertEqual(ast.literal_eval(host),'127.0.0.1')


class RenewalCommand(unittest.TestCase):
    def test_renew_disables_certbot_sleep_and_preserves_hook_budget(self):
        from scripts import telefonia_vps as vps
        with tempfile.TemporaryDirectory() as root:
            code=Path(root).resolve();binary=code/'.acme-venv/bin/certbot';binary.parent.mkdir(parents=True);binary.touch()
            directory=code/'config';data=code/'data'
            with patch.object(vps,'CODE',code),patch.object(vps,'DATA',data),patch.object(vps,'require_host') as host,patch.object(vps,'command') as command:
                vps.renew(directory)
            host.assert_called_once_with(directory)
            command.assert_called_once_with([binary,'renew','--no-random-sleep-on-renew',
                '--config-dir',directory/'acme','--work-dir',data/'acme-work','--logs-dir',data/'acme-logs',
                '--deploy-hook',str(code/'deploy/telefonia/cert-deploy-hook')],timeout=2250)
