# PM2,5 por turno em Irajá

O estudo testa uma decisão concreta em dias de semana. Uma atividade normalmente feita às 7h pode começar às 13h quando a concentração ambiente prevista for menor. As janelas de três horas e o padrão da manhã são hipóteses de pesquisa. A decisão real depende da agenda de quem organiza a atividade.

## Teste fora da amostra

A tabela horária do MonitorAr-Rio declara concentrações de PM2,5 em µg/m³. Usamos a estação Irajá (IR, código 5), com uma leitura não negativa por hora em cada janela, 7h–10h e 13h–16h. Leituras conflitantes excluem o dia. Leituras idênticas na mesma hora contam uma vez. Consideramos dias de segunda a sexta, incluindo feriados. A consulta encontrou 18.084 linhas de 1º de janeiro de 2024 a 31 de março de 2026. Essa última data é também o registro de PM2,5 mais recente encontrado na fonte consultada. [MonitorAr-Rio](https://services1.arcgis.com/OlP4dGNtIcnD3RYf/arcgis/rest/services/Qualidade_do_ar_dados_horarios_2011_2018/FeatureServer)

A regra escolhe a tarde quando a mediana de manhã menos tarde para aquele mês, calculada apenas em 2024, for de pelo menos 2 µg/m³. Exigimos sete dias pareados para estimar a mediana. Nos demais casos a atividade fica de manhã. O limiar de 2 µg/m³ é um parâmetro do exercício. Avaliamos os dias de 1º de janeiro de 2025 a 31 de março de 2026. A regra, o horário fixo e o melhor turno observado usam os mesmos dias dentro de cada interpretação do relógio.

| Medida no período de teste | Horário local descrito pelo município | Se o carimbo exigir conversão UTC → local |
| --- | ---: | ---: |
| Dias de semana com as duas janelas completas, de 325 | 276 | 271 |
| Mudanças para a tarde | 141 | 90 |
| Mudanças com concentração menor | 99 | 56 |
| Mudanças com concentração maior | 37 | 33 |
| Mudanças com concentração igual | 5 | 1 |
| Redução média com a regra, comparada à manhã (µg/m³) | 3,18 | 0,80 |
| Redução média com a tarde fixa, comparada à manhã (µg/m³) | 4,24 | 1,75 |
| Redução média com o melhor turno observado, comparada à manhã (µg/m³) | 5,34 | 3,05 |

As médias incluem os dias em que o horário fica na manhã. O melhor turno observado é um teto retrospectivo que usa a medição dos dois turnos. A tarde fixa obteve maior redução média nos dias observados, mas exige disponibilidade todas as tardes. A regra de calendário troca menos vezes e, em 37 trocas na leitura principal, leva a uma concentração maior. O ganho de uma previsão por turno precisará ser medido contra os dois horários fixos e contra a regra de calendário, respeitando o número de mudanças que o parceiro puder absorver.

A descrição do serviço declara que os horários estão em GMT−3 após a alteração de novembro de 2023, enquanto o esquema REST da tabela declara UTC para o campo de data. A análise principal usa os horários exibidos pelos números da API como horário local, conforme a descrição. A coluna de sensibilidade subtrai três horas. A diferença entre os resultados torna importante confirmar a convenção com a fonte. As concentrações são medidas na estação e descrevem o ar nesse ponto. [Descrição da série](https://services1.arcgis.com/OlP4dGNtIcnD3RYf/arcgis/rest/services/Qualidade_do_ar_dados_horarios_2011_2018/FeatureServer) · [Metadados da tabela](https://services1.arcgis.com/OlP4dGNtIcnD3RYf/arcgis/rest/services/Qualidade_do_ar_dados_horarios_2011_2018/FeatureServer/2?f=pjson)

## Da referência à previsão

Para avaliar uma previsão feita na véspera, fixe as duas janelas com um parceiro e use a previsão CAMS no ponto mais próximo de Irajá, com horário de validade compatível com cada janela. Com passos de três horas, avalie explicitamente se o instante amostrado representa a média medida nas três horas, ou use passos mais finos se disponíveis. O inventário [R2 do Fôlego](dados-r2.md) contém o Parquet histórico diário e um arquivo subdiário de 28 de novembro de 2026 para o Brasil. O arquivo pode servir para testar a leitura dos passos, mas sua rodada é posterior ao período municipal avaliado. O recorte independente de julho de 2025 está documentado no [estudo de desempenho do MonitorAr](estudo-monitorar-pm25.md#comparador-de-estação-e-célula-cams). O SHA-256 desse recorte não apareceu no inventário R2 consultado. Procure uma cópia em outro cache antes de solicitar o recorte novamente. Uma etapa em operação também precisa de uma fonte recente e dos horários reais de recebimento das observações e do CAMS.

Veja o [notebook reproduzível](../notebooks/iraja-pm25-turnos.ipynb) e o [registro das métricas](evidence/iraja-pm25-turns.json). O notebook abre as métricas salvas e permite recalcular com três consultas pequenas ao serviço municipal.

```sh
uv run --frozen python -m folego.evaluate.iraja_pm25_turns \
  --output /tmp/iraja-pm25-turnos.json
```
