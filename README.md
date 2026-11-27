# Science 351 • Operação Comercial & I&D Assistida por IA
## Versão Preliminar de Homologação (Fase 01 & 02)

Esta versão intermédia foi construída para permitir à equipa da **Science 351** testar, validar e dar o seu parecer sobre a dinâmica do sistema antes da ativação do plano Clay e da integração final com o CRM corporativo.

---

### 1. Componentes Disponíveis Nesta Versão

1. **Motor de Sinais Regulatórios Europeus & Empresas Portuguesas:**
   * Mapeamento de empresas industriais de Portugal nos setores mais expostos à transição regulamentar:
     * **Embalagens plásticas e filmes** (PPWR - Reciclabilidade e PCR obrigatório).
     * **Papel e Cartão** (PPWR Art. 5º - Proibição de PFAS para contacto alimentar).
     * **Química, Tintas e Resinas** (REACH / SVHC - Eliminação de solventes, biocidas e monómeros voláteis).
     * **Metais e Compósitos** (ESPR / CSRD - Vernizes sem BPA e descarbonização).
   * Algoritmo de scoring de oportunidade (0 a 100) com base na proximidade do prazo legal (2026/2030) e dimensão da empresa.
   * Decisores técnicos de topo identificados (Diretores de I&D, Engenheiros de Materiais, Sustentabilidade).

2. **Mini-CRM Dedicado da Science 351 (Área de Gestão de Leads):**
   * **Dashboard de Métricas (KPIs):** Total de leads, valor estimado do pipeline em projetos de formulação (€), contagem por nível de urgência e diretiva europeia.
   * **Vista de Tabela & Vista Kanban:** Gestão fluida dos estados do pipeline:
     `Novo` ➔ `Qualificado` ➔ `Em Análise Técnica` ➔ `RAG Gerado` ➔ `Reunião Agendada`.
   * **Filtros Avançados:** Por Diretiva (PPWR, REACH, ESPR, CSRD), Urgência e pesquisa textual em tempo real.
   * **Ficha Técnica 360º de Lead:**
     * Gatilho regulamentar exato e prazo vinculativo.
     * Substrato e matriz polimérica / celulósica.
     * Desafio técnico de formulação e TRL pretendido.
     * Contacto direto do decisor técnico.

3. **Simulador de Triagem Documental RAG Just-in-Time (Antevisão da Fase 3):**
   * Na ficha da lead, é possível clicar em **"Gerar Minuta & Guião de Reunião"** para simular o motor RAG:
     * Sugestão de rota de bancada para os cientistas.
     * Citações com **DOIs verificáveis** de literatura científica.
     * Geração automática de 4 perguntas técnicas para a equipa comercial levar à reunião com o prospect.

---

### 2. Como Executar a Aplicação Localmente

#### A. Backend (Python REST API + SQLite)
```bash
# Na raiz do projeto:
python backend/server.py
```
*A API fica disponível em `http://127.0.0.1:8000` (Endpoints: `/api/leads`, `/api/leads/stats`, `/api/leads/scan-now`).*

#### B. Frontend (React + Vite + TypeScript)
```bash
cd frontend
npm run dev
```
*A interface de utilizador abre no navegador em `http://localhost:5173`.*

---

### 3. Próxima Etapa: Expansão Europeia & Conexão ao Clay/CRM

Assim que o cliente aprovar o fluxo e fornecer as credenciais do CRM e do Clay:
1. Ativação do **Clay Webhook Receiver** para ingestão de empresas europeias (Espanha, França, Alemanha, etc.).
2. Substituição do botão de simulação pela injeção direta de campos personalizados na API do CRM definitivo da Science 351.
