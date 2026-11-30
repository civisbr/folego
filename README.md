<p align="center">
  <img src="web/assets/logo.png" alt="Fôlego" width="420" />
</p>

<p align="center"><strong>Mais antecedência. Mais fôlego para o SUS.</strong><br>Observatório aberto de fumaça de queimadas e saúde.</p>

<p align="center">
  <a href="https://civisbr.github.io/folego/">Painel público</a> ·
  <a href="PROJECT.md">Requisitos</a> ·
  <a href="docs/methodology.md">Metodologia</a> ·
  <a href="docs/validation.md">Validação</a> ·
  <a href="https://github.com/civisbr/folego/actions/workflows/ci.yml"><img src="https://github.com/civisbr/folego/actions/workflows/ci.yml/badge.svg" alt="Verificações automatizadas" /></a>
</p>

O Fôlego publica a previsão diária de PM2,5 do Copernicus/CAMS por região de saúde, ponderada pela população, e um estudo nacional de associação com internações do SUS. A página **Avaliação** mostra os erros históricos dos modelos de internações e oferece um gráfico interativo de 2025 com os totais nacionais observados e estimados no teste retrospectivo.

**O site usa apenas dados reais de pesquisa, sem validação operacional.** O estudo de 413 regiões encontrou associação respiratória pequena (RR 1,018; IC 1,013–1,024 por +10 µg/m³). Nos backtests nacionais, acrescentar PM2,5 observado ou previsto não melhorou a previsão de internações. Por isso o site não publica previsões de internações nem pagamentos. Não é ferramenta clínica.

### O que está implementado

- Painel responsivo seguindo o [design fornecido](docs/design-reference.png), com a identidade visual original, mapa MapLibre, busca nacional, filtros por estado e dia, gráfico, detalhes e lista acessível de regiões.
- **5.571 municípios correspondidos (100%) e 439 regiões de saúde**, a partir do IBGE e da API do Ministério da Saúde. Boa Esperança do Norte tem complemento documentado por resolução da SES/MT. [Proveniência e cobertura](web/public/data/manifest.json).
- Python 3.12 + uv, dependências travadas, Ruff, pytest, Makefile, CI e publicação no GitHub Pages.
- Adaptadores para SIH/SUS, CAMS/ADS, ERA5/CDS, NASA FIRMS e snapshot InfoGripe, com cache local. Adaptadores externos autenticados ainda dependem de credenciais e validação de integração.
- Normalização de códigos DATASUS/IBGE, filtros CID e idade SIH, contagem por residência/data, ponderação populacional de exposição e correção por IPCA a partir de índices fornecidos.
- Base cruzada de PM2,5 × lags 0–7, GLM quasi-Poisson, confundidores, excesso contrafactual e faixa da média condicional por simulação conjunta dos coeficientes.
- Executor de previsão de pesquisa sobre painéis preparados, preservando histórico de exposição e atraso de 62 dias para o SIH, além de divisões temporais, métricas semanais e teste de controle negativo.
- Modelo experimental de aprendizado de máquina para o total de internações respiratórias nos próximos cinco dias por região de saúde, com comparação sazonal e intervalo preditivo. [Protocolo e avaliação](docs/modelo-internacoes-ml.md).
- Exportação de agregados JSON/Parquet com supressão de contagens menores que 5 e pagamentos associados; arquivos públicos de previsão ambiental e estudo combinado.

### Primeiro piloto com dados reais

O [piloto Madeira-Mamoré / 2019](docs/pilots/madeira-mamore-2019.md) processou **324 arquivos das 27 UFs**, conferindo **2.677 internações respiratórias por residência** com o TabNet: **diferença de 0% no total e nos 12 meses**. Quarenta e cinco desses atendimentos ocorreram fora de Rondônia. O recorte é por competência de processamento; a série por data de internação ainda precisa de uma janela maior para maturação. Isso valida a primeira ingestão e sua conferência, sem atribuir internações à fumaça ou liberar previsões reais.

```sh
uv run --extra sih folego pilot --require-tabnet \
  --publish-report docs/pilots/madeira-mamore-2019.md
```

Os arquivos brutos e as células diárias ficam fora do Git. O relatório publica apenas totais amplos, a consulta de referência e a proveniência dos arquivos oficiais.

### Executar localmente

Pré-requisitos: [uv](https://docs.astral.sh/uv/), Python 3.12, Node.js 22.12 ou superior e Make.

```sh
git clone https://github.com/civisbr/folego.git
cd folego
make setup
make check
make serve
```

Abra a URL impressa pelo Vite. Os arquivos públicos já estão versionados; explorar o painel não exige credenciais, ingestão nem download de microdados.

```sh
# Testes científicos e de transformação
make test

# Navegação e acessibilidade em desktop e celular
cd web
npx playwright install chromium
npm test
```

### Dados e pipeline

Antes de baixar dados do Copernicus ou da NASA, consulte o [inventário e o guia de restauração do R2](docs/dados-r2.md).

```sh
# Baixar/atualizar a correspondência oficial (cache em data/raw/territory)
uv run folego territory --refresh

# Regerar malha agregada
uv run folego geography

# Exemplos sintéticos apenas para pesquisa local, em data/marts/demo
make demo

# Uma competência SIH; requer a dependência opcional de DBC
uv sync --extra sih
uv run folego sih --state RO --year 2023 --month 9

# CAMS: solicitação JSON exportada da interface oficial do ADS
uv sync --extra climate
uv run folego cams \
  --dataset cams-global-atmospheric-composition-forecasts \
  --request requests/cams.json

# Previsão de pesquisa; os painéis de entrada precisam ser preparados e auditados
uv run folego forecast --history data/staging/history.parquet \
  --future data/staging/future.parquet --issued-on 2026-11-04
```

`requests/cams.json` no exemplo é um arquivo que você cria exportando a requisição do ADS; não é um arquivo de credenciais nem um dado distribuído no repositório. Leia o [guia operacional](docs/operations.md) para contratos de entrada, credenciais, cache, limites e automação.

```text
folego/
  ingest/        SIH, FIRMS, CAMS, ERA5, IBGE e InfoGripe
  transform/     códigos, desfechos e exposição
  models/        cross-basis, GLM, contrafactual e previsão
  evaluate/      origem móvel, métricas e controle negativo
  publish/       exportação segura, malha e demonstração
  resources/     complementos territoriais com fonte
web/             painel estático e arquivos públicos
notebooks/       somente exploração, sem lógica de produção
tests/           testes sintéticos e contratos de dados
data/            raw → staging → marts; fora do Git
```

### Transparência e próximos critérios de aceite

A [matriz de requisitos e validação](docs/validation.md) registra a ingestão nacional, as conferências TabNet, os estudos e os backtests realizados. A conclusão atual não sustenta previsão pública de internações com este modelo. O cron territorial audita a correspondência; `pm25.yml` atualiza apenas a previsão ambiental. O código de modelagem e os exemplos sintéticos locais ficam disponíveis para pesquisa, fora dos arquivos servidos pelo site.

O PM2,5 total do CAMS não isola, por si só, a contribuição das queimadas. A atribuição específica à fumaça exige uma definição adicional de exposição e análise de sensibilidade. Associação ecológica não é diagnóstico individual nem substitui a vigilância oficial. **AIH é valor pago pelo SUS, não custo real hospitalar.**

### Contribuir e licenças

Veja [CONTRIBUTING.md](CONTRIBUTING.md). Código e identificadores em inglês; documentação e interface em português. Os commits seguem os prefixos `feat:`, `fix:`, `test:`, `docs:` e `chore:`, com descrição imperativa em inglês, conforme a convenção recente do civisbr/brasilverso.

Código: [MIT](LICENSE). Dados derivados: [CC BY 4.0](DATA-LICENSE.md), respeitando as fontes originais. Atribuição: DATASUS/Ministério da Saúde, Copernicus/CAMS, NASA FIRMS e IBGE. O logo e o design fornecidos são preservados nos arquivos do projeto.
