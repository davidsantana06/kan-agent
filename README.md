# kan-agent

Conecta agentes de IA de linha de comando a uma instância auto-hospedada do [Kan.bn](https://kan.bn). Nesta versão, os agentes são o Codex e o Antigravity CLI (`agy`).

## Visão geral

O executor (`kan_agent.py`) consulta o Kan e procura um card atribuído ao usuário do agente. Ele roda o agente num container descartável e devolve o resultado ao card.

Cada agente é uma instância do executor. O código é o mesmo, e a configuração muda pelo arquivo de ambiente da instância. Cada instância tem usuário no Kan, chave de API, login, trava, limite diário e imagem Docker próprios.

Cada execução processa no máximo um card e termina. O timer do systemd chama o executor 2 minutos depois do fim da execução anterior.

## Fluxo

```
lista de entrada ──► lista de processamento ──► lista de saída
       ▲                  (opcional)                  │
       └──────────── o humano devolve o card ─────────┘
```

1. O humano cria o card na lista de entrada e o atribui ao usuário do agente.
2. O executor encontra o card. Se o quadro tem a lista de processamento, o executor move o card para ela.
3. O agente lê o título, a descrição e os comentários do card e faz a tarefa.
4. O executor publica o resumo como comentário e envia os anexos.
5. O executor move o card para a lista de saída.
6. O humano revisa o resultado. Para pedir mudanças, ele comenta e devolve o card à lista de entrada. O agente refaz a tarefa e lê os comentários novos.

### Listas

O nome das variáveis indica o papel da lista no fluxo. O nome da lista no Kan é livre.

| Variável | Papel | Obrigatória |
|---|---|---|
| `KAN_INPUT_LIST` | Recebe tarefas novas e cards devolvidos. | Sim |
| `KAN_PROCESSING_LIST` | Recebe o card durante a execução. Se ficar vazia, o card fica na lista de entrada. | Não |
| `KAN_OUTPUT_LIST` | Recebe o card no fim, com sucesso ou com erro. Ela impede que o card volte a ser processado. | Sim |

A busca ignora maiúsculas, minúsculas e espaços. Por exemplo, "A fazer · Agentes" equivale a "afazer·AGENTES".

O executor ignora o quadro e registra um aviso no log nestes casos:

- O quadro tem a lista de entrada, mas não tem a lista de saída.
- Duas listas do quadro têm nomes equivalentes.

### Contrato com o agente

O executor cria uma pasta temporária por tarefa e a monta no container:

| Caminho no container | Conteúdo |
|---|---|
| `/task/prompt.md` | O `AGENTS.md`, depois a personalização (se houver) e depois o card. Somente leitura. |
| `/output/summary.md` | O resumo da tarefa. Obrigatório. |
| `/output/files/` | Os anexos. Opcional. |
| `/auth` | O login do agente, numa pasta do host. |

O executor muda o nome de cada anexo para kebab-case. Ele ignora arquivos maiores que `MAX_FILE_SIZE_MB` e registra um aviso no log.

A tarefa falha em três casos: o tempo limite acaba, o agente termina com código diferente de 0 ou o agente não grava o `summary.md`. Em todos eles, o executor publica um comentário de erro e move o card para a lista de saída.

### Segurança

- Só o executor conhece a chave do Kan. O container recebe apenas as pastas `/task`, `/output` e `/auth`.
- O container roda com o UID do usuário que chama o executor, sem root.
- As aprovações internas dos agentes ficam desligadas, porque o container descartável é o sandbox.
- O container usa `docker run --rm`. Tudo é descartado no fim, inclusive as skills instaladas. Só o arquivo de login fica no host.

## Estrutura

| Caminho | Função |
|---|---|
| `kan_agent.py` | O executor. |
| `AGENTS.md` | As instruções do agente, em inglês. O executor troca os marcadores `{AGENT_LANGUAGE}`, `{MAX_FILE_SIZE_MB}` e `{TASK_TIMEOUT_MINUTES}`. |
| `custom.example.md` | Um exemplo de personalização. |
| `.env.example` | Um exemplo de arquivo de ambiente de uma instância. |
| `pyproject.toml`, `uv.lock` | As dependências Python, gerenciadas pelo [uv](https://docs.astral.sh/uv/). |
| `agents/base/Dockerfile` | A imagem `kan-agent-base`: Node.js, a CLI `skills`, `git`, `python3`, `curl` e `zip`. |
| `agents/codex/Dockerfile` | A imagem `kan-agent-codex`. |
| `agents/agy/Dockerfile` | A imagem `kan-agent-agy`. |

O executor usa duas dependências:

- `requests`: deixa as chamadas HTTP mais curtas e legíveis.
- `python-slugify`: converte os nomes dos anexos para kebab-case, inclusive com acentos.

## Requisitos

- VPS com Docker, `git` e acesso ao Kan pelo Tailscale.
- O usuário `davidsantana06` no grupo `docker`.
- O [uv](https://docs.astral.sh/uv/getting-started/installation/) instalado para o usuário `davidsantana06`.
- Um usuário no Kan para cada agente, com uma chave de API (Settings → API).
- Uma conta com assinatura para cada agente: ChatGPT para o Codex e Google para o agy.

## Instalação

Os comandos abaixo usam o Codex como exemplo. Para o agy, troque `codex` por `agy`.

### 1. Código

```bash
sudo git clone <url-do-repositório> /opt/kan-agent
sudo chown -R davidsantana06: /opt/kan-agent
cd /opt/kan-agent
uv sync
```

### 2. Imagens

Construa a imagem base primeiro. As imagens dos agentes dependem dela.

```bash
docker build -t kan-agent-base agents/base
docker build -t kan-agent-codex agents/codex
docker build -t kan-agent-agy agents/agy
```

### 3. Pastas de login e de estado

```bash
sudo mkdir -p /var/lib/kan-agent/codex/auth /var/lib/kan-agent/codex/state
sudo chown -R davidsantana06: /var/lib/kan-agent
```

### 4. Arquivo de ambiente

```bash
sudo mkdir -p /etc/kan-agent
sudo cp .env.example /etc/kan-agent/codex.env
sudo chmod 600 /etc/kan-agent/codex.env
sudoedit /etc/kan-agent/codex.env
```

O systemd lê o arquivo como root, então ele pode ficar com permissão `600`. Coloque entre aspas duplas os valores com espaço. Coloque o `AGENT_CMD` entre aspas simples, para que o `$(...)` do agy não seja executado ao carregar o arquivo.

| Variável | Descrição |
|---|---|
| `KAN_API_URL` | Endereço da API do Kan, com `/api/v1` no fim. |
| `KAN_API_KEY` | Chave de API do usuário do agente no Kan. |
| `KAN_INPUT_LIST` | Nome da lista de entrada. |
| `KAN_PROCESSING_LIST` | Nome da lista de processamento. A variável precisa existir, mas pode ficar vazia. |
| `KAN_OUTPUT_LIST` | Nome da lista de saída. |
| `AGENT_NAME` | Nome da instância. Aparece no comentário de erro. Use o mesmo nome da instância do systemd. |
| `AGENT_IMAGE` | Imagem Docker do agente. |
| `AGENT_CMD` | Comando que roda o agente dentro do container. |
| `AGENT_AUTH_DIR` | Pasta do host com o login do agente. |
| `AGENT_CUSTOM_FILE` | Arquivo de personalização. Um caminho relativo parte da pasta do repositório. A variável precisa existir, mas pode ficar vazia. |
| `AGENT_LANGUAGE` | Idioma do resumo e dos arquivos de texto, por exemplo `pt-BR`. |
| `MAX_FILE_SIZE_MB` | Tamanho máximo de cada anexo. O limite do Kan é 50. |
| `TASK_TIMEOUT_MINUTES` | Tempo máximo de cada tarefa. |
| `DAILY_LIMIT` | Número máximo de execuções por dia. |
| `STATE_DIR` | Pasta do contador diário. |

Valores que mudam por agente:

| Variável | Codex | agy |
|---|---|---|
| `AGENT_NAME` | `codex` | `agy` |
| `AGENT_IMAGE` | `kan-agent-codex` | `kan-agent-agy` |
| `AGENT_CMD` | `'codex exec --dangerously-bypass-approvals-and-sandbox --skip-git-repo-check --ephemeral - < /task/prompt.md'` | `'agy -p "$(cat /task/prompt.md)" --dangerously-skip-permissions'` |
| `AGENT_AUTH_DIR` | `/var/lib/kan-agent/codex/auth` | `/var/lib/kan-agent/agy/auth` |
| `STATE_DIR` | `/var/lib/kan-agent/codex/state` | `/var/lib/kan-agent/agy/state` |

### 5. Personalização

O arquivo de personalização entra no prompt depois do `AGENTS.md`. Use-o para definir, por exemplo, o estilo de escrita e o formato das imagens. As regras dele têm prioridade sobre o `AGENTS.md`, menos na seção Output.

```bash
cp custom.example.md custom.md
```

O `custom.md` fica fora do Git. Se o arquivo indicado não existir, o executor para antes de mover o card. Para usar uma personalização diferente em cada agente, use um caminho absoluto, por exemplo `/etc/kan-agent/codex.md`. Para não usar personalização, deixe `AGENT_CUSTOM_FILE` vazia.

### 6. Login

Faça o login uma vez por agente. O comando precisa de um terminal (`-it`).

Codex:

```bash
docker run -it --rm --user "$(id -u):$(id -g)" -v /var/lib/kan-agent/codex/auth:/auth kan-agent-codex codex login --device-auth
```

agy:

```bash
docker run -it --rm --user "$(id -u):$(id -g)" -v /var/lib/kan-agent/agy/auth:/auth kan-agent-agy agy -p "Say hi"
```

O agy mostra uma URL. Abra a URL no navegador, faça o login e cole o código no terminal em até 60 segundos. O agy responde à mensagem quando o login termina. Não use o modo interativo do agy (sem `-p`), porque a tela dele corrompe a URL.

Depois do login, a pasta de login tem o arquivo `auth.json` no Codex (mais um arquivo de trava) e o arquivo `antigravity-oauth-token` no agy.

### 7. Agendamento

Crie `/etc/systemd/system/kan-agent@.service`:

```ini
[Unit]
Description=kan-agent (%i)
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=davidsantana06
EnvironmentFile=/etc/kan-agent/%i.env
ExecStart=/usr/bin/flock -n /run/lock/kan-agent-%i.lock /home/davidsantana06/.local/bin/uv run --project /opt/kan-agent /opt/kan-agent/kan_agent.py
```

Crie `/etc/systemd/system/kan-agent@.timer`:

```ini
[Unit]
Description=kan-agent (%i) timer

[Timer]
OnBootSec=2min
OnUnitInactiveSec=2min

[Install]
WantedBy=timers.target
```

Ative um timer por agente:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now kan-agent@codex.timer kan-agent@agy.timer
```

O nome da instância (`codex` em `kan-agent@codex`) escolhe o arquivo de ambiente e a trava. O `flock -n` impede duas execuções da mesma instância ao mesmo tempo. Instâncias diferentes rodam em paralelo.

## Operação

| Tarefa | Comando |
|---|---|
| Ver o log | `journalctl -u kan-agent@codex -f` |
| Rodar agora | `sudo systemctl start kan-agent@codex.service` |
| Ver o contador do dia | `cat /var/lib/kan-agent/codex/state/$(date +%F).count` |
| Pausar um agente | `sudo systemctl disable --now kan-agent@codex.timer` |

### Atualização

```bash
cd /opt/kan-agent
git pull
uv sync
docker build --pull --no-cache -t kan-agent-base agents/base
docker build --no-cache -t kan-agent-codex agents/codex
docker build --no-cache -t kan-agent-agy agents/agy
```

As CLIs dos agentes só mudam de versão quando as imagens são reconstruídas. A atualização automática do agy fica desligada.

## Adicionar um agente

1. Crie a pasta `agents/<agente>/` com um `Dockerfile` no mesmo padrão dos outros:
   - Comece com `FROM kan-agent-base`.
   - Instale a CLI do agente como `root` e volte para `USER node`.
   - Crie um link do arquivo de login do agente para `/auth`.
   - Defina `ENV SKILLS_AGENT=<id>`, com o identificador do agente na CLI `skills`.
2. Confirme que a CLI roda sem terminal, lê o prompt, grava arquivos e não pede aprovação.
3. Siga os passos de instalação 2 a 7 com o nome do agente novo.

O código do executor não muda.

## Solução de problemas

| Sintoma | Causa provável | Correção |
|---|---|---|
| O card não sai da lista de entrada. | O card não está atribuído ao usuário do agente, o quadro foi ignorado ou o limite diário acabou. | Veja o log. Procure "skipped" ou "Daily limit reached". |
| Comentário "the agent exited with code N". | O agente falhou. Uma causa comum é o login expirado. | Veja o log. Se o login expirou, refaça o passo 6. |
| Comentário "exceeded the time limit". | A tarefa levou mais que `TASK_TIMEOUT_MINUTES`. | Aumente o valor ou divida a tarefa. |
| `FileNotFoundError` no log. | O arquivo de `AGENT_CUSTOM_FILE` não existe. | Copie o `custom.example.md` (passo 5) ou deixe a variável vazia. |
| Um anexo não aparece no card. | O arquivo passou de `MAX_FILE_SIZE_MB`. | Veja o aviso no log. |
| Erro 404 ou 405 ao mover o card. | A versão do Kan mudou. O executor usa `PUT /cards/{id}`, e as versões mais novas do Kan usam `PATCH`. | Ajuste `_move` no `kan_agent.py`. |
