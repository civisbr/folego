# Habilidade histórica das previsões diárias de PM2,5

O estudo mede a concordância entre a previsão ambiental arquivada do CAMS e o CAMS EAC4 por região de saúde, estação austral e antecedência. Avalia também se a previsão tem MAE menor que transportar a estimativa D0 da rodada anterior. O [notebook educacional](../notebooks/habilidade-previsao-pm25.ipynb) executa por padrão um exemplo sintético calculável à mão e pode repetir o recorte histórico com os dois Parquets locais.

## Desenho

A unidade é a combinação região de saúde, data de emissão e antecedência. Os dois produtos trazem médias regionais de PM2,5 total em µg/m³, ponderadas pelo WorldPop 2020. O pipeline usa dias locais UTC−3, com oito passos de três horas por dia. A rodada CAMS é das 00 UTC. D0 corresponde à data nominal da rodada e D1–D4 correspondem aos quatro dias locais seguintes.

A partição de desenvolvimento vai de 01/01/2019 a 31/12/2024 e o teste congelado vai de 01/01 a 31/12/2025. Emissão e validade devem estar na mesma partição. A auditoria valida chaves únicas, concentrações finitas, antecedências inteiras e a igualdade entre data de validade e data de emissão mais a antecedência. As estações DJF, MAM, JJA e SON usam o mês de validade. A grade retém estados de cobertura, em ordem de prioridade: validade fora da partição, previsão ausente, EAC4 ausente, avaliada. O fim da série EAC4 em 30/12/2025 fica visível nas contagens. Os limiares de 15 e 35 µg/m³ foram fixados no desenho, ambos inclusivos para EAC4 e para a previsão. Nenhum parâmetro foi ajustado.

O erro é previsão menos EAC4. O módulo calcula média assinada (viés), média absoluta (MAE), raiz do erro quadrático médio (RMSE) e correlação de Pearson. Para os excedentes, contabiliza acertos positivos (TP), falsos alarmes (FP), eventos perdidos (FN) e acertos negativos (TN). Sensibilidade = TP/(TP+FN), precisão = TP/(TP+FP) e razão de falsos alarmes = FP/(TP+FP). Razões e correlações indefinidas aparecem sem valor, com suporte reportado.

A **persistência da estimativa prevista anterior** transporta o D0 da rodada da região da véspera de calendário para os cinco leads da rodada atual. Um dia sem rodada D0 deixa o comparador ausente. A primeira emissão do teste pode usar o D0 de 31/12/2024. O horário de disseminação efetiva da rodada não consta do arquivo. O ganho de MAE é 1 − MAE da previsão dividido pelo MAE da persistência, no mesmo subconjunto pareado. MAE zero da persistência torna o ganho indefinido.

## Insumos e recorte histórico

Comparação histórica preliminar de Madeira-Mamoré, RO (`11004`), São Paulo, SP (`35016`) e Baixada Cuiabana, MT (`51002`). O recorte usa três regiões de contextos distintos para demonstrar o método. Os totais abaixo dão o mesmo peso a cada par região–emissão dentro do lead. Os nomes e códigos vêm da [malha regional do repositório](../web/public/data/regions.geojson).

Os arquivos restaurados do inventário `manifest-v1.json` do arquivo ambiental no R2 foram usados conforme o [guia de dados](dados-r2.md). Os metadados acompanham os Parquets em `data/marts/exposure/` e registram o CAMS global reanalysis (EAC4, DOI `10.24381/d58bbf47`), a previsão global de composição atmosférica CAMS e o WorldPop 2020.

| Arquivo | Bytes | SHA-256 |
| --- | ---: | --- |
| `pm25-forecast-daily.parquet` | 43.797.578 | `31e9bdd6d01292fdb56970ea8f19f2bd20015714b58cd9d6a6c5483d0bbcf3d9` |
| `pm25-forecast-daily.parquet.source.json` | 26.480 | `0c9f6ff7df2a62f7e433d1cb160636c8f06ce5038948797ec8322243cb3f212e` |
| `pm25-daily.parquet` | 18.160.866 | `4e9d20bc4342a0253da32b9edb8fb60d19b2a837b1c69c2bf33e9f14ad2708f8` |
| `pm25-daily.parquet.source.json` | 2.418 | `81cf236420426fbb7457faab0d5857522ae0539db08266c393ab90c96f8c3eb1` |

No recorte há 38.355 registros de previsão, emitidos de 01/01/2019 a 31/12/2025 com validade até 04/01/2026, e 15.339 registros EAC4, de 01/01/2012 a 30/12/2025. A etapa de leitura projeta as colunas necessárias e filtra os códigos na consulta Parquet.

## Resultados

No desenvolvimento, os pares avaliados variaram de 6.576 em D0 a 6.564 em D4, com três pares sem comparador por lead em 01/01/2019. Houve 30 alvos fora da partição no fim de 2024. No teste, 30 alvos caíram em janeiro de 2026 e outros 15, com validade em 31/12/2025, ficaram sem EAC4 (três por lead). Todos os 60 alvos fora da respectiva partição tinham previsão. Houve zero previsões ausentes nos dias elegíveis do recorte e todos os pares avaliados de 2025 tinham comparador.

| Lead no teste | Pares avaliados e pareados | Viés | MAE | RMSE | Correlação | MAE da persistência | Ganho de MAE |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| D0 | 1.092 | −7,436 | 9,469 | 16,159 | 0,802 | 9,938 | 4,7% |
| D1 | 1.089 | −7,814 | 9,419 | 16,041 | 0,803 | 10,648 | 11,5% |
| D2 | 1.086 | −8,127 | 9,523 | 16,076 | 0,802 | 10,893 | 12,6% |
| D3 | 1.083 | −8,384 | 9,854 | 16,453 | 0,778 | 10,959 | 10,1% |
| D4 | 1.080 | −8,500 | 9,957 | 16,687 | 0,765 | 11,047 | 9,9% |

Viés, MAE e RMSE em µg/m³. Em 2025, o MAE agrupado ficou abaixo da persistência em todos os leads. O ganho varia por região. Em Madeira-Mamoré, foi de +6,1% em D0 e −4,4% em D4 (364 e 360 pares). No DJF de 2025, o viés D0 foi de −0,24 µg/m³ em Madeira-Mamoré, −10,19 em São Paulo e −0,49 em Baixada Cuiabana (89 pares por região).

| Lead no teste | Limiar (µg/m³) | TP | FP | FN | TN | Positivos EAC4 | Positivos previsão | Sensibilidade | Precisão | Razão de falsos alarmes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| D0 | 15 | 301 | 22 | 143 | 626 | 444 | 323 | 67,8% | 93,2% | 6,8% |
| D0 | 35 | 26 | 1 | 182 | 883 | 208 | 27 | 12,5% | 96,3% | 3,7% |
| D4 | 15 | 278 | 18 | 161 | 623 | 439 | 296 | 63,3% | 93,9% | 6,1% |
| D4 | 35 | 42 | 5 | 166 | 867 | 208 | 47 | 20,2% | 89,4% | 10,6% |

Em D0, no limiar de 35 µg/m³, a precisão de 96,3% veio acompanhada de 182 eventos EAC4 perdidos em 208. Os dois produtos são modelados pelo CAMS e podem compartilhar erros. A comparação é descritiva e o recorte de três regiões tem alcance local. Validação com monitores, disponibilidade efetiva da rodada e inferência sobre diferenças de habilidade exigem estudos adicionais. As diferenças apresentadas aqui não têm intervalos de incerteza.

## Reprodução

Execute da raiz do repositório. Use o diretório externo que contém os Parquets restaurados. Para executar o modo sintético, remova a atribuição de `FOLEGO_FORECAST_DATA_DIR`. Um caminho real informado com arquivos ausentes gera um erro com a lista de caminhos requeridos.

```sh
FOLEGO_FORECAST_DATA_DIR=/caminho/absoluto/para/exposure uv run --frozen python - <<'PY'
import json
from pathlib import Path

notebook = Path("notebooks/habilidade-previsao-pm25.ipynb")
scope = {}
for cell in json.loads(notebook.read_text())["cells"]:
    if cell["cell_type"] == "code":
        exec("".join(cell["source"]), scope)

pl = scope["pl"]
in_test = pl.col("partition") == "test"
print(scope["coverage"].filter(in_test).select(
    "lead_day", "n", "bias", "mae", "rmse", "correlation", "paired_baseline_mae", "mae_skill",
).to_dicts())
print(scope["pooled_events"].filter(in_test & pl.col("lead_day").is_in([0, 4])).to_dicts())
PY
```
