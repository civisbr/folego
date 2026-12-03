# Calor, PM2,5 e internações de 0 a 4 anos

**Pesquisa histórica preliminar em Madeira-Mamoré (RO).** Na janela de 2019–2025, a razão entre as associações respiratórias de +10 µg/m³ de PM2,5 em dias quentes e de referência foi 0,9973 (IC95% 0,9819 a 1,0131). Para a média de PM2,5 dos dias 0 a 2, a razão foi 0,9948 (0,9795 a 1,0103). Os dois intervalos incluem 1 e admitem diferenças nos dois sentidos. O controle de lesões também teve intervalos de interação que incluem 1.

## Recorte e fontes

- Região de saúde **11004, Madeira-Mamoré**, escolhida pela [conferência de ingestão do SIH em 2019](pilots/madeira-mamore-2019.md), antes de ajustar este modelo. A conferência anterior usou competência de processamento. Aqui a unidade é o dia de internação dos residentes da região.
- Faixa de **0 a 4 anos**, com dois desfechos distintos do SIH/SUS, respiratório (J00–J99) e lesões (S00–T98). O painel contabiliza AIHs normais. Lesões são um controle negativo diagnóstico imperfeito, pois também podem variar com o calor e com atividades sazonais.
- PM2,5 diário da reanálise CAMS EAC4 em µg/m³, ponderado pelo WorldPop 2020, e temperatura média e umidade relativa diárias do ERA5. A ponderação do PM2,5 serve para caracterizar a exposição ambiental regional. O modelo compara contagens médias esperadas dentro da região. Uma taxa de incidência exigiria denominadores regionais anuais para crianças de 0 a 4 anos.
- Feriados regionais e SRAG viral hospitalizada do SIVEP-Gripe. A covariável `srag` do painel já é `log1p` da soma regional de casos por início de sintomas nos sete dias anteriores. O ajuste usa a coluna na escala original do painel.
- Painel privado `data/marts/panel/national-cams-era5.parquet`, com manifesto adjacente `.parquet.source.json`. Janela certificada de internações de 01/01/2012 a 31/01/2026. Cobertura conjunta do painel de 08/01/2012 a 30/12/2025.
- Painel de 618.303.567 bytes com SHA-256 `74e8373d28d11cb69a10b72da675ef30ccbc7b5c401f337e1e582a8e10b1fddf`. SHA-256 do manifesto `4e08aedeb3728396ef64b9355ee974939319889c254d2f659d3bda89a685d257`. O leitor calcula o hash por fluxo e consulta por região, idade, desfecho e data, projetando somente as colunas usadas. A projeção selecionou 10.212 linhas, duas por dia em 5.106 datas.

## Modelo e critérios de suporte

O P90 da temperatura média diária foi calculado de 01/01/2012 a 31/12/2018, sobre 2.550 dos 2.557 dias do calendário. Cada data pesa uma vez no P90. O limiar regional foi **28,0794 °C**. Um dia quente é aquele com temperatura média igual ou superior a esse limiar. A cobertura mínima da referência é 80%.

A análise vai de 01/01/2019 a 30/12/2025. Cada desfecho é ajustado por regressão Poisson com ligação log e com os termos principais de PM2,5 e calor, além da sua interação. O ajuste inclui temperatura média do dia linear e quadrática, temperatura da véspera linear, umidade, feriado, SRAG, efeitos de mês-ano e dia da semana. O modelo principal usa o PM2,5 do dia. A sensibilidade usa a média dos dias 0 a 2 em ordem retrospectiva e requer os três valores. O calendário diário torna explícitas as ausências de datas e de valores nas defasagens. Em ambas as janelas, a análise nos dois desfechos usa apenas dias com os dois desfechos e todos os regressores disponíveis.

Antes de ajustar, o código exige pelo menos 30 dias e 20 dias com alguma internação por regime e desfecho. Exige também 10 µg/m³ ou mais de sobreposição entre os intervalos P05–P95 de PM2,5 dos dois regimes. Esse critério limita extrapolações entre regimes. A identificação dos coeficientes ainda depende de haver variação dentro dos estratos de calendário. O ajuste verifica posto da matriz, convergência e finitude. Totais de saúde abaixo de 5 ficam suprimidos nos resultados.

O contraste em dias de referência é `exp(β_PM)`. Em dias quentes é `exp(β_PM + β_interação)`. A razão entre esses multiplicadores é `exp(β_interação)`. Os IC95% de Wald usam covariância robusta HAC com pesos de Bartlett em até 14 dias de calendário. Para o contraste quente, a variância usa `var(β_PM) + var(β_interação) + 2 cov(β_PM, β_interação)`. Apenas pares de observações à distância real de cada defasagem contribuem para a covariância. A dispersão de Pearson é a soma dos resíduos de Pearson ao quadrado dividida pelos graus de liberdade residuais.

## Resultados históricos

Os quatro ajustes usaram os mesmos 2.556 dias. As contagens de exclusão por dia ausente, exposição corrente ausente, defasagem incompleta e internação ausente foram todas zero. Os primeiros dias de janeiro puderam usar as exposições de dezembro de 2018. A próxima tabela reúne totais do período inteiro por regime de calor.

| Regime | Dias | Internações respiratórias | Internações por lesões |
| --- | ---: | ---: | ---: |
| Referência | 2.185 | 6.355 | 1.599 |
| Quente | 371 | 887 | 309 |

| PM2,5 em µg/m³ | Referência, mín. / P05 / P95 / máx. | Quente, mín. / P05 / P95 / máx. | Sobreposição P05–P95 |
| --- | ---: | ---: | ---: |
| No dia | 1,2 / 5,8 / 63,8 / 433,1 | 4,1 / 10,4 / 222,4 / 449,5 | 53,4 |
| Média dos dias 0 a 2 | 2,8 / 6,7 / 66,7 / 291,4 | 4,9 / 10,9 / 215,7 / 349,9 | 55,9 |

Os dias quentes alcançam concentrações bem mais altas no intervalo central. Os multiplicadores abaixo pressupõem uma associação linear na escala log dentro de cada regime, inclusive para concentrações acima da faixa de sobreposição.

| Desfecho e janela | RR por +10 em dias de referência (IC95%) | RR por +10 em dias quentes (IC95%) | Razão dos RRs (IC95%) | Dispersão |
| --- | --- | --- | --- | ---: |
| Respiratórias, no dia | 1,0028 (0,9894 a 1,0163) | 1,0001 (0,9840 a 1,0164) | 0,9973 (0,9819 a 1,0131) | 1,165 |
| Respiratórias, média 0 a 2 | 1,0040 (0,9878 a 1,0205) | 0,9988 (0,9828 a 1,0150) | 0,9948 (0,9795 a 1,0103) | 1,165 |
| Lesões, no dia | 1,0006 (0,9812 a 1,0204) | 1,0098 (0,9962 a 1,0237) | 1,0093 (0,9872 a 1,0319) | 1,071 |
| Lesões, média 0 a 2 | 1,0062 (0,9760 a 1,0372) | 1,0095 (0,9942 a 1,0251) | 1,0034 (0,9731 a 1,0345) | 1,071 |

A razão estimada para lesões se aproxima de 1 ao trocar a janela, e seu intervalo se alarga. As incertezas são apresentadas separadamente por desfecho. Comparar a interação nas duas séries por diferença formal exigiria considerar a covariância entre elas. Erro de medição do PM2,5 e da temperatura regionais, atividade sazonal e confusão residual limitam a interpretação. O PM2,5 inclui todas as fontes presentes na reanálise. Os resultados dizem respeito a associações nas internações do SUS nesta região e período.

Uma conferência independente reconstruiu o recorte diário por SQL em DuckDB e reajustou os quatro modelos por fórmula com a covariância HAC de 14 dias do statsmodels. A conferência confirmou a cobertura diária contínua, o P90, os totais por regime e a dispersão. A maior diferença absoluta entre os 12 contrastes e seus limites de confiança foi inferior a 1,5 × 10⁻¹⁴.

## Demonstração sintética e execução

O [notebook](../notebooks/calor-pm25-internacoes.ipynb) usa dados fictícios por padrão e constrói um exemplo de cálculo com os coeficientes conhecidos. No dia 0, o gerador usa interação log de 0,16 para respiratórias e 0 para lesões, equivalentes a razões dos RRs de 1,1735 e 1. Com a semente 8602, o ajuste recuperou respectivamente 1,1833 (IC95% 1,1679 a 1,1990) e 1,0112 (0,9898 a 1,0331). A média dos dias 0 a 2 é uma análise de sensibilidade. O gerador define a associação no dia 0.

    uv run --frozen python -m folego.evaluate.heat_pm25

    uv run --frozen python -m folego.evaluate.heat_pm25 \
      --panel /caminho/privado/national-cams-era5.parquet \
      --expected-sha256 74e8373d28d11cb69a10b72da675ef30ccbc7b5c401f337e1e582a8e10b1fddf

    uv run --frozen pytest tests/test_heat_pm25.py

Para o notebook em modo histórico, use `FOLEGO_HEAT_PANEL` com o caminho absoluto e, para conferir o mesmo arquivo, `FOLEGO_HEAT_SHA256` com o hash acima. O [guia de dados](dados-r2.md) localiza os produtos ambientais usados pelo painel. A execução histórica usa o painel privado e o manifesto disponíveis localmente.
