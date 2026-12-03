# Projeto do ambiente

Decisões de projeto do ambiente `EVGarbageTruck` e o que falta para treinar. A base na literatura está em [revisao-literatura.md](revisao-literatura.md).

## Objetivo

Ambiente Gymnasium sobre SUMO em que um agente decide, a cada ponto de decisão, para onde cada caminhão de lixo elétrico vai: **uma lixeira** (coletar), **um carregador** (recarregar) ou **o aterro** (descarregar). O agente equilibra coleta, bateria, capacidade do caminhão e tempo, em uma cidade com tráfego realista.

## Já implementado

> Estado em 03/12/2026, ainda sem commit.

### Ações
- A ação escolhe um destino em `action_decoder` (lixeiras + carregadores + aterros).
- **Mesmo destino da última ação** = continuar, sem nenhuma mudança.
- **Novo destino**: as paradas pendentes do destino anterior são canceladas (`clear_stops`), a rota é refeita a partir da posição atual e a parada do novo destino é agendada:
  - lixeira → `waste_collection` (90 s de coleta);
  - carregador → `recharge_substation`;
  - aterro → `go_to_landfill`.
- **Coleta em andamento não é interrompida** (`is_busy`): a nova ação vale quando a coleta termina.
- Se o SUMO recusa a parada (por exemplo, ela já ficou para trás no edge atual), o ambiente imprime um aviso e o caminhão continua onde está.

### Caminhão permanece na simulação
- Depois de cada destino, o caminhão estaciona fora da pista no fim da faixa (`hold_at_end`) e espera a próxima ação. Sem isso, o SUMO o removeria ao fim da rota.
- Se o caminhão estiver parado (esperando, recarregando ou no aterro) e chegar uma nova ação, ele sai da parada atual (`skip_stop`).
- Recarga e descarga podem ser interrompidas a qualquer momento.

### Pontos de decisão (SMDP)
O `step()` aplica a ação e avança a simulação até o próximo ponto de decisão:

| Gatilho | Quando |
|---|---|
| **Chegada** | o caminhão fica livre: esperando após coletar, no carregador ou no aterro |
| **Intervalo** | passaram `decision_interval` segundos (`config.json`, padrão 120 s); permite desviar no caminho |
| **Fim** | tempo máximo atingido ou todos os caminhões fora da simulação |

- Se o intervalo vence durante uma coleta, a decisão espera o caminhão ficar livre.
- O tempo decorrido fica em `env.decision_dt`, para a recompensa e o desconto `γ^Δt`.

### Interface Gymnasium
- **Um caminhão por enquanto** (o construtor recusa mais de um).
- `action_space = Discrete(n_lugares)`: índice do destino em `action_decoder`.
- `observation_space = Box(0, 1, (5 + 2·n_lugares + 2·n_lixeiras,))`, ou 39 valores no `example1`:
  - tempo do episódio, SOC, carga do caminhão, livre (0/1);
  - destino atual (one-hot);
  - distância pela rua até cada lugar, dividida por `max_obs_dist` (`auto`: maior distância entre lugares da rede × 1,25; acima disso ou sem caminho = 1);
  - nível de cada lixeira (sensor);
  - hora do dia (seno e cosseno);
  - ocupação de cada carregador por outros veículos.

  A taxa de enchimento **não** está na observação: o agente aprende (decisão de 03/12/2026).
- `step(action)` → `obs, reward, terminated, truncated, info` (recompensa e custo descritos abaixo).
- `reset(seed)`: reinicia o SUMO com `traci.load` (sem rodar o `activitygen` de novo), recria o caminhão e sorteia o SOC inicial (`initial_soc`) e o nível inicial das lixeiras (`initial_fill`).
- `terminated`: bateria zerada ou caminhão fora da simulação. `truncated`: `episode_time` atingido (padrão 4 h).
- `info` do passo: `collected_kg`, `unloaded_kg`, `overflow_kg`, `energy_kwh`, `decision_dt`, SOC, carga e nível das lixeiras.
- Validado com `gymnasium.utils.env_checker.check_env`.

### Níveis de dificuldade (`level` e `levels` no `config.json`)
Os valores do nível escolhido sobrescrevem a configuração base. Servem como currículo de treino e como benchmark.

| Nível | Enchimento | Caminhão | Episódio | Outros |
|---|---|---|---|---|
| 0 (depuração) | linear, determinístico | só peso (10 t) | 4 h | coleta 90 s, descarga 60 s |
| 1 | Poisson composto + perfil diário | volume compactado e peso (5,6 t) | 4 h | coleta 90 s, descarga 60 s |
| 2 | Poisson composto + perfil diário, **demanda 4×** (`demand_scale`) | volume compactado e peso (5,6 t) | 8 h (turno) | massa varia com a carga (12 t vazio), bateria de 336 kWh, carregadores de 150 kW, SOC inicial 30–60%, coleta de 45 s por contêiner, descarga de 10 min |

`demand_scale` multiplica as taxas de enchimento de todas as lixeiras. No nível 2, 4× foi escolhido pela análise de dificuldade ([analise-dificuldade.md](analise-dificuldade.md)): é onde transbordo, carga e bateria entram em conflito, e uma heurística ainda deixa margem.

### Dinâmica do lixo (`WastecollectionEnv/waste`)
O lixo é controlado em **volume** (m³); a massa é o volume vezes a densidade do lixo solto (`loose_density_kg_m3`, 100 kg/m³).

**Modelo linear (nível 0):** `V_i(t) = V_i(0) + r_i · t`, com `r_i` vindo de `fill_rate_kg_h` e capacidade de `max_capacity_kg`.

**Poisson composto (níveis 1 e 2):**
```
V_i(t) = V_i(0) + Σ_{k=1}^{N_i(t)} v_k
N_i(t) ~ Poisson, taxa λ_i(t) = λ̄_i · p(hora(t)) · ε_i
v_k    ~ LogNormal, média 0,05 m³ (saco de 50 L), σ_log = 0,5
p(h)   = perfil diário com média 1 (picos de manhã e à noite), turno começando às 6 h
ε_i    ~ LogNormal com média 1 e σ = 0,2 (variação entre dias, sorteada por episódio)
```
- Cada lixeira é um ponto com `containers` contêineres de `container_volume_m3`. No `example1`: 4 × 5 m³ = 20 m³, ou cerca de 2 t.
- `deposit_rate_h` (λ̄): 30 a 80 depósitos/h, entre 150 e 400 kg/h. Pontos heterogêneos, como em Groningen.
- **Sensores**: só o nível de cada lixeira. A estimativa de taxa e tempo até encher foi removida: o agente aprende o ritmo de cada lixeira pela hora do dia. O fator do dia fica oculto (parcialmente observável).
- O excesso acima da capacidade é contado como transbordo (kg).
- Base na literatura: depósitos registrados por sensores em contêineres subterrâneos (Wouda et al.; Mes et al.) e demanda estocástica (Markov et al.; Spinelli et al.). Ver [revisao-literatura.md](revisao-literatura.md).
- **A calibrar**: λ̄ e o perfil diário a partir de dados abertos (Wyndham, Mildura, sensores de Melbourne, COMPOSITION).

### Caminhão
- **Capacidade** (`truck_model = compacted`): `min(carga útil máxima, volume da caçamba · densidade compactada)` = `min(8 t, 16 m³ · 350 kg/m³)` = **5,6 t**. Compactadores traseiros têm de 10 a 27 m³; o lixo compactado fica em cerca de 300 a 400 kg/m³.
- **Massa** (nível 2): massa no SUMO = 12 t vazio + carga, atualizada a cada coleta e descarga (`traci.vehicle.setMass`). Isso afeta o consumo.
- **Bateria e recarga** (nível 2): 336 kWh e carregadores de 150 kW, como o Mercedes eEconic (336 kWh, até 160 kW). Os caminhões de Los Angeles têm 396 kWh, cerca de 3 kWh/km.
- **Tempos de serviço**: coleta e descarga não podem ser interrompidas. A recarga pode.
- Recarga confirmada no nível 0: cerca de 1,1% de SOC a cada 120 s (30 kW, 90% de eficiência, bateria de 80 kWh).

### Garagem e espera
- **Caminhão autônomo**: decisão de projeto. O consumo parado é desprezado, então esperar não custa energia.
- **Garagem no aterro** (`"garage": "landfill1"`): o turno começa com o caminhão esperando na garagem, com destino atual = aterro.
- **Ir ao aterro vazio** não cumpre os 10 min de descarga. Serve para voltar à garagem e esperar.
- **Ação CONTINUAR** (último índice, `env.CONTINUE`): a caminho, segue; parado, espera. É sempre o mesmo índice, o que facilita o aprendizado, já que é a ação mais frequente.
- **Destino = novo pedido**: repetir o destino depois de terminar o serviço refaz o serviço (por exemplo, coletar a mesma lixeira de novo, com volta na quadra). A caminho ou dentro do lugar (carregando), equivale a continuar.
- **"Esperar aqui"** (parar no meio do caminho) e **esperas com duração** ficaram de fora. Avaliar se houver evidência de ganho.

### Travamentos de trânsito (gridlock)
- Com o turno no pico da manhã, o tráfego de fundo pode travar por completo. Num teste com a seed 4, 63 dos 64 veículos ficaram parados com `time-to-teleport = -1`, e o caminhão perdeu o turno (recompensa −42,9).
- **Correção**: `time-to-teleport = 300`. O SUMO teleporta veículos parados há mais de 5 min. A seed 4 voltou ao normal (recompensa 37,3), e em 12 turnos o caminhão nunca foi teleportado.
- O ambiente registra em `info["teleports"]` se o caminhão foi teleportado.
- **Observação**: o tráfego de fundo gerado com destino a estacionamentos (ruas E202–E226) congestiona e gera muitos teleportes desses carros. Vale revisar esse gerador num cenário real.

### Robustez e reprodutibilidade (correções de 03/12/2026)
- **Parada recusada**: o SUMO recusa uma parada que não está à frente na rota, por exemplo uma lixeira que ficou para trás no edge atual. Nesse caso, o ambiente:
  1. calcula uma **volta na quadra** (`Action.loop_route`): sai do edge atual pelo caminho mais rápido e retorna ao edge do lugar;
  2. coloca a espera entre o fim da vaga e o caminhão. O SUMO usa a primeira passagem pelo edge que estiver à frente, então a espera fica depois da coleta;
  3. se ainda assim falhar, **não muda o destino**, mantém o caminhão esperando (não sai da simulação) e marca `info["action_failed"] = True`.
- **Espera** fica 10 m depois do fim da vaga (`hold_gap`), não mais no fim do edge. Uma espera nunca é criada na mesma posição de outra parada, porque nesse caso o SUMO só modificaria a existente.
- **Determinismo**: o tráfego de fundo sorteava a partir de `set`, cuja ordem muda entre processos (`PYTHONHASHSEED`). Agora usa listas ordenadas. Testado: dois processos com `PYTHONHASHSEED` diferentes geram rotas e episódios idênticos.
- **Relógio único**: o SUMO começa em `shift_start_h − warmup_s` (5h30), roda 30 min de aquecimento e o episódio começa às 6 h. O perfil diário do lixo e o tráfego usam o mesmo horário. O pico de tráfego da manhã (6–8 h) cai dentro do turno.
- **Lixeiras e aterro não são destino do tráfego de fundo**: eram áreas de estacionamento com uma vaga, e um carro qualquer podia ocupá-las por 6 min.
- **Relógio ao trocar de dia com TraCI** (avaliação externa, 03/12/2026): com o SUMO por socket, um `traci.load` com `--begin` **mais cedo** que o do carregamento anterior começava no `--begin` anterior. Exemplo: domingo (7h30) e depois segunda-feira (5h30) começava às 7h30, e o caminhão saía às 7h30 em vez de 6 h. Repetir o carregamento funciona. O libsumo não tem o problema.
  - **Correção**: `Sumo.reload` confere o relógio depois de cada carregamento e repete (até 3 vezes) se não bater com o `--begin`. O ambiente também gera um erro se um turno não começar no horário configurado.
  - **Teste**: as 49 transições entre dias (cada dia seguido de cada outro) tiveram 0 erros, com TraCI e com libsumo. Com a mesma seed, uma segunda-feira produz o mesmo episódio depois de qualquer dia, e o resultado é idêntico nos dois modos de execução.

### Execução sem interface
- `"gui": false` no `config.json` usa `sumo` em vez de `sumo-gui`.
- Teste: episódio de 4 h com ações aleatórias em cerca de 29 s reais, com o tráfego de fundo (cerca de 126 decisões).
- Mensagens das ações só aparecem com `Action.verbose = True`.

## Objetivo: operação de pelo menos 1 semana
Decisão de 03/12/2026: o ambiente deve permitir testar **uma semana de operação ou mais**. **Implementado** (bloco `"week"` do `config.json`; detalhes no relatório, seção 3.9):
- **Episódio**: modo `shift` (um turno, dia sorteado; para treino) ou `week` (turnos seguidos; para avaliação). Exemplo: `week.py`.
- **Fim de semana diferenciado**: sábado e domingo com turno mais curto (0,75×), início mais tarde (7 h e 8 h), menos tráfego (0,6× e 0,4×), mais lixo (1,1× e 1,2×) e perfil próprio. **Hipóteses a calibrar.**
- **Continuidade**: as lixeiras enchem durante a noite; o transbordo noturno entra na recompensa da última decisão do turno.
- **Noite na garagem**: a carga que sobrou é descarregada sem recompensa e a bateria vai a 100%.
- **Observação**: dia da semana (seno e cosseno) e indicador de fim de semana.
- **Tráfego por dia**: escala do tráfego por tipo de dia (`--scale`). O formato horário continua o de um dia útil.

**Primeiro teste (heurística de 60%, nível 2, segunda a domingo):** a semana roda em 73 s, mas revela um **problema de calibração**. Foram cerca de 50 t de transbordo por noite (309 t na semana, para 322 t coletadas).
- **A demanda 4× do nível 2** foi escolhida para um turno isolado. Em 24 h, ela gera cerca de 96 t por dia, e um caminhão coleta cerca de 60 t por turno.
- **Mesmo com 1×**, a lixeira mais movimentada (BIN-C) recebe cerca de 6 t durante a noite, contra 2 t de capacidade.
- **Na prática**, contêineres são dimensionados para aguentar o intervalo entre coletas. Com 4 pontos muito carregados isso não acontece.

### Cenário `data/week1` (calibrado para a semana)
Criado para resolver o problema acima. Usa a mesma rede, carregadores, aterro e caminhão do `example1`, com **30 pontos de coleta**:
- **Gerador**: `WastecollectionEnv/Tools/generate_bins.py` (seed 7). Escolhe ruas que aceitam caminhão, com pelo menos 45 m, sem outros lugares, alcançáveis nos dois sentidos a partir da garagem e espalhadas pela cidade (cada ponto o mais longe possível dos anteriores; um por rua). Resultado: pontos em toda a área (1,4 km × 420 m), com pelo menos 89 m entre eles.
- **Pontos**: de 2 a 4 contêineres de 3 m³ (0,6 a 1,2 t). A taxa base enche cada ponto em 1,2 a 3 dias, então uns precisam de coleta diária e outros aguentam mais. Taxa base total: 14,3 t/dia; capacidade total: 28,2 t.
- **Capacidade do caminhão medida** (heurística de 60%, dias úteis): cerca de **36 a 40 t por turno**. Com 1×, sobra folga; com 2×, fica perto do limite; com 3×, passa do limite (até 8 t de transbordo por dia).
- **Calibração**: nível 2 com `demand_scale = 2`, ou cerca de 29 t/dia, uns **75% da capacidade** nos dias úteis. No fim de semana (turno de 6 h, demanda 1,1× a 1,2×), fica acima da capacidade.

**Semana com a heurística de 60%** (`week.py`, nível 2):

| | Seed 42 | Seed 7 |
|---|---|---|
| Coletado | 176,9 t | 175,9 t |
| Transbordo | 16,1 t (8%) | 14,4 t (8%) |
| Por dia útil | 26–28 t, cerca de 2 t de transbordo | 24–27 t, cerca de 2 t |
| Sábado (com a noite) | 5,7 t de transbordo | 4,5 t |
| Recompensa | 97,5 | 97,1 |
| Tempo de execução | 50 s | 49 s |

O sábado concentra o transbordo, como esperado. Um agente pode aprender a se adiantar na sexta e no sábado. Para comparação, o `example1` teve 309 t de transbordo na mesma semana.

- **Interface**: 40 ações (39 lugares + CONTINUAR) e observação de 125 valores. A escala de distâncias `auto` deu 2.983 m. `check_env` passa.

## Decisões em aberto

### Gatilhos de decisão por informação (próximo passo)
A literatura dispara a re-decisão quando surge **informação nova**, não por relógio. Proposta:
- manter **chegada** como gatilho principal;
- adicionar eventos: **SOC abaixo de X%** e **lixeira passou de Y% de enchimento**;
- manter o **intervalo** só como reserva, com valor maior (por exemplo, 300 s).

### Desconto por tempo (`γ^Δt`)
- Somar a recompensa de cada passo de simulação dentro do intervalo de decisão.
- Descontar a próxima decisão por `γ^Δt`.
- Bibliotecas prontas usam `γ` fixo: será preciso um PPO adaptado (por exemplo, a partir do CleanRL).

### Máscara de ações
Bloquear ações inviáveis ou inúteis, por exemplo com `MaskablePPO` do sb3-contrib:
- lixeira vazia;
- aterro com o caminhão vazio;
- destino que a bateria não alcança.

### Recompensa (implementada, pesos em `reward_weights` no `config.json`)

```
r = + 0,5 · t coletadas na lixeira
    + 0,5 · t descarregadas no aterro
    − 2,0 · t transbordadas
    − 0,05 · kWh consumidos
    − 0,1 · [trocou de destino no meio do caminho]
    − 100 · [bateria zerou]   (fim do episódio)
```

- **Prêmio dividido entre coleta e descarga**: cada kg só pode ser coletado uma vez e só pode ser descarregado depois de coletado, então não há como explorar a regra. Parte do crédito chega cedo (ajuda a aprender) e parte só quando o serviço se completa no aterro.
- **Sem penalidade por tempo**: com episódio de duração fixa, ela só somaria uma constante. O transbordo já cria a urgência.
- Cada componente (já com peso e sinal) fica em `info["reward_components"]`, e a soma é a recompensa. Isso permite métodos multiobjetivo (por exemplo, o produto de Nash) sem mudar o ambiente.

### Restrição de bateria (CMDP)
- **Custo** = horas com SOC abaixo de `soc_min` (20%), em `info["cost"]`, separado da recompensa. É a convenção do Safety-Gymnasium.
- Com um algoritmo CMDP (por exemplo, PPO-Lagrangiano), o multiplicador do custo é aprendido.
- Sem CMDP, `cost_weight > 0` subtrai o custo da recompensa com peso fixo.
- Alternativa simples: um callback no treino que ajusta `env.cost_weight` como multiplicador de Lagrange, `λ ← max(0, λ + α · (custo médio − limite))`.
- A bateria zerada continua com a penalidade grande e encerra o episódio.

### Ainda não incluído na recompensa
- ação inútil (lixeira vazia, aterro com o caminhão vazio): será tratada pela máscara de ações;
- desconto `γ^Δt`.

## Roteiro até o primeiro treino

1. ~~**Interface Gym**~~ (feito).
2. ~~**Observação**~~ (feito).
3. ~~**Dinâmica do lixo**~~ (feito).
4. ~~**Recompensa e custo (CMDP)**~~ (feito).
5. **Gatilhos de informação** e **desconto `γ^Δt`**.
6. **Velocidade**: cenário sem ou com pouco tráfego para o início; parar de versionar `Results/`.
7. **Treino**: PPO com máscara de ações e **currículo** (poucas lixeiras, sem tráfego, episódios curtos → cenário completo). A literatura relata que PPO do zero falha nesse tipo de problema.

## Avaliação planejada

Comparar o agente com:
- **heurística simples**: lixeira mais cheia + recarga quando SOC < limite (reaproveitando `TruckControl`);
- **rota planejada** sem RL, no estilo de Wouda et al. (roteamento com coleta de prêmios), que é o baseline mais forte da literatura de coleta;
- **variações do próprio ambiente**: só na chegada × chegada + intervalo × chegada + eventos de informação.

Métricas por episódio:
- kg coletado;
- número de transbordos;
- energia consumida;
- distância e tempo;
- número de recargas.
