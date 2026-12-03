# Plano de paper (revista Q1)

Avaliação de 03/12/2026. Baseada em resumos e trechos de busca, sem leitura completa dos artigos. **Antes de submeter, fazer uma busca sistemática** (Scopus, Web of Science) e ler na íntegra os trabalhos da tabela abaixo.

## 1. Lacuna
Não encontramos trabalho que combine:
1. **RL**;
2. **caminhões de lixo elétricos**;
3. **lixeiras com sensores e enchimento estocástico**;
4. **tráfego microscópico** (SUMO).

| Trabalho | O que cobre | O que falta em relação ao nosso |
|---|---|---|
| Orfanoudakis et al. (2026), [*Learning to Route Electric Trucks Under Operational Uncertainty*](https://arxiv.org/html/2604.26566v1) | SMDP por eventos, PPO com grafo, máscara de ações, carregadores compartilhados | é frete genérico: sem lixo, enchimento ou transbordo |
| [Ghoreishi et al. (2025)](https://iris.uniroma1.it/retrieve/12506a69-2daa-4265-ab65-3076d85c61e2/Ghoreishi_Balancing%20efficiency%20and%20sustainability_2025.pdf) | sensores + frota elétrica | otimização estática (OR-Tools), sem RL |
| [VRP dinâmico multicompartimento](https://www.researchgate.net/publication/368558512_Dynamic_Multi-Compartment_Vehicle_Routing_Problem_for_Smart_Waste_Collection); [VRP preditivo](https://www.aidic.it/cet/19/76/209.pdf) | coleta com sensores | sem veículo elétrico, sem RL |
| [Coleta com veículos elétricos](https://www.researchgate.net/publication/381069410_Sustainable_waste_collection_optimization_using_electric_vehicles) | eletrificação | sem dinâmica de enchimento, sem RL |
| Wouda et al. (2024), [arXiv:2409.13386](https://arxiv.org/abs/2409.13386) | seleção e roteamento a partir de depósitos registrados | sem veículo elétrico, sem RL; **baseline forte** |

**Risco:** o trabalho de Orfanoudakis et al. é muito próximo na formulação. Não dá para vender "SMDP com RL para caminhões elétricos" como novidade. O diferencial deve ser:
- **dinâmica do lixo** (estoque estocástico, transbordo, sensores);
- **acoplamento entre carga, massa e energia**;
- **tempos de serviço**;
- **decisões disparadas por informação dos sensores**;
- **simulação microscópica com tráfego elétrico disputando os carregadores**.

## 2. Requisitos de revista Q1 e situação atual

| Requisito | Situação | O que fazer |
|---|---|---|
| **Escala** | `data/week1`: 30 pontos (60 a 120 contêineres), 1 caminhão, semana calibrada | 50 pontos ou mais numa rede real; idealmente vários caminhões |
| **Caso real** | rede sintética, demanda não calibrada | rede real (OpenStreetMap, por exemplo Campinas) e calibração com dados abertos de sensores |
| **Baselines fortes** | só heurísticas | replanejamento periódico com VRP ou política no estilo de Wouda et al. |
| **Rigor** | 2 a 3 seeds | 10 ou mais seeds, intervalos de confiança, teste em dias e demandas não vistos |
| **Reprodutibilidade** | ambiente local; ver seção 5 | código aberto, níveis padronizados, sementes determinísticas |

## 3. Posicionamentos possíveis

| | Foco | Revistas candidatas | Dificuldade |
|---|---|---|---|
| **1. Aplicado / sustentabilidade** | cidade real e conclusões práticas: valor do sensor, eletrificação, dimensionamento de bateria e carregador | *Waste Management*, *Resources, Conservation & Recycling*, *Sustainable Cities and Society* | **mais realista** |
| **2. IA aplicada** | benchmark + C-SMDP + PPO com restrição e máscara, com ablações | *Expert Systems with Applications*, *Engineering Applications of AI*, *IEEE T-ITS* | média; exige ganho claro sobre as baselines |
| **3. Pesquisa operacional / transporte** | contribuição metodológica (épocas disparadas por sensores, RL combinado com otimização) contra solvers exatos | *EJOR*, *Transportation Research Part C*, *Computers & OR* | **mais difícil** |

As classificações Q1 são do nosso conhecimento e mudam: conferir no Scimago ou no JCR.

## 4. Roteiro de experimentos (rascunho)
1. **Desempenho**: RL (PPO com máscara + CMDP) × heurística (`min_fill = 0,6`) × aleatória × baseline da pesquisa operacional, nos níveis 1 e 2 e no cenário real.
2. **Valor do sensor**: sensor perfeito × ruidoso × só contagem de depósitos (POMDP; política com memória).
3. **Épocas de decisão**: só chegada × chegada + intervalo × chegada + eventos de sensor.
4. **Restrição**: CMDP (Lagrangiano) × penalidade fixa × sem restrição.
5. **Desconto pelo tempo**: `γ^Δt` × `γ` fixo.
6. **Sensibilidade**: demanda (1× a 6×), tamanho da bateria, potência do carregador, número de carregadores.
7. **Generalização**: treinar em um conjunto de dias e testar em outros, além de mudanças de demanda.
8. **Operação de pelo menos 1 semana**: avaliar a política em sequência de turnos e dias, com continuidade das lixeiras, recarga noturna e dias úteis contra fim de semana.

## 5. Pendências do ambiente apontadas por avaliação externa (03/12/2026)
Todas resolvidas (detalhes em [projeto-ambiente.md](projeto-ambiente.md)).

| Problema | Situação |
|---|---|
| Parada recusada pelo SUMO podia tirar o caminhão da simulação sem coletar | **resolvido**: volta na quadra quando o lugar ficou para trás; se ainda falhar, o destino não muda e o caminhão continua esperando (`info["action_failed"]`) |
| Tráfego não determinístico entre processos (`set` com `PYTHONHASHSEED`) | **resolvido**: listas ordenadas; testado com dois `PYTHONHASHSEED` e episódios idênticos |
| Dois relógios (lixo às 6 h, tráfego à meia-noite) | **resolvido**: SUMO começa às 5h30 (`--begin`), aquece 30 min e o turno começa às 6 h |
| Carros de fundo estacionando nas lixeiras e no aterro (encontrado na revisão) | **resolvido**: lixeiras e aterro excluídos dos destinos do tráfego de fundo |
