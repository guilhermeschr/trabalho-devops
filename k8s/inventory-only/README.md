# Executar somente o Inventory

Este modo cria o perfil separado **inventory-preview**. Ele executa apenas:

- Duas réplicas do Inventory Java.
- PostgreSQL de escrita e PostgreSQL de leitura do Inventory.
- RabbitMQ com usuário de aplicação somente para Inventory.
- Gateway Nginx e Ingress, sem rotas para os demais microsserviços.
- Prometheus e Grafana com dashboard exclusivo de Estoque.

**Não inicia Auth, Produtos nem Pedidos. Não altera os outros perfis Minikube.**
O código de negócio dos microsserviços não foi alterado para criar este modo.

## Iniciar e abrir no Mac

Pré-requisitos: Docker Desktop instalado, Minikube, kubectl e Python 3.10+.
Não precisa de Node.js, Java ou Maven instalados no Mac: o Dockerfile compila o Java.

Abra um terminal na raiz desta cópia e execute:

```bash
bash iniciar-inventory.command
```

Ou execute as etapas separadamente:

```bash
python3 scripts/inventory-local.py up
python3 scripts/inventory-local.py verify
python3 scripts/inventory-local.py show
```

`up` abre o Docker Desktop no macOS se ele estiver instalado e parado, aguarda a
inicialização, prepara um Minikube com 2 CPUs/4 GiB, constrói **somente** a imagem
do Inventory e aplica o conjunto exclusivo. O Flyway prepara os dois bancos.
O primeiro build pode demorar para baixar dependências. Se outro perfil já estiver
rodando, ele continua intacto, mas também consome memória do Docker.

`verify` exige duas réplicas prontas, valida o Swagger pelo Ingress e o bloqueio
de rotas internas, adiciona estoque, realiza cinco adições concorrentes e aguarda
saldo projetado 25. Também verifica a coleta das duas réplicas e a saúde do Grafana.
Cria um UUID de produto fictício para esse teste; não depende do serviço Produtos.

`show` abre três abas no navegador:

| Tela | Endereço |
|---|---|
| Swagger do Inventory | http://localhost:8082/inventory/docs |
| Grafana, dashboard de Estoque | http://localhost:3002/d/inventory-local/inventory?orgId=1&kiosk |
| Painel Kubernetes | URL local gerada pelo comando dashboard |

No Grafana, entre com usuário `admin` e a senha exibida no terminal. Depois do
login, o dashboard fica em **Dashboards → Delivery → Inventory — Estoque em Kubernetes**.
Os gráficos exibem dados reais após executar o teste, não valores simulados.
Aguarde aproximadamente 30 segundos para formar as primeiras taxas nos gráficos.

O terminal também mostra um JWT de desenvolvimento válido por uma hora. Para
experimentar chamadas no Swagger, copie o JWT para **Authorize**. A assinatura é
feita localmente com a chave desse ambiente; JWT continua obrigatório nas rotas.
Nenhum Auth é iniciado e não foi criado um bypass de autenticação no Java.

Mantenha o terminal aberto para manter os acessos. Ctrl+C encerra somente os
port-forwards e o processo de acesso ao dashboard; o cluster continua rodando.
Para reabrir as abas:

```bash
python3 scripts/inventory-local.py show
```

Para consultar ou pausar somente este ambiente:

```bash
python3 scripts/inventory-local.py status
python3 scripts/inventory-local.py stop
```

Credenciais e logs ficam em `.local/inventory/`, ignorada pelo Git e pelo Docker.
Não apague as credenciais enquanto quiser reutilizar os bancos persistidos.
As portas 8082, 3002 e 9092 precisam estar livres. Prometheus também pode ser
consultado em http://localhost:9092 enquanto `show` estiver ativo.

## Validação da preparação

- Quatro testes automatizados do isolamento, configuração e geração de JWT aprovados.
- Manifests e configurações de monitoramento validados estaticamente.
- O comando de execução foi tentado no ambiente de preparação e interrompeu com
  `Ferramentas ausentes: docker, minikube, kubectl`.
- Este ambiente não acessa o Mac do usuário. **O cluster e as abas não foram
  iniciados no Mac a partir desta conversa.** A execução real ocorre quando o
  usuário roda o inicializador acima.

O modo completo anterior continua disponível no seu próprio inicializador;
não execute `iniciar-kubernetes.command` se quiser iniciar apenas Inventory.
