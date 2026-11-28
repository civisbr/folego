# Plano: site só com dados reais

Documento de passagem de trabalho (novembro de 2026). Objetivo: retirar do site tudo o que é sintético e deixar só o que vem de dados reais e validados no nível em que são apresentados.

## Por que mudar

- O painel inicial (`#painel`) mostra internações adicionais, pagamentos e alertas **sintéticos** (`web/public/data/forecast.json`, `mode: demonstration`, gerado por `folego demo`).
- O estudo nacional (413 regiões, `docs/evidence/national-cams-era5-knots15_35-spec7.json`) mostra associação real, mas pequena: internações respiratórias 1,018 (IC 1,013–1,024) por +10 µg/m³.
- Os backtests nacionais (observado: `docs/evidence/backtest-national-cams-era5-knots15_35.json`; com previsões CAMS arquivadas: `docs/evidence/forecast-backtest-national-cams-era5-knots15_35.json`) mostram que **o PM2,5 não melhora a previsão de internações**. A razão de MAE com/sem PM2,5 fica entre 1,001 e 1,007, e os picos são detectados igualmente com e sem ele. Ver `docs/methodology.md` e `docs/validation.md`.
- Conclusão: o site não deve sugerir previsão de internações nem de valores pagos. O que é real e útil: a previsão diária de PM2,5 por região e o estudo de associação.

## Estado atual do site (`web/`)

| Página | Conteúdo | Real? |
| --- | --- | --- |
| `#painel` (inicial) | Mapa MapLibre, filtros (estado, idade, horizonte), métricas de excesso, pagamento e alertas, detalhe por região com gráfico, lista de regiões, CSV do recorte | **Sintético** (`forecast.json`) |
| `#pm25` ("Previsão") | Tabela da previsão CAMS de PM2,5 por região e dia, com filtro por estado, destaque acima de 15 µg/m³ e aviso de rodada antiga | Real, atualizado todo dia pelo `.github/workflows/pm25.yml` |
| `#estudo` | RR combinados das 413 regiões (`web/public/data/study.json`, gerado por `folego export-study`) | Real |
| `#como-funciona` | Texto do desenho original (excesso, pagamento, alertas, “estado atual: demonstração”) | Desatualizado em parte |
| `#dados` | Cards de download (demonstração, PM2,5, regiões, correspondência, CSV do recorte) e API estática | Mistura |
| `#sobre` | Missão: estimar internações e valores pagos pela fumaça | Desatualizado |

Arquivos principais: `web/index.html` (estrutura do painel), `web/src/main.js` (painel, mapa, rotas, páginas de texto), `web/src/pm25.js`, `web/src/study.js`, `web/src/style.css`, `web/tests/*.spec.js` (Playwright + axe), `web/public/data/`.

## Recomendação

### 1. O painel inicial vira o mapa da previsão de PM2,5

Reaproveitar o mapa, a busca, o detalhe por região e a lista do painel atual, trocando os dados sintéticos por `pm25-forecast.json`:

- **Mapa:** cor de cada região pelo PM2,5 previsto do dia escolhido (seletor de dia 0–4 no lugar de “horizonte”), com escala em µg/m³ e marco em 15 µg/m³ (diretriz diária da OMS, 2021). A camada “PM2,5” já existe (`#pm-layer`); ela passa a ser a única.
- **Métricas do topo:**
  - regiões com algum dia acima de 15 µg/m³;
  - maior média diária prevista e a região onde ela ocorre;
  - data da rodada, com o aviso de atraso que `pm25.js` já calcula.
- **Detalhe da região:** gráfico dos 5 dias de PM2,5 e lista de municípios (o diálogo atual já lista os municípios).
- **Sai:** filtro de idade, “internações adicionais”, “pagamento adicional”, níveis de alerta (5/10/20%), faixa ilustrativa, botão de camada “Saúde”, rótulo “Cenário ilustrativo”, título “Antecipe o impacto da fumaça no SUS”.
- **A página `#pm25`:** a tabela vira a “lista de regiões” do painel. A rota `#pm25` deve redirecionar para `#painel`, para não quebrar links já divulgados. Mover para lá a lógica de validação, datas locais (UTC−3), ocultar dias passados e o aviso de idade (`web/src/pm25.js`), em vez de duplicá-la.
- **Título sugerido:** “Previsão de PM2,5 por região de saúde”. Subtítulo: previsão do Copernicus/CAMS, ponderada pela população, próximos 5 dias.
- **Seção curta “Quão boa é a previsão”:** reaproveitar o texto de `pm25.js`. Ele diz que a previsão fica abaixo da reanálise (−2,7 µg/m³ no ano e −4,5 µg/m³ de julho a outubro, no dia 0) e que a correlação cai de 0,55 para 0,41 do dia 0 ao dia 4, de julho a outubro.

### 2. Retirar a demonstração de internações

- Apagar `web/public/data/forecast.json` e as referências em `main.js`. Hoje `main.js` exige `forecast.mode === "demonstration"` e falha sem o arquivo.
- Atualizar `web/public/data/schema.json` e `web/public/data/manifest.json`: tirar o esquema e a proveniência do `forecast.json`, e incluir os de `pm25-forecast.json` e `study.json`.
- `folego demo` (`folego/publish/demo.py`) e o comando `export` podem ficar no código para pesquisa, mas não devem mais gravar em `web/public/data/`. Mudar o destino padrão ou retirar o comando; ajustar os testes que dependem dele.
- `.github/workflows/daily.yml`: o job `research` (previsão de internações não validada, ativado só com `vars.FOLEGO_HISTORY_URL`) contradiz a conclusão. Recomendo removê-lo e manter só a auditoria territorial.
- O código de modelagem (`folego/models`, `folego/pipeline.py`, `folego/evaluate`) **fica**: é a base do estudo e dos backtests.

### 3. Reescrever os textos

- **`#como-funciona`:** descrever o que o site faz hoje:
  1. PM2,5 do CAMS ponderado pela população (WorldPop 2020), dia local UTC−3, Fernando de Noronha encaixado na grade;
  2. estudo de associação: quasi-Poisson, defasagens de 0 a 7 dias, meta-análise de efeitos aleatórios;
  3. backtests mostrando que o PM2,5 não melhora a previsão de internações;
  4. limitações: PM2,5 total não é só fumaça, dados ecológicos, previsão subestima a época de queimadas, SIH cobre só o SUS.

  Remover “Estado atual: demonstração”, o contrafactual de 15 µg/m³, o pagamento e os alertas. Linkar `docs/methodology.md` e `docs/validation.md`.
- **`#dados`:**
  - tirar o card “Cenário de demonstração” e o “Exportar recorte em CSV” sintético;
  - incluir cards para `pm25-forecast.json` (já existe) e `study.json`;
  - opcional: exportar em CSV a previsão de PM2,5 do recorte;
  - na API estática, listar só arquivos reais;
  - revisar a frase “Os valores de saúde deste protótipo são sintéticos”.
- **`#sobre`:** a pergunta original (quanto a fumaça custa ao SUS nos próximos dias) foi testada e a resposta honesta é que, com este modelo e estes dados, não dá para prever. O site oferece a previsão de exposição e o estudo de associação. Manter o aviso “não é ferramenta clínica”.
- **Rodapé e `index.html`:** revisar textos que falem em demonstração ou excesso.
- **`README.md` e `PROJECT.md`:** revisar a descrição do produto. `PROJECT.md` é a especificação original; acrescentar uma nota de que a previsão de internações foi testada e descartada, em vez de reescrever o documento.

### 4. Documentação

- `docs/validation.md`: as linhas “Painel e arquivos abertos” e “Antes de ativar previsões públicas reais” devem refletir que a demonstração saiu. O item 7 da lista (“trocar `mode=demonstration`”) deixa de se aplicar.
- `docs/operations.md`: remover as instruções de `folego demo` para o site, se ele mudar.

## Ordem sugerida de trabalho

1. **Dados e esquema:** `schema.json`, `manifest.json`, retirar `forecast.json`, ajustar `folego demo`/`export` e os testes Python (`tests/test_publish.py`, `tests/test_territory.py`, se tocar no manifesto).
2. **Painel:** reescrever a parte do painel em `index.html` e `main.js` para PM2,5, unificar com `pm25.js` e redirecionar `#pm25`.
3. **Textos:** reescrever as páginas e o rodapé.
4. **Testes web:**
   - reescrever `web/tests/dashboard.spec.js` para o novo painel (mapa, seletor de dia, busca, detalhe, lista, falha de carregamento);
   - ajustar `web/tests/pm25.spec.js` (usa `page.clock.setFixedTime` para não depender da data; manter isso);
   - manter o axe sem violações em desktop e mobile (o cabeçalho móvel quebra linha: `style.css`, `@media (max-width: 800px)`).
5. **Docs:** `validation.md`, `operations.md`, `README.md`.
6. **Verificações:** `make check` (Ruff + pytest), `cd web && npm run lint && npm test && npm run build`. Confirmar o CI no GitHub depois do push.

## Regras do repositório a manter

- **`AGENTS.md`:**
  - commits como `CivisBR` com `git config --local` (já configurado);
  - prefixos `feat:`/`fix:`/`docs:` em inglês;
  - código em inglês, interface e documentação em português;
  - não publicar previsões reais sem os critérios de `docs/validation.md`.
- Nada de atribuição de IA em commits ou PRs.
- Comentários só explicam o porquê.
- Arquivos públicos em `web/public/data/` são gravados com permissão 644 e marcados `mode: research` e `validated: false`.
- Dados de saúde publicados só agregados; células < 5 suprimidas; sem microdados.
- Segredos: `ADS_API_KEY` está nos segredos do repositório (usado por `pm25.yml`). Nunca imprimir nem gravar `~/.cdsapirc`, `~/.netrc` ou `~/.config/folego/firms-key`.
- O workflow `pm25.yml` faz commit diário de `web/public/data/pm25-forecast.json` como `github-actions[bot]` e só aceita mudança nesse arquivo. Se o painel passar a ler outro arquivo, ajustar o job `publish` (verificação de esquema e lista de arquivos permitidos).

## Pendências conhecidas (baixas)

- O manifesto de `pm25-forecast-daily.parquet` não traz o próprio hash.
- O ano da atribuição Copernicus usa o ano da execução nas séries históricas.
- Não há proteção de branch na `main`. O segredo é de repositório, não de environment.
- A cópia de trabalho temporária usada nos estudos (`git worktree list`) fica guardada para novos estudos; remover com `git worktree remove` quando não for mais necessária.
