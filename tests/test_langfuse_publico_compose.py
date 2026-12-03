"""Real rendered Compose startup, opt-in; owns only a unique local test project."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import unittest
import yaml
from scripts import langfuse_publico as public
from scripts import telefonia_vps as vps


@unittest.skipUnless(os.getenv('ANITA_TEST_DOCKER')=='true','requires local Docker opt-in')
class GatewayCompose(unittest.TestCase):
    def test_effective_tmpfs_and_actual_rendered_bundle_start(self):
        project='anita-gateway-test-'+secrets.token_hex(6)
        network=project+'-proxy'
        def command(*args):
            return subprocess.run(list(map(str,args)),check=True,capture_output=True,text=True,timeout=90)
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp).resolve()/'pilot';vps.render(directory);public.render(directory)
            root=public.addon(directory);(root/'nginx.conf').chmod(0o644)
            # Point the rendered bind mount to its real temporary location and
            # replace only the external network with a unique owned test network.
            # The actual gateway service definition is consumed unchanged.
            override=directory/'test-location.yaml'
            override.write_text(yaml.safe_dump({'services':{'langfuse-public-gateway':{'volumes':[
                str(root/'nginx.conf')+':/etc/nginx/nginx.conf:ro']}},
                'networks':{'langfuse-traefik':{'name':network,'external':True}}}))
            compose=['docker','compose','--project-name',project,'--env-file',directory/'compose.env',
                     '-f',directory/'compose.yaml','-f',root/'compose.yaml','-f',override]
            config=json.loads(command(*compose,'config','--format','json').stdout)
            self.assertEqual(config['services']['langfuse-public-gateway']['tmpfs'],['/tmp:rw,noexec,nosuid,size=64m'])
            command('docker','network','create',network)
            try:
                command(*compose,'up','-d','--no-deps','langfuse-public-gateway')
                container=command(*compose,'ps','-q','langfuse-public-gateway').stdout.strip()
                self.assertRegex(container,r'^[a-f0-9]{12,64}$')
                self.assertEqual(command('docker','inspect','--format','{{.State.Running}}',container).stdout.strip(),'true')
                command('docker','exec',container,'nginx','-t')
                # Request the real listener; default Host is deliberately denied.
                response=subprocess.run(['docker','exec',container,'wget','-S','-O','/dev/null','http://127.0.0.1:8080/'],capture_output=True,text=True,timeout=10)
                self.assertIn('404 Not Found',response.stderr)
            finally:
                try:command(*compose,'down','--timeout','5')
                finally:command('docker','network','rm',network)


if __name__=='__main__':unittest.main()
