# Entrega do Trabalho Prático 3

Esta implementação parte da `main` do repositório
`guilhermeschr/trabalho-devops`, commit
`6e77dacc9d53e0975dc7456f6279f023f119a7cf`. A branch de entrega é
`feature/kubernetes-entrega`. Não exige substituir o CI/CD T2 do Inventory
ou de Produtos. O perfil técnico `delivery-preview` foi preservado por
compatibilidade com os scripts; ele executa o conjunto completo do T3.

## Correspondência com o enunciado

| Requisito | Implementação | Como demonstrar |
|---|---|---|
| Aplicação completa no Minikube | Auth, Produtos, Inventory, Pedidos e dependências | `up` e `verify` |
| Manifests por microsserviço | `k8s/{auth,products,inventory,orders}/` | Deployment, Service, ConfigMap, Secret de exemplo e Ingress em cada pasta |
| Configuração externa e dados sensíveis | ConfigMaps e Secrets gerados fora do Git | Inspecionar os nomes dos recursos, sem exibir os valores |
| Mínimo de duas réplicas | `replicas: 2` e probes em cada Deployment | `status` e Kubernetes Dashboard |
| Prometheus e Grafana no cluster | `k8s/monitoring/`, datasource e dashboard provisionados | Oito pods coletados e gráficos de tráfego |
| CI/CD mantido | Novo `kubernetes.yml` além dos workflows T2 existentes | Testes, integração Minikube e CD local condicionado a runner |
| Instruções e execução na avaliação | `k8s/README.md` e inicializador macOS | Ambiente local ativo durante a apresentação |

O modo `inventory-only` é opcional para estudo individual. A entrega e a
avaliação do enunciado utilizam o conjunto completo.

## Executar a versão que será enviada

Em um checkout da branch de entrega, com Docker Desktop aberto:

```bash
python3 scripts/k8s-local.py doctor
python3 scripts/k8s-local.py up
python3 scripts/k8s-local.py verify
python3 scripts/k8s-local.py show
```

No macOS, `bash iniciar-kubernetes.command` executa `up`, `verify` e `show`.
Consulte os pré-requisitos e portas no [guia](README.md). O acesso depende
apenas da máquina local; não cria uma conta Kubernetes online.

Uma execução aprovada de `verify` gera `.local/k8s/verification.json`.
O relatório identifica o commit e informa se a árvore Git estava limpa.
Repita a verificação após alterar código ou configuração. O verificador rejeita
imagens antigas e rollouts incompletos. Sem metadados Git (por exemplo, um ZIP),
o relatório registra commit e estado da árvore como `null`. Para confirmar o
CI, acompanhe a execução real do workflow depois de publicar a branch.
Não trate uma execução local ou os testes estáticos como aprovação do CI.

## Revisão antes de publicar

```bash
git status --short --branch
git log --oneline main..HEAD
git diff --stat main...HEAD
git diff --check main...HEAD
```

Não adicione `.local/`, `.env`, senhas, tokens ou manifests de Secrets reais.
Os exemplos `secret.example.yaml` usam somente `GENERATED_LOCALLY`.

A publicação deve ser feita para a branch `feature/kubernetes-entrega` do
repositório autorizado, depois de conferir `git remote -v`. A integração
com `develop` ou `main` deve ser revisada pelo grupo. Publicar a branch não
registra um runner local nem configura Variables ou Secrets do GitHub.
A configuração opcional do CD local está no guia de execução.

O [registro de validação](VALIDACAO.md) distingue os testes já executados
na preparação, a demonstração anterior e as verificações ainda pendentes.

## Importar o bundle no clone existente

O arquivo `trabalho-devops-kubernetes-entrega.bundle` preserva os commits da
entrega e depende do commit base já existente no repositório. Baixe-o, depois
execute no clone local, com a árvore de trabalho limpa:

```bash
git fetch origin
git bundle verify /caminho/trabalho-devops-kubernetes-entrega.bundle
git fetch /caminho/trabalho-devops-kubernetes-entrega.bundle feature/kubernetes-entrega
git switch -c feature/kubernetes-entrega FETCH_HEAD
```

Se essa branch já existir no clone, revise-a antes de integrar; não force a
substituição. O ZIP é uma alternativa para consultar os arquivos, mas não
carrega o histórico Git. Nenhum desses comandos faz push ou merge.
