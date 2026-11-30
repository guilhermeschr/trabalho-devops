# Registro de validação — Trabalho Prático 3

Versão de entrega preparada em 26/11/2026 na branch
`feature/kubernetes-entrega`, baseada na `main` do repositório
`guilhermeschr/trabalho-devops`, commit `6e77dac`.

## Verificações repetidas em 26/11/2026

| Verificação | Resultado |
|---|---|
| Instalação npm e lockfile | `npm ci` aprovado |
| Tipagem dos três serviços Node | Aprovada |
| Auth | 54 testes aprovados, com cobertura |
| Produtos | 76 testes aprovados, com cobertura |
| Pedidos | 84 testes aprovados, com cobertura |
| Builds dos três serviços Node | Aprovados |
| Testes Python | 44 aprovados; inclui manifests, credenciais, modo isolado e relatório de sucesso/falha/interrupção e rejeição de imagens antigas |
| Kustomize | Conjuntos completo e Inventory isolado renderizados |
| Schema Kubernetes | 96 recursos estáticos/Jobs válidos; nenhum erro no kubeconform |
| Prometheus | Configuração válida e seis regras aprovadas pelo promtool |
| Grafana | Dashboard JSON válido |
| GitHub Actions | Workflow Kubernetes aprovado pelo actionlint |
| Sintaxe | Script Python e inicializador macOS aprovados |
| Revisão de entrega | Diff sem erros de espaços; credenciais geradas excluídas do versionamento |

Os **214 testes Node** passaram com os limiares de cobertura dos serviços.
O verificador `doctor` confirmou que este ambiente de preparação não tem
Docker e Minikube disponíveis. O kubectl fornecido para validação estática
não representa acesso ao cluster do usuário.

O Maven/Java 21 foi novamente acionado, mas não conseguiu baixar o parent POM
Spring Boot devido à resolução de rede neste ambiente. Portanto, o build e os
testes Java **não foram revalidados nesta data**. Nenhum arquivo da aplicação
Java foi alterado para contornar essa limitação. O workflow executa `mvn verify`
com Docker, incluindo Testcontainers e JaCoCo; essa execução ainda precisa
ser observada no GitHub ou na máquina de avaliação.

## Histórico da preparação e da demonstração anterior

Em 23/11/2026, foram executados na preparação 237 testes unitários dos
microsserviços (incluindo 23 de Inventory), builds Node e JAR Java e verificações
de configuração. O Mockito foi pré-carregado como agente no ambiente restrito;
essa adaptação não faz parte do projeto. Os testes com Testcontainers não
foram executados naquela preparação.

Na demonstração posterior pelo navegador do usuário, o cluster Minikube
`inventory-preview`, namespace `delivery-browser`, foi observado com:

- Duas réplicas prontas de cada um dos quatro microsserviços.
- Bancos e RabbitMQ ativos; Jobs de migração concluídos.
- Fluxo completo pelo Service do gateway, com cadastro, JWT, produto, estoque,
  pedido e conclusão idempotente.
- Dez pedidos concorrentes com saldo correto e projeção de produto preservada.
- Oito pods de aplicação coletados no Prometheus.
- Swagger dos quatro serviços e dashboard Grafana abertos.

Essa demonstração compilou o código em Jobs e usou artefatos em PVC, acessando
as páginas pelo proxy da API Kubernetes. **Ela não valida o build das imagens
Docker nem o caminho pelo Ingress do procedimento definitivo.** Não há
revalidação do estado atual desse cluster em 26/11/2026, pois a conexão ao
navegador do usuário não está disponível nesta sessão.

## Etapas necessárias para fechar a execução definitiva

No computador de avaliação, execute o procedimento versionado:

```bash
python3 scripts/k8s-local.py up
python3 scripts/k8s-local.py verify
python3 scripts/k8s-local.py show
```

O primeiro comando constrói as quatro imagens Docker e implanta o conjunto
versionado no perfil `delivery-preview`, namespace `delivery-local`. O segundo
exige fluxo real pelo Ingress, duas réplicas prontas, concorrência, Swagger,
Prometheus e Grafana. Ele grava um relatório novo, inclusive em caso de falha.
O terceiro abre as guias e mantém os acessos locais enquanto o terminal estiver
aberto. Execute também `mvn -f services/inventory/pom.xml verify` com JDK 21,
Maven e Docker, ou acompanhe essa etapa no CI.

O workflow remoto, o registro de runner e o CD automático não foram executados
ou habilitados nesta preparação. Nenhum push ou merge foi realizado. O código
está preparado para revisão e envio; a execução definitiva acima permanece
pendente e não deve ser apresentada como aprovada por este registro.
