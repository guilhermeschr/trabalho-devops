import base64,contextlib,hashlib,hmac,importlib.util,io,json,tempfile,time,unittest
from pathlib import Path
import yaml

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('inventory_local',ROOT/'scripts/inventory-local.py')
app=importlib.util.module_from_spec(spec);spec.loader.exec_module(app)


def resources(directory):
    config=yaml.safe_load((directory/'kustomization.yaml').read_text());objects=[]
    for name in config['resources']:
        path=directory/name
        if path.is_dir():objects.extend(resources(path))
        else:objects.extend(yaml.safe_load_all(path.read_text()))
    return objects


class InventoryOnly(unittest.TestCase):
    def test_only_inventory_and_its_own_dependencies_are_selected(self):
        objects=resources(ROOT/'k8s/inventory-only')
        workloads={x['metadata']['name'] for x in objects if x['kind'] in ['Deployment','StatefulSet','Job']}
        self.assertEqual(workloads,{'inventory-service','inventory-write-db','inventory-read-db','rabbitmq','nginx-gateway','prometheus','grafana'})
        self.assertEqual(app.PROFILE,'inventory-preview')
        self.assertNotEqual(app.PROFILE,'delivery-preview')

    def test_gateway_keeps_internal_routes_blocked_without_other_upstreams(self):
        cm=yaml.safe_load((ROOT/'k8s/inventory-only/gateway-configmap.yaml').read_text())
        text=cm['data']['nginx.conf']
        for name in ['auth-service','products-service','orders-service']:self.assertNotIn(name+':',text)
        self.assertIn('location ^~ /internal/',text)
        self.assertIn('proxy_set_header X-Internal-Token "";',text)
        self.assertIn('inventory-service:3000',text)
        self.assertIn('location = /inventory/docs {',text)
        self.assertIn('location = /inventory/docs-json {',text)
        self.assertIn('error_page 404 = @route_not_found;',text)

    def test_dashboard_and_scraping_cover_inventory_only(self):
        folder=ROOT/'k8s/inventory-only'
        prom=yaml.safe_load(yaml.safe_load((folder/'prometheus-configmap.yaml').read_text())['data']['prometheus.yml'])
        self.assertEqual({j['job_name'] for j in prom['scrape_configs']},{'inventory','prometheus'})
        dashboard=json.loads(yaml.safe_load((folder/'grafana-configmap.yaml').read_text())['data']['delivery.json'])
        self.assertEqual(dashboard['uid'],'inventory-local')
        self.assertEqual(len(dashboard['panels']),6)

    def test_credentials_and_development_jwt_need_no_auth_service(self):
        original=app.LOCAL
        try:
            with tempfile.TemporaryDirectory() as directory:
                app.LOCAL=Path(directory)
                first=app.credentials();second=app.credentials()
                self.assertEqual(first,second)
                generated=json.loads((app.LOCAL/'secrets.json').read_text())['items']
                names={x['metadata']['name'] for x in generated}
                self.assertEqual(names,{'inventory-secret','inventory-write-db-secret','inventory-read-db-secret','rabbitmq-secret','metrics-tokens','grafana-secret'})
                rabbit=next(x for x in generated if x['metadata']['name']=='rabbitmq-secret')
                definitions=json.loads(rabbit['stringData']['definitions.json'])
                self.assertEqual({u['name'] for u in definitions['users']},{'admin','inventory'})
                jwt=app.token(first);header,payload,signature=jwt.split('.')
                expected=base64.urlsafe_b64encode(hmac.new(first['jwt'].encode(),(header+'.'+payload).encode(),hashlib.sha256).digest()).rstrip(b'=').decode()
                self.assertEqual(signature,expected)
                claims=json.loads(base64.urlsafe_b64decode(payload+'='*(-len(payload)%4)))
                self.assertGreater(claims['exp'],time.time())
                self.assertEqual((app.LOCAL/'credentials.json').stat().st_mode&0o777,0o600)
        finally:app.LOCAL=original


if __name__=='__main__':unittest.main()
