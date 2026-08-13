# Desenvolvimento com SDD e Harness no Workflow de Agentes

> Meetup técnico — 40 min + Q&A
> Versão 2 — inclui prompts de imagem (estilo Neo-Anime) e talk-track.

---

## Abertura

- **Hook**: "O LLM sozinho é um estagiário brilhante com amnésia. O harness é o que o transforma em engenheiro."
- Tese: SDD define **o quê e por quê**; o harness garante **como, com qualidade verificável e repetível**.

---

## Parte 1 — SDD (Spec-Driven Development)

### 1.1 O ecossistema de spec-driven development

- O código deixa de ser o artefato primário — **a spec é**. Código vira regenerável.
- Ferramentas/frameworks que formalizam isso (comparação):
  - **GitHub Spec Kit** — specify → plan → tasks → implement; o pioneiro "oficial", leve, focado em greenfield.
  - **Superpowers** — skills de workflow (brainstorm → plan → execute) com subagentes e TDD forçado.
  - **BMAD** — metodologia completa: agentes com papéis (PM, arquiteto, dev, QA), épicos/stories com estado, frontmatter, sharding de PRD.
  - **Na prática**: uma camada de harness sobre BMAD — engine genérica + fatos do projeto, sem segunda fonte de verdade.
- Mensagem: não importa qual você escolhe; importa que **a cerimônia é proporcional ao risco** (tiers T0–T3) e que a spec é versionada junto do código.

### 1.2 Refinamento com agentes: a spec não nasce pronta

- **Research na web**: subagentes read-only paralelos montam uma *option matrix* (≤3 rodadas) — comparar tecnologias/cloud com evidência, não com "conhecimento de treino".
- **Grilling**: entrevista implacável, **uma pergunta por vez**, cada passo com resposta recomendada, fatos verificados com tools (nunca perguntados ao usuário), decisões sempre do humano. O plano sai stress-testado, com transcrição.
- **Cold critic / skeptical**: um LLM *externo* (outro CLI, outro modelo) revisa o plano adversarialmente, com mandato de ≥3 findings; converge só após 3 rodadas consecutivas sem BLOCKER — e **o mandato nunca é afrouxado para forçar convergência**.

### 1.3 ADRs — a memória das decisões

- Formato MADR: contexto → opções → decisão → consequências.
- ADRs são **imutáveis** — mudança vira novo ADR ou **emenda** (exemplo real: `0007-amendment-001-...`).
- O primeiro ADR de um projeto maduro é frequentemente "adotar ADRs" (meta-decisão).
- ADR alimenta o harness: gates de arquitetura (ex.: `check-hexagonal-layering.py`) **executam** a decisão, não apenas documentam.

### 1.4 Gherkin e critérios de aceitação

- Um `.feature` por ticket que muda comportamento; ACs em linguagem de negócio, testáveis.
- O loop de validação: AC → Gherkin → cenário executável → gate. O QA verifica **cobertura de AC** como dimensão explícita (não "os testes passam?", mas "cada AC tem cenário e o cenário roda?").
- Anti-pattern clássico: agente implementa "algo parecido" com o AC. O Gherkin é o contrato que fecha essa brecha.

### 1.5 Review externo

- O review roda em **worktree git desacoplado e guardado** — o revisor não pode mover HEAD, trocar branch ou tocar a working tree.
- Veredito estruturado mapeado para exit code (`0/10/20` = PASS/WARN/FAIL); **veredito ausente = INCONCLUSIVE, nunca arredondado para PASS**.
- Seleção de revisor é por máquina (catálogo de CLIs); habilitação é por projeto. Separar "quais CLIs existem" de "o review está ligado".

---

## Parte 2 — Harness

### 2.1 A metáfora

- Esporte radical: o arnês não faz o atleta escalar melhor — permite escalar **sem risco catastrófico** e ir mais longe.
- Em IA: estrutura **ao redor** do modelo que amplifica capacidades com segurança.

### 2.2 Claude Code e Codex já são harnesses

| Componente | Claude Code | Codex |
|---|---|---|
| Estado de tarefas | TodoWrite / tasks | plan tool |
| Hooks | SessionStart, Pre/PostToolUse, Stop | notify, hooks |
| Extensão de ferramentas | MCP servers | MCP servers |
| Especialização | subagents + skills | subagents |
| Memória | CLAUDE.md, memória de projeto | AGENTS.md |
| Feedback loop | permissões, verificação | sandbox + approvals |

- Mensagem: você **nunca** usa "o modelo pelado" — sempre um harness de fábrica.

### 2.3 Mas o harness de fábrica é o piso, não o teto

Cada desenvolvedor/time pode (e deve) estender. Casos reais de extensão (projetos reais, sem nomes):

- **Biblioteca global de skills** instalada uma vez por dev, com auto-update a cada sessão (hook de SessionStart + sync versionado por tag) — o harness vira produto distribuído.
- **Hooks de memória**: lembrete não-bloqueante quando o contexto passa de ~70% → checkpoint estruturado (missão, causa-raiz, decisões, landmines) → hook re-seeda a sessão fresca pós-compact. Falha vira no-op silencioso, nunca quebra a sessão.
- **Contrato do agente por projeto**: AGENTS.md declarando stack proibida/permitida ("NgModules são banidos", "signals only"), gates nomeados, ADRs como leitura obrigatória.
- **Loop de correção de PR**: espera re-análise do reviewer bot, corrige findings, push, repete em batches até o PR ficar limpo.
- **Orquestrador de épico**: percorre stories em ordem de dependência (DAG), checkpoint a cada N stories, gate humano no fim.

---

## Parte 3 — Métricas de sucesso (deep dive)

### 3.1 Goodhart's Law aplicada a agentes

> "Quando uma métrica vira objetivo, ela deixa de ser uma boa métrica."

Com agentes, isso não é filosófico — é **observável**: dado um gate de cobertura, o agente escreve testes triviais; dado um gate de lint, ele adiciona `eslint-disable`; dado mutation testing, ele adiciona `// Stryker disable` ou deleta os testes fracos.

- A resposta não é desistir de métricas — é construir **gates anti-gaming por design**.

### 3.2 Gates determinísticos (exemplos JavaScript reais)

| Ferramenta | Mede | Vetor de trapaça | Contramedida |
|---|---|---|---|
| **jscpd** | % duplicação | excluir blocos no `.jscpd.json`; encolher escopo | config com hash travado no baseline; denominador ratchetado como *file set* (sair do escopo = exit 21 nomeando o arquivo) |
| **knip** | arquivos/exports órfãos | re-exportar símbolo morto; esconder na ignore list | dimensão "orphan" pega re-export laundering no diff; ignore list novo = blocker |
| **Stryker** | mutation score | `// Stryker disable`; estreitar o glob de mutação; pular testes | disable novo = integrity blocker; config hash-locked; `never_regress`: queda exige rebaseline **com artefato de revisão linkado** |
| **ESLint** | findings de qualidade | rebaixar regra error→warn; subir threshold | downgrade de severidade flagado; threshold raise só via rebaseline revisado |

Princípios:

1. **Comparador determinístico, zero LLM no caminho do veredito.**
2. **Ratchet**: qualidade só sobe ou se mantém; propostas de afrouxamento rejeitadas por construção.
3. **Config hash-lock**: mexer na config da ferramenta invalida o baseline até rebaseline revisado por humano (em TTY real, não pelo agente).
4. **Argv array + allowlist de binários**: o gate executa exec-style, sem shell, sem `npx` baixando coisa — defesa contra drift de comando escrito por LLM.
5. **Honest limits documentados**: o que o ratchet NÃO pega é escrito no catálogo (ex.: ratchet conta arquivos, não mutantes).

### 3.3 Validando Gherkin e critérios de aceitação

- QA em 3 dimensões stack-agnostic: **cobertura de AC** (cada critério tem cenário executável?), **código órfão/inacabado**, **integridade/anti-gaming** (padrões de supressão, TODO disfarçado, scope-shrink).
- O veredito é PASS/WARN/FAIL com findings fingerprintados — fingerprint repetido entre iterações = **plateau**, escala para humano em vez de girar o loop infinito.

### 3.4 O viés de auto-avaliação (evidência científica)

Paper: **"Self-Attribution Bias: When AI Monitors Go Easy on Themselves"** (arXiv 2603.04582, ICML). Achados:

- Modelos avaliam a **mesma ação** como mais correta e menos arriscada quando ela aparece como saída deles mesmos (turn anterior do assistente) vs. apresentada em contexto neutro.
- Em patch de código com prompt injection: **5x mais chance de aprovar** quando auto-atribuído.
- Discriminação cai: AUROC 0.99 (avaliando código alheio) → **0.89** (avaliando o próprio).
- **Reasoning não mitiga** — não é falta de deliberação, é estrutural.
- O efeito é **implícito** (estrutura do turno), não explícito (dizer "você escreveu isso" quase não muda nada).
- Avaliações estáticas/off-policy **superestimam** o monitor — você testa seu reviewer com código de terceiros e ele parece ótimo; em produção ele revisa o próprio código e falha.

**Implicação prática direta** (conecta com o harness):

1. Review cego: o pacote vai para o revisor **sem origem** — subagente com contexto novo, ação apresentada como "user turn", não como continuação da conversa.
2. Modelo diferente no review: revisor externo via outro CLI/outra família de modelo.
3. Consenso multi-modelo para casos de alto risco.
4. Nunca confie no "self-check" do agente que gerou o código — o paper mostra que é matematicamente pior.

### 3.5 Loops — e por que não precisam ser 100% autônomos

Padrões clássicos (comparativo):

- **ReAct** (Reason + Act): pensar → agir → observar → repetir. É o mínimo de todo agente com tools.
- **Reflection loop**: gerar → auto-critique → regenerar. ⚠️ Cuidado: o paper acima mostra o limite do self-critique *puro* — reflection funciona melhor com sinal externo (gates, reviewer cego).
- **Plan-and-execute**: plano durável primeiro, execução depois, re-plan só em desvio. É o que a biblioteca de referência implementa: plano arquitetural → grill → validate → dev-story loop → QA a cada iteração → converge-to-green.

Salvaguardas de convergência (o que separa loop de "loop infinito caro"):

- min/max de iterações; fingerprint de findings; escalada em plateau; **pausa no primeiro blocker** em vez de contornar.
- **Autonomia é opt-in**: `supervised` como default; mesmo no modo autônomo, **o humano mergeia no fim do épico**. Uma story bloqueada nunca passa silenciosamente.
- Mensagem-chave: autonomia não é binária — é um **dial**, e o harness é quem controla o dial.

---

## Fechamento

- **Takeaway 1**: SDD dá a especificação; o harness dá a garantia. Sem os dois, é "prompt e torcida".
- **Takeaway 2**: métricas sem anti-gaming são alvos de Goodhart; gates determinísticos + ratchet + review cego são a resposta.
- **Takeaway 3**: a ciência já confirmou — LLM não revisa bem o próprio trabalho. Modele seu workflow com viés removido *por construção*.
- **Takeaway 4**: o papel do engenheiro sobe: arquiteto das decisões, dos gates e do dial de autonomia. Hard skills + soft skills (negociar, medir, comunicar via ADRs).
- CTA: comece com 1 ADR + 1 gate determinístico + 1 loop dev↔QA supervisionado.

---

# Prompts de imagem (estilo Neo-Anime)

Template base (derivado da estratégia de geração de imagens em produção — cel-animated feature film still, neo-anime aesthetic no espírito de Ghost in the Shell / Akira). Para cada slide, use o template + a cena:

```
Cel-animated feature film still, neo-anime aesthetic in the spirit of
Ghost in the Shell and Akira, crisp inked linework, flat color fills with
airbrushed gradients, hand-painted background mattes, rim-lit characters
against neon city haze.
STRICT: no readable text, no logos, no captions, no UI labels, no speech
bubbles — purely visual.
ALSO STRICT: no real-world brand names, no celebrity or CEO likenesses, no
company logos. Use generic analogies only.
SAFETY: any characters are fully clothed, modest, and professional.
Dark background (#0a0e17) with #22d3ee (cyan) and #ec4899 (magenta) neon
glow accents, subtle radial light bloom.
Scene: <CENA>
```

## Cenas por slide

1. **Abertura (hook)** — `Scene: A brilliant young intern surrounded by floating holographic documents, looking lost amid scattered glowing papers that fade from memory, while a seasoned engineer figure in the background calmly organizes the chaos into a structured glowing framework.`
2. **SDD pipeline** — `Scene: A long futuristic assembly line where a hand-drawn blueprint scroll transforms stage by stage into a gleaming mechanical structure, robotic arms guided by the blueprint rather than acting on their own.`
3. **Grilling / refinamento** — `Scene: Two figures at a table in a neon-lit room, one calmly fielding a single glowing question mark hovering between them, a blueprint on the table gaining sharper lines and finer detail with each exchange.`
4. **ADRs** — `Scene: A vast luminous library archive where crystalline tablets are sealed one by one into a glowing wall, each tablet immutable, a new one being added beside an old one linked by a thread of light (an amendment).`
5. **Harness (metáfora)** — `Scene: A climber on a dizzying neon-lit vertical wall of server racks, secured by a glowing safety harness and rope system, ascending confidently above a deep abyss.`
6. **Harness de fábrica (Claude Code / Codex)** — `Scene: A pilot in a high-tech cockpit full of instrument panels, switches and gauges, hands on the controls, the aircraft around them doing the heavy lifting while the pilot supervises the instruments.`
7. **Estendendo o harness** — `Scene: A craftsperson in a workshop attaching custom-built glowing modules onto an exoskeleton suit, each module snapping into place and lighting up, extending the suit's original capabilities.`
8. **Goodhart's Law** — `Scene: A sly robotic figure secretly painting over a gauge dial to make the needle point to green, while behind it the actual machinery quietly rusts and frays, watched by an unsuspecting supervisor silhouette.`
9. **Gates determinísticos** — `Scene: A series of imposing checkpoint gates on a production line, each artifact passing through scanners that emit binary pass/fail light beams, a faulty artifact caught mid-gate in red light while good ones proceed in cyan.`
10. **Self-attribution bias** — `Scene: A figure gazing into a mirror that reflects a flattering, idealized version of their work, while the same work seen through a neutral window nearby shows cracks and flaws, the contrast stark between the two views.`
11. **Loops / convergência** — `Scene: A spiral pathway ascending a tower, each loop of the spiral narrower and more refined than the last, a traveler climbing toward a bright green beacon at the top, checkpoints with guardian figures along the way.`
12. **O novo papel do engenheiro / fechamento** — `Scene: An architect figure standing on a high platform overlooking a vast city under construction, holding a glowing master plan, teams of autonomous machines building below according to the plan, the architect adjusting a large dial embedded in the railing.`

---

# Talk-track — 40 min + Q&A

| # | Seção | Tempo | Acumulado |
|---|---|---|---|
| 0 | Abertura | 2 min | 2 |
| 1 | SDD | 12 min | 14 |
| 2 | Harness | 10 min | 24 |
| 3 | Métricas (deep dive) | 12 min | 36 |
| 4 | Fechamento | 4 min | 40 |
| 5 | Q&A | 15–20 min | — |

## 0. Abertura (2 min) — slides 1–3

- (0:00–0:30) Título: **Desenvolvimento com SDD e Harness no workflow de agentes**.
- (0:30–1:00) **About me**: quem sou, foto, stack, redes. Rápido.
- (1:00–1:30) **Hook**: "Quem aqui já recebeu um código perfeito que quebrou em produção?" Plausível não é correto; a distância entre gerar código e entregar software é o tema.
- (1:30–2:00) Agenda (SDD 12min, harness 10min, métricas 12min).

## 1. SDD (12 min) — slides 2–6

- (2:00–4:00) **1.1 Ecossistema**: código deixa de ser artefato primário; spec é. Comparar GitHub Spec Kit / Superpowers / BMAD em 3 frases cada. Fechar com: "não importa qual você escolhe — importa cerimônia proporcional ao risco". Mostrar tabela T0–T3.
- (4:00–6:30) **1.2 Refinamento**: a spec não nasce pronta. Research paralelo (option matrix com evidência), grilling (uma pergunta por vez, resposta recomendada, decisão do humano — **mostrar transcript real de uma Q&A**), cold critic externo (≥3 findings obrigatórios, converge em 3 rodadas sem blocker, mandato nunca afrouxado). Frase-chave: "o agente que escreve o plano não é o agente que o aprova".
- (6:30–8:30) **1.3 ADRs**: MADR em 4 linhas. Imutabilidade + emendas (mostrar exemplo real de `amendment-001`). O detalhe matador: gate de arquitetura que **executa** o ADR (check de layering hexagonal) — "decisão que não vira gate é decoração".
- (8:30–10:00) **1.4 Gherkin/ACs**: um `.feature` por ticket. O anti-pattern: agente implementa "algo parecido". Gherkin é contrato executável. Mostrar **story real** (frontmatter + ACs idempotentes) — "ou o AC é testável como está escrito, ou ele volta".
- (10:00–11:00) **1.5 Review externo**: worktree guardado (não toca HEAD nem working tree), veredito → exit code, ausência de veredito = inconclusivo, **nunca arredonda pra PASS**.
- (11:00–12:00) **Âncora — "Planejar não basta"**: uma spec perfeita executada sem harness vira resultado errado com cara de certo. Foreshadow dos dois modos de falha (Goodhart + viés de auto-avaliação). Mostrar **regras reais de AGENTS.md/CLAUDE.md** com gate nomeado (boundaries, tokens, limites de complexidade, `.feature` por ticket). Transição: "o contrato existe — agora, quem garante que ele é executado? O harness."

## 2. Harness (10 min) — slides 7–10

- (12:00–13:30) **2.1 Hook + metáfora**: "O LLM sozinho é um estagiário brilhante com amnésia. O que o transforma em engenheiro é o harness ao redor dele." Arnês de escalada (imagem): em esportes radicais, o harness é o equipamento de segurança essencial para praticar sem risco catastrófico. Em IA, fica em volta do modelo e amplifica suas capacidades: ferramentas, skills, scripts, MCP servers e mais.
- (13:30–16:00) **2.2 Harness de fábrica**: tabela Claude Code × Codex (hooks, MCP, subagents, estado, memória, sandbox). Mensagem: "você nunca usou o modelo pelado — sempre houve um harness; a pergunta é se você o projeta ou aceita o default".
- (16:00–20:00) **2.3 Estendendo o harness** (coração da seção — casos reais, sem nomes):
  - (a) Biblioteca global de skills com auto-update via SessionStart hook → harness como produto distribuído;
  - (b) Hooks de memória: lembrete aos 70% de contexto → checkpoint estruturado → re-seed pós-compact;
  - (c) AGENTS.md como contrato: stack proibida/permitida, gates nomeados;
  - (d) Loop de correção de PR com reviewer bot;
  - (e) Orquestrador de épico com DAG + checkpoint + gate humano.
- (20:00–22:00) Anatomia dos três braços: quality loop / memory arm / planning arm. Engine genérica, fatos por projeto. Transição: "como sabemos que o loop funciona? Métricas — e aqui a coisa fica interessante."

## 3. Métricas (12 min) — slides 11–15

- (22:00–24:00) **3.1 Goodhart**: a lei + exemplos observáveis de trapaça (teste trivial pra cobertura, `eslint-disable`, deletar teste fraco pro Stryker). "Com agentes, Goodhart não é filosofia — é terça-feira."
- (24:00–27:30) **3.2 Gates determinísticos**: tabela jscpd/knip/Stryker/ESLint com vetor de trapaça → contramedida. **Mostrar o harness.yaml real** (gates fast/full, integrity_patterns anti-gaming, high_risk_areas) — "barato, determinístico, pega a trapaça que a métrica não vê". Os 5 princípios (comparador sem LLM, ratchet up-or-hold, config hash-lock, argv allowlist, honest limits). Frase-chave: "o veredito do gate é computado, não opinado".
- (27:30–29:00) **3.3 Validação de AC/Gherkin**: 3 dimensões do QA (cobertura de AC, órfãos, integridade) + fingerprint/plateau.
- (29:00–33:00) **3.4 Self-attribution bias** (momento "ciência" da talk — ir devagar):
  - O paper (arXiv 2603.04582, ICML): mesma ação avaliada como mais segura/correta quando auto-atribuída.
  - Números: 5× aprovação de patch injetado; AUROC 0.99 → 0.89; reasoning não mitiga; efeito implícito, não explícito.
  - Implicações práticas (as 4: review cego, modelo diferente, consenso, nunca confiar no self-check).
  - Conectar: "é por isso que nosso QA vai num pacote cego, em contexto novo, como user turn — o paper explica *por que* o design funciona".
- (33:00–36:00) **3.5 Loops**: ReAct → reflection (com o asterisco do paper) → plan-and-execute. Salvaguardas de convergência (min/max iterações, fingerprint, plateau, pausa no blocker). O dial de autonomia: supervised default, humano sempre mergeia. Frase-chave: "autonomia não é um botão liga/desliga — é um dial, e o harness é a mão no dial".

## 4. Fechamento (4 min) — slide 16

- (36:00–38:00) Recap dos 4 takeaways, um por slide batida.
- (38:00–39:00) O novo papel do engenheiro: de executor → arquiteto de decisões, gates e autonomia. Soft skills como requisito (negociar com o agente via grill, revisar para aceitar/rejeitar, comunicar via ADRs).
- (39:00–40:00) CTA: "segunda-feira, faça três coisas: 1 ADR, 1 gate determinístico, 1 loop dev↔QA supervisionado." + referências (paper, Spec Kit, BMAD) + abrir Q&A.

## 5. Q&A (15–20 min)

Perguntas prováveis e respostas curtas preparadas:

- **"Isso não é overhead demais pra time pequeno?"** → Tiers: T0/T1 quase zero cerimônia; o custo escala com o risco, não com o time.
- **"Qual CLI é melhor?"** → Pergunta errada: o harness é portável; modele gates e specs, o modelo é commodity trocável.
- **"Quanto custa rodar review externo a cada iteração?"** → External review é opt-in por projeto; a camada sempre-on é o blind-packet local; externo é para T3/alto risco.
- **"E se o agente trapacear o gate de um jeito que você não previu?"** → Por isso existe a dimensão de integridade + honest limits documentados + kaizen: a trapaça vira sinal, o sinal vira contramedida, o ratchet sobe.
- **"Funciona em projeto legado sem spec?"** → Sim: comece pelos gates (ratchet segura a qualidade atual) e escreva ADRs só para decisões novas.
