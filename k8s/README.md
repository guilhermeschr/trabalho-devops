# Trabalho Prático 3 — Kubernetes local

Esta é a implementação do Trabalho Prático 3 do sistema de delivery. A aplicação roda no
perfil Minikube **delivery-preview**, namespace **delivery-local**. Nenhum comando
precisa de uma conta em nuvem. Os comandos abaixo são executados na raiz desta cópia.

## 1. Pré-requisitos

- Docker Desktop instalado e **aberto**, com containers Linux.
- Minikube e kubectl instalados.
- Python 3.10+ e Node.js 24+.
- Internet para baixar dependências e imagens na primeira execução.
- Como ponto de partida, 4 CPUs e 6 GiB de memória disponíveis para o Minikube.
  Uma máquina com 16 GiB de RAM é recomendável para executar o conjunto com folga.
  É possível ajustar os recursos; confirme que o Docker Desktop tem esse limite disponível.

No macOS, se você já usa Homebrew:

```bash
brew install minikube kubectl python node@24
```

O Node 24 precisa estar no PATH. Confirme com `node --version`.
Docker Desktop: https://docs.docker.com/desktop/setup/install/mac-install/
Minikube: https://minikube.sigs.k8s.io/docs/start/
Kubectl: https://kubernetes.io/docs/tasks/tools/

```bash
python3 scripts/k8s-local.py doctor
```

Esse comando apenas verifica as ferramentas e o Docker. Não instala programas.

## 2. Iniciar a aplicação completa

```bash
python3 scripts/k8s-local.py up
```

O processo:

1. Cria/inicia o perfil Minikube dedicado e habilita o Ingress.
2. Constrói as quatro imagens Docker dentro do Minikube, na arquitetura da máquina.
3. Gera credenciais locais aleatórias e as mantém em `.local/k8s/`, fora do Git.
4. Cria os seis PostgreSQL e o RabbitMQ, com armazenamento persistente.
5. Executa os Jobs de migração de Auth, Produtos e Pedidos, um de cada vez.
6. Aplica os Deployments, com duas réplicas por microsserviço.
7. Inicia o gateway, Prometheus e Grafana e aguarda os recursos ficarem prontos.

O Inventory usa Flyway, que coordena as migrações concorrentes por bloqueio no
banco. Os três serviços TypeORM usam `MIGRATIONS_RUN=false` nos Deployments;
suas migrações são executadas antes pelos Jobs. Fora do Kubernetes o padrão
continua sendo executar migrações no startup.

A primeira inicialização pode demorar devido ao download de imagens e dependências.
Se falhar, corrija a causa indicada e execute novamente; as credenciais e volumes são preservados.

Para usar uma alocação diferente:

```bash
python3 scripts/k8s-local.py up --cpus 4 --memory 7168
```

Não é necessário instalar Java/Maven no computador para esse comando: o Dockerfile
compila o Inventory usando Maven e Java 21.

## 3. Abrir a aplicação e os painéis

Depois de `up` e `verify`, abra todas as guias de apresentação com:

```bash
python3 scripts/k8s-local.py show
```

O comando mantém os acessos na interface de loopback, abre os quatro Swagger,
Grafana, Prometheus e Kubernetes Dashboard no navegador padrão. Mantenha o
terminal aberto; Ctrl+C encerra os acessos e preserva o cluster. Se uma porta
estiver ocupada, encerre o acesso anterior e tente novamente. Não execute `show`
ao mesmo tempo que os comandos `access` abaixo nas mesmas portas.

No macOS, `bash iniciar-kubernetes.command` executa as três etapas (`up`, `verify`
e `show`). O script só abre a apresentação se implantação e verificação passarem.


Abra um terminal por acesso e mantenha o comando em execução:

```bash
python3 scripts/k8s-local.py access api
```

| Página | Endereço |
|---|---|
| Swagger de Produtos | http://localhost:8080/docs |
| Swagger de Auth | http://localhost:8080/auth/docs |
| Swagger de Inventory | http://localhost:8080/inventory/docs |
| Swagger de Pedidos | http://localhost:8080/orders/docs |

```bash
python3 scripts/k8s-local.py access grafana
```

Grafana: http://localhost:3001. O usuário é `admin`; veja a senha local:

```bash
python3 -c 'import json; print(json.load(open(".local/k8s/credentials.json"))["grafana"]["password"])'
```

Entre em **Dashboards → Delivery → Delivery — Kubernetes local**. O dashboard é
provisionado automaticamente e mostra disponibilidade por pod, requisições,
erros, latência, CPU e memória. Gere tráfego com a verificação da próxima seção.

```bash
python3 scripts/k8s-local.py access prometheus
```

Prometheus: http://localhost:9090. Em **Status → Target health**, devem aparecer
duas réplicas de cada serviço com coleta ativa, além do próprio Prometheus.

O acesso `api` encaminha ao gateway para facilitar abrir o Swagger sem alterar DNS.
A verificação automatizada usa o **Ingress Controller** e envia `Host: delivery.local`,
portanto também testa a entrada exigida no trabalho.

Para abrir a aplicação pelo próprio Ingress no navegador, adicione
`127.0.0.1 delivery.local` ao arquivo hosts da sua máquina e execute:

```bash
kubectl --context delivery-preview -n ingress-nginx port-forward service/ingress-nginx-controller 8081:80
```

Acesse http://delivery.local:8081/docs. O port-forward evita diferenças de rede do
Docker Desktop no Mac. Não é necessário contratar domínio ou configurar DNS público.

## 4. Verificar o trabalho completo

```bash
python3 scripts/k8s-local.py verify
```

O verificador cria dados de teste com identificadores únicos e exige:

- Pelo menos duas réplicas prontas em cada um dos quatro Deployments, rollout
  atualizado e imagens identificadas pelo conteúdo do código deste checkout.
- Cadastro e login reais, JWT e fluxo completo de produto, estoque e pedido pelo Ingress.
- Conclusão idempotente de pedido e convergência das projeções CQRS.
- Doze alterações sucessivas de produto preservando a última versão projetada.
- Dez pedidos concorrentes, com saldo final correto.
- Bloqueio de rotas internas e de métricas na entrada pública.
- Swagger UI e JSON dos quatro serviços.
- Pelo menos oito targets de aplicação `UP` no Prometheus.
- Grafana saudável.

Se qualquer condição falhar, o comando termina com erro. A existência dos arquivos
não é tratada como prova de que o ambiente está funcionando.

## 5. Organização dos arquivos

| Diretório | Responsabilidade |
|---|---|
| `k8s/auth/` | Deployment, Service, ConfigMap, exemplo de Secret, Ingress e Job de migração |
| `k8s/products/` | Mesmos recursos para Produtos |
| `k8s/inventory/` | Recursos do Inventory; migrações coordenadas pelo Flyway |
| `k8s/orders/` | Recursos de Pedidos e Job de migração |
| `k8s/databases/` | Seis PostgreSQL independentes, cada um com StatefulSet, Service, configuração, exemplo de Secret e PVC |
| `k8s/rabbitmq/` | Broker, permissões por serviço, configuração e persistência |
| `k8s/gateway/` | Nginx com as mesmas regras públicas da aplicação e Ingress de fallback |
| `k8s/monitoring/` | Prometheus, Grafana, dashboard, alertas, PVCs e RBAC |
| `scripts/k8s-local.py` | Inicialização, imagens, deploy, acesso e verificação |
| `.github/workflows/kubernetes.yml` | Testes, integração Minikube e CD local opcional |

Há um `kustomization.yaml` por conjunto. Kustomize já vem no kubectl; não é
necessário instalar Helm. `kubectl kustomize k8s` permite revisar o conjunto.
Os Jobs são aplicados separadamente, antes dos Deployments.

Os arquivos `secret.example.yaml` são modelos explicativos. Não os aplique com
`kubectl apply -R -f k8s`, pois contêm placeholders. Use o script ou os conjuntos
Kustomize. O script transforma as credenciais locais em Secrets Kubernetes reais.

**Não apague `.local/k8s/` enquanto quiser reutilizar os dados persistidos.**
Ela contém as credenciais usadas na criação dos bancos e do Grafana. Gere suas
próprias credenciais ao extrair a cópia; não compartilhe essa pasta com colegas.

## 6. Como os componentes se comunicam

- A entrada HTTP chega ao Ingress e é encaminhada ao Nginx.
- O Nginx seleciona o Service do microsserviço e preserva as regras de segurança.
- Cada Service tem endereço estável e encaminha chamadas aos pods disponíveis.
- Pedidos chama `products-service:3000` e `inventory-service:3000` por REST interno.
- Cada microsserviço usa somente seus bancos.
- Produtos e Inventory publicam a Outbox no RabbitMQ e atualizam seus bancos de leitura.
- A entrega de eventos é pelo menos uma vez. Duplicatas são esperadas; versões das
  projeções e marcação idempotente evitam aplicar novamente ou voltar ao estado antigo.
- O Prometheus descobre os pods diretamente pela API Kubernetes, com permissão
  apenas para listar/observar pods deste namespace, e usa tokens exclusivos para métricas.

As duas réplicas não significam duas cópias do banco: ambas compartilham os bancos
do seu microsserviço. PostgreSQL/RabbitMQ têm uma instância cada nesta atividade local.
Isso não configura alta disponibilidade dos dados nem tolerância à falha do computador.

## 7. Atualizar, inspecionar e parar

Depois de modificar código, `up` reconstrói as imagens e atualiza o ambiente.
As tags são calculadas a partir do conteúdo da aplicação para evitar reutilizar
acidentalmente uma imagem antiga. Também é possível separar as etapas:

```bash
python3 scripts/k8s-local.py build
python3 scripts/k8s-local.py deploy
python3 scripts/k8s-local.py status
```

O deploy executa rollouts explícitos para que mudanças de ConfigMap e Secret
sejam carregadas. O uso de `subPath` em alguns arquivos de configuração requer
reiniciar o pod para reler o arquivo. Não se promete atualização sem interrupção
para os componentes de instância única.

Logs e diagnóstico:

```bash
kubectl --context delivery-preview -n delivery-local logs deployment/inventory-service --tail=100
kubectl --context delivery-preview -n delivery-local logs job/products-migrate
kubectl --context delivery-preview -n delivery-local get events --sort-by=.lastTimestamp
kubectl --context delivery-preview -n delivery-local describe pod NOME_DO_POD
```

| Sintoma | Verificação |
|---|---|
| `Pending` | CPU/memória disponíveis e estado dos PVCs |
| `ImagePullBackOff` | Imagem local presente no perfil correto; execute `build` e `deploy` |
| `CrashLoopBackOff` | Logs, credenciais, dependências e resultado dos Jobs |
| `401` no Prometheus | Token de métricas do pod e Secret `metrics-tokens` |
| `404` no Ingress | Cabeçalho `Host: delivery.local` e Ingress Controller pronto |
| Porta local ocupada | Encerre o port-forward anterior ou use outra porta manualmente |

Para pausar e manter os dados:

```bash
python3 scripts/k8s-local.py stop
```

`minikube delete -p delivery-preview` exclui o cluster e os dados dos PVCs. Use
somente quando quiser descartar este ambiente de testes. O script não executa essa exclusão.

## 8. CI/CD

O workflow T3 é adicional aos workflows já existentes do Inventory e de Produtos.
Ele não modifica nem aciona por conta própria os serviços já hospedados no Render.

1. CI executa tipagem e testes com cobertura dos três serviços Node e `mvn verify`
   do Inventory, incluindo integração com Docker/Testcontainers.
2. Executa os testes das configurações e gera relatórios.
3. Cria um Minikube temporário no runner GitHub, constrói as quatro imagens e
   executa a verificação completa do cluster. Evidências sem credenciais são anexadas.
4. Opcionalmente, após aprovação dessas etapas, faz CD para um runner local
   dedicado com labels `self-hosted` e `delivery-preview`.

Para ativar o CD local, o responsável precisa registrar esse runner no GitHub e
configurar `K8S_LOCAL_DEPLOY_ENABLED=true` em Variables do repositório. Ele só
executa em pushes de `main` ou `develop` após os testes. Não é necessário ativá-lo
para executar o trabalho manualmente. O runner precisa ter as mesmas ferramentas
locais e acesso ao Docker; preserve a pasta `.local/k8s/` desse checkout.

Um runner hospedado do GitHub não acessa automaticamente o Minikube do seu Mac.
O runner local é uma forma explícita de fornecer esse acesso. Use apenas para
código confiável do grupo. Registro do runner e ativação remota não foram realizados
pela criação desta cópia.

## 9. Divisão sugerida e apresentação

Você pode estudar e assumir `k8s/inventory/` e `k8s/databases/inventory-*/`.
Os demais integrantes podem assumir as pastas de seus microsserviços. Combinar
alterações de nomes, portas e credenciais antes de integrar.

Roteiro de demonstração:

1. Execute `status` e mostre dois pods prontos de cada microsserviço.
2. Execute `verify` e apresente o fluxo completo pelo Ingress.
3. Abra o Grafana e mostre tráfego dos quatro serviços e disponibilidade dos pods.
4. Exclua um pod de aplicação e observe a recuperação pelo Deployment:

```bash
kubectl --context delivery-preview -n delivery-local get pods -l app=inventory-service
kubectl --context delivery-preview -n delivery-local delete pod NOME_DE_UM_POD_DO_INVENTORY
kubectl --context delivery-preview -n delivery-local get pods -l app=inventory-service -w
```

5. Mostre os ConfigMaps, os nomes dos Secrets (sem exibir seus valores), o Ingress
   e os PVCs. Explique a diferença entre configuração, credencial, Service e pod.

Consulte `VALIDACAO.md` para distinguir verificações executadas, a demonstração
anterior e as etapas que precisam ser repetidas no ambiente final. O resultado
atual de `verify` fica em `.local/k8s/verification.json`, com data, perfil, commit,
estado da árvore Git e resumo dos recursos, sem valores de credenciais. Cada
execução substitui o relatório anterior; uma falha ou interrupção registra
`failed`, nunca mantém um sucesso antigo. O relatório é evidência do estado
observado, não garantia de disponibilidade posterior. Em uma cópia extraída de
ZIP sem Git, commit e estado da árvore ficam `null`; use o bundle Git para
preservar o histórico da entrega.

Para revisar e preparar o envio ao repositório, consulte [ENTREGA.md](ENTREGA.md).
