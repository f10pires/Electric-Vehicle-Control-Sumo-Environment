# Análise do ambiente e da dificuldade (heurística)

Avaliação feita em 03/12/2026, sem GUI, com tráfego de fundo, cenário `example1` (4 lixeiras, 8 carregadores, 1 aterro, 1 caminhão).

**Políticas comparadas:**
- **Heurística** (`TruckControl/rule_based.py`): decide só pela observação.
  1. SOC < 30% → carregador mais próximo, até 80%;
  2. carga ≥ 90% → aterro;
  3. lixeira mais cheia acima de `min_fill` (30%);
  4. sem nada a fazer → descarrega ou espera.

  A caminho de um destino, mantém o destino.
- **Aleatória**: destino sorteado a cada decisão.

> **Limitação:** 2 a 3 seeds por configuração. Os números mostram tendências, não diferenças estatisticamente testadas.

## 1. Heurística × aleatória por nível (média de 3 seeds)

| Nível | Política | Recompensa | Coletado (t) | Transbordo (t) | Energia (kWh) | Trocas no caminho | SOC mín. | Custo CMDP (h) | Bateria zerou |
|---|---|---|---|---|---|---|---|---|---|
| 0 (4 h) | heurística | **18,3** | 19,0 | 0 | 15 | 0 | 65% | 0 | 0/3 |
| | aleatória | 8,3 | 20,4 | 0 | 121 | 57 | 11% | 0,60 | 0/3 |
| 1 (4 h) | heurística | **7,4** | 8,4 | 0 | 20 | 0 | 63% | 0 | 0/3 |
| | aleatória | −3,4 | 8,7 | 0,09 | 121 | 57 | 11% | 0,60 | 0/3 |
| 2 (8 h) | heurística | **9,3** | 13,2 | 0 | 79 | 0 | 34% | 0 | 0/3 |
| | aleatória | −116,7 | 10,7 | 0,23 | 385 | 68 | 0% | 2,51 | **3/3** |

**Leitura:**
- **A recompensa separa as políticas** em todos os níveis.
- **Nos níveis 0 e 1, a coleta não é o gargalo**: a política aleatória coleta tanto quanto a heurística e quase não deixa transbordar. A diferença vem só de energia e trocas de destino.
- **No nível 2, a bateria passa a pesar**: a aleatória zera a bateria nas 3 execuções. A heurística fica em 30% a 38% de SOC e recarrega no máximo uma vez.
- **No nível 2 com a demanda padrão, a coleta continua folgada**: 11,6 t geradas em 8 h, nenhum transbordo.

## 2. Varredura de demanda (nível 2, heurística base, 2 seeds)

A taxa de depósitos λ̄ de todas as lixeiras foi multiplicada por um fator.

| Demanda | Gerado em 8 h (t) | Coletado (t) | Transbordo (t) | Energia (kWh) | Recargas | SOC mín. | Recompensa |
|---|---|---|---|---|---|---|---|
| 1× (padrão) | 11,6 | 14,3 | 0 | 84 | 0 | 37% | 10,1 |
| 2× | 23,1 | 25,7 | 0 | 129 | 0 | 31% | 18,7 |
| **4×** | 45,8 | 45,9 | **1,7** | 170 | **1** | 29% | 33,6 |
| 6× | 68,3 | 63,8 | **6,0** | 173 | 1 | 30% | 43,2 |

**Leitura:**
- **A capacidade de um caminhão fica em torno de 60 a 65 t por turno de 8 h.** Cada volta (coletas, ida ao aterro e 10 min de descarga) leva cerca de uma hora para cerca de 5,6 t.
- **Até 2×, o problema é folgado.** Não há transbordo nem recarga necessária.
- **Em 4×, todos os conflitos aparecem juntos**: transbordo começa, uma recarga é necessária e o SOC encosta no limite da heurística (30%).
- **Em 6×, a demanda passa da capacidade.** O transbordo é inevitável e o problema vira escolher qual lixeira deixar transbordar.

## 3. Variações da heurística (nível 2, demanda 4×, 2 seeds)

| Variante | Recompensa | Transbordo (t) | Energia (kWh) | Recargas |
|---|---|---|---|---|
| base (`min_fill = 0,3`) | 33,6 | 1,67 | 170 | 1 |
| `min_fill = 0,1` (coleta cedo) | 33,4 | 1,29 | 203 | 1 |
| **`min_fill = 0,6` (espera encher)** | **40,2** | **0,01** | **133** | **0** |
| `load_full = 0,6` (aterro cedo) | 33,5 | 1,10 | 157 | 1 |
| `soc_low = 0,5` (recarrega cedo) | 34,1 | 1,83 | 167 | 1 |

**Leitura:**
- **As decisões importam.** Só mudar o limiar de coleta melhora a recompensa em cerca de 20%, praticamente zera o transbordo e economiza 22% de energia e a recarga.
- Esperar a lixeira encher funciona porque cada parada tem custo fixo (3 min de serviço mais o deslocamento). Coletas maiores e menos frequentes aproveitam melhor o caminhão.
- **Há espaço para o RL**: a melhor regra fixa testada ainda é simples. Um agente pode, por exemplo, combinar nível, ritmo de enchimento aprendido, hora do dia, distância e carga.

## 4. Outras medidas
- **Decisões por turno**: de 110 a 160, com mediana de 120 s entre decisões. A maioria é disparada pelo intervalo, não por chegada.
- **Tempo de execução**: de 30 a 50 s por turno de 8 h, ou cerca de 3 a 4 decisões por segundo. Um milhão de decisões levaria de 3 a 4 dias em um único processo.
- **Sem erros do SUMO**: nenhuma parada recusada em todas as execuções.

## 5. Conclusões
1. **Os níveis 0 e 1, e o nível 2 com a demanda padrão, são fáceis**: servem para depuração e para o início do currículo.
2. **A região interessante é o nível 2 com demanda de 3× a 4×.** Coleta, transbordo, carga e bateria entram em conflito, e uma heurística razoável ainda deixa margem.
3. **Acima de cerca de 5×, o cenário fica além da capacidade de um caminhão.** Útil para testar priorização, mas a recompensa máxima possível já tem transbordo.
4. **A penalidade de bateria zerada (−100) domina a recompensa das políticas ruins**: cerca de 10 vezes a recompensa de um turno bom. Funciona como barreira, mas vale acompanhar no treino.

## 6. Decisão tomada
**O nível 2 passou a usar `demand_scale = 4`.** Verificação com o novo config (2 seeds):

| Heurística | Gerado (t) | Transbordo (t) | Energia (kWh) | Recargas | Recompensa |
|---|---|---|---|---|---|
| base (`min_fill = 0,3`) | 45,8 | 1,67 | 169 | 1 | 33,6 |
| `min_fill = 0,6` | 45,8 | 0,01 | 132 | 0 | **40,0** |

As tabelas das seções 1 a 3 foram medidas antes dessa mudança: o "nível 2" da seção 1 corresponde a 1×, e a linha 4× da seção 2 corresponde ao nível 2 atual.

**Depois das correções de robustez** (volta na quadra, determinismo, relógio único, lixeiras fora do tráfego de fundo), nível 2 com 2 seeds:

| Heurística | Transbordo (t) | Energia (kWh) | Recargas | Recompensa |
|---|---|---|---|---|
| base (`min_fill = 0,3`) | 1,03 | 169 | 1 | 36,4 |
| `min_fill = 0,6` | 0,01 | 128 | 0 | **40,4** |

Nenhuma ação recusada pelo SUMO nessas execuções. A heurística de 60% continua sendo a referência.

## 7. Próximos passos sugeridos
- **Paralelizar o treino**: vários ambientes, cada um com seu SUMO. Para isso, os arquivos de saída (`statistic-output`, `tripinfo-output`) precisam ter caminhos diferentes por processo ou ser desligados.
- **Mais seeds** (cerca de 10) para as comparações finais.
- **Baseline**: usar a melhor variante (`min_fill = 0,6`) como referência para o RL.
