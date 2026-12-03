const repository = "https://github.com/civisbr/folego/blob/main/";

const studies = [
  {
    title: "Desempenho da previsão de PM2,5",
    summary:
      "Em três regiões, o CAMS teve menor erro médio que a referência baseada na previsão da véspera em 2025. Em Madeira-Mamoré, o erro foi maior no quarto dia.",
    notebook: "habilidade-previsao-pm25.ipynb",
    report: "estudo-habilidade-previsao-pm25.md",
  },
  {
    title: "PM2,5 previsto e medido em superfície",
    summary:
      "Na estação de Irajá, em 321 dias de 2025, a previsão regional no dia 0 ficou em média 11,88 µg/m³ acima da medição. A análise descreve uma estação.",
    notebook: "monitorar-pm25-2025.ipynb",
    report: "estudo-monitorar-pm25.md",
  },
  {
    title: "Atlas histórico de exposição a PM2,5",
    summary:
      "Mapas e tabelas com a duração dos episódios e a população das regiões expostas. CAMS e MERRA-2 concordaram pouco sobre os dias de episódio no recorte de três regiões.",
    notebook: "atlas-exposicao.ipynb",
    report: "atlas-exposicao.md",
  },
  {
    title: "Queimadas, vento e transporte de fumaça",
    summary:
      "No Vale do Jamari, o indicador que inverteu a direção do vento teve associação maior com o PM2,5. O recorte oferece pouca evidência de transporte na direção esperada.",
    notebook: "transporte-fumaca.ipynb",
    report: "transporte-fumaca.md",
  },
  {
    title: "Calor, PM2,5 e internações infantis",
    summary:
      "Em Madeira-Mamoré, o estudo com crianças de 0 a 4 anos não encontrou diferença clara na associação entre PM2,5 e internações respiratórias entre dias quentes e os demais dias.",
    notebook: "calor-pm25-internacoes.ipynb",
    report: "calor-pm25-internacoes.md",
  },
];

export const researchPage = () => `
  <h1>Estudos e notebooks</h1>
  <p>Explore as análises históricas do Fôlego. Os notebooks Jupyter incluem exemplos sintéticos executáveis. Os relatórios detalham os dados, métodos, resultados e limitações de cada estudo.</p>
  <div class="data-cards">
    ${studies
      .map(
        ({ title, summary, notebook, report }) => `
          <article class="data-card">
            <h2>${title}</h2>
            <p>${summary}</p>
            <div class="research-links">
              <a href="${repository}notebooks/${notebook}" aria-label="Abrir notebook: ${title}">Abrir notebook ↗</a>
              <a href="${repository}docs/${report}" aria-label="Ler relatório: ${title}">Ler relatório ↗</a>
            </div>
          </article>`,
      )
      .join("")}
  </div>`;
