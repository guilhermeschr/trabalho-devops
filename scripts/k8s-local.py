#!/usr/bin/env python3
"""Ambiente T3 isolado: Python padrão + Docker, Minikube, kubectl e Node 24."""
import argparse, base64, contextlib, hashlib, json, os, re, secrets, shutil, socket, subprocess, sys, time, webbrowser
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / '.local' / 'k8s'
NAMESPACE = 'delivery-local'
APPS = ('auth', 'products', 'inventory', 'orders')
DATABASES = ('auth', 'products-write', 'products-read', 'inventory-write', 'inventory-read', 'orders')
PROFILE = os.environ.get('DELIVERY_MINIKUBE_PROFILE', 'delivery-preview')


def run(args, capture=False, **kwargs):
    return subprocess.run([str(x) for x in args], cwd=ROOT, check=True,
                          text=True, stdout=subprocess.PIPE if capture else None, **kwargs)


def kube(*args, capture=False):
    # Always target this dedicated profile. Never inherit the user's current context.
    return run(['kubectl', '--context', PROFILE, '--namespace', NAMESPACE, *args], capture=capture)


def save_private(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')
    path.chmod(0o600)


def rabbit_hash(password):
    salt = secrets.token_bytes(4)
    return base64.b64encode(salt + hashlib.sha256(salt + password.encode()).digest()).decode()


def prepare_secrets():
    path = LOCAL / 'credentials.json'
    if path.exists():
        credentials = json.loads(path.read_text())
    else:
        credentials = {'jwt': secrets.token_hex(32), 'internal': secrets.token_hex(32),
                       'databases': {db: secrets.token_hex(24) for db in DATABASES},
                       'metrics': {app: secrets.token_hex(32) for app in APPS},
                       'rabbit': {user: secrets.token_hex(24) for user in ('admin', 'products', 'inventory')},
                       'grafana': {'user': 'admin', 'password': secrets.token_urlsafe(24)}}
        save_private(path, credentials)
    objects = []
    def secret(name, data):
        objects.append({'apiVersion': 'v1', 'kind': 'Secret', 'metadata': {'name': name, 'namespace': NAMESPACE},
                        'type': 'Opaque', 'stringData': data})
    for db in DATABASES:
        secret(db + '-db-secret', {'POSTGRES_PASSWORD': credentials['databases'][db]})
    for app in APPS:
        data = {'JWT_SECRET': credentials['jwt'], 'METRICS_TOKEN': credentials['metrics'][app]}
        if app != 'auth': data['INTERNAL_SERVICE_TOKEN'] = credentials['internal']
        for db in ([app] if app in ('auth', 'orders') else [app + '-write', app + '-read']):
            data[db.upper().replace('-', '_') + '_DB_PASSWORD'] = credentials['databases'][db]
        if app in ('products', 'inventory'):
            data['RABBITMQ_URL'] = 'amqp://' + app + ':' + credentials['rabbit'][app] + '@rabbitmq:5672/%2F'
        secret(app + '-secret', data)
    definitions = {'users': [{'name': user, 'password_hash': rabbit_hash(password),
                             'hashing_algorithm': 'rabbit_password_hashing_sha256',
                             'tags': 'administrator' if user == 'admin' else ''}
                            for user, password in credentials['rabbit'].items()],
                   'vhosts': [{'name': '/'}], 'permissions': []}
    definitions['permissions'].append({'user': 'admin', 'vhost': '/', 'configure': '.*', 'write': '.*', 'read': '.*'})
    for app in ('products', 'inventory'):
        regex = r'^(delivery\.events|' + app + r'\.read\.projector)$'
        definitions['permissions'].append({'user': app, 'vhost': '/', 'configure': regex, 'write': regex, 'read': regex})
    secret('rabbitmq-secret', {'definitions.json': json.dumps(definitions)})
    secret('metrics-tokens', credentials['metrics'])
    secret('grafana-secret', {'GF_SECURITY_ADMIN_USER': credentials['grafana']['user'],
                              'GF_SECURITY_ADMIN_PASSWORD': credentials['grafana']['password']})
    save_private(LOCAL / 'secrets.json', {'apiVersion': 'v1', 'kind': 'List', 'items': objects})
    print('Credenciais locais preparadas. Valores preservados nas próximas execuções.')
    return credentials


def doctor():
    missing = [name for name in ('docker', 'minikube', 'kubectl', 'node') if shutil.which(name) is None]
    if missing:
        raise RuntimeError('Instale as ferramentas ausentes: ' + ', '.join(missing) + '. Consulte k8s/README.md.')
    version = run(['node', '--version'], capture=True).stdout.strip()
    if int(version.lstrip('v').split('.')[0]) < 24:
        raise RuntimeError('Este projeto requer Node.js 24 ou superior.')
    run(['docker', 'info'], capture=True, stderr=subprocess.PIPE)
    print('Docker em execução; Minikube, kubectl e Node disponíveis. Perfil dedicado: ' + PROFILE)


def tag():
    digest = hashlib.sha256()
    files = [ROOT / 'package.json', ROOT / 'package-lock.json', ROOT / 'tsconfig.base.json', ROOT / 'scripts/products-build-info.mjs']
    files += [p for p in (ROOT / 'services').rglob('*') if p.is_file() and not any(x in p.parts for x in ('node_modules', 'target', 'dist', 'coverage'))]
    for path in sorted(files):
        digest.update(str(path.relative_to(ROOT)).encode()); digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def build_images():
    value = tag()
    for app in APPS:
        run(['minikube', '-p', PROFILE, 'image', 'build', '-t', 'delivery/' + app + ':' + value,
             '-f', 'services/' + app + '/Dockerfile', '.'])
    LOCAL.mkdir(parents=True, exist_ok=True)
    (LOCAL / 'image-tag').write_text(value + '\n')
    print('Quatro imagens construídas no Minikube: ' + value)
    return value


def render_images(text, value):
    for app in APPS: text = text.replace('image: delivery/' + app + ':local', 'image: delivery/' + app + ':' + value)
    return text


def deploy(value):
    kube('apply', '-f', 'k8s/namespace.yaml')
    prepare_secrets()
    kube('apply', '-f', str(LOCAL / 'secrets.json'))
    kube('apply', '-f', 'k8s/migration-configmap.yaml')
    for app in APPS: kube('apply', '-f', 'k8s/' + app + '/configmap.yaml')
    kube('apply', '-k', 'k8s/databases')
    kube('apply', '-k', 'k8s/rabbitmq')
    for db in DATABASES: kube('rollout', 'status', 'statefulset/' + db + '-db', '--timeout=300s')
    kube('rollout', 'status', 'statefulset/rabbitmq', '--timeout=300s')
    # Only these disposable migration Jobs are replaced. Persistent data is retained.
    for app in ('auth', 'products', 'orders'):
        kube('delete', 'job', app + '-migrate', '--ignore-not-found=true', '--wait=true')
        path = LOCAL / (app + '-migration.yaml')
        path.write_text(render_images((ROOT / 'k8s' / app / 'migration-job.yaml').read_text(), value))
        kube('apply', '-f', str(path))
        try:
            kube('wait', '--for=condition=complete', 'job/' + app + '-migrate', '--timeout=330s')
        except subprocess.CalledProcessError:
            kube('logs', 'job/' + app + '-migrate', '--all-containers=true')
            raise
    rendered = render_images(run(['kubectl', 'kustomize', 'k8s'], capture=True).stdout, value)
    path = LOCAL / 'rendered.yaml'; path.write_text(rendered)
    kube('apply', '-f', str(path))
    # ConfigMap/Secret changes need an explicit rollout, including subPath mounts.
    for app in (*[x + '-service' for x in APPS], 'nginx-gateway', 'prometheus', 'grafana'):
        kube('rollout', 'restart', 'deployment/' + app)
    for app in (*[x + '-service' for x in APPS], 'nginx-gateway', 'prometheus', 'grafana'):
        kube('rollout', 'status', 'deployment/' + app, '--timeout=360s')
    print('Deploy concluído no perfil ' + PROFILE + '. Execute: python3 scripts/k8s-local.py verify')


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); return sock.getsockname()[1]


@contextlib.contextmanager
def forward(service, target, namespace=NAMESPACE):
    port = free_port()
    with open(os.devnull, 'w') as sink:
        process = subprocess.Popen(['kubectl', '--context', PROFILE, '-n', namespace, 'port-forward',
                                    'service/' + service, str(port) + ':' + str(target), '--address=127.0.0.1'],
                                   cwd=ROOT, stdout=sink, stderr=sink)
        try:
            for _ in range(100):
                if process.poll() is not None: raise RuntimeError('Port-forward falhou: ' + service)
                try:
                    with socket.create_connection(('127.0.0.1', port), timeout=0.2): break
                except OSError: time.sleep(0.1)
            else: raise RuntimeError('Timeout no port-forward: ' + service)
            yield 'http://127.0.0.1:' + str(port)
        finally:
            process.terminate()
            try: process.wait(timeout=5)
            except subprocess.TimeoutExpired: process.kill(); process.wait()


def get_json(url):
    with urlopen(url, timeout=10) as response: return json.load(response)


def verify_deployments(deployments, image_tag):
    for app in APPS:
        dep = next((x for x in deployments if x['metadata']['name'] == app + '-service'), None)
        if dep is None:
            raise RuntimeError('Deployment ausente: ' + app)
        desired = dep['spec'].get('replicas', 0)
        status = dep.get('status', {})
        if desired < 2 or status.get('readyReplicas', 0) < desired or status.get('availableReplicas', 0) < desired:
            raise RuntimeError('Faltam réplicas prontas: ' + app)
        if status.get('observedGeneration', 0) < dep['metadata']['generation'] or status.get('updatedReplicas', 0) < desired:
            raise RuntimeError('Rollout ainda incompleto: ' + app)
        containers = dep['spec']['template']['spec']['containers']
        expected = 'delivery/' + app + ':' + image_tag
        if not any(c['name'] == app + '-service' and c['image'] == expected for c in containers):
            raise RuntimeError('Imagem não corresponde ao código deste checkout: ' + app + '. Execute up novamente.')


def verify():
    deployments = json.loads(kube('get', 'deployments', '-o', 'json', capture=True).stdout)['items']
    verify_deployments(deployments, tag())
    print('Os quatro microsserviços possuem réplicas prontas e imagens correspondentes ao código atual.')
    # The complete business flow actually traverses the Ingress, not just the gateway Service.
    with forward('ingress-nginx-controller', 80, 'ingress-nginx') as url:
        env = {**os.environ, 'GATEWAY_URL': url, 'GATEWAY_HOST': 'delivery.local'}
        run(['node', 'scripts/verify-flow.mjs'], env=env)
        run(['node', 'scripts/verify-k8s-replicas.mjs'], env=env)
    with forward('nginx-gateway', 80) as url:
        for app in APPS:
            base = url if app == 'products' else url + '/' + app
            run(['node', 'scripts/verify-' + app + '-swagger.mjs'], env={**os.environ, 'SWAGGER_BASE_URL': base})
    with forward('prometheus', 9090) as url:
        deadline = time.monotonic() + 90
        while True:
            targets = get_json(url + '/api/v1/targets')['data']['activeTargets']
            counts = {app: sum(t['labels'].get('job') == app and t['health'] == 'up' for t in targets) for app in APPS}
            if all(x >= 2 for x in counts.values()): break
            if time.monotonic() > deadline: raise RuntimeError('Coleta Prometheus incompleta: ' + json.dumps(counts))
            time.sleep(3)
        print('Prometheus: as oito réplicas estão UP. ' + json.dumps(counts))
    with forward('grafana', 3000) as url:
        if get_json(url + '/api/health').get('database') != 'ok': raise RuntimeError('Grafana indisponível')
    print('Verificação completa aprovada: Ingress, negócio, concorrência, Swagger, métricas e Grafana.')


def verify_and_record():
    """Record a fresh result; a failed run must never leave an old success report."""
    report = {'startedAt': datetime.now(timezone.utc).isoformat(),
              'profile': PROFILE, 'namespace': NAMESPACE, 'result': 'running'}
    path = LOCAL / 'verification.json'
    save_private(path, report)
    try:
        verify()
        # Deliberately exclude Secrets, environment variables and configuration data.
        objects = json.loads(kube('get', 'pods,deployments,statefulsets,services,ingress,pvc',
                                  '-o', 'json', capture=True).stdout)['items']
        report['resources'] = [
            {'kind': obj['kind'], 'name': obj['metadata']['name'],
             'readyReplicas': obj.get('status', {}).get('readyReplicas'),
             'replicas': obj.get('spec', {}).get('replicas'),
             'phase': obj.get('status', {}).get('phase')}
            for obj in objects]
        try:
            report['commit'] = run(['git', 'rev-parse', 'HEAD'], capture=True, stderr=subprocess.PIPE).stdout.strip()
            report['workingTreeClean'] = not run(['git', 'status', '--porcelain'], capture=True, stderr=subprocess.PIPE).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            # An exported ZIP can run, but cannot attest a Git revision.
            report['commit'] = None
            report['workingTreeClean'] = None
        report['result'] = 'passed'
    except BaseException as error:
        report['result'] = 'failed'
        report['errorType'] = type(error).__name__
        raise
    finally:
        report['finishedAt'] = datetime.now(timezone.utc).isoformat()
        save_private(path, report)
    print('Evidência sem credenciais gravada em .local/k8s/verification.json.')


def show():
    """Keep loopback forwards alive and request presentation tabs in the local browser."""
    if not (LOCAL / 'credentials.json').exists():
        raise RuntimeError('Execute up e verify antes de abrir a apresentação.')
    processes, streams = [], []

    def start(command, logfile):
        stream = open(LOCAL / logfile, 'w')
        streams.append(stream)
        process = subprocess.Popen(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
        processes.append(process)
        return process

    def listening(port):
        with socket.socket() as sock:
            return sock.connect_ex(('127.0.0.1', port)) == 0

    try:
        for name, port, target in [('nginx-gateway', 8080, 80), ('grafana', 3001, 3000), ('prometheus', 9090, 9090)]:
            if listening(port):
                raise RuntimeError('Porta ' + str(port) + ' ocupada. Encerre o acesso anterior e execute show novamente.')
            process = start(['kubectl', '--context', PROFILE, '-n', NAMESPACE, 'port-forward',
                             'service/' + name, str(port) + ':' + str(target), '--address=127.0.0.1'], name + '.log')
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError('Falha ao abrir ' + name + '. Consulte .local/k8s/' + name + '.log.')
                if listening(port):
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError('Timeout ao abrir ' + name)
        dashboard = start(['minikube', '-p', PROFILE, 'dashboard', '--url'], 'dashboard.log')
        urls = ['http://localhost:8080/docs', 'http://localhost:8080/auth/docs',
                'http://localhost:8080/inventory/docs', 'http://localhost:8080/orders/docs',
                'http://localhost:3001/d/delivery-local/delivery?orgId=1', 'http://localhost:9090/targets']
        for _ in range(45):
            match = re.search(r'https?://(?:127\.0\.0\.1|localhost):[^\s\x1b]+', (LOCAL / 'dashboard.log').read_text())
            if match:
                urls.append(match.group().split('#')[0] + '#/deployment?namespace=' + NAMESPACE)
                break
            if dashboard.poll() is not None:
                break
            time.sleep(1)
        else:
            print('Dashboard ainda iniciando. Consulte .local/k8s/dashboard.log.')
        for url in urls:
            webbrowser.open_new_tab(url)
        print('Guias solicitadas ao navegador. Grafana: admin; senha em .local/k8s/credentials.json.')
        print('Mantenha este terminal aberto. Ctrl+C encerra os acessos e preserva o cluster.', flush=True)
        while all(process.poll() is None for process in processes[:3]):
            time.sleep(1)
        raise RuntimeError('Um acesso foi encerrado. Execute show novamente.')
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for stream in streams:
            stream.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['doctor', 'secrets', 'up', 'build', 'deploy', 'verify', 'show', 'status', 'access', 'stop'])
    parser.add_argument('service', nargs='?', choices=['api', 'grafana', 'prometheus'], default='api')
    parser.add_argument('--cpus', default='4'); parser.add_argument('--memory', default='6144')
    args = parser.parse_args()
    if args.action == 'doctor': doctor()
    elif args.action == 'secrets': prepare_secrets()
    elif args.action == 'up':
        doctor()
        run(['minikube', 'start', '-p', PROFILE, '--driver=docker', '--cpus=' + args.cpus, '--memory=' + args.memory, '--disk-size=20g'])
        run(['minikube', '-p', PROFILE, 'addons', 'enable', 'ingress'])
        run(['kubectl', '--context', PROFILE, '-n', 'ingress-nginx', 'rollout', 'status', 'deployment/ingress-nginx-controller', '--timeout=300s'])
        deploy(build_images())
    elif args.action == 'build': build_images()
    elif args.action == 'deploy':
        path = LOCAL / 'image-tag'
        if not path.exists(): raise RuntimeError('Execute up ou build antes do deploy.')
        deploy(path.read_text().strip())
    elif args.action == 'verify': verify_and_record()
    elif args.action == 'show': show()
    elif args.action == 'status': kube('get', 'pods,deployments,statefulsets,services,ingresses,pvc', '-o', 'wide')
    elif args.action == 'access':
        service, local, remote = {'api': ('nginx-gateway', 8080, 80), 'grafana': ('grafana', 3001, 3000), 'prometheus': ('prometheus', 9090, 9090)}[args.service]
        print('Acesse http://localhost:' + str(local) + '. Ctrl+C encerra apenas este acesso.', flush=True)
        kube('port-forward', 'service/' + service, str(local) + ':' + str(remote), '--address=127.0.0.1')
    elif args.action == 'stop': run(['minikube', '-p', PROFILE, 'stop'])


if __name__ == '__main__':
    try: main()
    except KeyboardInterrupt: sys.exit(130)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        print('ERRO: ' + str(error), file=sys.stderr); sys.exit(1)
