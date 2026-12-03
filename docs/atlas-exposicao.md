# Atlas regional de episódios de PM2,5

O atlas compara a duração e a coincidência de episódios identificados por CAMS EAC4 e MERRA-2. O [notebook](../notebooks/atlas-exposicao.ipynb) começa com uma demonstração sintética e permite consultar uma região de saúde e um ano. A comparação histórica desta nota cobre três regiões e descreve a concordância entre duas reanálises.

## Unidade, eventos e cobertura

A unidade é a região de saúde em uma data do calendário UTC−3. Use os marts diários, que já contêm concentrações regionais ponderadas pela população e um total WorldPop 2020 por região. A chave é o código da região como texto e a data. Em cada fonte, a chave deve ser única, a população deve ser positiva e finita e as concentrações disponíveis devem ser finitas e não negativas. Para cada região, a variação temporal da população e a diferença entre as duas fontes devem ficar dentro de uma tolerância absoluta de 0,001 pessoa. O atlas usa o peso comum, tomando o mínimo validado do CAMS quando disponível e o do MERRA-2 nas demais regiões. Os manifestos precisam apontar para o mesmo raster WorldPop 2020 e a mesma malha regional versionada.

O critério primário exige PM2,5 diário **≥35 µg/m³ por pelo menos dois dias consecutivos** na mesma região e fonte. A sensibilidade usa **≥15 µg/m³**, com a mesma duração. Uma leitura abaixo do limiar, uma lacuna ou o fim da janela encerra a sequência observável. Um excedente isolado aparece somente na contagem de excedentes. O atlas registra início, fim, duração e pico de cada sequência, quantos dias têm leitura na outra fonte e quantos pertencem simultaneamente a episódios. Quando a sequência é adjacente a uma lacuna ou à borda da janela, a extremidade correspondente tem continuidade incerta.

O algoritmo classifica toda a janela antes de resumir por ano. Registra um episódio no ano da primeira data observada da sequência e reparte suas pessoas-dia conforme a data dos dias classificados. O calendário regional inclui dias ausentes de ambas as fontes. A tabela anual distingue cobertura pareada, cobertura em apenas uma fonte e ausência de cobertura. Entre os dias pareados, discrimina pertencimento a episódio em ambos os produtos, em apenas um deles ou em nenhum.

## Indicadores

- **Pessoas-dia em regiões com episódio** somam o peso WorldPop 2020 de cada região uma vez por data em episódio dentro de cada fonte. Cem moradores em uma região com três dias de episódio equivalem a 300 pessoas-dia. Moradores podem aparecer em vários dias. A estimativa representa residentes em regiões classificadas com base em PM2,5 médio regional. Comparar os totais de cada produto separadamente evita contagem dupla. Em janelas incompletas, os totais descrevem a cobertura observada.
- **Concordância de Jaccard** divide o número de região-dias em episódio em ambos os produtos pelo número de região-dias em episódio em pelo menos um deles, sempre entre os dias pareados. O índice fica ausente quando o denominador é zero, inclusive na ausência de dias pareados. A métrica é descritiva. Cada fonte identifica suas próprias sequências antes do pareamento e, portanto, uma data sem cobertura na outra fonte pode contribuir para a duração de um episódio.
- **Médias de PM2,5 pareadas** usam as mesmas datas nas duas fontes. O resumo entre regiões pondera cada região-dia pareado pela população fixa de 2020 e informa a soma dos pesos. A diferença tem sinal CAMS menos MERRA-2. O resumo usa o total de região-dias em cada categoria para Jaccard.

No exemplo sintético, a região 11004 tem 100 moradores. A série CAMS de 30/12 a 01/01 contém `35, 38, 40` µg/m³ e forma um episódio com pico 40, iniciado em 2024. Ele contribui com 200 pessoas-dia em 2024 e 100 em 2025. Em 02/01, a lacuna CAMS interrompe a sequência. O código e os limites da região correspondem à malha local. As concentrações e contagens populacionais do exemplo são fictícias.

## Comparação histórica preliminar

O recorte fixo inclui **Madeira-Mamoré (11004), Alto Acre (12001) e São Paulo (35016)** entre 01/01/2019 e 31/12/2025. As três regiões têm 7.671 região-dias de calendário e 7.668 região-dias pareados. A única data com cobertura unilateral é 31/12/2025, disponível no MERRA-2 nas três regiões. Não há região-dias exclusivos do CAMS ou ausentes em ambas as fontes no recorte. Os pesos em cada região são constantes ao longo das duas séries e variam entre produtos somente na ordem de 10⁻¹⁰ pessoa.

| Limiar diário (µg/m³) | Inícios CAMS / MERRA-2 | Região-dias pareados em ambos | Só CAMS | Só MERRA-2 | Nenhum | Jaccard |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 35 | 308 / 66 | 500 | 1.483 | 75 | 5.610 | 0,243 |
| 15 | 306 / 261 | 1.550 | 2.535 | 267 | 3.316 | 0,356 |

Diminuir o limiar pode unir sequências antes separadas. Neste recorte, o CAMS teve mais região-dias em episódio com o limiar de 15 µg/m³ (4.085, ante 1.983 com 35 µg/m³), com dois inícios a menos.

| Região em 2019, limiar de 35 µg/m³ | Dias pareados | Dias em episódio CAMS / MERRA-2 | Milhões de pessoas-dia CAMS / MERRA-2 | Jaccard |
| --- | ---: | ---: | ---: | ---: |
| Madeira-Mamoré (11004) | 365 | 62 / 49 | 41,280 / 32,625 | 0,734 |
| Alto Acre (12001) | 365 | 36 / 39 | 2,758 / 2,987 | 0,667 |
| São Paulo (35016) | 365 | 194 / 2 | 2.386,862 / 24,607 | 0,010 |

Em 2019, São Paulo teve a menor sobreposição no recorte. A diferença em dias de episódio e o peso populacional maior ampliam a diferença em pessoas-dia. Os produtos diferem na grade, na resolução temporal dos insumos e na composição da estimativa de PM2,5. As métricas comparam PM2,5 total entre produtos modelados. A retenção de séries regionais agregadas impede atribuir os episódios a incêndios ou separar a exposição por localização dentro da região.

## Procedência e reprodução

Os arquivos foram restaurados do inventário privado `folego-environmental-archive/manifest-v1.json` e conferidos por tamanho e SHA-256. O CAMS usa o EAC4 (DOI `10.24381/d58bbf47`), com médias de oito análises de três em três horas. O MERRA-2 usa `tavg1_2d_aer_Nx` (DOI `10.5067/KLICLTZ8EM9D`), com médias de 24 campos horários do estimador `DUST25 + SS25 + BC + 1,4 OC + 1,375 SO4` em µg/m³. O CAMS cobre 01/01/2012–30/12/2025 (2.244.607 linhas), e o MERRA-2, 01/01/2012–31/12/2025 (2.245.046 linhas). Ambos abrangem 439 regiões. O manifesto do CAMS registra a associação de quatro pixels populacionais à célula CAMS mais próxima na região 26010, fora do recorte deste estudo.

| Arquivo restaurado | Bytes | SHA-256 |
| --- | ---: | --- |
| `pm25-daily.parquet` | 18.160.866 | `4e9d20bc4342a0253da32b9edb8fb60d19b2a837b1c69c2bf33e9f14ad2708f8` |
| `pm25-merra2-daily.parquet` | 17.579.810 | `0d12e2f6b769f653d6276abd7bb217b6f33782fc16bdf822e20bce7f95358af6` |
| `pm25-daily.parquet.source.json` | 2.418 | `81cf236420426fbb7457faab0d5857522ae0539db08266c393ab90c96f8c3eb1` |
| `pm25-merra2-daily.parquet.source.json` | 4.286 | `6690e85419b710e67cf97ba39b06deb526ccfbfda092f5ed3921b3643caff6c5` |

O raster WorldPop Brasil 2020 de 1 km registrado nos dois manifestos tem SHA-256 `37409736b9b693c140a984be03d7942664242a3139b5081e32a39c8d44029c8b`. A malha `web/public/data/regions.geojson` tem SHA-256 `d00170834e93367ef936a1d6704f440382011d5a487f6f0404764c87f9a00cbc`.

Execute na raiz do checkout e substitua o diretório pelo caminho que contém os dois marts e os dois manifestos. Cada execução emite JSON com o resumo por ano e a tabela por região e ano. O notebook usa o mesmo recorte ao receber `FOLEGO_ATLAS_DATA_DIR`. Os passos para restaurar o acervo estão no [guia R2](dados-r2.md).

```sh
uv run --frozen python -m folego.evaluate.exposure_atlas \
  --data-dir /caminho/privado/exposure --inicio 2019-01-01 --fim 2025-12-31 \
  --regiao 11004 --regiao 12001 --regiao 35016 --limiar 35

uv run --frozen python -m folego.evaluate.exposure_atlas \
  --data-dir /caminho/privado/exposure --inicio 2019-01-01 --fim 2025-12-31 \
  --regiao 11004 --regiao 12001 --regiao 35016 --limiar 15
```
