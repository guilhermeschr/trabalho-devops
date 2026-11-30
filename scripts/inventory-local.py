#!/usr/bin/env python3
"""Executa somente Inventory e suas dependências em um perfil Minikube dedicado."""
import argparse, base64, concurrent.futures, hashlib, hmac, importlib.util, json, os, re, secrets, shutil, socket, subprocess, sys, time, uuid, webbrowser
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('delivery_helpers', ROOT / 'scripts/k8s-local.py')
helper = importlib.util.module_from_spec(spec); spec.loader.exec_module(helper)
PROFILE = 'inventory-preview'
LOCAL = ROOT / '.local' / 'inventory'
helper.PROFILE = PROFILE; helper.LOCAL = LOCAL
run = helper.run; kube = helper.kube
DATABASES = ('inventory-write', 'inventory-read')
DEPLOYMENTS = ('inventory-service', 'nginx-gateway', 'prometheus', 'grafana')


def credentials():
    path = LOCAL / 'credentials.json'
    if path.exists(): value = json.loads(path.read_text())
    else:
        value = {'jwt': secrets.token_hex(32), 'internal': secrets.token_hex(32), 'metrics': secrets.token_hex(32),
                 'databases': {db: secrets.token_hex(24) for db in DATABASES},
                 'rabbit': {user: secrets.token_hex(24) for user in ('admin', 'inventory')},
                 'grafana': secrets.token_urlsafe(24)}
        helper.save_private(path, value)
    objects = []
    def add(name, data):
        objects.append({'apiVersion':'v1','kind':'Secret','metadata':{'name':name,'namespace':helper.NAMESPACE},'type':'Opaque','stringData':data})
    for db in DATABASES: add(db+'-db-secret', {'POSTGRES_PASSWORD': value['databases'][db]})
    add('inventory-secret', {'JWT_SECRET':value['jwt'],'INTERNAL_SERVICE_TOKEN':value['internal'],'METRICS_TOKEN':value['metrics'],
                            'INVENTORY_WRITE_DB_PASSWORD':value['databases']['inventory-write'],
                            'INVENTORY_READ_DB_PASSWORD':value['databases']['inventory-read'],
                            'RABBITMQ_URL':'amqp://inventory:'+value['rabbit']['inventory']+'@rabbitmq:5672/%2F'})
    regex = r'^(delivery\.events|inventory\.read\.projector)$'
    definitions = {'users':[{'name':user,'password_hash':helper.rabbit_hash(password),'hashing_algorithm':'rabbit_password_hashing_sha256',
                            'tags':'administrator' if user=='admin' else ''} for user,password in value['rabbit'].items()],
                   'vhosts':[{'name':'/'}], 'permissions':[{'user':user,'vhost':'/','configure':'.*' if user=='admin' else regex,
                                                        'write':'.*' if user=='admin' else regex,'read':'.*' if user=='admin' else regex} for user in value['rabbit']]}
    add('rabbitmq-secret', {'definitions.json':json.dumps(definitions)})
    add('metrics-tokens', {'inventory':value['metrics']})
    add('grafana-secret', {'GF_SECURITY_ADMIN_USER':'admin','GF_SECURITY_ADMIN_PASSWORD':value['grafana']})
    helper.save_private(LOCAL/'secrets.json', {'apiVersion':'v1','kind':'List','items':objects})
    return value


def doctor():
    missing = [tool for tool in ('docker','minikube','kubectl') if not shutil.which(tool)]
    if missing: raise RuntimeError('Ferramentas ausentes: '+', '.join(missing))
    try: run(['docker','info'],capture=True,stderr=subprocess.PIPE)
    except subprocess.CalledProcessError:
        if sys.platform != 'darwin': raise RuntimeError('Inicie o Docker antes de continuar.')
        run(['open','-a','Docker'])
        for _ in range(60):
            result=subprocess.run(['docker','info'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            if result.returncode==0: break
            time.sleep(2)
        else: raise RuntimeError('Docker ainda indisponível. Conclua sua inicialização e execute novamente.')


def build():
    digest=hashlib.sha256()
    for path in sorted((ROOT/'services/inventory').rglob('*')):
        if path.is_file() and 'target' not in path.parts:
            digest.update(str(path.relative_to(ROOT)).encode()); digest.update(path.read_bytes())
    tag=digest.hexdigest()[:12]
    run(['minikube','-p',PROFILE,'image','build','-t','delivery/inventory:'+tag,'-f','services/inventory/Dockerfile','.'])
    LOCAL.mkdir(parents=True,exist_ok=True)
    (LOCAL/'image-tag').write_text(tag+'\n')
    return tag


def deploy(tag):
    kube('apply','-f','k8s/inventory-only/namespace.yaml')
    credentials(); kube('apply','-f',str(LOCAL/'secrets.json'))
    kube('apply','-f','k8s/inventory/configmap.yaml')
    for db in DATABASES: kube('apply','-k','k8s/databases/'+db)
    kube('apply','-k','k8s/rabbitmq')
    for name in (*[db+'-db' for db in DATABASES],'rabbitmq'):
        kube('rollout','status','statefulset/'+name,'--timeout=300s')
    text=run(['kubectl','kustomize','k8s/inventory-only'],capture=True).stdout
    text=text.replace('image: delivery/inventory:local','image: delivery/inventory:'+tag)
    rendered=LOCAL/'rendered.yaml';rendered.write_text(text)
    kube('apply','-f',str(rendered))
    for name in DEPLOYMENTS: kube('rollout','restart','deployment/'+name)
    for name in DEPLOYMENTS: kube('rollout','status','deployment/'+name,'--timeout=360s')


def token(value):
    def encode(obj): return base64.urlsafe_b64encode(json.dumps(obj,separators=(',',':')).encode()).rstrip(b'=')
    message=encode({'alg':'HS256','typ':'JWT'})+b'.'+encode({'sub':str(uuid.uuid4()),'email':'inventory-demo@example.com','iat':int(time.time()),'exp':int(time.time())+3600})
    signature=base64.urlsafe_b64encode(hmac.new(value['jwt'].encode(),message,hashlib.sha256).digest()).rstrip(b'=')
    return (message+b'.'+signature).decode()


def api(base,path,method='GET',body=None,jwt=None,host=None):
    headers={'Content-Type':'application/json'}
    if jwt:headers['Authorization']='Bearer '+jwt
    if host:headers['Host']=host
    request=Request(base+path,data=json.dumps(body).encode() if body is not None else None,headers=headers,method=method)
    try:
        with urlopen(request,timeout=15) as response:status=response.status;raw=response.read().decode()
    except HTTPError as response:status=response.code;raw=response.read().decode()
    try:value=json.loads(raw)
    except json.JSONDecodeError:value=raw
    return status,value


def require(condition,message):
    if not condition:raise RuntimeError(message)


def verify():
    # Refuse to call this an Inventory-only environment if unrelated application pods exist.
    pods=json.loads(kube('get','pods','-o','json',capture=True).stdout)['items']
    names=[pod['metadata']['labels'].get('app','') for pod in pods]
    require(not any(name in names for name in ('auth-service','products-service','orders-service')),'Há microsserviços de terceiros neste perfil; verifique o contexto antes de continuar.')
    ready=sum(pod['metadata']['labels'].get('app')=='inventory-service' and any(c['type']=='Ready' and c['status']=='True' for c in pod.get('status',{}).get('conditions',[])) for pod in pods)
    require(ready>=2,'O Inventory ainda não tem duas réplicas prontas.')
    value=credentials(); jwt=token(value)
    with helper.forward('ingress-nginx-controller',80,'ingress-nginx') as base:
        call=lambda path,method='GET',body=None,auth=None:api(base,path,method,body,auth,'inventory.local')
        status,_=call('/inventory/docs');require(status==200,'Swagger UI indisponível no Ingress.')
        status,document=call('/inventory/docs-json');require(status==200 and 'paths' in document,'OpenAPI indisponível.')
        for path in ('/api/v1/inventory/'+str(uuid.uuid4()),):require(call(path)[0]==401,'JWT deveria ser obrigatório.')
        require(call('/internal/v1/inventory/debit','POST',{})[0]==404,'Rota interna exposta pelo gateway.')
        require(call('/actuator/prometheus')[0]==404,'Métricas expostas pelo gateway.')
        product_id=str(uuid.uuid4())
        status,result=call('/api/v1/inventory','POST',{'productId':product_id,'quantity':20},jwt)
        require(status==200,'Falha na adição de estoque: '+str(result))
        def add(_):return call('/api/v1/inventory','POST',{'productId':product_id,'quantity':1},jwt)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            for status,result in pool.map(add,range(5)):require(status==200,'Falha em adição concorrente: '+str(result))
        for _ in range(60):
            status,result=call('/api/v1/inventory/'+product_id,auth=jwt)
            if status==200 and result.get('availableQuantity')==25:break
            time.sleep(0.5)
        else:raise RuntimeError('Projeção não convergiu para saldo 25: '+str(result))
    with helper.forward('prometheus',9090) as base:
        for _ in range(30):
            status,result=api(base,'/api/v1/targets')
            up=[x for x in result['data']['activeTargets'] if x['labels'].get('job')=='inventory' and x['health']=='up']
            if len(up)>=2:break
            time.sleep(3)
        else:raise RuntimeError('Prometheus não está coletando as duas réplicas.')
    with helper.forward('grafana',3000) as base:
        status,result=api(base,'/api/health');require(status==200 and result.get('database')=='ok','Grafana indisponível.')
    helper.save_private(LOCAL/'demo.json',{'productId':product_id,'availableQuantity':25})
    print('Inventory verificado: duas réplicas, JWT, estoque concorrente, projeção, Ingress, Swagger e métricas. Produto de teste: '+product_id)


def show():
    value=credentials();processes=[];streams=[]
    def start(command,logfile):
        stream=open(LOCAL/logfile,'w');streams.append(stream)
        process=subprocess.Popen(command,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT)
        processes.append(process);return process
    def available(port):
        with socket.socket() as sock:return sock.connect_ex(('127.0.0.1',port))==0
    try:
        for name,port,target in [('nginx-gateway',8082,80),('grafana',3002,3000),('prometheus',9092,9090)]:
            if available(port):raise RuntimeError('A porta '+str(port)+' está ocupada. Encerre o acesso anterior antes de abrir este ambiente.')
            process=start(['kubectl','--context',PROFILE,'-n',helper.NAMESPACE,'port-forward','service/'+name,str(port)+':'+str(target),'--address=127.0.0.1'],name+'.log')
            for _ in range(100):
                if process.poll() is not None:raise RuntimeError('Falha ao abrir '+name+'. Consulte '+str(LOCAL/(name+'.log')))
                if available(port):break
                time.sleep(0.1)
            else:raise RuntimeError('Timeout ao abrir '+name)
        start(['minikube','-p',PROFILE,'dashboard','--url'],'dashboard.log')
        dashboard_url=None
        for _ in range(90):
            text=(LOCAL/'dashboard.log').read_text()
            match=re.search(r'https?://(?:127\.0\.0\.1|localhost):[^\s\x1b]+',text)
            if match:dashboard_url=match.group().split('#')[0]+'#/workloads?namespace='+helper.NAMESPACE;break
            if processes[-1].poll() is not None:break
            time.sleep(1)
        print('\nSwagger: http://localhost:8082/inventory/docs')
        print('Grafana: http://localhost:3002/d/inventory-local/inventory?orgId=1&kiosk')
        print('Grafana — usuário: admin | senha: '+value['grafana'])
        print('JWT de demonstração (válido por uma hora; use no Authorize do Swagger):\n'+token(value))
        urls=['http://localhost:8082/inventory/docs','http://localhost:3002/d/inventory-local/inventory?orgId=1&kiosk']
        if dashboard_url:urls.append(dashboard_url)
        else:print('Painel Kubernetes ainda indisponível; consulte '+str(LOCAL/'dashboard.log'))
        for url in urls:webbrowser.open_new_tab(url)
        print('\nAs abas foram solicitadas ao navegador. Mantenha este terminal aberto. Ctrl+C encerra os acessos e mantém o cluster.',flush=True)
        while all(p.poll() is None for p in processes[:3]):time.sleep(1)
        raise RuntimeError('Um dos acessos foi encerrado. Execute show para abrir novamente.')
    finally:
        for process in processes:
            if process.poll() is None:process.terminate()
        for process in processes:
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:process.kill();process.wait()
        for stream in streams:stream.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['up','verify','show','status','stop'])
    args=parser.parse_args()
    if args.action=='up':
        doctor()
        run(['minikube','start','-p',PROFILE,'--driver=docker','--cpus=2','--memory=4096','--disk-size=15g'])
        run(['minikube','-p',PROFILE,'addons','enable','ingress'])
        run(['kubectl','--context',PROFILE,'-n','ingress-nginx','rollout','status','deployment/ingress-nginx-controller','--timeout=300s'])
        deploy(build())
    elif args.action=='verify':verify()
    elif args.action=='show':show()
    elif args.action=='status':kube('get','pods,deployments,statefulsets,services,ingress,pvc','-o','wide')
    elif args.action=='stop':run(['minikube','-p',PROFILE,'stop'])


if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:sys.exit(130)
    except (RuntimeError,OSError,subprocess.CalledProcessError) as error:
        print('ERRO: '+str(error),file=sys.stderr);sys.exit(1)
