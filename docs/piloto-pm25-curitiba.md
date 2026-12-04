# Piloto prospectivo de PM2,5 em Curitiba

O piloto mede se a previsão CAMS para o dia seguinte chega cedo o bastante para orientar o planejamento em Curitiba e se supera uma referência simples. O primeiro caso de uso é o planejamento de atividades ao ar livre para o dia seguinte. As emissões são privadas e experimentais. O piloto registra PM2,5 e horários de disponibilidade. Alertas públicos, recomendações por turno e estimativas de impacto na saúde exigem avaliações próprias.

## Emissão e fontes

| Insumo | Rotina | Registro |
| --- | --- | --- |
| [Boletim da estação CIC no IAT](https://geopr.iat.pr.gov.br/server/rest/services/Hosted/boletim_ultimas_24h/FeatureServer/0) | Consulta a cada duas horas e durante a tentativa de emissão. | Horário da coleta, horário das linhas do boletim, poluente dominante, concentração conforme a fonte e índice de PM2,5. |
| [Previsão CAMS usada pelo Fôlego](https://github.com/civisbr/folego/blob/main/web/public/data/pm25-forecast.json) | Tentativa às 16h30 de Curitiba, com corte às 17h. | Data e hora da geração, hora em que o piloto recebeu o arquivo, data prevista, concentração D1 e identificadores de integridade disponíveis. |

A emissão aceita a rodada do dia corrente para o dia local seguinte. O valor CAMS representa a média diária de oito passos, agregada com os pesos populacionais da Região de Saúde de Curitiba (41002). A estação CIC mede um ponto. A diferença espacial deve aparecer na interpretação dos erros. Se a rodada estiver atrasada, indisponível ou incompatível, a tentativa registra o motivo. Uma consulta atrasada além do corte jamais vira emissão de um dia anterior. O horário de recebimento é o momento em que o Worker terminou de ler a resposta. A diferença entre esse horário e o horário da linha indica quanto tempo havia passado quando o piloto a viu. A frequência de captura limita a precisão dessa estimativa de disponibilidade.

O boletim publica um campo de concentração (`conc`) associado ao poluente listado (`poluente`). Quando o poluente é outro, a linha não fornece a concentração de PM2,5. O índice `mp2_5_iqa` é registrado como fornecido. A documentação geral do IAT descreve a avaliação diária em µg/m³, mas falta confirmar a janela, as regras de cobertura e o significado do horário no campo `conc` do serviço específico. Enquanto isso, o piloto registra os dados de origem e mantém a previsão por persistência e a pontuação suspensas. Consulte a [documentação do monitoramento do IAT](https://www.iat.pr.gov.br/Pagina/Monitoramento-da-Qualidade-do-Ar) e o [relatório anual do IAT](https://www.iat.pr.gov.br/sites/agua-terra/arquivos_restritos/files/documento/2025-11/relatorio_anual_qualidade_do_ar_iat_2024.pdf#page=46).

## Arquivo e operação

O Worker `folego-curitiba-pm25-prospective` é acionado por agendamento no Cloudflare. O bucket privado `folego-pm25-prospective` usa R2 Standard. O código e a configuração estão em [infra/cloudflare/curitiba-pm25-prospective](../infra/cloudflare/curitiba-pm25-prospective). O vínculo `PILOT_ARCHIVE` é suficiente para escrita.

- `v1/iat/<instante-agendado-UTC>.json` registra cada rodada de observação.
- `v1/d1/<data-prevista>.json` registra a tentativa diária, inclusive abstenções.
- A primeira escrita de cada chave é preservada. Uma repetição de execução não substitui a evidência arquivada. Se faltar a chave de um horário agendado, registre a lacuna e verifique os logs do Worker.
- `payload_sha256` identifica os bytes da resposta lida. O arquivo guarda apenas o recorte necessário de cada resposta. As horas `started_at`, `received_at` e `issued_at` são em UTC. Para validar o cumprimento do corte, compare também a hora de gravação do objeto no R2 com `decision_deadline_at`.
- Consulte no painel **Workers & Pages → folego-curitiba-pm25-prospective → Observability** para ver tentativas e falhas de escrita. Consulte **R2 → folego-pm25-prospective** para recuperar os registros. Os agendamentos usam UTC. Se o fuso civil mudar, revise a janela e os horários junto com a convenção de dia do produto CAMS.

## Como avaliar o uso preventivo

1. Confirme com a fonte a unidade, a janela e a regra de cobertura e obtenha uma série de concentração da CIC que também cubra os períodos em que outro poluente domina o boletim. Use essa série para computar a média do dia local e apurar dias válidos. Mantenha datas indisponíveis no denominador de cobertura.
2. Defina a persistência como a última média de um dia local completo, válida e disponível antes do corte. Registre o valor e a data em cada emissão nova. Se reconstruir a referência para um dia anterior, use apenas registros arquivados antes do corte com semântica confirmada.
3. Compare CAMS e persistência nos mesmos dias com observação válida. Informe cobertura no prazo, erro absoluto médio, viés, acertos, falsos alertas e episódios perdidos. Escolha o limiar e o custo dos erros com quem tomará a decisão antes de avaliar os resultados. Dias sem emissão ficam explícitos porque reduzem a utilidade do serviço.
4. Passe a um teste com parceiro quando houver evidência suficiente de que a previsão chega no prazo e melhora a referência com uma frequência de falsos alertas que ele consiga absorver. Para orientar a escolha de um turno, avalie separadamente previsões e observações com resolução subdiária e os horários reais da decisão.

```sh
node --test infra/cloudflare/curitiba-pm25-prospective/worker.test.mjs
```
