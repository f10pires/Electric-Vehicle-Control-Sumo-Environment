# Ambiente de coleta de lixo com caminhões elétricos em SUMO

**Relatório técnico: uso, formulação matemática e referências**

Versão de 03/12/2026. Este relatório consolida os outros documentos da pasta `docs/`:
- [projeto-ambiente.md](projeto-ambiente.md): decisões de projeto e roteiro;
- [analise-dificuldade.md](analise-dificuldade.md): avaliação com heurísticas;
- [revisao-literatura.md](revisao-literatura.md): levantamento inicial da literatura.

---

## Sumário
1. [Visão geral](#1-visão-geral)
2. [Como usar](#2-como-usar)
3. [Formulação matemática](#3-formulação-matemática)
4. [Parâmetros e origem dos valores](#4-parâmetros-e-origem-dos-valores)
5. [Níveis de dificuldade e resultados de referência](#5-níveis-de-dificuldade-e-resultados-de-referência)
6. [Limitações conhecidas](#6-limitações-conhecidas)
7. [Referências](#7-referências)
8. [Leituras sugeridas sobre problemas semelhantes](#8-leituras-sugeridas-sobre-problemas-semelhantes)

---

## 1. Visão geral

`EVGarbageTruck` é um ambiente [Gymnasium](https://gymnasium.farama.org/) sobre o simulador de tráfego microscópico **SUMO**, controlado via **TraCI**. Um agente decide para onde um caminhão de lixo elétrico vai:
- **uma lixeira**, para coletar;
- **um carregador**, para recarregar;
- **o aterro**, para descarregar.

O caminhão circula numa cidade com tráfego de fundo realista, gerado pelo `activitygen`, em que parte da frota é elétrica e disputa os mesmos carregadores.

O agente precisa equilibrar quatro objetivos em conflito:
1. coletar o máximo de lixo;
2. evitar que as lixeiras transbordem;
3. gastar pouca energia;
4. não deixar a bateria abaixo de um limite de segurança.

Esse último objetivo é tratado como **restrição** (CMDP), não como parte da recompensa.

**Componentes principais:**

| Componente | Arquivo | Papel |
|---|---|---|
| Ambiente Gym | `WastecollectionEnv/environment/WasteCollectionEnv.py` | espaços, `step`, `reset`, recompensa, custo |
| Caminhão | `WastecollectionEnv/ev/__init__.py` | estado (SOC, carga, massa, rota, distâncias) |
| Ações no SUMO | `WastecollectionEnv/ev/__action__.py` | rotas, paradas, espera, recarga |
| Dinâmica do lixo | `WastecollectionEnv/waste/__init__.py` | enchimento das lixeiras e sensores |
| Simulação | `WastecollectionEnv/sumo/__init__.py` | geração de tráfego, início e reinício do SUMO |
| Heurística (baseline) | `TruckControl/rule_based.py` | política por regras, só pela observação |
| Cenário | `data/example1/*.json` | rede, lixeiras, carregadores, aterro, caminhão, configuração |

---

## 2. Como usar

### 2.1 Instalação
1. **SUMO 1.26** com a variável `SUMO_HOME` definida e os executáveis `sumo`, `sumo-gui` e `activitygen` no `PATH`.
2. **Ambiente Python** (o projeto usa `.venv`):
   ```powershell
   python -m venv .venv
   ```
   ```powershell
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
   > O `requirements.txt` inclui `libsumo` e `sumo-data` fixados na 1.26.0. Sem fixar, o pip instala o `sumo-data` mais novo, com DLLs incompatíveis, e o `libsumo` falha ao carregar.
3. **Rodar a partir da raiz do repositório**: os caminhos do `config.json` são relativos a ela.

### 2.2 Scripts de exemplo

| Script | O que faz | Exemplo |
|---|---|---|
| `main.py` | um ambiente, sem GUI, com a heurística (`min_fill = 0,6`); imprime cada decisão e o resumo do turno | `.venv\Scripts\python.exe main.py` |
| `parallel.py` | a heurística em vários ambientes paralelos (um SUMO por processo); resumo por episódio e velocidade | `.venv\Scripts\python.exe parallel.py` |
| `test.py` | abre o `sumo-gui` para acompanhar a heurística; episódio curto e mensagens de cada ação | `.venv\Scripts\python.exe test.py` |
| `week.py` | uma semana de operação (modo `week`) com a heurística, no cenário `data/week1`; resumo por turno e da semana | `.venv\Scripts\python.exe week.py` |

**Cenários:**
- **`data/example1`**: 4 pontos de coleta grandes. Calibrado para um turno isolado (níveis 0 a 2).
- **`data/week1`**: 30 pontos espalhados, gerados por `WastecollectionEnv/Tools/generate_bins.py`. Calibrado para a operação semanal: nível 2 com demanda 2×.

As opções são variáveis globais no início de cada script:
- **`parallel.py`**:
  - `N_ENVS`: número de ambientes;
  - `EPISODES`: turnos por ambiente;
  - `LEVEL`;
  - `SEED`: o ambiente *i* usa `SEED + i`;
  - `LIBSUMO`.
- **`test.py`**:
  - `HOURS`: duração do episódio;
  - `DELAY`: pausa da GUI por passo, em ms;
  - `LEVEL`;
  - `SEED`.
- **No `sumo-gui`**: *Locate → Vehicles → `ev1`*, botão direito → *Start Tracking* para seguir o caminhão. A simulação começa às 5h30 e o caminhão aparece às 6 h.

### 2.2.1 Execução paralela e libsumo
`WastecollectionEnv/vector.py` cria ambientes paralelos com o `AsyncVectorEnv` do Gymnasium, um processo e um SUMO por ambiente:

```python
from WastecollectionEnv.vector import make_vector_env

if __name__ == "__main__":                    # obrigatório no Windows
    envs = make_vector_env(12, "data/example1", level=2, libsumo=True)
    obs, info = envs.reset(seed=0)            # o ambiente i usa a seed 0 + i
```

- **Rotas**: geradas uma vez (`prepare_scenario`) no processo principal. Os processos só leem.
- **Pastas**: cada ambiente grava em `Results/<cenário>/env_<k>`. As saídas do SUMO ficam desligadas no treino (`sim_outputs = false`).
- **`libsumo=True`**: roda o SUMO dentro do processo Python, sem socket. Dá **o mesmo resultado** que o TraCI (mesma seed, episódio idêntico) e é **cerca de 8× mais rápido** por ambiente. Não abre GUI.
- **`make_env(scenario, rank, ...)`** devolve o construtor de um ambiente, para usar com o `SubprocVecEnv` do Stable-Baselines3.

Desempenho medido (nível 2, heurística, 60 decisões por ambiente, 16 núcleos):

| Ambientes | TraCI (decisões/s) | libsumo (decisões/s) | Memória (libsumo) |
|---|---|---|---|
| 1 | 2,5 | 20,4 | cerca de 145 MB |
| 4 | 3,1 | 20,4 | cerca de 420 MB |
| 8 | 4,1 | 24,7 | cerca de 780 MB |
| 12 | 5,6 | **29,1** | cerca de 1,2 GB |

**Por que o paralelismo escala pouco**: o `AsyncVectorEnv` avança todos os ambientes juntos, e cada lote só termina quando o **ambiente mais lento** chega ao próximo ponto de decisão. Como os passos do SMDP duram de segundos a 10 min simulados (descarga no aterro), quase sempre algum ambiente está numa parada longa. Mesmo assim, 12 ambientes com libsumo dão cerca de 12× o TraCI com um ambiente: um milhão de decisões passa de cerca de 4,6 dias para cerca de 10 h. Um coletor assíncrono, que use cada ambiente assim que ele fica pronto, poderia escalar melhor.

### 2.3 Uso pela API
```python
import json
from pathlib import Path
from datetime import datetime
from WastecollectionEnv.environment import WasteCollectionEnv
from TruckControl.rule_based import RuleBased

P = Path("data/example1")
ld = lambda n: json.load(open(P / f"{n}.json", encoding="utf-8"))

env = WasteCollectionEnv.EVGarbageTruck(
    config=ld("config"), vehicles=ld("vehicles"), start=datetime(2026, 1, 1),
    additional=ld("additional"), bins=ld("bins"), evses=ld("evses"),
    landfills=ld("landfills"), results_path=Path("Results") / P.name,
)

policy = RuleBased(env.action_decoder, env.bins, env.evses, env.landfills, min_fill=0.6)

obs, info = env.reset(seed=0)
done = False
while not done:
    action = policy.get_action(obs)          # ou env.action_space.sample(), ou um agente
    obs, reward, terminated, truncated, info = env.step(action)
    done = terminated or truncated

print(info["reward_components"], info["cost"])
env.close()
```

### 2.4 Configuração (`data/example1/config.json`)

| Chave | Significado |
|---|---|
| `gui` | `true` usa `sumo-gui` (visual); `false` usa `sumo` (mais rápido) |
| `level` | nível de dificuldade (0, 1 ou 2); os valores de `levels[level]` sobrescrevem a base |
| `decision_interval` | tempo máximo entre decisões (s) |
| `warmup_s` | aquecimento do tráfego antes do turno (s) |
| `garage` | aterro que serve de garagem: o caminhão começa o turno ali |
| `time-to-teleport` | 300 s: veículo travado por mais tempo é teleportado pelo SUMO (desfaz *gridlocks*) |
| `sumo_warnings` | `false`: esconde os avisos do SUMO (por exemplo, teleportes do tráfego de fundo) |
| `week` | operação semanal: `mode` (`shift` ou `week`), `days_per_episode`, `start_day`, `random_day`, `overnight_soc` e o turno de `weekday`, `saturday` e `sunday` (`shift_start_h`, `shift_hours_factor`, `traffic_scale`, `demand_factor`, `profile`) |
| `vary_traffic` | `true`: seed do SUMO e do tráfego de fundo sorteada a partir da seed do episódio |
| `generate_routes` | `true`: o ambiente gera as rotas ao iniciar (`false` nos processos paralelos) |
| `sim_outputs` | `true`: grava estatísticas e `tripinfo` do SUMO na pasta do ambiente |
| `episode_time` | duração do episódio (s) |
| `initial_fill`, `initial_soc` | faixas sorteadas no `reset` |
| `max_obs_dist` | distância (m) que vale 1 na observação; `"auto"` = maior distância pela rua entre dois lugares × `obs_dist_margin` (1,25). No `example1`: 2.357 m |
| `reward_weights` | pesos de cada componente da recompensa |
| `soc_min`, `cost_weight` | limite da restrição de bateria (%) e peso fixo opcional do custo |
| `waste_model` | parâmetros do enchimento (densidade, depósitos, perfil diário, sensor) |

**Dados do cenário:**
- `bins.json`: posição de cada lixeira e, no modelo estocástico, `containers`, `container_volume_m3` e `deposit_rate_h`. As taxas de enchimento podem ser multiplicadas por um fator global, `demand_scale`, definido no nível.
- `vehicles.json`: rota inicial e capacidade (`body_volume_m3`, `compaction_density_kg_m3`, `max_payload_kg`).
- `evses.json`: carregadores.
- `landfills.json`: aterro.

### 2.5 Interface

- **Ação**: `Discrete(n_lugares + 1)`.
  - **0 … n−1**: destino em `env.action_decoder` (lixeiras, depois carregadores, depois aterros). Escolher um destino é sempre um **novo pedido**. Se o caminhão já terminou o serviço ali e está esperando, ele faz o serviço de novo: por exemplo, coleta a mesma lixeira, com volta na quadra.
  - **n = `env.CONTINUE`**: **continuar**. A caminho, segue para o destino atual; parado, continua esperando (ou carregando).
  - Escolher o destino atual com o caminhão ainda a caminho, ou dentro do lugar (por exemplo, carregando), equivale a continuar.
- **Observação**: `Box(0, 1, (4 + 2n + m + 2 + e + 3,))`, com `n` lugares, `m` lixeiras e `e` carregadores (47 valores no `example1`):

| Índices | Conteúdo |
|---|---|
| 0 | tempo decorrido no episódio / duração |
| 1 | SOC (0 a 1) |
| 2 | carga / capacidade do caminhão |
| 3 | livre (1 = parado e pronto para nova ação) |
| 4 … 4+n−1 | destino atual (one-hot) |
| 4+n … 4+2n−1 | distância pela rua até cada lugar / `max_obs_dist` (máximo 1; sem caminho = 1) |
| 4+2n … 4+2n+m−1 | nível de cada lixeira (sensor) |
| 4+2n+m, 4+2n+m+1 | hora do dia como círculo: $(\sin\theta+1)/2$ e $(\cos\theta+1)/2$, com $\theta = 2\pi\,t_{\text{dia}}/86400$ |
| 4+2n+m+2 … 4+2n+m+e+1 | ocupação de cada carregador por outros veículos: veículos carregando ÷ vagas (vagas = comprimento ÷ 7,5 m; máximo 1) |
| últimos 3 | dia da semana como círculo: $(\sin\phi+1)/2$, $(\cos\phi+1)/2$ com $\phi = 2\pi d/7$; e fim de semana (0/1) |

- **`info`** de cada passo:
  - `reward_components` (componentes já com peso; a soma é a recompensa) e `cost` (custo da restrição);
  - `collected_kg`, `unloaded_kg`, `overflow_kg`, `energy_kwh`, `decision_dt`;
  - `action` (`"CONTINUE"` ou o destino pedido), `switched`, `action_failed` (ação recusada; plano anterior mantido) e `teleports` (vezes que o SUMO teleportou o caminhão para desfazer um travamento);
  - `day`, `day_name`, `weekend`, `shift` (turnos já feitos no episódio), `new_shift` e `overnight_unloaded_kg` (operação semanal);
  - SOC, carga, `bins_fill` e `bins_time_to_full_h`.

---

## 3. Formulação matemática

### 3.1 Processo de decisão: SMDP com restrição

O problema é um **processo de decisão semi-Markoviano com restrição** (C-SMDP):

$$
\mathcal{M} = (\mathcal{S}, \mathcal{A}, P, r, c, \tau, \gamma)
$$

- $\mathcal{S}$ é o estado completo: simulação SUMO (posições, trânsito, baterias), níveis das lixeiras e carga do caminhão. O agente vê uma observação $o_k \in [0,1]^{4+2n+m+2+e+3}$.
- $\mathcal{A} = \{1, \dots, n\} \cup \{\textsf{CONTINUAR}\}$: os destinos e a ação de continuar.
- $\tau_k$ é o tempo da $k$-ésima decisão, e $\Delta t_k = \tau_{k+1} - \tau_k$ é aleatório.
- $r$ é a recompensa e $c$ é o custo da restrição.

**Épocas de decisão.** Seja $\mathbb{1}^{\text{livre}}(t)$ o indicador de que o caminhão está parado e fora de serviço (esperando ou carregando). A próxima decisão ocorre em

$$
\tau_{k+1} = \min\Big\{\, t > \tau_k \;:\; \underbrace{\mathbb{1}^{\text{livre}}(t) = 1 \wedge \mathbb{1}^{\text{livre}}(t^-) = 0}_{\text{chegada}} \;\;\vee\;\; \underbrace{t - \tau_k \ge T_{\text{int}} \wedge \neg\,\text{serviço}(t)}_{\text{intervalo}} \;\;\vee\;\; \text{fim} \Big\}
$$

- $T_{\text{int}}$ é o `decision_interval` (120 s).
- Durante coleta ou descarga (serviço), a decisão é adiada até o caminhão ficar livre.
- O intervalo permite **desviar no caminho**.

**Objetivo.** Maximizar o retorno descontado pelo tempo, sujeito à restrição:

$$
\max_{\pi} \; \mathbb{E}_\pi\Big[\sum_k \gamma^{\tau_k}\, r_k\Big]
\quad \text{s.a.} \quad
\mathbb{E}_\pi\Big[\sum_k c_k\Big] \le d
$$

O desconto $\gamma^{\tau_k}$, em vez de $\gamma^k$, é o padrão em SMDPs com tempo variável. O ambiente fornece $\Delta t_k$ em `info["decision_dt"]`, mas o desconto em si é responsabilidade do algoritmo de treino.

### 3.2 Ações: efeito no SUMO

**CONTINUAR** não altera nada no SUMO. Ao escolher um destino (um novo pedido), fora de serviço:
1. As paradas pendentes são canceladas.
2. A rota é recalculada a partir da posição atual (`changeTarget`).
3. É agendada a parada do destino:
   - lixeira: coleta por $T^{\text{col}}_i$;
   - carregador: recarga por tempo indeterminado;
   - aterro: descarga por $T^{\text{desc}}$.
4. É agendada uma parada de espera logo depois da vaga do destino. Ela mantém o caminhão na simulação até a próxima ação.

Se o lugar já ficou para trás no edge atual, o caminhão **dá a volta na quadra** (sai pelo caminho mais rápido e retorna). Se a ação ainda assim não puder ser aplicada, o **plano anterior é restaurado**: rota e paradas do destino anterior (o serviço e a espera, se ele ainda não tinha sido feito; só a espera, se já tinha). A observação continua igual à rota executada, e `info["action_failed"]` fica verdadeiro. Se nem o plano anterior puder ser restaurado, o destino fica vazio e o caminhão espera no fim da rota.

**Relógio**: o SUMO começa 30 min antes do turno (`--begin`), aquece o tráfego e o turno começa no horário do dia (6 h nos dias úteis). Com TraCI, um recarregamento com `--begin` mais cedo que o anterior pode começar no horário anterior, então o ambiente confere o relógio, recarrega se preciso e gera um erro se o turno não começar no horário certo. O tráfego de fundo e o perfil diário do lixo usam o mesmo horário. A frota de fundo é sorteada com listas ordenadas, então o resultado é igual entre processos para a mesma seed.

Tempos de serviço:

$$
T^{\text{col}}_i = t_{\text{cont}} \cdot n^{\text{cont}}_i \quad (\text{nível 2}),
\qquad T^{\text{col}}_i = 90\ \text{s} \quad (\text{níveis 0 e 1})
$$

### 3.3 Enchimento das lixeiras

O lixo é controlado em **volume** $V_i(t)$ (m³). A massa é $M_i(t) = \rho_{\text{solto}}\, V_i(t)$, com $\rho_{\text{solto}} = 100$ kg/m³.

**Modelo linear (nível 0):**

$$
V_i(t) = V_i(0) + s \cdot r_i \, t
$$

**Modelo de Poisson composto não homogêneo (níveis 1 e 2):**

$$
V_i(t) = V_i(0) + \sum_{k=1}^{N_i(t)} v_k
$$

Os termos da soma são:
- **Número de depósitos**: $N_i(t)$ é um processo de Poisson com intensidade

$$
\lambda_i(t) = s \cdot \bar{\lambda}_i \cdot s_{d(t)} \cdot p_{d(t)}\big(h(t)\big) \cdot \varepsilon_{i,d(t)}
$$

  - $t$: tempo da semana (segundos desde segunda-feira 0h); $h(t) = \lfloor t/3600 \rfloor \bmod 24$ é a hora e $d(t) = \lfloor t/86400 \rfloor \bmod 7$ é o dia (segunda = 0);
  - $s$: `demand_scale` do nível (4 no nível 2);
  - $\bar{\lambda}_i$: taxa média de depósitos (`deposit_rate_h`);
  - $s_d$: fator de demanda do dia (`demand_factor`: 1,0 nos dias úteis, 1,1 no sábado, 1,2 no domingo);
  - $p_d(h)$: perfil do dia com média 1 (`daily_profile` nos dias úteis, `weekend_profile` no fim de semana, com picos mais tarde);
  - $\varepsilon_{i,d} \sim \text{LogNormal}(-\sigma_\varepsilon^2/2,\; \sigma_\varepsilon)$: fator do dia, com média 1, sorteado a cada turno ($\sigma_\varepsilon = 0{,}2$).
- **Volume de cada depósito**:

$$
v_k \sim \text{LogNormal}(\mu_v, \sigma_v),
\qquad \mu_v = \ln \bar{v} - \sigma_v^2/2,
\qquad \bar{v} = 0{,}05\ \text{m}^3,\ \sigma_v = 0{,}5
$$

**Momentos** (úteis para calibrar com dados):

$$
\mathbb{E}[\Delta V_i] = \lambda_i\, \mathbb{E}[v]\, \Delta t,
\qquad
\mathrm{Var}[\Delta V_i] = \lambda_i\, \mathbb{E}[v^2]\, \Delta t,
\qquad
\mathbb{E}[v^2] = \bar{v}^2 e^{\sigma_v^2}
$$

**Simulação**: a cada passo $\delta = 0{,}5$ s, sorteia-se $n \sim \text{Poisson}(\lambda_i \delta)$ e somam-se $n$ volumes.

**Capacidade e transbordo**: a capacidade é $C_i = n^{\text{cont}}_i \cdot V^{\text{cont}}$. O excesso vira transbordo:

$$
O_i \mathrel{+}= \max\big(0,\, V_i - C_i\big), \qquad V_i \leftarrow \min(V_i, C_i)
$$

### 3.4 Sensores

Lixeiras "futuristas" medem **só o nível** $V_i / C_i$. A taxa de enchimento não é medida nem estimada pelo ambiente: **o agente precisa aprendê-la**.
- **O que dá para aprender**: a taxa média de cada lixeira ($\bar{\lambda}_i$, fixa por posição na observação) e o perfil diário $p(h)$, pela hora do dia (seno e cosseno).
- **O que fica oculto**: o fator do dia $\varepsilon_i$ e a aleatoriedade dos depósitos. Isso torna o problema parcialmente observável. Uma política com memória (LSTM ou observações empilhadas) pode inferir $\varepsilon_i$ ao longo do turno.

### 3.5 Caminhão: capacidade, massa e coleta

**Capacidade** (modelo compactado, níveis 1 e 2):

$$
K = \min\big(M_{\max},\; V_{\text{caçamba}} \cdot \rho_{\text{compactado}}\big) = \min(8\,000,\; 16 \cdot 350) = 5\,600\ \text{kg}
$$

**Coleta** ao parar na lixeira $i$, com $L$ a carga atual:

$$
\Delta L = \min\big(M_i,\; K - L\big), \qquad L \leftarrow L + \Delta L, \qquad V_i \leftarrow V_i - \Delta L / \rho_{\text{solto}}
$$

**Descarga** no aterro: $L \leftarrow 0$, com duração $T^{\text{desc}}$ (10 min) só se $L > 0$. Vazio, o caminhão apenas para.

**Garagem**: fica no aterro (`garage` no `config.json`). O caminhão começa o turno esperando ali (destino atual = aterro). **CONTINUAR** com o caminhão na garagem significa esperar ali.

**Caminhão autônomo**: por hipótese, não há consumo relevante com o caminhão parado (sem motorista, sem climatização de cabine). Esperar não gasta energia.

**Massa no SUMO** (nível 2): $m(t) = m_{\text{vazio}} + L(t)$, com $m_{\text{vazio}} = 12$ t. A massa afeta o consumo pelo modelo de energia do SUMO.

### 3.6 Bateria

O consumo e a recarga são calculados pelo **modelo de energia elétrica do SUMO** (dispositivo `battery`). O modelo considera:
- inércia e massa;
- resistência ao rolamento e aerodinâmica;
- energia rotacional;
- eficiências de propulsão e de recuperação;
- consumo auxiliar constante.

Para o agente, o efeito líquido é:

$$
E(t+\delta) = E(t) - P_{\text{cons}}(t)\,\delta + \eta\, P_{\text{carga}}\,\delta\,\mathbb{1}^{\text{carregando}}(t),
\qquad \text{SOC}(t) = \frac{E(t)}{E_{\max}}
$$

No nível 2:
- $E_{\max} = 336$ kWh;
- $P_{\text{carga}} = 150$ kW;
- $\eta = 0{,}9$.

### 3.7 Recompensa

A recompensa da decisão $k$ soma o que aconteceu entre $\tau_k$ e $\tau_{k+1}$:

$$
r_k = w_{\text{col}} \frac{C_k}{1000} + w_{\text{desc}} \frac{U_k}{1000} - w_{\text{transb}} \frac{O_k}{1000} - w_{E}\, E_k - w_{\text{troca}}\, \mathbb{1}^{\text{troca}}_k - w_{\text{bat}}\, \mathbb{1}^{\text{bateria zerou}}_k
$$

As grandezas são:
- $C_k$: kg coletados;
- $U_k$: kg descarregados;
- $O_k$: kg transbordados;
- $E_k$: kWh consumidos;
- $\mathbb{1}^{\text{troca}}_k$: trocou de destino com o caminhão a caminho.

Pesos padrão:

| $w_{\text{col}}$ | $w_{\text{desc}}$ | $w_{\text{transb}}$ | $w_E$ | $w_{\text{troca}}$ | $w_{\text{bat}}$ |
|---|---|---|---|---|---|
| 0,5 / t | 0,5 / t | 2,0 / t | 0,05 / kWh | 0,1 | 100 |

- Cada kg só pode ser coletado uma vez e só pode ser descarregado depois de coletado, então dividir o prêmio entre coleta e descarga não cria exploração.
- **Não há penalidade por tempo**: com episódio de duração fixa, ela só somaria uma constante.
- Cada termo, já com peso e sinal, é registrado separadamente em `info["reward_components"]`. Isso permite tratamentos multiobjetivo, como o produto de Nash ou a fronteira de Pareto.

### 3.8 Restrição de bateria (custo do CMDP)

$$
c_k = \frac{1}{3600}\int_{\tau_k}^{\tau_{k+1}} \mathbb{1}\big[\text{SOC}(t) < \text{SOC}_{\min}\big]\, dt \quad [\text{h}], \qquad \text{SOC}_{\min} = 20\%
$$

- **Com algoritmo CMDP** (por exemplo, PPO-Lagrangiano), resolve-se o problema de ponto de sela:

$$
\max_\pi \min_{\lambda \ge 0}\; \mathbb{E}\Big[\sum_k \gamma^{\tau_k} r_k\Big] - \lambda\Big(\mathbb{E}\Big[\sum_k c_k\Big] - d\Big),
\qquad
\lambda \leftarrow \max\big(0,\; \lambda + \alpha(\bar{c} - d)\big)
$$

- **Sem CMDP**: `cost_weight` > 0 usa $r_k - \lambda_{\text{fixo}}\, c_k$.

### 3.9 Operação semanal

Bloco `"week"` do `config.json`. O turno de cada tipo de dia:

| Dia | Início | Duração | Tráfego (`--scale`) | Demanda $s_d$ | Perfil |
|---|---|---|---|---|---|
| Segunda a sexta | 6 h | $T_{\text{ep}}$ (8 h no nível 2) | 1,0 | 1,0 | `daily_profile` |
| Sábado | 7 h | $0{,}75\,T_{\text{ep}}$ (6 h) | 0,6 | 1,1 | `weekend_profile` |
| Domingo | 8 h | $0{,}75\,T_{\text{ep}}$ (6 h) | 0,4 | 1,2 | `weekend_profile` |

Os valores de fim de semana são **hipóteses a calibrar**. O tráfego escala tanto as viagens do `activitygen` quanto os carros sorteados pelo gerador de fundo. A distribuição horária do tráfego continua a de um dia útil.

**Modos de episódio** (`week.mode`):
- **`shift`** (padrão, para treino): um turno por episódio. O dia da semana é sorteado no `reset` (`random_day`) ou escolhido com `reset(options={"day": d})`.
- **`week`**: `days_per_episode` turnos seguidos, a partir de `start_day`. Entre um turno e outro, a **noite**:
  1. as lixeiras continuam enchendo do fim do turno até o início do próximo ($V_i$ segue o modelo acima, em passos de 60 s); o transbordo noturno entra na recompensa da última decisão do turno;
  2. o caminhão volta à garagem; a carga que sobrou é descarregada sem recompensa (`info["overnight_unloaded_kg"]`);
  3. a bateria é recarregada até `overnight_soc` (100%);
  4. o SUMO reinicia com o tráfego do dia seguinte, e o caminhão começa o turno esperando na garagem.

  O passo que cruza a noite tem $\Delta t_k$ = tempo de semana entre as decisões (inclui a noite), e `info["new_shift"]` fica verdadeiro.

**Observação**: dia da semana como círculo, $\big((\sin\phi+1)/2,\;(\cos\phi+1)/2\big)$ com $\phi = 2\pi d/7$, e indicador de fim de semana $\mathbb{1}[d \ge 5]$. O tempo do turno é a fração do turno do dia.

### 3.10 Fim do episódio
- **`terminated`**: bateria zerada ($E \le 0$) ou caminhão fora da simulação.
- **`truncated`**: fim do turno (modo `shift`) ou fim do último turno (modo `week`). O turno do dia útil é $T_{\text{ep}}$ (4 h nos níveis 0 e 1; 8 h no nível 2), e o do fim de semana é $0{,}75\,T_{\text{ep}}$.

---

## 4. Parâmetros e origem dos valores

| Parâmetro | Valor | Origem |
|---|---|---|
| Densidade do lixo solto | 100 kg/m³ (faixa de 60 a 120) | tabelas de densidade de RSU (fonte secundária; conferir no Tchobanoglous) |
| Densidade compactada no caminhão | 350 kg/m³ (faixa de 300 a 400) | idem; compactação de 3:1 a 5:1 (Medway; Britannica) |
| Volume da caçamba | 16 m³ (mercado: 10 a 27 m³) | especificações de compactadores traseiros (Medway; Terberg) |
| Carga útil máxima | 8 t | hipótese de projeto |
| Massa vazia | 12 t | hipótese de projeto (caminhão pesado) |
| Bateria e recarga | 336 kWh; 150 kW | Mercedes eEconic (336 kWh, até 160 kW); LASAN: 396 kWh, cerca de 3 kWh/km |
| Pontos de coleta | 4 contêineres × 5 m³ | contêineres subterrâneos (Groningen; Twente) |
| Depósitos | 50 L em média; λ̄ de 30 a 80 por hora (×4 no nível 2) | hipótese; **a calibrar** com dados abertos de sensores |
| Perfil diário | picos às 7–9 h e 18–20 h | hipótese; **a calibrar** |
| Tempos de serviço | 45 s por contêiner; 10 min de descarga | hipótese de projeto |

---

## 5. Níveis de dificuldade e resultados de referência

| Nível | Enchimento | Caminhão | Episódio | Extras |
|---|---|---|---|---|
| 0 | linear | só peso (10 t) | 4 h | depuração |
| 1 | Poisson composto + perfil diário | compactado (5,6 t) | 4 h | — |
| 2 | Poisson composto, demanda 4× | compactado (5,6 t) | 8 h | massa variável, bateria de 336 kWh, 150 kW, SOC inicial de 30% a 60%, tempos de serviço |

**Referência no nível 2** (2 seeds; detalhes em [analise-dificuldade.md](analise-dificuldade.md)):

| Política | Transbordo (t) | Energia (kWh) | Recargas | Recompensa |
|---|---|---|---|---|
| Heurística base (`min_fill = 0,3`) | 1,67 | 169 | 1 | 33,6 |
| **Heurística `min_fill = 0,6`** (baseline a superar) | 0,01 | 132 | 0 | **40,0** |
| Aleatória (com demanda 1×) | 0,23 | 385 | 33 | −116,7 (bateria zera) |

---

## 6. Limitações conhecidas
- **Calibração para a semana**: no `example1`, a demanda do nível 2 (4×) foi calibrada para um turno isolado. Numa semana, gera cerca de 96 t por dia contra cerca de 60 t coletáveis por turno (cerca de 50 t de transbordo por noite). **Para operação semanal, use o cenário `data/week1`**: 30 pontos, demanda 2× (cerca de 75% da capacidade do caminhão), 8% de transbordo na semana com a heurística. Ver [projeto-ambiente.md](projeto-ambiente.md).
- **Um caminhão só**: a interface ainda não é multiagente.
- **Parâmetros de demanda não calibrados**: o modelo é estruturalmente baseado na literatura, mas $\bar{\lambda}_i$ e $p(h)$ ainda não foram ajustados a dados reais.
- **Desconto pelo tempo**: o ambiente fornece $\Delta t_k$, mas bibliotecas como o Stable-Baselines3 usam $\gamma$ fixo.
- **Paralelismo síncrono**: com passos de duração variável, o lote espera o ambiente mais lento (ver 2.2.1). Um coletor assíncrono ainda não foi implementado.
- **Tráfego por episódio** (`vary_traffic`): com a seed do tráfego variando, a mesma heurística varia bastante entre episódios (recompensa de 32 a 40 em 8 turnos). Comparações precisam de várias seeds.
- **Sensores perfeitos**: ruído, falhas e observação só por contagem de depósitos ainda não foram implementados.
- **Sem horário do aterro, filas nos carregadores nem variação do trânsito ao longo do turno** (previstos para um nível 3).

---

## 7. Referências

**Simulação e ferramentas**
- Lopez, P. A. et al. (2018). *Microscopic Traffic Simulation using SUMO*. IEEE ITSC. *(referência clássica)*
- Kurczveil, T., López, P. A., Schnieder, E. (2014). *Implementation of an Energy Model and a Charging Infrastructure in SUMO*. SUMO 2013, LNCS. *(modelo de bateria do SUMO; referência clássica)*
- Towers, M. et al. (2024). *Gymnasium: A Standard Interface for Reinforcement Learning Environments*. *(referência clássica)*

**Dinâmica do lixo e coleta**
- Wouda, N. A., Aerts-Veenstra, M., van Foreest, N. (2024). *An integrated selection and routing policy for urban waste collection*. [arXiv:2409.13386](https://arxiv.org/abs/2409.13386).
- Mes, M., Schutten, M., Pérez Rivera, A. (2014). *Inventory routing for dynamic waste collection*. Waste Management. [Working paper](https://ris.utwente.nl/ws/files/5141220/wp_431.pdf).
- Markov, I., Bierlaire, M., Cordeau, J.-F., Maknoon, Y., Varone, S. (2020). *Waste collection inventory routing with non-stationary stochastic demands*. Computers & Operations Research. [doi:10.1016/j.cor.2019.104798](https://doi.org/10.1016/j.cor.2019.104798).
- Spinelli et al. (2024). *A rolling horizon heuristic approach for a multi-stage stochastic waste collection problem*. [arXiv:2405.14499](https://arxiv.org/abs/2405.14499).
- Ferrer, J., Alba, E. (2019). *BIN-CT: Urban waste collection based on predicting the container fill level*. [arXiv:1807.01603](https://arxiv.org/abs/1807.01603).
- Tchobanoglous, G., Theisen, H., Vigil, S. (1993). *Integrated Solid Waste Management*. McGraw-Hill. *(densidades de RSU; referência clássica)*

**Caminhões elétricos**
- Mercedes-Benz Trucks. [*eEconic*](https://mercedes-benz-trucks.com/hk/en/trucks/eeconic.html): bateria de 336 kWh e recarga de até 160 kW.
- South Coast AQMD (2024). [*LASAN refuse trucks*](https://www.aqmd.gov/home/research/pubs-docs-reports/newsletters/mar-apr-2024/lasan-refuse-trucks): 396 kWh.
- Medway Council. [*Waste collection vehicle specifications*](https://www.medway.gov.uk/download/downloads/id/2339/waste_collection_vehicle_specifications.pdf): volume, densidade e compactação.

**Decisão sequencial e restrições**
- Puterman, M. L. (1994). *Markov Decision Processes*. Wiley. *(SMDP; referência clássica)*
- Altman, E. (1999). *Constrained Markov Decision Processes*. Chapman & Hall. *(CMDP; referência clássica)*
- Schulman, J. et al. (2017). *Proximal Policy Optimization Algorithms*. [arXiv:1707.06347](https://arxiv.org/abs/1707.06347).

**Dados abertos para calibração**
- [Wyndham Smart Bin Daily Fill Level](https://data.gov.au/data/en/dataset/660a87c3-480e-498b-bfc3-ec84dc504b1c)
- [Mildura RRC Smart Bin Fill Levels](https://data.gov.au/data/en/dataset/mildura-rrc-smart-bin-fill-levels)
- [Netvox R718X Bin Sensor (Melbourne)](https://data.gov.au/data/dataset/netvox-r718x-bin-sensor1)
- [COMPOSITION Fill Level Sensors (Zenodo)](https://zenodo.org/records/3375560)
- [FIKWaste (MDPI Data)](https://www.mdpi.com/2306-5729/6/3/25)

> As referências marcadas como *clássicas* foram incluídas de memória e não foram conferidas nas buscas deste projeto. Conferir os dados bibliográficos antes de citar em artigo.

---

## 8. Leituras sugeridas sobre problemas semelhantes

**Mais próximas do ambiente (ler primeiro)**
1. ***Learning to Route Electric Trucks Under Operational Uncertainty*** ([arXiv:2604.26566](https://arxiv.org/pdf/2604.26566)). Roteamento e recarga de caminhões elétricos como SMDP por eventos, com PPO e conjunto de ações variável. É o trabalho mais próximo do nosso.
2. **Wouda et al. (2024)** ([arXiv:2409.13386](https://arxiv.org/abs/2409.13386)). Coleta com seleção de contêineres e roteamento, a partir de depósitos registrados por sensores. Resultados fortes sem RL; é o baseline a ter em mente.
3. **Pendyala, Atamna e Glasmachers** ([arXiv:2404.02577](https://arxiv.org/pdf/2404.02577); [arXiv:2503.17194](https://arxiv.org/pdf/2503.17194)). PPO em contêineres de lixo: só funcionou com currículo e engenharia de recompensa.

**Roteamento dinâmico e estocástico**
- Ulmer, M. W. et al. (2020). *On modeling stochastic dynamic vehicle routing problems*. EURO J. on Transportation and Logistics ([registro](https://iro.uiowa.edu/esploro/outputs/journalArticle/On-modeling-stochastic-dynamic-vehicle-routing/9984380425102771)). MDP baseado em rotas: como formalizar replanejamento.
- Revisão de RL para roteamento dinâmico e estocástico ([arXiv:2103.00507](https://arxiv.org/pdf/2103.00507.pdf)): RL avalia bem o futuro; solvers exatos buscam bem as ações.
- Despacho dinâmico de veículos com épocas por eventos (SMDP) ([arXiv:2307.07508](https://arxiv.org/pdf/2307.07508)).

**Coleta de lixo (pesquisa operacional)**
- Mes, Schutten e Pérez Rivera (2014): roteamento com estoque para contêineres com sensores.
- Markov et al. (2020): demanda não estacionária e probabilidade de transbordo.
- Revisão em CEJOR ([Springer](https://link.springer.com/article/10.1007/s10100-023-00892-y)): estado da arte em coleta com níveis de enchimento.
- Beliën, J., De Boeck, L., Van Ackere, J. (2014). *Municipal solid waste collection and management problems: a literature review*. Transportation Science. *(referência clássica)*

**Roteamento de veículos elétricos**
- Schneider, M., Stenger, A., Goeke, D. (2014). *The Electric Vehicle-Routing Problem with Time Windows and Recharging Stations*. Transportation Science. *(referência clássica)*
- Dorokhova et al. (2021). *Routing of Electric Vehicles With Intermediary Charging Stations: A Reinforcement Learning Approach* ([PMC8187862](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8187862/)).
- Roteamento de EVs com V2G e RL ([arXiv:2204.05545](https://arxiv.org/pdf/2204.05545)).

**RL para roteamento (métodos)**
- Nazari, M. et al. (2018). *Reinforcement Learning for Solving the Vehicle Routing Problem*. NeurIPS. *(referência clássica)*
- Kool, W., van Hoof, H., Welling, M. (2019). *Attention, Learn to Solve Routing Problems!* ICLR. *(referência clássica)*

**RL com restrições, tempo variável e ações inválidas**
- Ray, A., Achiam, J., Amodei, D. (2019). *Benchmarking Safe Exploration in Deep RL* (Safety Gym). *(referência clássica; convenção `info["cost"]`)*
- Stooke, A., Achiam, J., Abbeel, P. (2020). *Responsive Safety in RL by PID Lagrangian Methods*. ICML. *(referência clássica)*
- Sutton, R., Precup, D., Singh, S. (1999). *Between MDPs and semi-MDPs: A framework for temporal abstraction in RL*. Artificial Intelligence. *(referência clássica)*
- SMDP com tempo de decisão variável ([arXiv:2108.06161](https://arxiv.org/pdf/2108.06161.pdf); [arXiv:2006.16210](https://ar5iv.arxiv.org/html/2006.16210)).
- Huang, S., Ontañón, S. (2022). *A Closer Look at Invalid Action Masking in Policy Gradient Algorithms*. FLAIRS. *(referência clássica; máscara de ações)*

**Ambientes com SUMO**
- [sumo-rl](https://awesome.ecosyste.ms/projects/github.com%2Flucasalegre%2Fsumo-rl): semáforos com Gymnasium.
- [RouteRL](https://arxiv.org/pdf/2502.20065): escolha de rota multiagente com SUMO e PettingZoo.
