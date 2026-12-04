# Auditoria preliminar do CAMS com o MonitorAr em 2025

A estação de Irajá, no Rio de Janeiro, foi a única selecionada no recorte de três municípios. Nos 321 dias comparáveis no D0, o PM2,5 previsto para a região de saúde foi, em média, 11,88 µg/m³ maior que a concentração medida na estação. No limiar analítico de 15 µg/m³, a previsão e a estação ficaram ambas acima ou no limiar em 44 dias. Em 194 dias apenas a previsão atingiu o limiar e em um dia apenas a estação o atingiu. Essa é uma comparação entre uma previsão regional e uma medição pontual.

## Recorte e critérios

Os municípios escolhidos para o piloto foram Rio de Janeiro, São Paulo e Brasília. Para cada município, a seleção usa a estação com mais dias elegíveis e desempata pelo identificador, sem consultar os erros de previsão. Um dia requer 18 horas distintas com concentração registrada. Uma estação requer pelo menos 240 dias elegíveis em 2025.

O leitor usa a concentração de MP2,5, valores finitos e não negativos, status `VA` e código `V` ou em branco. Um código em branco permanece sujeito ao status da medição e à ressalva de qualidade da fonte. As médias aritméticas usam horários inteiros. Repetições iguais contam uma vez e medições conflitantes da mesma estação e hora são excluídas. O MMA informa que a exportação automática pode conter inconsistências e medições ainda sem validação técnica. [Dados do MonitorAr de 2025](https://dados.mma.gov.br/dataset/ar-puro-monitorar/resource/e4f35322-b8a7-423c-bc12-21bbd0804a0a) · [Dicionário e nota de qualidade do MMA](https://dados.mma.gov.br/dataset/5be05b46-3bda-4f6e-9bf2-810e716fff33/resource/09c0df22-3688-45f6-b8da-40eb55012477/download/arquivo-auxiliar-dados-monitorar.pdf)

O município da estação é associado à região de saúde pela tabela territorial do Fôlego. A comparação exige emissão e validade em 2025 e antecedência D0–D4. Cada dia de validade usa a previsão daquela antecedência. Os limiares de 15 e 35 µg/m³ são inclusivos nos dois lados. O cálculo registra dias sem previsão e dias com emissão fora da janela.

- **Rio de Janeiro.** Irajá, estação 383, região Metropolitana I (33005). A estação teve 321 dias elegíveis.
- **São Paulo.** Nenhuma estação teve dia elegível no arquivo nacional sob os filtros do estudo. Há registros com concentração ausente.
- **Brasília.** A melhor cobertura foi de 64 dias elegíveis, abaixo do mínimo.

## Resultados em Irajá

| Antecedência | Dias pareados | Erro absoluto médio (µg/m³) | Viés previsão menos medição (µg/m³) | Ambos ≥15 | Só previsão ≥15 | Só estação ≥15 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| D0 | 321 | 12,21 | +11,88 | 44 | 194 | 1 |
| D1 | 320 | 12,65 | +12,32 | 42 | 206 | 3 |
| D2 | 319 | 12,47 | +12,05 | 41 | 202 | 4 |
| D3 | 318 | 12,44 | +11,79 | 41 | 196 | 4 |
| D4 | 317 | 12,71 | +12,16 | 42 | 192 | 3 |

No limiar de 35 µg/m³, a estação registrou um dia de excedência no recorte, que a previsão perdeu em todos os horizontes. A previsão excedeu o limiar em outros 10 dias no D0 e 17 dias no D4. Um único evento observado dá pouca informação sobre a detecção de episódios intensos.

O CSV não especifica fuso nos horários. A análise principal usa as datas e horas como chegam. Na sensibilidade, os horários são tratados como UTC e deslocados em três horas para a mesma estação. O viés variou de +11,88 para +11,87 µg/m³ no D0 e de +12,16 para +12,14 µg/m³ no D4. O deslocamento modificou a classificação de alguns eventos. A interpretação operacional exige confirmar a referência horária com o provedor.

A média prevista é regional e ponderada pela população. A estação mede a concentração em um ponto. Parte da diferença pode refletir a escala espacial, a localização da estação e a disponibilidade e qualidade das medições. Os resultados descrevem uma estação em 2025. Para ampliar a avaliação, é preciso obter séries tecnicamente validadas e comparar previsões extraídas perto das estações, preservando separadamente a avaliação do produto regional.

## Reproduzir

Veja o [notebook Jupyter](../notebooks/monitorar-pm25-2025.ipynb) e os [resultados agregados com hashes SHA-256](evidence/monitorar-pm25-2025.json). Restaure o único Parquet de previsões regionais conforme o [guia do R2](dados-r2.md). O programa lê o ZIP do MMA em fluxo e grava somente o JSON de métricas.

```sh
OPENBLAS_NUM_THREADS=1 POLARS_MAX_THREADS=1 uv run --frozen python -m folego.evaluate.monitorar_pm25 \
  --monitorar /caminho/dados_monitorar_2025.zip \
  --forecast /caminho/pm25-forecast-daily.parquet
```

## Comparador de estação e célula CAMS

A [página de desempenho](https://civisbr.github.io/folego/#desempenho-pm25) permite filtrar estação, mês, antecedência e limiar. A previsão regional tem um resultado com todos os pares disponíveis. Em Irajá, as duas linhas adicionais usam o mesmo conjunto de dias com medição e ambas as previsões, para comparar as escalas sem mudar a amostra.

Para Irajá, usamos a célula CAMS mais próxima de −22,902778°, −43,2075° no recorte de 1º a 31 de julho de 2025. A célula ficou centrada em −22,8°, −43,2°. A requisição ao ADS usou área norte/oeste/sul/leste `[-22.4, -43.8, -23.4, -42.8]`, rodada 00 UTC e passos de 3 a 120 horas, de três em três horas. O agregador usa as mesmas médias diárias UTC−3 da previsão regional. O arquivo de grade tem SHA‑256 `b07a8c668109a0e60fb0cebd31423bf24d0b53b1c8f792e5fc47ed3b17535b47`.

Em 31 dias comuns no D0 de julho, o erro absoluto médio foi **12,41 µg/m³** para a média regional e **12,82 µg/m³** para a célula. Os vieses foram +10,55 e +10,41 µg/m³, respectivamente. O recorte não mostrou melhora do erro absoluto médio ao aproximar a previsão da estação.

A segunda etapa examinou o arquivo nacional de 2025 para estações em UFs no fuso UTC−3, exigindo código de validação explícito `V` além do status `VA`. Para limitar o primeiro comparador, selecionamos as estações com mais dias elegíveis nas duas primeiras UFs distintas do ranking de cobertura. A seleção usou somente a cobertura antes de parear as previsões. A estação CIC em Curitiba (126593, região 41002) teve 335 dias elegíveis. Leandrinho em Dias d’Ávila (188, região 29004) teve 317. O erro absoluto médio D0 foi de 3,36 e 3,04 µg/m³, respectivamente. A marcação consta da exportação nacional e não certifica o conjunto completo junto aos operadores. A referência horária também requer confirmação. A camada pública de MP2,5 do QUALAR oferece as últimas 48 horas e o serviço histórico consultado exige autenticação. [Camada pública da CETESB](https://arcgis.cetesb.sp.gov.br/server/rest/services/QUALAR/CETESB_QUALAR/MapServer/2) · [Acesso ao QUALAR](https://qualar.cetesb.sp.gov.br/qualar/)

O [JSON do painel](../web/public/data/pm25-performance.json) contém somente médias diárias ambientais e a identificação pública das estações. Reproduza com:

```sh
OPENBLAS_NUM_THREADS=1 POLARS_MAX_THREADS=1 uv run --frozen --extra climate \
  python -m folego.evaluate.pm25_performance \
  --monitorar /caminho/dados_monitorar_2025.zip \
  --forecast /caminho/pm25-forecast-daily.parquet \
  --point /caminho/cams-iraja-julho-2025.zip \
  --output web/public/data/pm25-performance.json
```

O [estudo de escolha por turno em Irajá](estudo-pm25-turnos-iraja.md) avalia a cobertura horária municipal e uma regra de calendário fora da amostra.
