# Previsão regional do total de internações respiratórias em cinco dias

Protocolo de pesquisa da versão 1, definido em 28/11/2026, antes de avaliar retrospectivamente as emissões de 2025. A pergunta é se um modelo de árvores compartilhado pelas regiões reduz o erro absoluto em relação a uma referência sazonal que um gestor poderia calcular para sua própria região. O desfecho é o volume total esperado de internações no SUS. Atribuir parte desse volume à fumaça exigiria outro desenho.

## Unidade, fontes e disponibilidade

Cada emissão na data `d` produz uma estimativa da soma das internações com data de entrada entre `d` e `d+4`, inclusive, para cada uma das 439 regiões de saúde do cadastro territorial do projeto. A região é a de residência. Somam-se as AIHs normais nas quatro faixas de idade, usando apenas `outcome=respiratory`. A variável já inclui asma e pneumonia no conjunto J00–J99.

| Fonte local | Uso e condições |
| --- | --- |
| `data/marts/outcomes/daily-admissions.parquet` e manifesto | Série esparsa de contagens finais agregadas, por dia, região, idade e desfecho. A janela certificada vai de 01/01/2012 a 31/01/2026, com todas as UFs nas competências de jan/2012 a jul/2026. Completar células ausentes com zero apenas dentro dessa janela, preservando dias existentes com contagem zero. |
| `data/marts/calendar.parquet` e manifesto | Feriado público e ponto facultativo nacional ou estadual no dia da emissão. O arquivo cobre 2012–2025. O pacote de calendários usado na reconstrução é identificado no manifesto. Feriados municipais e mudanças de última hora excedem a cobertura dessa fonte. |
| `data/marts/national/forecast-backtests/` | Os arquivos regionais do modelo anterior permitem uma comparação secundária por região e estação. Usam outra especificação e outro conjunto de informações. |

Para simular a disponibilidade do SIH, a última competência presumida disponível é o mês civil encerrado antes da emissão. A última **data de internação utilizável** é o último dia do mês dessa competência menos seis meses. Assim, toda emissão em janeiro de 2025 pode usar contagens até 30/06/2024. A janela de 28 dias dessa emissão vai de 03/06 a 30/06/2024. O mesmo relógio limita os rótulos elegíveis quando se ajusta o modelo ou se calibra o intervalo.

Essa regra aproxima a informação histórica disponível. O mês de processamento de uma AIH e o instante em que a última UF disponibilizou aquele arquivo são eventos distintos. O mart contém a versão consolidada extraída em 2026. Faltam cópias datadas da série tal como estava publicada em cada emissão, inclusive de revisões. A auditoria local encontrou 99,991% dos registros do capítulo J processados até seis competências após a internação. Essa proporção mede maturação por competência e não estima a pontualidade da publicação mensal. Uma verificação operacional precisará registrar, para cada UF e competência, a primeira disponibilidade, revisões e respectivos hashes. [Evidência de maturação do SIH](evidence/sih-maturity.json)

A versão 1 usa calendário e histórico clínico maduro. ERA5 e as reanálises de PM2,5 foram produzidos retrospectivamente. As séries finais de SRAG e FIRMS tampouco documentam o que havia chegado em cada emissão. O arquivo CAMS contém previsões ambientais identificadas pela rodada e pelos dias de antecedência, mas a versão 1 prescinde dessas entradas. A comparação com o modelo anterior é o único uso dos resultados com CAMS.

## Referência sazonal e modelo

Denote por `Y(r,d)` o total de cinco dias da região `r` com início em `d`. A referência sazonal é a média aritmética de `Y(r,d−364)`, `Y(r,d−728)` e `Y(r,d−1092)`. Os três deslocamentos são múltiplos de sete dias, de modo que cada janela inicia no mesmo dia da semana da emissão. Os três históricos são exigidos desde a primeira emissão de treino.

Uma única regressão por árvores com *gradient boosting* aprende com as regiões em conjunto. A resposta é diretamente `Y(r,d)`, a distribuição de trabalho é Poisson e a saída pontual é uma média não negativa, mantida sem arredondamento para a avaliação. O modelo recebe as seguintes variáveis.

- Os três totais sazonais e sua média, calculados na própria região.
- As médias diárias regionais em 28 e 84 dias completos, ambos os períodos terminando na última data de internação utilizável na emissão.
- Dia da semana de emissão, seno e cosseno do dia do ano e os dois indicadores de calendário da emissão.

A história regional dá ao modelo a escala local das contagens. O código da região serve de chave de junção. O ajuste usa `HistGradientBoostingRegressor` do scikit-learn com `loss="poisson"`, 100 iterações, taxa de aprendizado 0,08, no máximo 31 folhas por árvore, mínimo de 40 amostras por folha, penalização L2 de 1, 127 intervalos de discretização, semente 42 e parada antecipada desativada. Os hiperparâmetros são fixados antes da calibração e do teste. O mesmo ajuste serve a todas as datas posteriores.

## Separação temporal

| Etapa | Emissões inclusivas | Última data do alvo | Pares região–emissão esperados |
| --- | --- | --- | ---: |
| Ajuste do modelo e dos limiares de pico | 01/01/2019 a 26/06/2023 | 30/06/2023 | 719.082 |
| Calibração dos intervalos | 01/01/2024 a 26/06/2024 | 30/06/2024 | 78.142 |
| Teste final | 01/01/2025 a 31/12/2025 | 04/01/2026 | 160.235 |

O ajuste poderia ser feito em 01/01/2024 pelo relógio de maturação adotado. Os últimos rótulos de calibração já satisfazem esse relógio em 01/01/2025. A lacuna entre as etapas permite avaliar todas as emissões de 2025 com um único modelo e um único calibrador por método. Em cada emissão, novas competências maduras entram nas variáveis históricas segundo a mesma regra. O teste começa e termina na mesma data em todas as regiões. Uma origem por dia cria alvos sobrepostos, especialmente em dias consecutivos. As frequências e diferenças apresentadas são descritivas, sem pressupor independência entre emissões.

## Avaliação em 2025

A medida principal é o **MAE por região e emissão**, em internações por janela de cinco dias, calculado para o modelo e para a referência exatamente nos mesmos pares. O MAE nacional aqui é a média dos erros absolutos desses pares. Calcular também a razão entre os dois MAEs e quantas regiões melhoram, pioram ou empatam. Reportar separadamente os resultados regionais e seus denominadores. Redução do MAE agregado satisfaz a pergunta primária deste experimento. O tamanho da redução, sua distribuição entre regiões e o desempenho nos picos orientam a interpretação.

| Medida complementar | Regra |
| --- | --- |
| MAPE | Cem vezes a média de `abs(Y−previsão)/Y` nos pares com `Y>0`. Informar pares válidos e excluídos por zero. O MAE inclui os zeros. |
| WAPE e viés | `100 × soma(abs(Y−previsão)) / soma(Y)` e média de `previsão−Y`, respectivamente. O viés positivo significa superestimação. |
| Picos | Para cada região, calcular o percentil 90 linear dos alvos de treino. Um observado ou previsto é pico quando supera estritamente esse limiar. Contar acertos, falsos alarmes e picos perdidos. Calcular precisão e sensibilidade a partir dessas contagens. |
| Intervalo preditivo de 80% | Para cada método, agrupar as emissões de calibração e ordenar `abs(Y−previsão)/sqrt(1+previsão)`. Obter `q` pela posição `min(n, ceil(0,8×(n+1)))`, indexada a partir de 1. A largura de cada lado é `q×sqrt(1+previsão)`. Arredondar o limite inferior para baixo e truncá-lo em zero, e o superior para cima. Medir cobertura inclusiva e largura média no teste. |

Denominadores nulos produzem medidas indefinidas, que devem ser identificadas. O intervalo usa a dispersão empírica de erros de cada método e cobre a variabilidade do total observado. A meta nominal é marginal. A avaliação regional verifica se a cobertura se mantém em locais com escalas diferentes. Mudanças entre períodos e a sobreposição das janelas limitam interpretações da cobertura fora do teste.

### Comparação secundária com o modelo anterior

Restringir as emissões ao período comum de 01/07 a 31/10/2025. Nos arquivos regionais, localizar o estrato `respiratory/all` e a dobra de 2025. Incluir somente regiões com os 123 dias de emissão nos dois experimentos. O modelo anterior retém o número de emissões e o resumo da dobra. Com todos os 123 dias é possível identificar o mesmo conjunto de datas em cada lado. Nas dobras incompletas faltam as chaves das datas efetivamente avaliadas.

Comparar o MAE da regressão regional anterior com CAMS previsto e da sua variante sem PM2,5 ao MAE dos dois métodos deste experimento, preservando regiões, datas e alvo. Comparar MAPE com os denominadores positivos correspondentes. Informar quantas regiões e pares entram na comparação. A especificação anterior usa seis graus de liberdade para a tendência, ajusta por região até 62 dias antes de 1º de julho e recebe clima e SRAG observados. O conjunto nacional desse estudo também teve seleção por exposição. Uma diferença de erro compara os procedimentos completos nas regiões em comum. Isolar o efeito da escolha do algoritmo exigiria uma experiência com as mesmas entradas, períodos de ajuste e critérios de elegibilidade. O modelo anterior fixa seu próprio limiar de picos e seus resumos não preservam todas as previsões por dia. [Desenho e evidência do modelo anterior](evidence/forecast-backtest-national-cams-era5-knots15_35.json)

## Execução e critérios de interpretação

Projetar apenas as colunas necessárias nos Parquets agregados e filtrar `respiratory` antes de somar as idades. Construir o calendário diário por região e obter somas por diferenças de somas acumuladas ou janelas vetorizadas. Uma matriz de atributos numéricos, um ajuste compartilhado em CPU e três avaliações em lote bastam para os tamanhos acima. Verificar a unicidade das chaves, a continuidade das datas, a janela do manifesto e os denominadores em cada etapa. A execução nacional dispensa tanto reprocessamento das AIHs individuais quanto ajustes separados para cada região.

Antes de alterar o modelo, escrever um teste sintético identificado, com sinal conhecido e independente do conjunto de teste real. Verificar que o sinal aprendido melhora a referência na série sintética e que alterar internações posteriores ao corte deixa inalteradas as variáveis e previsões anteriores. Registrar as datas, parâmetros, versões e hashes das entradas usadas na execução. Manter contagens e previsões individuais por região e emissão em armazenamento local privado.

Um resultado favorável neste teste justificaria nova validação prospectiva com as versões efetivamente recebidas e revisão da calibração e utilidade em cada região. Mudanças de variáveis, períodos ou hiperparâmetros motivadas pelos resultados de 2025 exigem outro período de teste. O protocolo trata de pesquisa retrospectiva. A decisão sobre qualquer publicação de previsão de internações continua sujeita aos critérios do projeto. [Critérios de validação e publicação](validation.md)

## Resultado nacional de 2025

A execução avaliou 160.235 pares de região e data de emissão, com 365 emissões em cada uma das 439 regiões. O erro absoluto médio do modelo de árvores foi **29,9% maior** que o da referência sazonal. A referência teve menor MAE em 332 regiões e o modelo em 107. [Evidência agregada da execução](evidence/admissions-ml-2025.json)

| Métrica | Referência sazonal | Modelo de árvores |
| --- | ---: | ---: |
| Erro absoluto médio (MAE, internações em cinco dias) | **9,22** | 11,98 |
| Erro percentual absoluto médio (MAPE) | **28,45%** | 32,10% |
| Erro absoluto em proporção ao total observado (WAPE) | **20,78%** | 26,98% |
| Viés médio (previsto menos observado, internações) | −3,88 | −5,86 |
| Picos detectados entre 47.781 janelas acima do limiar regional | **34,82%** | 19,05% |
| Precisão das indicações de pico | **67,15%** | 57,81% |
| Cobertura observada do intervalo nominal de 80% | 90,00% | 78,42% |
| Largura média do intervalo (internações) | 35,44 | 28,67 |

O MAPE usa 160.140 janelas com internações observadas. As 95 janelas com total zero entram no MAE e na cobertura. A cobertura do intervalo do modelo ficou abaixo de 80% em 208 regiões, ante 50 com a referência. A referência teve cobertura nacional maior com intervalos mais largos. Cada pico contado corresponde a uma janela sobreposta acima do limiar de sua região.

Entre julho e outubro, o comparativo com a regressão anterior usou 50.799 pares nas 413 regiões com os 123 dias completos em ambos os relatórios. Os 52.451 totais diários usados para construir os alvos coincidiram entre as fontes nesse recorte. O MAPE usa 50.776 janelas positivas, com a mesma exclusão de 23 zeros para todos os métodos.

| Método no recorte comum | MAE por região e emissão | Mediana dos MAPEs regionais |
| --- | ---: | ---: |
| Referência sazonal | **8,64** | **24,04%** |
| Regressão anterior sem PM2,5 | 9,91 | 24,39% |
| Regressão anterior com PM2,5 previsto pelo CAMS | 10,01 | 24,45% |
| Modelo de árvores | 11,62 | 26,13% |

A referência sazonal teve o menor erro nos dois recortes. O teste avaliou contagens de internações. Uma taxa por 100 mil habitantes exige denominadores populacionais compatíveis com a região e o ano. Para previsões públicas, ainda é preciso cumprir os critérios de validação operacional, incluindo reconstruir a disponibilidade histórica do SIH. [Critérios de validação e publicação](validation.md)

### Reproduzir a execução

```sh
uv sync --frozen
uv run folego admissions-ml-backtest
```

O comando grava `data/marts/admissions-ml/national-summary.json` e o relatório privado de métricas regionais referenciado no resumo. Usar `--region` treina outro modelo, somente com as regiões indicadas, e grava `selected-summary.json`. Para reproduzir a comparação secundária, cruzar `july_october_2025` do relatório privado com as dobras `respiratory/all` de 2025 dos arquivos regionais do modelo anterior. Filtrar 123 emissões em cada lado, calcular a média do MAE e a mediana do MAPE entre as regiões e conferir a identidade dos alvos do painel anterior com o mart do SIH de 1º de julho a 4 de novembro.

### Série nacional no site

A página Avaliação oferece o recorte fixo de 2025. Cada ponto soma os totais de cinco dias das 439 regiões para uma mesma data de emissão. O arquivo público contém apenas os totais nacionais observados, estimativas pontuais e métricas agregadas. O comando recusa a exportação para subconjuntos, dados sintéticos e janelas com total observado inferior a cinco. Os intervalos foram calibrados por região e emissão e a série pública apresenta somente estimativas pontuais nacionais.

```sh
uv run folego admissions-ml-backtest --public-history web/public/data/admissions-history.json
```

### Piloto prospectivo privado

O piloto emite as estimativas dos dois métodos para a data local da execução e os quatro dias seguintes. O ajuste e a calibração usam cópias congeladas dos insumos da primeira execução. Cada emissão registra a hora, a versão disponível do mart SIH, o corte nominal, o corte efetivo, a projeção por região e a faixa nominal de 80%. Quando o último mês certificado antecede o corte nominal, a emissão usa o último dia certificado e registra a diferença em dias. Essa defasagem deve constar na análise de desempenho.

Em um checkout com o mart SIH e o calendário disponíveis, executar a partir da raiz do projeto.

```sh
uv run --frozen python -m folego.evaluate.admissions_pilot
```

Os resultados ficam em `data/marts/admissions-pilot/issues/`, com uma emissão por data. Os insumos são arquivados por hash em `data/marts/admissions-pilot/inputs/`. Uma repetição no mesmo dia preserva a primeira emissão. Se o computador estiver desligado, as emissões perdidas ficam ausentes. O comando usa a data efetiva da execução.

O piloto registra a versão que chegou ao mart local. A atualização do mart segue o fluxo de ingestão do SIH e deve ser registrada. Para a primeira avaliação, cruzar as janelas emitidas com as contagens observadas após a maturação, comparar as duas estimativas nas mesmas regiões e datas e relatar MAE, detecção de picos, cobertura e largura dos intervalos. As metas de aprovação e o período de avaliação devem ser fixados antes de consultar os resultados.

#### Critérios do piloto registrados em 29/11/2026

A avaliação principal cobre as 365 datas de emissão entre 29/11/2026 e 28/11/2027. As metas foram definidas após a primeira emissão e antes de haver desfechos maduros para qualquer emissão do piloto.

- Pelo menos 90% das datas programadas devem ter uma emissão completa para as 439 regiões, com o histórico certificado alcançando o corte nominal. As emissões com histórico mais antigo entram na análise descritiva separada e nas métricas do conjunto completo.
- O modelo de árvores deve reduzir o erro absoluto médio em pelo menos 5% em comparação com a referência sazonal, nos mesmos pares de região e emissão com histórico no corte nominal.
- A faixa nominal de 80% do modelo deve conter entre 75% e 85% dos totais observados nesses pares. O relatório apresenta também a largura das faixas e o desempenho por região.
- A sensibilidade e a precisão para picos devem alcançar pelo menos as da referência sazonal, usando o percentil 90 regional congelado no ajuste original. Uma métrica de pico indefinida impede a aprovação automática.

O relatório pode apresentar resultados parciais à medida que os dados amadurecem. A decisão principal aguarda a certificação da janela de cinco dias da última emissão programada, que termina em 02/12/2027. Os critérios servem para avaliar o piloto. Qualquer publicação operacional exige a revisão científica e os demais critérios de validação do projeto. [Critérios de publicação](validation.md)

Neste computador, a conferência roda diariamente após a emissão e grava `data/marts/admissions-pilot/evaluation.json`. Para executar manualmente com o SIH certificado disponível no checkout:

```sh
uv run --frozen python -m folego.evaluate.admissions_pilot_scoring
```

#### Atualização semanal e acompanhamento das emissões

Neste computador, a atualização privada do SIH está agendada para as segundas-feiras às 2h, no horário de Brasília. A rotina começa na primeira competência após a última incorporada ao mart, verifica as 27 UFs e para na primeira lacuna. Se houver avanço, reconstrói o mart fora do caminho ativo, confere o novo período certificado e as regiões do piloto, e ativa juntos o Parquet e seu manifesto. A cópia anterior fica disponível no armazenamento local. O ajuste e a calibração do piloto continuam usando os insumos congelados.

Depois que a rotina ativar a primeira versão nova, use o comando abaixo para atualizar o mart utilizado pelo piloto. Para reconstruções manuais com `folego outcomes`, indique outro destino com `--output` e preserve o par ativo.

```sh
uv run --frozen --extra sih python -m folego.evaluate.admissions_pilot_refresh
```

O último resultado da atualização fica em `data/marts/admissions-pilot/sih-refresh.json`. A seção `attendance` de `evaluation.json` conta dias encerrados sem emissão e dias encerrados com histórico anterior ao corte nominal. O relatório também indica a defasagem da emissão de hoje e quantos dias adicionais podem ficar abaixo do corte ou sem emissão antes que a meta de 90% se torne inalcançável. Esses indicadores de execução estão disponíveis antes que os desfechos amadureçam.

#### Execução no GitHub Actions

O workflow `admissions-pilot.yml` em `main` executa a emissão às 6h07 a partir do Cloudflare. A busca de novas competências do SIH roda às segundas-feiras às 2h11 e a operação `watch` das 12h20 verifica a emissão do dia. Os horários são de Brasília.

O bucket R2 privado `folego-admissions-pilot` guarda o histórico de emissões, o mart certificado com o manifesto e as versões congeladas. As partições do SIH usadas para reconstruir o mart são guardadas em arquivos criptografados por lado cliente. Cada execução restaura o estado por SHA-256 em um runner novo. A atualização do índice é a última escrita da execução. O backup original é mantido no prefixo `backups/`, e o workflow trabalha no prefixo `pilot-v1/`.

O ambiente GitHub `admissions-pilot` aceita a branch `main`. Ele fornece `FOLEGO_R2_ACCOUNT`, `FOLEGO_R2_API_TOKEN` e `FOLEGO_R2_CACHE_PASSPHRASE`. O workflow não disponibiliza os dados como artefatos do GitHub. Antes de fazer upload, a rotina confere a classe Standard, o acesso privado e o limite interno de **3 GB**. O cálculo usa o maior valor entre a métrica da conta e a soma dos objetos enumerados nos buckets privados do piloto e do arquivo ambiental. A sincronização para quando o próximo conjunto de objetos ultrapassaria esse limite. O atraso do DATASUS continua registrado no relatório semanal.

Para verificar a leitura no runner, executar o workflow manualmente com `operation=verify`. `daily` e `weekly` repetem as respectivas tarefas. Uma execução diária no mesmo dia preserva a primeira emissão registrada. Para restaurar também o cache SIH, é necessária a chave de criptografia mantida no ambiente privado e em uma cópia de recuperação fora do repositório.

O resumo de uma execução diária ou semanal no GitHub Actions mostra a data da última emissão gravada, o corte certificado do SIH, a frequência de emissões perdidas ou atrasadas e o armazenamento estimado nos buckets do projeto. O resumo usa indicadores operacionais. As estimativas e as métricas por região permanecem no R2 privado.

Todos os dias às 7h37, no horário de Brasília, a operação `confirm` do GitHub Actions procura o registro da primeira emissão inédita gerada pelo agendamento. O workflow grava esse registro somente quando a execução diária foi disparada pelo cron e a data ainda não constava no R2. A conferência relê o arquivo por SHA-256 e aponta para a execução de origem no resumo, usando somente a data e o link. Pode ser iniciada manualmente com `operation=confirm`.


#### Disparo diário pelo Cloudflare Workers

O Worker `folego-admissions-confirm` chama o workflow no GitHub Actions com `operation=daily` às 6h07 de Brasília (`7 9 * * *` UTC) e com `operation=confirm` às 7h37 (`37 10 * * *` UTC). A confirmação das 7h37 relê o registro histórico da primeira emissão. A operação `watch` verifica a emissão do próprio dia. O GitHub registra os disparos do Worker como `workflow_dispatch`. Confira a operação e o ID da execução nos logs do Worker. [Código e configuração](../infra/cloudflare/admissions-confirm/) · [Cron Triggers](https://developers.cloudflare.com/workers/configuration/cron-triggers/)

As URLs públicas e de prévia do Worker ficam desativadas. O único segredo do Worker é `GITHUB_ACTIONS_TOKEN`, um token do GitHub restrito ao repositório `civisbr/folego` com permissão **Actions: Read and write**. O executor e as credenciais do R2 permanecem no GitHub Actions. [Permissão de disparo no GitHub](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event)
