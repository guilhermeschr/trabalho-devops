"""Checks the Kubernetes resource graph and secret consistency without a cluster."""
import contextlib, importlib.util, io, json, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('k8s_local', ROOT / 'scripts/k8s-local.py')
local = importlib.util.module_from_spec(spec); spec.loader.exec_module(local)


def load(path):
    return yaml.safe_load((ROOT / path).read_text())


def resources(directory=ROOT / 'k8s'):
    items = []
    for entry in load(str(directory.relative_to(ROOT) / 'kustomization.yaml'))['resources']:
        path = directory / entry
        if path.is_dir(): items.extend(resources(path))
        else: items.extend(yaml.safe_load_all(path.read_text()))
    return items


class KubernetesContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = resources()
        cls.by_key = {(r['kind'], r['metadata']['name']): r for r in cls.items}

    def test_all_namespaced_resources_are_isolated(self):
        self.assertEqual(len(self.items), len(self.by_key), 'Recursos duplicados')
        for item in self.items:
            if item['kind'] != 'Namespace': self.assertEqual(item['metadata']['namespace'], 'delivery-local')

    def test_all_four_services_have_two_ready_probe_configured_replicas(self):
        for app in local.APPS:
            dep = self.by_key['Deployment', app + '-service']
            self.assertEqual(dep['spec']['replicas'], 2)
            pod = dep['spec']['template']['spec']; container = pod['containers'][0]
            self.assertFalse(pod['automountServiceAccountToken'])
            for key in ('startupProbe', 'livenessProbe', 'readinessProbe', 'resources'): self.assertIn(key, container)
            self.assertEqual(container['image'], 'delivery/' + app + ':local')
            self.assertEqual(self.by_key['Service', app + '-service']['spec']['selector'], dep['spec']['selector']['matchLabels'])
            cm = self.by_key['ConfigMap', app + '-config']['data']
            self.assertEqual(cm['MIGRATIONS_RUN'], 'false')
            self.assertEqual(cm['APP_ENV'], 'local')

    def test_database_names_ports_and_persistence_match_the_apps(self):
        for db in local.DATABASES:
            app = db.split('-')[0]; prefix = db.upper().replace('-', '_') + '_DB'
            app_cm = self.by_key['ConfigMap', app + '-config']['data']
            db_cm = self.by_key['ConfigMap', db + '-db-config']['data']
            self.assertEqual(app_cm[prefix + '_HOST'], db + '-db')
            self.assertEqual(app_cm[prefix + '_NAME'], db_cm['POSTGRES_DB'])
            self.assertEqual(app_cm[prefix + '_USER'], db_cm['POSTGRES_USER'])
            self.assertIn(('PersistentVolumeClaim', db + '-db-data'), self.by_key)
            self.assertEqual(self.by_key['StatefulSet', db + '-db']['spec']['replicas'], 1)

    def test_every_config_and_persistent_volume_reference_resolves(self):
        for item in self.items:
            if item['kind'] not in ('Deployment', 'StatefulSet'): continue
            pod = item['spec']['template']['spec']
            for volume in pod.get('volumes', []):
                if 'configMap' in volume: self.assertIn(('ConfigMap', volume['configMap']['name']), self.by_key)
                if 'persistentVolumeClaim' in volume: self.assertIn(('PersistentVolumeClaim', volume['persistentVolumeClaim']['claimName']), self.by_key)
            for c in pod['containers']:
                for source in c.get('envFrom', []):
                    if 'configMapRef' in source: self.assertIn(('ConfigMap', source['configMapRef']['name']), self.by_key)

    def test_ingress_cannot_bypass_the_gateway(self):
        for item in self.items:
            if item['kind'] != 'Ingress': continue
            self.assertEqual(item['spec']['ingressClassName'], 'nginx')
            for rule in item['spec']['rules']:
                self.assertEqual(rule['host'], 'delivery.local')
                for path in rule['http']['paths']: self.assertEqual(path['backend']['service']['name'], 'nginx-gateway')
        nginx = self.by_key['ConfigMap', 'nginx-config']['data']['nginx.conf']
        self.assertIn('location ^~ /internal/', nginx)
        self.assertIn('proxy_set_header X-Internal-Token "";', nginx)
        self.assertNotIn('location = /metrics', nginx)

    def test_prometheus_collects_each_pod_with_namespace_scoped_permissions(self):
        prom = yaml.safe_load(self.by_key['ConfigMap', 'prometheus-config']['data']['prometheus.yml'])
        jobs = {x['job_name']: x for x in prom['scrape_configs']}
        for app in local.APPS:
            job = jobs[app]
            self.assertEqual(job['kubernetes_sd_configs'][0]['role'], 'pod')
            self.assertEqual(job['kubernetes_sd_configs'][0]['namespaces']['names'], ['delivery-local'])
            self.assertEqual(job['authorization']['credentials_file'], '/run/secrets/' + app)
            self.assertEqual(job['relabel_configs'][0]['regex'], app + '-service')
        rules = self.by_key['Role', 'prometheus']['rules']
        self.assertEqual(rules[0]['resources'], ['pods'])
        self.assertNotIn('ClusterRole', [x['kind'] for x in self.items])
        dashboard = json.loads(self.by_key['ConfigMap', 'grafana-config']['data']['delivery.json'])
        self.assertGreaterEqual(len(dashboard['panels']), 6)

    def test_migrations_are_jobs_and_use_the_same_image_and_configuration(self):
        for app in ('auth', 'products', 'orders'):
            job = load('k8s/' + app + '/migration-job.yaml')
            c = job['spec']['template']['spec']['containers'][0]
            self.assertEqual(c['image'], self.by_key['Deployment', app + '-service']['spec']['template']['spec']['containers'][0]['image'])
            self.assertEqual(c['envFrom'], self.by_key['Deployment', app + '-service']['spec']['template']['spec']['containers'][0]['envFrom'])
            self.assertIn('/migration/migrate.cjs', c['command'])
        script = self.by_key['ConfigMap', 'migration-script']['data']['migrate.cjs']
        self.assertIn('pg_advisory_lock', script)
        self.assertIn("require('/app/node_modules/reflect-metadata')", script)

    def test_example_secrets_have_no_actual_credentials(self):
        for path in (ROOT / 'k8s').rglob('*secret.example.yaml'):
            obj = yaml.safe_load(path.read_text())
            self.assertEqual(obj['kind'], 'Secret')
            self.assertTrue(all(v == 'GENERATED_LOCALLY' for v in obj['stringData'].values()))
        self.assertNotIn('Secret', [x['kind'] for x in self.items])


class LocalCredentials(unittest.TestCase):
    def test_secrets_are_consistent_private_and_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            original = local.LOCAL; local.LOCAL = Path(directory)
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    first = local.prepare_secrets(); second = local.prepare_secrets()
                self.assertEqual(first, second)
                items = json.loads((local.LOCAL / 'secrets.json').read_text())['items']
                secrets = {x['metadata']['name']: x['stringData'] for x in items}
                for app in local.APPS:
                    self.assertEqual(secrets[app + '-secret']['JWT_SECRET'], first['jwt'])
                    self.assertEqual(secrets[app + '-secret']['METRICS_TOKEN'], secrets['metrics-tokens'][app])
                    self.assertNotEqual(secrets['metrics-tokens'][app], first['internal'])
                for db in local.DATABASES:
                    prefix = db.upper().replace('-', '_') + '_DB_PASSWORD'
                    self.assertEqual(secrets[db.split('-')[0] + '-secret'][prefix], secrets[db + '-db-secret']['POSTGRES_PASSWORD'])
                self.assertEqual((local.LOCAL / 'credentials.json').stat().st_mode & 0o777, 0o600)
                definitions = json.loads(secrets['rabbitmq-secret']['definitions.json'])
                for user in definitions['users']:
                    self.assertNotIn('password', user)
                    self.assertEqual(user['hashing_algorithm'], 'rabbit_password_hashing_sha256')
            finally: local.LOCAL = original


class DeployedVersion(unittest.TestCase):
    def deployments(self):
        return [{'metadata': {'name': app + '-service', 'generation': 3},
                 'spec': {'replicas': 2, 'template': {'spec': {'containers': [
                     {'name': app + '-service', 'image': 'delivery/' + app + ':current'}]}}},
                 'status': {'observedGeneration': 3, 'updatedReplicas': 2, 'readyReplicas': 2, 'availableReplicas': 2}}
                for app in local.APPS]

    def test_current_complete_rollout_is_accepted(self):
        local.verify_deployments(self.deployments(), 'current')

    def test_ready_pods_from_an_old_image_are_rejected(self):
        with self.assertRaisesRegex(RuntimeError, 'Imagem não corresponde'):
            local.verify_deployments(self.deployments(), 'changed-source')

    def test_old_ready_replicas_do_not_approve_an_incomplete_rollout(self):
        deployments = self.deployments()
        deployments[0]['status']['updatedReplicas'] = 1
        with self.assertRaisesRegex(RuntimeError, 'Rollout ainda incompleto'):
            local.verify_deployments(deployments, 'current')

    def test_only_one_replica_is_rejected_even_when_ready(self):
        deployments = self.deployments()
        deployments[0]['spec']['replicas'] = 1
        with self.assertRaisesRegex(RuntimeError, 'Faltam réplicas prontas'):
            local.verify_deployments(deployments, 'current')


class VerificationEvidence(unittest.TestCase):
    def test_failure_replaces_an_earlier_success(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(local, 'LOCAL', Path(directory)):
            local.save_private(local.LOCAL / 'verification.json', {'result': 'passed'})
            with patch.object(local, 'verify', side_effect=RuntimeError('cluster indisponível')):
                with self.assertRaises(RuntimeError):
                    local.verify_and_record()
            report = json.loads((local.LOCAL / 'verification.json').read_text())
            self.assertEqual(report['result'], 'failed')
            self.assertEqual(report['errorType'], 'RuntimeError')
            self.assertIn('finishedAt', report)

    def test_interrupt_also_records_failure(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(local, 'LOCAL', Path(directory)):
            with patch.object(local, 'verify', side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    local.verify_and_record()
            self.assertEqual(json.loads((local.LOCAL / 'verification.json').read_text())['result'], 'failed')

    def test_success_evidence_excludes_configuration_and_sensitive_fields(self):
        objects = {'items': [{'kind': 'Deployment', 'metadata': {'name': 'inventory-service'},
                             'spec': {'replicas': 2, 'template': {'env': {'PASSWORD': 'private-value'}}},
                             'status': {'readyReplicas': 2}}]}
        with tempfile.TemporaryDirectory() as directory, patch.object(local, 'LOCAL', Path(directory)):
            with patch.object(local, 'verify'), patch.object(local, 'kube', return_value=SimpleNamespace(stdout=json.dumps(objects))), \
                    patch.object(local, 'run', side_effect=[SimpleNamespace(stdout='commit-id\n'), SimpleNamespace(stdout='')]), \
                    contextlib.redirect_stdout(io.StringIO()):
                local.verify_and_record()
            text = (local.LOCAL / 'verification.json').read_text()
            report = json.loads(text)
            self.assertEqual(report['result'], 'passed')
            self.assertTrue(report['workingTreeClean'])
            self.assertEqual(report['resources'][0]['readyReplicas'], 2)
            self.assertNotIn('private-value', text)
            self.assertNotIn('PASSWORD', text)

    def test_exported_source_can_verify_without_git_metadata(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(local, 'LOCAL', Path(directory)):
            with patch.object(local, 'verify'), patch.object(local, 'kube', return_value=SimpleNamespace(stdout='{"items":[]}')), \
                    patch.object(local, 'run', side_effect=FileNotFoundError), contextlib.redirect_stdout(io.StringIO()):
                local.verify_and_record()
            report = json.loads((local.LOCAL / 'verification.json').read_text())
            self.assertEqual(report['result'], 'passed')
            self.assertIsNone(report['commit'])
            self.assertIsNone(report['workingTreeClean'])


if __name__ == '__main__': unittest.main()
