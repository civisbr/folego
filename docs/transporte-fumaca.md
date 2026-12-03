# Queimadas, vento e PM2,5 no Vale do Jamari

No piloto histórico de agosto e setembro de 2019, o escore de fogo alinhado ao vento teve coeficiente descritivo de **+2,74 µg/m³** de PM2,5 por unidade do log da FRP transformada. Ao inverter o vento, o coeficiente foi **+4,54 µg/m³**. O controle teve coeficiente maior que o escore alinhado, portanto a comparação não sustenta uma associação específica à direção do vento neste recorte. A amostra tinha 58 dias pareados de uma única região receptora.

O [notebook](../notebooks/transporte-fumaca.ipynb) apresenta um exemplo verificável à mão e permite repetir o piloto com os insumos externos. O [registro agregado da execução histórica](evidence/transporte-fumaca-vale-do-jamari-2019.json) inclui a solicitação ao Copernicus, células extraídas, hashes e exclusões.

## Insumos e recorte

O receptor **Vale do Jamari (11001, RO)** foi definido antes de ajustar a associação. O anel de 50–300 km ao redor de seu centro está dentro do domínio do ERA5. As quatro regiões emissoras brasileiras elegíveis na malha do Fôlego foram 11003, 11004, 11005 e 11007. O território fora do Brasil fica sem cobertura na série de fogo regional, inclusive onde intercepta esse anel.

| Insumo | Medida usada |
| --- | --- |
| FIRMS VIIRS S-NPP, 375 m, processamento padrão | Soma regional diária da potência radiativa do fogo (FRP, MW), após filtro para fogo em vegetação com confiança nominal ou alta. Dias UTC−3. Usamos o agregado fires-daily.parquet e a lista de falhas do manifesto. [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/content/descriptions/FIRMS_VIIRS_Firehotspots.html) |
| ERA5 de níveis simples | Reanálise do vento a 10 m. Componentes u10 (leste) e v10 (norte), em m/s, na grade de 0,25°. [Copernicus CDS](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels?tab=overview) |
| CAMS EAC4 e WorldPop 2020 | PM2,5 total em µg/m³. O Fôlego calcula a média de oito análises a cada três horas no dia UTC−3 e pondera a agregação regional pela população WorldPop de 2020. [CAMS EAC4](https://ads.atmosphere.copernicus.eu/datasets/cams-global-reanalysis-eac4?tab=overview) |
| Malha do Fôlego | O campo properties.center representa cada região com um ponto. Usamos esses pontos como aproximação tanto para a origem quanto para o destino do deslocamento. [Malha usada no piloto](../web/public/data/regions.geojson) |

A consulta ao inventário privado no R2 e aos 13 arquivos de solicitação ERA5 disponíveis encontrou apenas 2m_temperature e 2m_dewpoint_temperature. O agregado meteorology-daily.parquet fornece temperatura e umidade. O piloto recuperou as componentes de vento em uma solicitação separada ao CDS conforme o [guia do acervo](dados-r2.md). O NetCDF tem 2.154.416 bytes e 240 instantes de reanálise. A área solicitada tem limites de −7° e −15° de latitude, −74° e −59° de longitude. O período inclui os dias 01–30 de agosto e setembro de 2019, às 00h, 06h, 12h e 18h UTC.

A média de vento de um dia UTC−3 usa os horários locais 03h, 09h, 15h e 21h. O último depende da amostra de 00h UTC do dia seguinte. Para cada região emissora, o dia só entra quando tem as quatro amostras das duas componentes. A borda inicial de 31/07, a lacuna da solicitação em 31/08 e a borda final de 30/09 deixaram 31/07, 30/08, 31/08 e 30/09 incompletos. Com a defasagem de um dia e os alvos entre 02/08 e 30/09, ficam excluídos **31/08 e 01/09**. Nenhum alvo perdeu suporte por ausência de PM2,5 ou falta de dados FIRMS no dia anterior.

## Da geometria à comparação

1. Calcule a distância de grande círculo e o rumo inicial do centro da região emissora ao centro da região receptora. Selecione origens a 50–300 km, inclusive, e obtenha vento na célula ERA5 mais próxima de cada origem.
2. Use fogo e vento médio vetorial do dia local anterior ao alvo. Inclua a FRP da origem no escore alinhado se o vento apontar em até 45° para o receptor, com módulo de pelo menos 0,5 m/s e tempo aproximado de viagem de até 24 h. Calcule as horas como distância em km dividida pela velocidade em km/h. Para o controle invertido, repita com as duas componentes multiplicadas por −1. O módulo e as detecções ficam iguais. Calmaria ou vento transversal geram escore zero quando os dados estão completos.
3. Nos mesmos dias com todos os insumos presentes, ajuste uma regressão descritiva do PM2,5 diário sobre os escores alinhado e invertido, ambos transformados em log1p(FRP em MW). Inclua o fogo local do dia anterior com a mesma transformação, o PM2,5 anterior e um indicador de mês do calendário. Chaves duplicadas geram erro e as defasagens seguem o calendário dia a dia.

| Resultado histórico | Valor |
| --- | ---: |
| Alvos, dias excluídos e dias pareados | 60, 2 e 58 |
| Dias com escore alinhado positivo | 14 |
| Dias com escore invertido positivo | 7 |
| Dias com ambos os escores positivos | 0 |
| Dias sem escore positivo | 37 |
| Coeficiente do fogo alinhado | +2,744 |
| Coeficiente do fogo invertido | +4,543 |
| Coeficiente do fogo local | +7,337 |
| Coeficiente do PM2,5 anterior | +0,280 |

Os coeficientes de fogo medem uma diferença condicional em µg/m³ por +1 na transformação logarítmica. O coeficiente do PM2,5 anterior usa +1 µg/m³ no preditor. As estimativas são descritivas e a comparação dos coeficientes não inclui intervalos de confiança.

## Limites de interpretação

- As coordenadas representam regiões extensas. A localização e o horário de cada foco, a altura da pluma e as trajetórias ficam fora do desenho. A velocidade constante e o vento de superfície em quatro horários servem para uma aproximação geométrica.
- Fogo no mesmo dia do pico de PM2,5, transporte acima de 10 m, origens a mais de 300 km e ventos que mudam dentro do dia podem produzir exposições que o escore perde. Mesmo dentro do anel, um centro pode representar mal a distância de um foco ao receptor.
- O controle invertido mantém os mesmos incêndios e condições gerais de vento. Estiagem, chuva, altura da camada limite, sazonalidade residual e outras fontes de material particulado podem afetar ambos os escores. A variação do controle se concentra em poucos dias e a série pode ter autocorrelação.
- O CAMS é uma reanálise modelada de PM2,5 total que incorpora emissões de incêndio do GFAS. O piloto mede associações com o PM2,5 total, sem estimar a fração atribuível ao fogo ou usar medições independentes de PM2,5. [Documentação do CAMS](https://confluence.ecmwf.int/spaces/CKB/pages/83395896/CAMS%2BReanalysis%2Bdata%2Bdocumentation)

## Replicação

Execute da raiz do Fôlego. O modo padrão usa dados sintéticos com coeficientes conhecidos. Para o histórico, use um ambiente com o extra climate, os dois Parquets e seus manifestos .parquet.source.json, o NetCDF ERA5 e sua solicitação .request.json. Os arquivos podem estar fora do checkout. Compare tamanhos e SHA-256 com o registro da execução. Se algum insumo faltar ou a solicitação e os metadados não comprovarem o vento do recorte, a execução informa a indisponibilidade.

~~~sh
uv run --frozen python -m folego.evaluate.smoke_transport

uv run --frozen --extra climate python -m folego.evaluate.smoke_transport --real \
  --fires "$FOLEGO_TRANSPORT_FIRES" \
  --pm25 "$FOLEGO_TRANSPORT_PM25" \
  --era5 "$FOLEGO_TRANSPORT_ERA5" \
  --request "$FOLEGO_TRANSPORT_REQUEST" \
  --regions "$PWD/web/public/data/regions.geojson"
~~~

Para repetir no notebook Jupyter, defina também FOLEGO_TRANSPORT_REGIONS para o caminho da malha e FOLEGO_TRANSPORT_REAL=1 no ambiente do kernel. O módulo lê arquivos já existentes e limita a projeção e os filtros dos Parquets às colunas, regiões e datas do piloto.
