# Revisão de literatura

Levantamento inicial (dezembro de 2026) de trabalhos próximos ao ambiente de coleta de lixo com caminhões elétricos em SUMO.

> **Limitação:** este levantamento foi feito a partir de resumos e trechos de busca, sem leitura completa dos artigos. Antes de qualquer afirmação de novidade, fazer uma busca sistemática (Scopus, Web of Science, IEEE Xplore) e ler na íntegra os trabalhos marcados como **prioritários**.

## 1. Quando o agente decide (épocas de decisão)

| Trabalho | Como decide | Observação |
|---|---|---|
| Deep RL para despacho dinâmico de veículos ([arXiv 2307.07508](https://arxiv.org/pdf/2307.07508)) | Por eventos: chegada de novo chamado ou fim de viagem | Intervalos aleatórios entre decisões → modelado como SMDP |
| **Prioritário:** *Learning to Route Electric Trucks Under Operational Uncertainty* ([arXiv 2604.26566](https://arxiv.org/pdf/2604.26566)) | SMDP orientado a eventos: decide quando o caminhão entra em um estado que pede ação | Roteamento + recarga de caminhões elétricos; PPO com conjunto de ações variável. Trabalho mais próximo do nosso |
| Recarga de ônibus elétricos no trajeto ([tese, U. Alberta](https://era.library.ualberta.ca/items/0206b146-6073-47c5-8ffb-0a0477c1c7a4/download/5086d98e-3325-4a67-a076-22047d224401)) | Épocas de decisão aleatórias | Justifica SMDP pela aleatoriedade do trânsito |
| Roteamento de EVs com recarga intermediária ([Dorokhova et al., 2021](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8187862/)) | MDP comum, uma decisão por nó | Q-learning, sem SMDP |
| Roteamento de EVs com V2G ([arXiv 2204.05545](https://arxiv.org/pdf/2204.05545)) | Uma decisão por atribuição de veículo a nó | MDP por época |

**Conclusão:** decidir na chegada ao destino (por evento) é o padrão. Nosso gatilho "na chegada" segue essa linha.

## 2. Desvio no meio do caminho

- Muitos trabalhos **proíbem** mudar o destino com o veículo a caminho, por exemplo em coleta e entrega com vários veículos ([arXiv 2207.00885](https://arxiv.org/pdf/2207.00885v3.pdf)).
- Quem permite, **replaneja quando chega informação nova** (um novo pedido, por exemplo). Esse é o MDP baseado em rotas de Ulmer et al. ([Iowa](https://iro.uiowa.edu/esploro/outputs/journalArticle/On-modeling-stochastic-dynamic-vehicle-routing/9984380425102771), [AAAI](https://cdn.aaai.org/ojs/6685/6685-40-9914-1-10-20200521.pdf)).
- Um trabalho sobre gatilhos de replanejamento aponta o custo de mudar o destino com o motorista já a caminho ([CORE](https://core.ac.uk/download/301372274.pdf)).
- Revisão de RL para roteamento dinâmico e estocástico: solvers exatos exploram bem o espaço de ações; RL avalia melhor o efeito futuro; poucos métodos fazem os dois ([arXiv 2103.00507](https://arxiv.org/pdf/2103.00507.pdf)).
- **Não encontramos trabalhos com intervalo fixo de decisão** (como os nossos 120 s). O gatilho usual é informação nova.

## 3. Tempo variável entre decisões

- A correção padrão em SMDP é descontar por **`γ^τ`**, com τ = tempo até a próxima decisão. Na prática, é a única diferença para um MDP ([arXiv 2108.06161](https://arxiv.org/pdf/2108.06161.pdf); [arXiv 2408.13333](https://arxiv.org/pdf/2408.13333)).
- Em ambientes com tempo variável, só os algoritmos com essa correção aprenderam a política ótima; as versões MDP comuns não ([arXiv 2006.16210](https://ar5iv.arxiv.org/html/2006.16210)).
- **Lacuna prática:** não encontramos como aplicar `γ^τ` em PPO ou DQN de bibliotecas prontas. É preciso adaptar a GAE e o alvo do DQN.

## 4. Coleta de lixo

| Trabalho | Abordagem | Relevância |
|---|---|---|
| Wouda et al., 2024 ([arXiv 2409.13386](https://arxiv.org/html/2409.13386v1)) | Roteamento com coleta de prêmios + meta-heurística, nível estimado pelo número de depósitos | Mais de 40% de redução em custo de rota e 25% na frota; sensores mais avançados quase não reduziram custos. **Baseline forte a superar** |
| BIN-CT, Ferrer e Alba ([arXiv 1807.01603](https://arxiv.org/pdf/1807.01603)) | Previsão do nível dos contêineres para gerar rotas | Modelagem do enchimento |
| Revisão em CEJOR ([Springer](https://link.springer.com/article/10.1007/s10100-023-00892-y)) | Revisão | Sugere modelar o nível das lixeiras como demanda estocástica |
| Nguyen et al., EJOR 2025 ([RePEc](https://econpapers.repec.org/RePEc:eee:ejores:v:327:y:2025:i:1:p:309-325)) | Deep RL guiando busca local (lixo eletrônico) | RL como seletor de operadores, não como política de rota |
| Lixo hospitalar ([PMC11861366](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11861366/)) | DQN + A* | VRP capacitado, sem dinâmica de enchimento |
| **Prioritário:** Pendyala, Atamna e Glasmachers ([arXiv 2404.02577](https://arxiv.org/pdf/2404.02577); [arXiv 2503.17194](https://arxiv.org/pdf/2503.17194)) | PPO + currículo + engenharia de recompensa (contêineres de triagem) | **PPO do zero falhou**; só funcionou com currículo e recompensa desenhada. Causas: recompensa atrasada e eventos críticos raros (transbordo) |
| TMORL ([thesai.org](https://thesai.org/Downloads/Volume16No11/Paper_74-Transformer_Driven_Multi_Agent_Reinforcement_Learning_Framework.pdf)) | Multiagente com transformer, recompensa multiobjetivo | Relata redução de combustível, tempo e transbordo; resultados dos próprios autores |

## 5. Ferramentas com SUMO

- Não há ambiente pronto para redirecionamento de veículos; o comum é um wrapper próprio sobre o TraCI.
- [sumo-rl](https://awesome.ecosyste.ms/projects/github.com%2Flucasalegre%2Fsumo-rl): semáforos, interface Gymnasium. Referência de estrutura.
- [RouteRL](https://arxiv.org/pdf/2502.20065): escolha de rota multiagente com SUMO + PettingZoo.

## 6. Lacuna observada

Na busca inicial, **não encontramos** um trabalho que combine todos estes elementos:

1. caminhões de lixo **elétricos** (bateria e recarga);
2. **dinâmica de enchimento** das lixeiras e capacidade do caminhão;
3. **simulação microscópica de tráfego** (SUMO), com consumo de energia e trânsito realistas;
4. decisões em **SMDP por eventos**, com **desvio no caminho** disparado por informação nova;
5. ambiente **aberto** compatível com Gymnasium.

Os mais próximos cobrem partes: caminhões elétricos em SMDP (2604.26566), coleta com nível de enchimento sem RL (Wouda et al.) e RL em contêineres de lixo sem roteamento (Pendyala et al.).
