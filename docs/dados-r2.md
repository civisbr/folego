# Onde estão os dados do Fôlego

Use este guia ao retomar um estudo neste repositório. Confira primeiro o cache local. Se o arquivo estiver ausente, procure no R2 e restaure apenas o recorte necessário. Consulte o Copernicus ou a NASA para datas, variáveis ou resoluções que estejam fora do acervo.

## CAMS, ERA5 e MERRA-2

O bucket privado `folego-environmental-archive` guarda os arquivos verificados de CAMS, ERA5 e MERRA-2. O objeto **`manifest-v1.json`** é o inventário. Cada entrada informa o caminho original relativo à raiz do repositório, tamanho, SHA-256 e chaves dos objetos na ordem em que devem ser lidos. Os manifestos `.source.json` e as solicitações disponíveis registram a procedência e o recorte original.

| O que você procura | Caminho no repositório | Cobertura |
| --- | --- | --- |
| PM2,5 diário da reanálise CAMS EAC4 | `data/marts/exposure/pm25-daily.parquet` | 439 regiões, de 01/01/2012 a 30/12/2025 |
| Previsões arquivadas de PM2,5 do CAMS | `data/marts/exposure/pm25-forecast-daily.parquet` | 439 regiões, datas de previsão de 01/01/2019 a 04/01/2026. Consulte a coluna `issue_date` para a data de emissão. |
| Temperatura e umidade diárias do ERA5 | `data/marts/exposure/meteorology-daily.parquet` | 439 regiões, de 01/01/2012 a 30/12/2025 |
| Arquivos brutos e metadados CAMS | `data/raw/cams/` | Reanálise EAC4 e arquivos de previsão disponíveis quando a cópia foi feita. |
| Arquivos brutos, solicitações e manifestos ERA5 | `data/raw/era5/` | Consulte `request.json` e `source.json` de cada arquivo para confirmar variáveis, resolução, área e datas. |
| PM2,5 diário do MERRA-2 | `data/marts/exposure/pm25-merra2-daily.parquet` | De 01/01/2012 a 31/12/2025. |
| Temperatura e umidade diárias do MERRA-2 | `data/marts/exposure/meteorology-merra2-daily.parquet` | De 01/01/2012 a 31/12/2025. |
| Cache recortado de aerossóis do MERRA-2 | `data/staging/merra2/` | NetCDFs mensais e manifestos, de jan/2012 a dez/2025. |
| Cache recortado de meteorologia do MERRA-2 | `data/staging/merra2-slv/` | NetCDFs mensais e manifestos, de jan/2012 a dez/2025. |

O cache MERRA-2 preserva os recortes mensais usados pelo Fôlego. Ele permite reprocessar esses recortes para as variáveis preservadas. Consulte a [fonte de aerossóis](https://doi.org/10.5067/KLICLTZ8EM9D) e a [fonte de meteorologia](https://doi.org/10.5067/VJAFPLI1CSIV) se precisar de campos ou domínios além do recorte.

Para trabalhar com séries por região, restaure o Parquet e seu `.parquet.source.json`. Para refazer a agregação espacial ou mudar as variáveis, confira os brutos disponíveis no inventário. A cobertura das séries agregadas pode ser maior que a cobertura dos respectivos brutos preservados.

## Piloto prospectivo de PM2,5 em Curitiba

O bucket privado `folego-pm25-prospective` guarda as consultas ao boletim da estação CIC em `v1/iat/` e as tentativas de emissão para o dia seguinte em `v1/d1/`. Os [procedimentos do piloto](piloto-pm25-curitiba.md) descrevem horários, chaves e critérios de avaliação. O arquivo é mantido pelo Worker do piloto.

## Como restaurar um arquivo

Na interface do R2, abra o bucket ambiental e baixe `manifest-v1.json`. Objetos únicos podem ser baixados diretamente. Se uma entrada tiver várias chaves no campo `objects`, concatene-as na ordem indicada. Confira o SHA-256 do arquivo completo antes de colocá-lo no caminho do manifesto.

Para automatizar a restauração no checkout, o exemplo abaixo usa `FOLEGO_R2_ACCOUNT` e `FOLEGO_R2_API_TOKEN` fornecidos pelo ambiente autorizado. Leia a credencial de uma fonte privada. Evite imprimi-la, incluí-la no comando ou copiá-la para o Git. A chave de recuperação do cache SIH não é usada para ler o bucket ambiental.

```sh
uv run --frozen python - data/marts/exposure/pm25-daily.parquet data/marts/exposure/pm25-daily.parquet.source.json <<'PY'
import hashlib
import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

account = os.environ["FOLEGO_R2_ACCOUNT"]
if not re.fullmatch(r"[0-9a-f]{32}", account):
    raise SystemExit("Identificador de conta Cloudflare inválido")
base = (
    f"https://api.cloudflare.com/client/v4/accounts/{account}/r2"
    "/buckets/folego-environmental-archive/objects"
)
headers = {"Authorization": f"Bearer {os.environ['FOLEGO_R2_API_TOKEN']}"}
with httpx.Client(headers=headers, timeout=120) as client:
    response = client.get(f"{base}/manifest-v1.json")
    response.raise_for_status()
    manifest = response.json()
    assert manifest["bucket"] == "folego-environmental-archive"
    entries = {row["path"]: row for row in manifest["files"]}
    for name in sys.argv[1:]:
        row = entries.get(name)
        path = Path(name)
        if row is None or path.is_absolute() or ".." in path.parts:
            raise SystemExit(f"Caminho ausente ou inválido no manifesto: {name}")
        if path.exists():
            with path.open("rb") as handle:
                if hashlib.file_digest(handle, "sha256").hexdigest() == row["sha256"]:
                    continue
            raise SystemExit(f"Arquivo local diferente: {path}. Preserve-o antes de restaurar.")
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as folder:
            staged = Path(folder) / "restore"
            checksum = hashlib.sha256()
            with staged.open("wb") as target:
                for item in row["objects"]:
                    with client.stream("GET", f"{base}/{item['key']}") as part:
                        part.raise_for_status()
                        for chunk in part.iter_bytes():
                            target.write(chunk)
                            checksum.update(chunk)
            if staged.stat().st_size != row["bytes"] or checksum.hexdigest() != row["sha256"]:
                raise SystemExit(f"Restauração com tamanho ou SHA-256 incorreto: {path}")
            staged.replace(path)
        print(f"Restaurado: {path}")
PY
```

Para listar os caminhos sem baixar os dados, baixe somente o inventário. Depois de identificar os caminhos, troque os argumentos do exemplo pelos arquivos necessários.

## Piloto de internações e site

| O que você procura | Onde está |
| --- | --- |
| Estado ativo, emissões e insumos congelados do piloto | R2 privado `folego-admissions-pilot`, índice `pilot-v1/index.json`. Os objetos ficam em `pilot-v1/objects/`, identificados por SHA-256. |
| Backup original do piloto | Mesmo bucket, `backups/20261129T231800Z-34dd4ad0f06b.tar.gz` e seu manifesto `.json`. |
| Partições intermediárias do SIH | Cache criptografado do bucket do piloto, referenciado pelo campo `sih` do índice. A restauração desse cache requer a senha de recuperação armazenada de forma privada. |
| Previsão ambiental do site e avaliação histórica publicada | Arquivos públicos versionados em `web/public/data/`. |

O [workflow privado do piloto](../.github/workflows/admissions-pilot.yml) restaura e salva o estado no R2. O comando `operation=verify` confere a restauração do estado diário no runner. Para detalhes de horários, critérios e arquitetura, consulte o [protocolo do piloto](modelo-internacoes-ml.md). O [guia operacional](operations.md) descreve o fluxo de ingestão e agregação para estudos novos.

### Ambiente congelado e alerta do piloto

As operações de emissão, atualização semanal e verificação de restauração usam a revisão
`e7ab32ef0ba565e01883129707c0f471be6f4e02` e seu `uv.lock`. Os hashes dos fontes e
as versões de NumPy, Polars, scikit-learn e holidays dessa revisão coincidem com o
`protocol-v1.json` do R2. A revisão do workflow pode avançar em `main` sem mudar o
ambiente do estudo. Mudanças do protocolo exigem uma decisão de pesquisa e preservação
do piloto vigente.

Às 12h20 de Brasília, a operação `watch` consulta o índice do R2 e verifica o hash do
arquivo da emissão do dia. Se ela estiver ausente, o GitHub Actions marca o job como
falho e registra a data no resumo. A conferência das 7h37 continua verificando o
registro da primeira emissão inédita. As duas conferências usam a versão atual do
workflow e leem somente o necessário.
