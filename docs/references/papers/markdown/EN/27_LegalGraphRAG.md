# LegalGraphRAG: Multi-Agent Graph Retrieval-Augmented Generation for Reliable Legal Reasoning
---
source_pdf: "27_LegalGraphRAG.pdf"
pages: 30
language: "English / source text"
conversion: "Automated text extraction from PDF; figures remain as captions or extracted text where available."
---

<!-- page 1 -->
## Page 1

LegalGraphRAG: Multi-Agent Graph Retrieval-Augmented Generation
for Reliable Legal Reasoning
Zerui Chen1,3 , Qinggang Zhang4† , Zhishang Xiang2,3 , Zhimin Wei1,3 , Linfeng Gao1,3 ,
Xiao Huang5 , Zhihong Zhang1† , Jinsong Su1,3†
1
School of Informatics, Xiamen University
2
Institute of Artificial Intelligence, Xiamen University
3
Key Laboratory of Digital Protection and Intelligent Processing of Intangible Cultural
Heritage of Fujian and Taiwan (Xiamen University), Ministry of Culture and Tourism, China
4
School of Artificial Intelligence, Jilin University 5 The Hong Kong Polytechnic University
chenzerui1@stu.xmu.edu.cn

qinggangzhang@jlu.edu.cn

Domain-Specific Query: Please adjudicate the following cases: Defendant
Zhang signed a labor contract ... serving as the head chef of the project
department. His main responsibility was handling the financial...
Legal

Abstract

Medical
Financail

Graph-based Retrieval-Augmented Generation
(GraphRAG) advances flat document retrieval
by structuring knowledge as relational graphs,
enabling more coherent and effective reasoning. However, applying it to specific domains
like legal reasoning faces critical challenges.
(i) Legal corpora are heterogeneous, containing
multi-granular knowledge from cases, articles,
and interpretations. A flat knowledge graph
cannot adequately differentiate between factual
details, applied rules, and abstract principles,
limiting accurate retrieval. (ii) Reliable legal
judgment demands transparent, evidence-based
reasoning. Traditional RAG passes retrieved
context directly to an LLM without verification,
resulting in opaque, error-prone reasoning. To
this end, we propose LegalGraphRAG, a framework designed for reliable legal reasoning. Our
approach introduces two core components: a
hierarchical legal graph that hierarchically organizes legal sources to enable retrieval at appropriate abstraction levels, and a multi-agent
system for reliable legal reasoning, where a Researcher retrieves candidate evidence, an Auditor rigorously verifies its validity against source
documents, and an Adjudicator synthesizes the
set of verified evidence to render a final judgment. Extensive experiments show that LegalGraphRAG achieves the state-of-the-art performance, outperforming existing GraphRAG
baselines in accurate and trustworthy legal analysis. Our code, datasets and implementation
details are available at https://github.com/
XMUDeepLIT/LegalGraphRAG.

1

(a) Heterogeneous Knowledge Base

Mixed Granularity

indexing
Tree Vector DB Graph
Flat Knowledge Construction

Facts/Rules/Principles

(b) The Semantic Similarity Trap

Similarity ≠ Utility

I missed the governing Rules
needed to solve this.

(c) Trust & Verification Issues

Blind Trust in Context

Answer: Referencing the similar case (Fragment A), such acts of utilizing...with the
provisions of Article 382...liable for the crime of Corruption.
Case A: defendant Bai has... (irrelavant)
How can I trust this unexplainable
Article 271: Employees of... (relavant)
verdict? This answer is risky.
Article 382: If a state functionary...(irrelavant)

Figure 1: Challenges of Traditional RAG in DomainSpecific Tasks. (i) Flat Graph Structure: Struggles
to handle heterogeneous documents. (ii) Unverified
Retrieval: Contains excessive irrelevant information.

Introduction

The rapid advancement of Large Language Models
(LLMs), like GPT (Achiam et al., 2023), Gemini (Comanici et al., 2025) and Qwen (Yang et al.,
2025a) series, has driven significant progress in
† Corresponding author.

{zhihong,jssu}@xmu.edu.cn

intelligent decision-making across various realworld tasks (Zhao et al., 2023; Naveed et al., 2025).
However, deploying these models in specialized,
knowledge-intensive fields like legal reasoning remains challenging due to the domain’s demanding standards of rigor and reliability (Lai et al.,
2024; Hou et al., 2025; Siino et al., 2025). Domainspecific tasks necessitate a comprehensive understanding and multi-step reasoning across a vast
knowledge base of specialized concepts, rigorous
rules, and complex dependencies (Wang et al.,
2023; Kim et al., 2025), which requires strict logical reasoning and domain expertise that exceed the
capabilities of general-purpose LLMs. While Supervised Fine-Tuning (SFT) (Ouyang et al., 2022;
Hu et al., 2022) on domain corpora enables models to internalize that expertise, this approach in-

37455

Proceedings of the 64th Annual Meeting of the Association for Computational Linguistics (Volume 1: Long Papers), pages 37455–37484
July 2-7, 2026 ©2026 Association for Computational Linguistics

<!-- page 2 -->
## Page 2

Figure 2: Retrieval performance comparison revealing
that conventional RAG methods struggle with heterogeneous domain documents, suffering from high error
rates and limited effectiveness. detailed experimental
setup is introduced in Section 3.1 and Appendix A.3.

curs substantial computational costs and often risks
critical catastrophic forgetting in many real-world
scenarios (Yue et al., 2024; Luo et al., 2025).
Recently, Retrieval-Augmented Generation
(RAG) (Lewis et al., 2020; Borgeaud et al., 2022;
Li et al., 2025; Zhang et al., 2025b) offers a practical solution to adapt LLMs for specific domains.
RAG systems enable LLMs to generate responses
by leveraging not only their parametric knowledge
but also real-time retrieved domain knowledge,
thereby providing more accurate and reliable answers (Mallen et al., 2023; Zhang et al., 2025b;
Zhou et al., 2025; Liu et al., 2026). However,
standard RAG systems typically retrieve information based on semantic similarity (Karpukhin et al.,
2020; Chen et al., 2024), treating documents as
independent text segments. This hinders complex
multi-hop reasoning over hierarchical legal concepts and multiple documents, limiting effectiveness in legal analysis.
Graph-based Retrieval-Augmented Generation
(GraphRAG) (Edge et al., 2024; Zhang et al.,
2025a; Xiang et al., 2025; Liu et al., 2025; Yang
et al., 2026) advances this paradigm by organizing
domain corpora into structured relational graphs.
This structural awareness captures hierarchical relationships between different concepts, thereby enabling more precise retrieval and supporting the
multi-hop reasoning required for complex queries.
However, directly applying standard GraphRAG to
the legal domain faces critical challenges (as illustrated in Figure 1): ❶ A flat graph structure cannot
capture the multi-granular hierarchies present in
legal corpora, which span factual details, applied
rules, and abstract principles across legal cases,
articles, and interpretations, thereby limiting accu-

rate retrieval. ❷ Lack of verifiable, evidence-based
reasoning. Traditional RAG passes retrieved context directly to an LLM without any verification.
This “retrieve-then-generate” pipeline often results
in opaque, error-prone reasoning, particularly when
the retrieved context is long and contains substantial irrelevant information (Cao et al., 2024).
In this paper, we propose LegalGraphRAG,
a novel framework that synergizes graph-based
retrieval with the multi-agent reasoning system
for reliable legal reasoning. Specifically, LegalGraphRAG consists of two key components: (i)
Hierarchical legal graph (HierarGraph), which organizes legal knowledge into a hierarchical graph
to effectively decouple historical cases, relevant
statutes, and judicial interpretations, and (ii) a
multi-agent system for evidence-based reasoning (Xi et al., 2025; Xiang et al., 2026), where the
legal judgment process is structured as a transparent pipeline that retrieves, verifies, and reasons over
graph-grounded evidence to produce interpretable
decisions. Generally, our contributions are summarized as follows:
• We propose LegalGraphRAG, an evidencebased legal reasoning framework driven by
a multi-agent system operating on a hierarchical knowledge graph, which address legal
heterogeneity and ensure reliable reasoning.
• We design a hierarchical legal knowledge
graph with Ontology, Fact, and Rule layers
to model multi-granular legal knowledge and
support accurate retrieval.
• We establish a multi-agent system for
evidence-based reasoning that performs adjudication through a transparent pipeline of
retrieval, validation, and synthesis, grounding
judgments in verifiable evidence chains.
• Extensive experiments show that LegalGraphRAG consistently outperforms existing
GraphRAG baselines and legal language models in accurate and trustworthy legal analysis.

2

Problem Statement

Complex legal reasoning is formulated as an openended generation task evaluating the decisionmaking capabilities of LLMs within the legal domain. Formally, given a criminal fact description f
and a defendant d, a LLM is tasked with predicting
the applicable charges y. In this paper, we focus on
integrating this reasoning framework with RAG to
assess the model’s ability to leverage external legal

37456

<!-- page 3 -->
## Page 3

knowledge for judicial reasoning. This task can be
organized into the following stages:
Knowledge Organization. Given an offline corpus
of legal documents D, including historical cases,
articles and interpretations we construct a domainspecific legal knowledge graph:
KG = Φ(D),

(1)

where Φ(·) denotes the organization function.
Knowledge Retrieval. For a legal query characterized by criminal facts f and a defendant d, we
retrieve relevant evidence from KG to form a contextual reference:
C = R(f, d, KG),

(2)

where R(·) represents the retrieval operator.
Judgment Generation. Finally, the legal judgment
(e.g., charge) y is inferred by reasoning over the
query and retrieved evidence:
P (y | f, d, C) = G(f, d, C),

(3)

where G(·) denotes the generator LLM.

3

Preliminary Study

Applying standard retrieval paradigms to the specialized, knowledge-intensive legal domain faces
critical challenges due to the inherent structural
complexity and rigorous standards of such fields.
To illustrate these challenges, we conduct two preliminary experiments to empirically investigate the
specific limitations of existing methods regarding
knowledge granularity and generation quality.
3.1 Investigation on Knowledge Granularity
Complex domain knowledge possesses an inherent
hierarchy. In the legal context, this necessitates distinguishing between abstract statutory principles
and concrete case facts. We hypothesize that standard retrieval strategies fail to distinguish between
these semantic granularities because they treat all
text segments in the same way. To verify this, we
compare a Flat Strategy against a naive Hierarchical Strategy that explicitly segregates articles from
case narratives (detailed in Appendix A.3).
As illustrated in Figure 2, the empirical results
confirm our hypothesis. Flat Strategy exhibit a
distinct “granularity bias”, frequently prioritizing
high-frequency factual details due to surface-level
semantic overlaps, often at the expense of essential
abstract principles. Conversely, Hierarchical Strategy aligns better with the domain’s logical structure,

improving retrieval performance by 25.3%. This
observation suggests that structural flatness constitutes a fundamental bottleneck for standard RAG
when handling multi-granular knowledge.
3.2

Investigation on Generation Quality

Reliable domain reasoning demands not only information retrieval but also evidence verification.
Real-world legal environments often contain documents that share similar keywords but differ fundamentally in their domain applicability. To simulate
this realistic challenge, we conduct a test (detailed
in Appendix A.4). Specifically, we inject legally
plausible but factually irrelevant documents into
the retrieval context to evaluate the model’s ability
to focus on relevant evidence.
Charge
Method

ACC↑
(%)

RAG (Correct Context)
RAG + 2 Irrelevant Docs
RAG + 4 Irrelevant Docs
RAG + 6 Irrelevant Docs

42.8
34.9
32.9
29.8

Articles

Term of Penalty

∆

ACC↑
(%)

∆

MAE↓
(months)

∆

–
↓ 7.9
↓ 9.9
↓ 13.0

74.7
57.2
51.1
46.8

–
↓ 17.5
↓ 23.6
↓ 27.9

24.3
27.7
28.4
31.7

–
↑ 3.4
↑ 4.1
↑ 7.4

Table 1: Performance degradation under varying levels
of simulated retrieval noise. ACC (↑) denotes Accuracy
for Charge and Articles prediction. MAE (↓) represents
Mean Absolute Error for Term of Penalty.

As summarized in Table 1, standard RAG models exhibit significant sensitivity to context purity.
The inclusion of irrelevant information precipitates
a sharp performance drop. This observation shows
that without a dedicated verification mechanism
to filter irrelevant content, the model struggles to
distinguish valid evidence from misleading information, which undermines reasoning reliability.
3.3

Discussion and Motivation

The findings from these two studies highlight fundamental limitations in applying standard RAG to
complex domains: ❶ Flat retrieval mechanisms
fail to navigate the hierarchical nature of domain
knowledge (e.g., distinguishing rules from facts),
resulting in biased context. ❷ The lack of an explicit verification step makes the system fragile to
misleading information, which is unacceptable in
rigorous fields like law. These insights motivate
the design of LegalGraphRAG, which incorporates
a Hierarchical Legal Graph to resolve granularity
conflicts and a Evidence-based Legal Reasoning
(Researcher-Auditor-Adjudicator) framework to enforce rigorous verification.

37457

<!-- page 4 -->
## Page 4

Stage2: Evidence-Based Reasoning

Stage1: Exploring Heterogeneous Legal Knowledge
HierarGraph

Researcher
Query
Defendant Zhang signed a labor
contract with the Xiangjiaba Hydropower
Station Yaojiaba Tunnel Project Department of
the original Sichuan Road and ...
Mapping to
legal essence

F5

Case Feature
D: Employee... C: Misappropriation of funds...
V: Company funds... M: Subjective intent...

Com2

F4

Predict
directly

Com1

F1

Fact Graph

F3

Fine-grained
Evidence Check

A2
A1

O1

C2

Article 271

C1

Symbols
: Forward Process
: Edges between nodes
: Community Node
: Case Node
: Case Feature Node
: Offence Node
: Article Node(Gi)
: Article Node(Ge)
: Judicial Interpretation Node

Chef is not State
functionaries

State functionaries who, taking advantage of their office,
misappropriate, steal, swindle, or use other illegal means to take
Judicial Interpretation
possession of public property
are to be convicted of the crime of
..."state functionaries" refers to
embezzlement...
persons performing public service...

C3

Embezzlement, Misappropriation of funds...

C4

Article 382

C4
O2

A2

Query
The defendant Zhang Mou entered into a labor contract
with the ... serving as the head chef of the project department. His
main responsibility was handling the financial reimbursement for the
monthly expenses of all canteens ...

F6

F2

Candidate charges

Auditor
C3

C2

A1

Searched Results

Ontology Graph

Prune Irrelevant Documents

Rule Graph

J4

A2
J1

Final Context

A1

J3

A1

C2

C3

A2

C4

Adjudicator

Final Results

Charge: job-related embezzlement Articles: 271 Imprisonment: 18
Resoning: Zhang served as the head chef of the project department and was ...
[1] corresponds to Article 271 Paragraph 1...
[2] corresponds to Cases1([Charges: job-related embezzlement] [Name: Xu 3Mou])...

J2

Figure 3: The architecture of LegalGraphRAG. The framework consists of two main phases: (1) Hierarchical
Knowledge Construction, which builds a Hierarchical Legal Graph (HierarGraph) comprising an Fact Graph,
Ontology Graph and Rule Graph to organize heterogeneous legal knowledge; and (2) Evidence-based Legal
Reasoning, where a multi-agent system (Researcher, Auditor, and Adjudicator) performs structured retrieval,
validation, and synthesis over the HierarGraph to generate interpretable legal decisions.

4

The Framework of LegalGraphRAG

4.1 Overview
Traditional GraphRAG approaches face limitations
in legal judgment due to the heterogeneous and
multi-granular nature of legal corpora. To address
this challenge, We propose LegalGraphRAG, an
evidence-based legal reasoning framework driven
by a multi-agent system operating on a hierarchical
knowledge graph. The framework operates in two
distinct phases: (i) Hierarchical Knowledge Construction, which organizes legal knowledge into
a layered graph structure to effectively decouple
historical cases, relevant statutes, and judicial interpretations, and (ii) Evidence-based Legal Reasoning, structures the legal judgment process as
a transparent pipeline that retrieves, verifies, and
reasons over graph-grounded evidence to produce
interpretable decisions. The whole framework is
illustrated in Figure 3.
4.2 Hierarchical Knowledge Construction
Legal reasoning involves heterogeneous information sources, including historical cases, abstract
legal articles, and interpretations. Employing a flat
storage structure is not enough to handle the inherent structural differences of these data sources,
leading to disorganized information and inefficient
retrieval. To address this challenge, we construct

a Hierarchical Legal Graph (HierarGraph) H that
organizes legal knowledge into distinct semantic
layers, enabling explicit differentiation among legal concepts and providing a structured basis for
reliable reasoning. The HierarGraph is composed
of three specialized subgraphs:
Fact Graph (Gf ac ), which serves as a structured
collection of verified legal precedents, providing
the essential factual basis for ensuring legally
grounded judgments. Accordingly, Gfac models the
natural structure of legal documents by explicitly
connecting Cases (C), Articles (A), and Offense
(O) nodes. Relationships are established via eca ,
linking a case c to its cited article a, and eco , linking
a case c to its convicted offense o. This structure
provides the factual granularity required for evidence gathering. Formally, it is defined as:
Gf ac = (Vf ac , Ef ac ) =



|Gfac |
ci , ai , oi i=1
.

(4)

Ontology Graph (Gont ), which bridges the semantic gap and mitigates noise by abstracting case
features. Gont distills raw narratives containing
instance-specific details (e.g., dates and locations)
into a purified semantic space that reflects the “legal
essence”. Specifically, we design a domain-specific
legal ontology based on legal theory (Rüthers et al.,
2013), encompassing four key dimensions: Defendant Attributes, Criminal Behaviors, Victim Characteristics and Subjective Mental States. Keywords

37458

<!-- page 5 -->
## Page 5

and entities are extracted and aligned with these
properties to form structured embeddings, serving
as indices for Case Feature Nodes (F).
To reveal hidden connections between different
cases, we employ the k-Nearest Neighbors (k-NN)
algorithm to connect nodes with high semantic similarity. We then apply the Leiden algorithm (Traag
et al., 2019) to group related cases into communities, each treated as a Community Node (K). Each
k contains the summarized information of the cases
inside it, facilitating hierarchical retrieval that navigates from broad contexts to specific details. Formally, this subgraph is defined as:
Gont = (Vont , Eont ) =



|Gont |
ci , kj i=1,j=1
.

(5)

Rule Graph (Grul ), which resolves statutory ambiguities by systematically linking Articles (A)
with its corresponding Judicial Interpretations (J ).
This explicit alignment establishes the contextual
grounding necessary for precise legal reasoning.
Moreover, applying the correct article often depends on specific conditions. A small difference
can lead to a completely different judgment for the
same crime. (e.g. whether the defendant is an adult
or a minor). Simple semantic matching often fails
to distinguish these subtle differences. To address
this, we equip each a with a Diagnostic Checklist
(D). This mechanism breaks down complex legal
rules into specific verification steps. Formally, this
subgraph is defined as:
Grul = (Vrul , Erul ) =

where



|Grul |
ai , ji i=1
.

D(ai ) = {d1 , . . . , d|C| }

(6)
(7)

By integrating these three layers, HierarGraph
H transforms heterogeneous legal corpora into a
structured ecosystem. This architecture directly
addresses the limitations of flat retrieval by offering multi-granular support for following evidencebased legal reasoning. The detailed construction
procedures are provided in Appendix B.1.
4.3 Evidence-based Legal Reasoning
To leverage the multi-granular knowledge encoded
in our HierarGraph, we propose a multi-agent system for evidence-based reasoning, in which specialized agents sequentially traverse the graph to
perform evidence retrieval, validation, and synthesis. Specifically, the workflow consists of three
agents:1) Researcher, 2) Auditor, and 3) Adjudicator. Through structured graph traversal and logical

analysis, the framework resolves the raw case query
by constructing a final, verifiable judgment.
4.3.1 Evidence Retrieval
A reliable evidence-based reasoning process begins
with grounding a raw case description in relevant
legal evidence. To this end, Researcher perform
structured evidence retrieval over the Gont and the
Gfac , transforming unstructured case narratives into
a coherent set of related Cases (C) and Articles (A).
Specifically, the Researcher aligns the case description with the ontological dimensions defined
in Section 4.2. Based on these features, We formulate the evidence retrieval process R(q) as the
union of three operators, where q is the legal query:
R(q) = Rsem (q) ∪ Rcom (q) ∪ Rchg (q)

(8)

First, we employ Semantic Match Retrieval to locate direct evidence via semantic similarity, where
ϕ(·) denotes ontology-aligned embeddings:
Rsem (q) = Top-k sim ϕ(q), ϕ(c)
c∈Gont



(9)

Next, to capture structural context, we conduct
Community Expansion Retrieval. We first identify
the top-ranked communities by topic SK aligned
with the query, and then retrieve the most similar
cases within these communities:
K∗ = argmax sim ϕ(q), ϕ(K)
K∈Gont

Rcom (q) = Top-k sim ϕ(q), ϕ(c)
c∈K∗





(10)

Finally, we implement Charge-Anchored Retrieval to anchor the legal basis by collecting cases
linked to inferred charges. Here, O(q) denotes
the set of predicted charges and N represents the
neighboring cases connected to charge o in Gf ac :
Rchg (q) =

[

o∈O(q)

NGf ac (o)

(11)

The specific retrieval algorithms and parameter
settings are detailed in Appendix B.2.
4.3.2 Evidence Validation
Given the candidate evidence retrieved in the Evidence Retrieval, this stage focuses on validating
whether the case facts genuinely satisfy the conditions required by the law, rather than relying on
surface-level semantic relevance.
Specifically, for each candidate article, we verify
its applicability by evaluating the case facts using
the associated Diagnostic Checklist and Judicial

37459

<!-- page 6 -->
## Page 6

CAIL
Model

Size

Public Safety
ACC / F1

Economic
ACC / F1

CMDL

Social Order
ACC / F1

Person Rights
ACC / F1

Average

Public Safety
ACC / F1

Economic
ACC / F1

Social Order
ACC / F1

Person Rights
ACC / F1

All

∆

25.8
44.0
25.4
23.5

32.4
52.3
32.1
34.2

28.7
44.7
35.7
23.6

35.8
53.1
37.0
40.8

27.2
42.7
27.5
19.1

42.1
51.9
36.2
37.0

32.8
53.0
34.1
41.5

49.6
57.7
53.6
47.0

26.7
35.2
26.6
21.2

↑ 22.8
↑ 19.9
↑ 22.9
↑ 28.2

18.0
35.0

28.0
64.0

22.7
54.7

31.9
62.7

21.9
58.2

32.0
61.9

35.9
62.5

50.3
71.6

28.4
42.8

↑ 21.1
↑ 6.7

49.7
54.5
58.3

53.6
58.8
61.5

39.6
57.1
51.8

52.1
59.4
55.8

30.3
40.9
50.2

49.5
43.4
54.8

48.4
61.5
65.8

63.3
62.1
64.4

30.3
42.8
42.4

↑ 19.1
↑ 6.7
↑ 7.1

45.8
36.8
37.9
53.8
53.5
65.5

57.3
40.0
50.1
62.6
56.5
66.5

44.8
42.5
43.2
53.6
50.6
59.8

55.2
48.8
45.1
60.1
52.7
65.1

46.8
45.3
44.2
52.5
53.5
58.5

58.5
50.7
51.3
62.8
55.0
63.7

49.6
46.2
43.7
52.1
62.4
70.1

57.8
52.4
46.9
66.9
62.8
72.7

33.3
34.4
30.5
43.1
43.1
49.5

↑ 16.1
↑ 13.2
↑ 19.0
↑ 6.3
↑ 6.3
–

Open-Source Models
Qwen-2.5-7B-Instruct
Qwen-3-8B
Internlm3-8b-instruct
Glm-4-9b-chat

7B-Inst
8B-Inst
8B-Inst
9B-Inst

24.0
31.7
29.8
18.4

45.8
49.2
49.1
33.7

23.1
25.8
26.7
19.7

42.5
42.7
42.0
36.1

22.9
26.3
25.2
15.8

36.7
39.8
34.3
32.1

GPT-4o-mini
DeepSeek-V3.1

∼8B
∼200B

19.7
31.0

35.5
51.3

19.6
29.0

33.3
48.4

15.5
29.8

35.2
50.2

DISC-LawLLM-7B
ADAPT
Legal ∆

7B-Inst
7B-Inst
7B-Inst

40.1
38.7
40.8

50.9
43.7
50.6

31.0
32.7
25.1

51.5
43.4
37.4

34.8
27.6
32.1

47.7
41.7
43.7

Naive RAG
G-retriever
LightRAG
RAPTOR
HippoRAG2
LegalGraphRAG (Ours)

8B-Inst
8B-Inst
8B-Inst
8B-Inst
8B-Inst
8B-Inst

31.0
33.8
20.4
34.6
34.5
42.9

45.7
48.0
43.6
50.4
38.2
54.3

24.4
26.0
21.7
31.6
24.0
38.5

38.7
39.8
42.5
43.9
33.5
53.6

28.1
23.8
19.0
32.1
28.8
37.6

38.4
39.3
42.5
45.6
35.0
51.1

27.4
27.6
28.1
26.0

46.0
47.8
47.3
44.5

Advanced Models
29.0
35.2

46.3
54.8

Legal Specific Methods
34.5
35.2
34.1

56.0
50.7
53.6

RAG Based Methods
34.5
32.6
26.9
32.4
31.0
37.2

46.8
50.1
50.6
45.7
36.3
58.3

Table 2: Performance comparison on CAIL and CMDL. We employ Qwen3-8B as the default backbone
model. The best results are highlighted in bold, and the second-best are underlined. We visualize the gains of
LegalGraphRAG over each baseline in the ∆ columns .

Interpretations encoded in the Grul . The verification outcomes are then aggregated to produce a
definitive applicability judgment for each article.
Based on these judgments, Auditor filters the
retrieval subgraph by pruning inapplicable articles
and their associated case and charge nodes. Finally,
it organizes the remaining nodes into a legally consistent and evidence-supported subgraph, which
serves as a validated knowledge basis for subsequent decision-making. Further implementation
details can be found in Appendix B.2.
4.3.3 Evidence Synthesis
In the final stage, the validated evidence produced
in the previous steps is synthesized to derive a
legally grounded judgment. Based on the verified
subgraph, Adjudicator integrates the confirmed articles (Af ), cases (C f ), and offense information
(Of ) to determine the applicable charges and their
statutory basis. This process is formulated as:
J = Adjudicator(q ⊕ Af ⊕ C f ⊕ Of )

(12)

Crucially, the judgment is not produced as a direct verdict. Instead, it is accompanied by explicit
citations to the statutory articles and judicial interpretations used in the reasoning process, ensuring
that every conclusion is directly traceable to verified evidence in the HierarGraph.
Overall, LegalGraphRAG formulates legal judgment as a transparent, evidence-based reasoning
pipeline rather than a black-box generation process.
Through sequential evidence grounding, validation,

and synthesis, the system enforces stepwise verification and ensures that every conclusion is explicitly derived from and supported by verified legal
evidence, resulting in reliable judicial decisions.

5

Experiment

This section presents a comprehensive evaluation
of LegalGraphRAG on two legal judgment benchmarks. Our experiments are designed to answer the
following three questions. Q1 (Generation Accuracy): Does LegalGraphRAG outperform SOTA
GraphRAG methods and leading legal-domain
LLMs in generation quality? Q2 (Case Study):
How does LegalGraphRAG handle specific legal
cases, and does it provide more interpretable outputs compared to baselines? Q3 (Ablation Study):
What is the contribution of each core component to
the final performance of LegalGraphRAG? More
additional experiments are provided in Appendix C
5.1

Experiment Setup

Datasets We evaluate on two widely used legal
benchmarks: CAIL2018 (Xiao et al., 2018) and
CMDL (Huang et al., 2024), covering diverse criminal sub-fields such as Public Safety, Social Order,
Economic Offenses, and Person Rights. The retrieval knowledge base is built from a collection of
authoritative legal sources, including case datasets
and statutory texts. Further dataset details are provided in Appendix D.1 & D.2.
Baselines To ensure a comprehensive evaluation, we categorize our comparative experiments

37460

<!-- page 7 -->
## Page 7

Query
Please render a judgment against the defendant Zhang based on the following facts: “Defendant Zhang signed a
labor contract ... On December 19, 2016, the Yaojiaba Tunnel Project Department transferred 98,160 yuan into Zhang's account
after the canteen expense reimbursement. Zhang withdrew 95,000 yuan ... and took an additional 3,000 yuan the following day.”

RAG Based Methods
Indexing

Tree

Graph
Vector DB

Flat Knowledge Construction
Answer

GraphRAG

Retrieval and Inference
Similarity: 0.94 Content: defendant Bai has...
Similarity: 0.92 Content: From 2009 to 2011...
Similarity: ...
Content: ...
Similarity: 0.79 Content: Article 271 ...
Missing key Articles for reasoning
Due to a lack of key knowledge, I am unable
to perform credible reasoning.

Answer

Multi-Agent Reasoning

Researcher

Auditor

Adjudicator

Execution Process
Searching Cases and Articles in HierarGraph
Article 382: If a state functionary...
Case 1: defendant Bai has...
Article 271: Employees of...
Case 2: From 2009 to 2011...

Legal Syllogism Based Methods
Considering relevant articles
Article 382: If a state functionary...
Article 383: Those who commit...
Article 385: A state functionary...
Article 271: Employees of...
Missing Articles because of
Model bias

Evidence-Based Reasoning

HierarGraph

Charge:Embezzlement Article: 382 Imprisonment: 36 months

Major premise

Answer Charge: job-related embezzlement
Article: 271 Imprisonment: 18 months

Auditor each Articles with Fact
Article 382: If a state functionary...
Article 271: Employees of...

Minor premise
Reasoning with fact

Case 1: defendant Bai has...
Case 2: From 2009 to 2011...

Final Judge Based on the Auditor’s result
Defendant Zhang is found guilty of ... He was an employee of the project
department [2] and used his position to illegally take possession of ...
[1] Criminal Law, Article 271 [2] Criminal Law, Article 92 [3] Judici...

According to Article 382, ​I need to first check
whether the defendant is a state employee, but I
do not know the definition of a state employee?
Obstacles encountered during reasoning
due to a lack of external knowledge.
Answer

Charge:Embezzlement Article: 382 Imprisonment: 36 months

Charge: Job-Related Embezzlement Article: 271 Imprisonment: 18 months

Figure 4: A comparative case study illustrating the reasoning trajectories of different methods. While Naive
RAG fails due to missing legal articles and syllogism-based methods struggle with ambiguities, LegalGraphRAG
derives the correct judgment. By leveraging the HierarGraph and Evidence-based Legal Reasoning, our framework
demonstrates transparency and reliability, providing a verifiable reasoning chain grounded in legal evidence.

Figure 5: Retrieval Performance Comparison. LegalGraphRAG demonstrates superior retrieval effectiveness
and significantly lower error ratios compared to conventional flat graph baselines.

into four distinct groups: (i) Open-Source Models, utilizing Qwen-series (Yang et al., 2025a), InternLM (Fei et al., 2025) and GLM (GLM et al.,
2024) as foundational backbones; (ii) Advanced
Models, represented by GPT-4o-mini (Achiam
et al., 2023) and DeepSeek-V3.1 (Liu et al.,
2024). (iii) Legal-Specific Methods, which include domain-specialized approaches such as DiscLLM (Yue et al., 2024), Legal∆ (Dai et al.,
2025), and ADAPT (Deng et al., 2024b); and (iv)
RAG-Based Methods, encompassing Naive RAG
and advanced graph-augmented strategies like Gretriever (He et al., 2024a), RAPTOR (Sarthi et al.,
2024), LightRAG (Guo et al., 2024), and HippoRAG2 (Gutiérrez et al., 2025). Detailed configurations are provided in Appendix D.4.

Evaluation Metrics We employ Accuracy and
Micro-F1 score to evaluate prediction performance.
Detailed definitions are provided in Appendix D.3.
Implementation Details We utilize GPT-4omini for graph construction and BGE-m3 (Chen
et al., 2024) for embedding generation. Various
LLMs serve as backbone models for the reasoning
phase. We employ Qwen3-8B (Yang et al., 2025a)
as the default backbone model for our main experiments. Full hyperparameter settings and hardware
specifications are detailed in Appendix D.5.
5.2

Generation Accuracy (Q1)

To address Q1, we evaluate LegalGraphRAG
against SOTA RAG methods and specialized legal LLMs on two legal judgment datasets. The
primary comparison results for charge prediction
are reported in Table 2, with extended analyses in
Tables 4, 5, and 6 in Appendix. We summarize the
key observations below.
Obs.1. LegalGraphRAG consistently outperforms baselines in legal datasets. Our method
achieves the best results on most evaluation metrics
across both datasets. Notably, LegalGraphRAG delivers significant improvements ranging from 6.3%
to 19.1% over the strongest baselines. Unlike standard GraphRAG methods that struggle in the legal
domain, our approach effectively structures heterogeneous knowledge, thereby enhancing legal
reasoning capabilities and improving charge pre-

37461

<!-- page 8 -->
## Page 8

Traceable Correct

Untraceable Correct

CAIL

45
40.5
2.4

40

Accuracy (%)

35
30

20

10

15.6

19.2

19.6
38.1

20.1

14.3

5
0

31.9

28.1

25

15

32.6

13.4

12.3

Raptor

HippoRAG2

8.0
1.3
G-retriever

LightRAG

LegalGraphRAG
(Ours)

Settings

ACC

∆

LegalGraphRAG (Full)

40.9

–

w/o HierarGraph

33.7

w/o Researcher
w/o Semantic Match
w/o Community Exp.
w/o Charge-Anchored

36.9
39.1
38.5
39.3

↓ 7.2

w/o Auditor

37.5

↓ 4.0
↓ 1.8
↓ 2.4
↓ 1.6
↓ 3.4

Figure 6: Reliability Analysis. LegalGraphRAG significantly increases the proportion of Traceable Correct
samples, effectively minimizing Untraceable Correct
predictions where the answer is correct but lacks supporting evidence in the retrieved context.

Table 3: Ablation study of LegalGraphRAG components on the CAIL dataset. Results underscore the indispensable role of the HierarGraph for knowledge organization and the synergy between the Researcher and
Auditor agents in ensuring reasoning accuracy.

diction accuracy overall.
Obs.2. LegalGraphRAG substantially surpasses
existing specialized legal LLMs. Our approach
outperforms Legal ∆ and ADAPT by an average of
7.1% and 6.7%, respectively. Moreover, as shown
in Table 4 in Appendix, LegalGraphRAG integrates
flexibly with different backbone models, achieving
a peak performance of 78.7% on CMDL when combined with strong backbones. This demonstrates
strong adaptability and robust reasoning compared
to specialized legal-domain baselines.

chain. LegalGraphRAG significantly increases the
ratio of “Traceable Correct” samples (defined in
Appendix A.5). By enforcing strict verification, our
system ensures that every statute cited in the judgment is explicitly present in the retrieved context,
transforming opaque predictions into transparent,
traceable decisions.

5.3 Case Study (Q2)
To demonstrate the superior interpretability of our
framework, we present a qualitative analysis of
a representative criminal case in Figure 4. More
cases are provided in Appendix E.
Obs.3. LegalGraphRAG retrieves significantly
more relevant and comprehensive evidence. As
illustrated in Figure 5, conventional flat graph structures (e.g., HippoRAG2) struggle to handle heterogeneous legal documents, often failing to capture
essential statutes. This structural limitation leads
to fragmented context. In contrast, our hierarchical
organization effectively structures legal knowledge,
ensuring that the retrieved context is sufficient to
support robust reasoning.
Obs.4. LegalGraphRAG guarantees decision
traceability through rigorous evidence grounding. While baseline models often achieve correct predictions, our reliability analysis (Figure
6) reveals a critical issue of “unsupported correctness”, where the model predicts the right charge
but fails to retrieve the necessary supporting evidence. This implies that the prediction is not supported by relevant evidence or a valid reasoning

5.4

Ablation Study (Q3)

To quantify the impact of each component, we performed a systematic ablation study by removing
specific modules from the full LegalGraphRAG
framework. Results are detailed in Table 3.
Obs.5. Hierarchical structure is the cornerstone
of performance. Removing the hierarchical graph
(w/o HierarGraph) causes the sharpest accuracy
drop of 7.2%. This confirms that separating concrete facts from abstract rules into distinct granular
levels is essential, providing structural precision
that flat indexing lacks.
Obs.6. The multi-agent workflow guarantees
reasoning reliability. Excluding the Researcher
and Auditor degrades accuracy by 4.0% and
3.4%, respectively. This validates their synergistic roles: the Researcher maximizes evidence coverage through diverse retrieval strategies, while
the Auditor enforces rigorous verification, ensuring
only validated evidence supports the judgment.

6

Conclusion

In conclusion, we have presented LegalGraphRAG,
an evidence-based legal reasoning framework that
addresses the critical challenges of legal heterogeneity and reasoning reliability. By integrating a
hierarchical knowledge graph with a collaborative
multi-agent system, our approach transforms the le-

37462

<!-- page 9 -->
## Page 9

gal reasoning process into a transparent pipeline of
retrieval, verification, and synthesis. Extensive experiments on legal judgment benchmarks validate
that LegalGraphRAG establishes a new state-ofthe-art, significantly advancing accurate and trustworthy AI for reliable and complex legal analysis.

Limitation
While LegalGraphRAG demonstrates significant
proficiency in processing textual legal documents
and statutes, its current scope is confined to unimodal textual inputs. Real-world judicial proceedings, however, often rely on a heterogeneity of
evidence types, including crime scene photography, surveillance footage, scanned handwritten documents, and audio recordings of court hearings.
Currently, our framework requires all non-textual
evidence to be transcribed or described textually
before processing, which may result in the loss
of critical visual or auditory nuances essential for
fact verification. For instance, distinguishing between “inten” and “negligence” might sometimes
rely on visual cues in surveillance video that textual descriptions fail to capture fully. Extending
the Hierarchical Legal Knowledge Graph to incorporate multimodal nodes (e.g., embedding visual
evidence into the Fact Graph) represents a promising avenue for future research. Such an extension
would enable the model to perform cross-modal
reasoning, verifying textual testimony against visual evidence, thereby moving closer to a holistic
and robust “Smart Court” system.

Ethics Statement
We confirm that this study fully complies with the
ACL Ethics Policy. Below, we address specific ethical considerations regarding the data and the application of our proposed model, LegalGraphRAG.
Data Privacy and Compliance Our experiments
involve four publicly available datasets (CAIL2018,
CMDL, JuDGE, and LeCaRDv2) and statutory
texts. These resources are established benchmarks
in the legal NLP community. We emphasize that
all court judgments utilized in this work have been
pre-processed and anonymized by the original data
providers. Private details, including the real names
of defendants and victims, have been removed or
masked to ensure no personally identifiable information (PII) is exposed. We strictly use this data
for academic research purposes and adhere to their
respective data usage licenses.

Bias and Fairness We acknowledge that models trained on historical legal judgment data may
inadvertently capture or amplify inherent biases
present in the judicial system, such as those related
to region or gender. While our work focuses on
improving the logical reasoning and retrieval capabilities of legal LLMs through GraphRAG, where
the outputs are interpreted with clear evidence.
Intended Use and Misuse The proposed LegalGraphRAG is designed as an assistive tool to support legal professionals and researchers in retrieving precedents and analyzing case facts. It is not
intended to replace human judges or lawyers, nor
should it be deployed as a fully automated decisionmaking system in real-world judicial scenarios.
The “prison term” and “judgment” predictions generated by the model should be viewed as reference
probabilities rather than enforceable verdicts.

Acknowledgements
The project was supported by National Key
R&D Program of China (No. 2022ZD0160501),
Natural Science Foundation of Fujian Province
of China (No. 2024J011001), and the Public
Technology Service Platform Project of Xiamen
(No.3502Z20231043). We also thank the reviewers
for their insightful comments.

References
Josh Achiam, Steven Adler, Sandhini Agarwal, Lama
Ahmad, Ilge Akkaya, Florencia Leoni Aleman,
Diogo Almeida, Janko Altenschmidt, Sam Altman,
Shyamal Anadkat, and 1 others. 2023. Gpt-4 technical report. arXiv preprint arXiv:2303.08774.
Sebastian Borgeaud, Arthur Mensch, Jordan Hoffmann, Trevor Cai, Eliza Rutherford, Katie Millican, George Bm Van Den Driessche, Jean-Baptiste
Lespiau, Bogdan Damoc, Aidan Clark, and 1 others.
2022. Improving language models by retrieving from
trillions of tokens. In International conference on
machine learning. PMLR.
Zhiwei Cao, Qian Cao, Yu Lu, Ningxin Peng, Luyang
Huang, Shanbo Cheng, and Jinsong Su. 2024. Retaining key information under high compression ratios:
Query-guided compressor for llms. In Proceedings
of the 62nd Annual Meeting of the Association for
Computational Linguistics (Volume 1: Long Papers),
pages 12685–12695.
Zhiwei Cao, Baosong Yang, Huan Lin, Suhang Wu, Xiangpeng Wei, Dayiheng Liu, Jun Xie, Min Zhang,
and Jinsong Su. 2023. Bridging the domain gaps in
context representations for k-nearest neighbor neural

37463

<!-- page 10 -->
## Page 10

machine translation. In Proceedings of the 61st Annual Meeting of the Association for Computational
Linguistics (Volume 1: Long Papers), pages 5841–
5853.
Jianlv Chen, Shitao Xiao, Peitian Zhang, Kun Luo, Defu
Lian, and Zheng Liu. 2024. Bge m3-embedding:
Multi-lingual, multi-functionality, multi-granularity
text embeddings through self-knowledge distillation.
arXiv preprint arXiv:2402.03216.
Pierre Colombo, Telmo Pessoa Pires, Malik Boudiaf,
Dominic Culver, Rui Melo, Caio Corro, Andre FT
Martins, Fabrizio Esposito, Vera Lúcia Raposo, Sofia
Morgado, and 1 others. 2024. Saullm-7b: A pioneering large language model for law. arXiv preprint
arXiv:2403.03883.
Gheorghe Comanici, Eric Bieber, Mike Schaekermann,
Ice Pasupat, Noveen Sachdeva, Inderjit Dhillon, Marcel Blistein, Ori Ram, Dan Zhang, Evan Rosen, and
1 others. 2025. Gemini 2.5: Pushing the frontier with
advanced reasoning, multimodality, long context, and
next generation agentic capabilities. arXiv preprint
arXiv:2507.06261.
Jiaxi Cui, Munan Ning, Zongjian Li, Bohua Chen, Yang
Yan, Hao Li, Bin Ling, Yonghong Tian, and Li Yuan.
2023. Chatlaw: A multi-agent collaborative legal
assistant with knowledge graph enhanced mixtureof-experts large language model. arXiv preprint
arXiv:2306.16092.
Xin Dai, Buqiang Xu, Zhenghao Liu, Yukun Yan,
Huiyuan Xie, Xiaoyuan Yi, Shuo Wang, and Ge Yu.
2025. Legal δ: Enhancing legal reasoning in llms via
reinforcement learning with chain-of-thought guided
information gain. arXiv preprint arXiv:2508.12281.
Hudson de Martim. 2025. Graph rag for legal norms: A
hierarchical and temporal approach. arXiv preprint
arXiv:2505.00039.
Chenlong Deng, Kelong Mao, and Zhicheng Dou.
2024a. Learning interpretable legal case retrieval
via knowledge-guided case reformulation. arXiv
preprint arXiv:2406.19760.
Chenlong Deng, Kelong Mao, Yuyao Zhang, and
Zhicheng Dou. 2024b. Enabling discriminative reasoning in llms for legal judgment prediction. arXiv
preprint arXiv:2407.01964.
Darren Edge, Ha Trinh, Newman Cheng, Joshua
Bradley, Alex Chao, Apurva Mody, Steven Truitt,
Dasha Metropolitansky, Robert Osazuwa Ness, and
Jonathan Larson. 2024. From local to global: A
graph rag approach to query-focused summarization.
arXiv preprint arXiv:2404.16130.
Zhiwei Fei, Xiaoyu Shen, Dawei Zhu, Fengzhe Zhou,
Zhuo Han, Alan Huang, Songyang Zhang, Kai Chen,
Zhixin Yin, Zongwen Shen, and 1 others. 2024. Lawbench: Benchmarking legal knowledge of large language models. In Proceedings of the 2024 conference
on empirical methods in natural language processing.

Zhiwei Fei, Songyang Zhang, Xiaoyu Shen, Dawei
Zhu, Xiao Wang, Jidong Ge, and Vincent Ng. 2025.
Internlm-law: An open-sourced chinese legal large
language model. In Proceedings of the 31st International Conference on Computational Linguistics.
Yan Gao, Zhiwei Cao, Zhongjian Miao, Baosong Yang,
Shiyu Liu, Min Zhang, and Jinsong Su. 2024. Efficient k-nearest-neighbor machine translation with
dynamic retrieval. In Findings of the Association for
Computational Linguistics: ACL 2024, pages 7990–
8001.
Sudipto Ghosh, Devanshu Verma, Balaji Ganesan, Purnima Bindal, Vikas Kumar, and Vasudha Bhatnagar.
2024. Inlegalllama: Indian legal knowledge enhanced large language model. In International Joint
Conference on Artificial Intelligence.
Team GLM, Aohan Zeng, Bin Xu, Bowen Wang, Chenhui Zhang, Da Yin, Dan Zhang, Diego Rojas, Guanyu
Feng, Hanlin Zhao, and 1 others. 2024. Chatglm: A
family of large language models from glm-130b to
glm-4 all tools. arXiv preprint arXiv:2406.12793.
Zirui Guo, Lianghao Xia, Yanhua Yu, Tu Ao, and
Chao Huang. 2024. Lightrag: Simple and fast
retrieval-augmented generation. arXiv preprint
arXiv:2410.05779.
Bernal Jiménez Gutiérrez, Yiheng Shu, Weijian Qi,
Sizhe Zhou, and Yu Su. 2025. From rag to memory:
Non-parametric continual learning for large language
models. arXiv preprint arXiv:2502.14802.
Zhang Han and Dou Zhicheng. 2023. Case retrieval
for legal judgment prediction in legal artificial intelligence. In Proceedings of the 22nd Chinese National
Conference on Computational Linguistics.
Xiaoxin He, Yijun Tian, Yifei Sun, Nitesh Chawla,
Thomas Laurent, Yann LeCun, Xavier Bresson,
and Bryan Hooi. 2024a. G-retriever: Retrievalaugmented generation for textual graph understanding and question answering. Advances in Neural
Information Processing Systems, 37:132876–132907.
Zhitao He, Pengfei Cao, Chenhao Wang, Zhuoran Jin,
Yubo Chen, Jiexin Xu, Huaijun Li, Kang Liu, and
Jun Zhao. 2024b. Agentscourt: Building judicial
decision-making agents with court debate simulation and legal knowledge augmentation. In Findings of the Association for Computational Linguistics: EMNLP 2024.
Mengzhe Hei, Qingbao Liu, Sheng Zhang, Honglin
Shi, Jiashun Duan, and Xin Zhang. 2024. A heterogeneous graph based on legal documents and legal statute hierarchy for chinese legal case retrieval.
IEEE Access, 12:93502–93516.
Justin Ho, Alexandra Colby, and William Fisher. 2025.
Incorporating legal structure in retrieval-augmented
generation: A case study on copyright fair use. arXiv
preprint arXiv:2505.02164.

37464

<!-- page 11 -->
## Page 11

Zhitian Hou, Zihan Ye, Nanli Zeng, Tianyong Hao, and
Kun Zeng. 2025. Large language models meet legal artificial intelligence: A survey. arXiv preprint
arXiv:2509.09969.
Edward J Hu, Yelong Shen, Phillip Wallis, Zeyuan
Allen-Zhu, Yuanzhi Li, Shean Wang, Lu Wang,
Weizhu Chen, and 1 others. 2022. Lora: Low-rank
adaptation of large language models. ICLR, 1(2):3.
Wanhong Huang, Yi Feng, Chuanyi Li, Honghan Wu, Jidong Ge, and Vincent Ng. 2024. Cmdl: A large-scale
chinese multi-defendant legal judgment prediction
dataset. In Findings of the Association for Computational Linguistics ACL 2024.
Cong Jiang and Xiaolei Yang. 2023. Legal syllogism
prompting: Teaching large language models for legal
judgment prediction. In Proceedings of the nineteenth international conference on artificial intelligence and law.
Hui Jiang, Ziyao Lu, Fandong Meng, Chulun Zhou,
Jie Zhou, Degen Huang, and Jinsong Su. 2022. Towards robust k-nearest-neighbor machine translation.
In Proceedings of the 2022 Conference on Empirical Methods in Natural Language Processing, pages
5468–5477.
Vladimir Karpukhin, Barlas Oguz, Sewon Min,
Patrick SH Lewis, Ledell Wu, Sergey Edunov, Danqi
Chen, and Wen-tau Yih. 2020. Dense passage retrieval for open-domain question answering. In
EMNLP (1), pages 6769–6781.
Zixuan Ke, Fangkai Jiao, Yifei Ming, Xuan-Phi Nguyen,
Austin Xu, Do Xuan Long, Minzhi Li, Chengwei Qin,
Peifeng Wang, Silvio Savarese, and 1 others. 2025.
A survey of frontiers in llm reasoning: Inference scaling, learning to reason, and agentic systems. arXiv
preprint arXiv:2504.09037.
Hyunjae Kim, Jiwoong Sohn, Aidan Gilson, Nicholas
Cochran-Caggiano, Serina Applebaum, Heeju Jin,
Seihee Park, Yujin Park, Jiyeong Park, Seoyoung
Choi, and 1 others. 2025. Rethinking retrievalaugmented generation for medicine: A large-scale,
systematic expert evaluation and practical insights.
arXiv preprint arXiv:2511.06738.
Jinqi Lai, Wensheng Gan, Jiayang Wu, Zhenlian Qi, and
Philip S Yu. 2024. Large language models in law: A
survey. AI Open, 5:181–196.
Patrick Lewis, Ethan Perez, Aleksandra Piktus, Fabio
Petroni, Vladimir Karpukhin, Naman Goyal, Heinrich Küttler, Mike Lewis, Wen-tau Yih, Tim Rocktäschel, and 1 others. 2020. Retrieval-augmented generation for knowledge-intensive nlp tasks. Advances
in neural information processing systems, 33:9459–
9474.
Haitao Li, Yifan Chen, Hu YiRan, Qingyao Ai, Junjie Chen, Xiaoyu Yang, Jianhui Yang, Yueyue Wu,
Zeyang Liu, and Yiqun Liu. 2025. Lexrag: Benchmarking retrieval-augmented generation in multi-turn

legal consultation conversation. In Proceedings of
the 48th International ACM SIGIR Conference on
Research and Development in Information Retrieval.
Haitao Li, Yunqiu Shao, Yueyue Wu, Qingyao Ai, Yixiao Ma, and Yiqun Liu. 2024. Lecardv2: A largescale chinese legal case retrieval dataset. In Proceedings of the 47th International ACM SIGIR Conference on Research and Development in Information
Retrieval.
Aixin Liu, Bei Feng, Bing Xue, Bingxuan Wang,
Bochao Wu, Chengda Lu, Chenggang Zhao, Chengqi
Deng, Chenyu Zhang, Chong Ruan, and 1 others.
2024. Deepseek-v3 technical report. arXiv preprint
arXiv:2412.19437.
Qichuan Liu, Chentao Zhang, Yuxuan Hu, Chenfeng
Zheng, Qinggang Zhang, and Zhihong Zhang. 2026.
Facilitating generative retrieval with logical denoising for interpretable conversational search. In Proceedings of the ACM Web Conference 2026, page
2296–2307.
Qichuan Liu, Chentao Zhang, Chenfeng Zheng, Guosheng Hu, Xiaodong Li, and Zhihong Zhang. 2025.
Beyond the answer: Advancing multi-hop QA with
fine-grained graph reasoning and evaluation. In Proceedings of the 63rd Annual Meeting of the Association for Computational Linguistics (Volume 1: Long
Papers), pages 23433–23456.
Antoine Louis, Gijs Van Dijck, and Gerasimos Spanakis.
2023. Finding the law: Enhancing statutory article
retrieval via graph neural networks. arXiv preprint
arXiv:2301.12847.
Antoine Louis, Gijs van Dijck, and Gerasimos Spanakis.
2024. Interpretable long-form legal question answering with retrieval-augmented large language models.
In Proceedings of the AAAI Conference on Artificial
Intelligence, volume 38.
Yun Luo, Zhen Yang, Fandong Meng, Yafu Li, Jie Zhou,
and Yue Zhang. 2025. An empirical study of catastrophic forgetting in large language models during
continual fine-tuning. IEEE Transactions on Audio,
Speech and Language Processing.
Alex Mallen, Akari Asai, Victor Zhong, Rajarshi Das,
Daniel Khashabi, and Hannaneh Hajishirzi. 2023.
When not to trust language models: Investigating
effectiveness of parametric and non-parametric memories. In Proceedings of the 61st Annual Meeting of
the Association for Computational Linguistics (Volume 1: Long Papers).
Humza Naveed, Asad Ullah Khan, Shi Qiu, Muhammad
Saqib, Saeed Anwar, Muhammad Usman, Naveed
Akhtar, Nick Barnes, and Ajmal Mian. 2025. A comprehensive overview of large language models. ACM
Transactions on Intelligent Systems and Technology,
16(5):1–72.
Long Ouyang, Jeffrey Wu, Xu Jiang, Diogo Almeida,
Carroll Wainwright, Pamela Mishkin, Chong Zhang,

37465

<!-- page 12 -->
## Page 12

Sandhini Agarwal, Katarina Slama, Alex Ray, and 1
others. 2022. Training language models to follow instructions with human feedback. Advances in neural
information processing systems, 35:27730–27744.
Xiao Peng and Liang Chen. 2024. Athena: Retrievalaugmented legal judgment prediction with large language models. arXiv preprint arXiv:2410.11195.
Nicholas Pipitone and Ghita Houir Alami. 2024.
Legalbench-rag:
A benchmark for retrievalaugmented generation in the legal domain. arXiv
preprint arXiv:2408.10343.
B. Rüthers, C. Fischer, and A. Birk. 2013. Rechtstheorie mit juristischer Methodenlehre. Grundrisse des
Rechts. C.H. Beck.
Pranab Sahoo, Ayush Kumar Singh, Sriparna Saha,
Vinija Jain, Samrat Mondal, and Aman Chadha.
2024. A systematic survey of prompt engineering in
large language models: Techniques and applications.
arXiv preprint arXiv:2402.07927.
Parth Sarthi, Salman Abdullah, Aditi Tuli, Shubh
Khanna, Anna Goldie, and Christopher D Manning.
2024. Raptor: Recursive abstractive processing for
tree-organized retrieval. In The Twelfth International
Conference on Learning Representations.
Jeffrey A Segal. 1984. Predicting supreme court cases
probabilistically: The search and seizure cases, 19621981. American Political Science Review, 78(4):891–
900.
Dong Shu, Haoran Zhao, Xukun Liu, David Demeter,
Mengnan Du, and Yongfeng Zhang. 2024. Lawllm:
Law large language model for the us legal system. In
Proceedings of the 33rd ACM International Conference on information and knowledge management.
Marco Siino, Mariana Falco, Daniele Croce, and Paolo
Rosso. 2025. Exploring llms applications in law:
A literature review on current legal nlp approaches.
IEEE Access.
Weihang Su, Baoqing Yue, Qingyao Ai, Yiran Hu, Jiaqi
Li, Changyue Wang, Kaiyuan Zhang, Yueyue Wu,
and Yiqun Liu. 2025. Judge: Benchmarking judgment document generation for chinese legal system.
In Proceedings of the 48th International ACM SIGIR Conference on Research and Development in
Information Retrieval.
Octavia-Maria Sulea, Marcos Zampieri, Shervin Malmasi, Mihaela Vela, Liviu P Dinu, and Josef Van Genabith. 2017. Exploring the use of text classification in
the legal domain. arXiv preprint arXiv:1710.09306.
Vincent A Traag, Ludo Waltman, and Nees Jan Van Eck.
2019. From louvain to leiden: guaranteeing wellconnected communities. Scientific reports, 9(1):1–
12.

Zhen Wan, Yating Zhang, Yexiang Wang, Fei Cheng,
and Sadao Kurohashi. 2024. Reformulating domain
adaptation of large language models as adapt-retrieverevise: A case study on chinese legal domain. In
Findings of the Association for Computational Linguistics: ACL 2024.
Cunxiang Wang, Xiaoze Liu, Yuanhao Yue, Xiangru
Tang, Tianhang Zhang, Cheng Jiayang, Yunzhi Yao,
Wenyang Gao, Xuming Hu, Zehan Qi, and 1 others.
2023. Survey on factuality in large language models:
Knowledge, retrieval and domain-specificity. arXiv
preprint arXiv:2310.07521.
Xuran Wang, Xinguang Zhang, Vanessa Hoo, Zhouhang
Shao, and Xuguang Zhang. 2024. Legalreasoner: A
multi-stage framework for legal judgment prediction
via large language models and knowledge integration.
IEEE Access.
Jason Wei, Xuezhi Wang, Dale Schuurmans, Maarten
Bosma, Fei Xia, Ed Chi, Quoc V Le, Denny Zhou,
and 1 others. 2022. Chain-of-thought prompting elicits reasoning in large language models. Advances
in neural information processing systems, 35:24824–
24837.
Hannes Westermann. 2024. Dallma: Semi-structured
legal reasoning and drafting with large language models. In 2nd Workshop on Generative AI and Law.
Nirmalie Wiratunga, Ramitha Abeyratne, Lasal Jayawardena, Kyle Martin, Stewart Massie, Ikechukwu NkisiOrji, Ruvan Weerasinghe, Anne Liret, and Bruno
Fleisch. 2024. Cbr-rag: case-based reasoning for
retrieval augmented generation in llms for legal question answering. In International Conference on CaseBased Reasoning. Springer.
Shiguang Wu, Zhongkun Liu, Zhen Zhang, Zheng Chen,
Wentao Deng, Wenhao Zhang, Jiyuan Yang, Zhitao Yao, Yougang Lyu, Xin Xin, Shen Gao, Pengjie
Ren, Zhaochun Ren, and Zhumin Chen. 2023a.
fuzi.mingcha.
Yiquan Wu, Siying Zhou, Yifei Liu, Weiming Lu, Xiaozhong Liu, Yating Zhang, Changlong Sun, Fei Wu,
and Kun Kuang. 2023b. Precedent-enhanced legal
judgment prediction with llm and domain-model collaboration. arXiv preprint arXiv:2310.09241.
Zhiheng Xi, Wenxiang Chen, Xin Guo, Wei He, Yiwen Ding, Boyang Hong, Ming Zhang, Junzhe Wang,
Senjie Jin, Enyu Zhou, and 1 others. 2025. The
rise and potential of large language model based
agents: A survey. Science China Information Sciences, 68(2):121101.
Zhishang Xiang, Chuanjie Wu, Qinggang Zhang,
Shengyuan Chen, Zijin Hong, Xiao Huang, and Jinsong Su. 2025. When to use graphs in rag: A comprehensive analysis for graph retrieval-augmented
generation. arXiv preprint arXiv:2506.05690.
Zhishang Xiang, Chengyi Yang, Zerui Chen, Zhimin
Wei, Yunbo Tang, Zongpei Teng, Zexi Peng, Zongxia

37466

<!-- page 13 -->
## Page 13

Li, Chengsong Huang, Yicheng He, Chang Yang,
Xinrun Wang, Xiao Huang, Qinggang Zhang, and Jinsong Su. 2026. A systematic survey of self-evolving
agents: From model-centric to environment-driven
co-evolution. TechRxiv, 2026(0227).

Jianqiiu Zhang. 2024. Should we fear large language
models? a structural analysis of the human reasoning system for elucidating llm capabilities and risks
through the lens of heidegger’s philosophy. arXiv
preprint arXiv:2403.03288.

Chaojun Xiao, Haoxi Zhong, Zhipeng Guo, Cunchao
Tu, Zhiyuan Liu, Maosong Sun, Yansong Feng, Xianpei Han, Zhen Hu, Heng Wang, and 1 others. 2018.
Cail2018: A large-scale legal dataset for judgment
prediction. arXiv preprint arXiv:1807.02478.

Qinggang Zhang, Shengyuan Chen, Yuanchen Bei,
Zheng Yuan, Huachi Zhou, Zijin Hong, Hao Chen,
Yilin Xiao, Chuang Zhou, Junnan Dong, and 1 others.
2025a. A survey of graph retrieval-augmented generation for customized large language models. arXiv
preprint arXiv:2501.13958.

Nuo Xu, Pinghui Wang, Long Chen, Li Pan, Xiaoyan
Wang, and Junzhou Zhao. 2020. Distinguish confusing law articles for legal judgment prediction. arXiv
preprint arXiv:2004.02557.
An Yang, Anfeng Li, Baosong Yang, Beichen Zhang,
Binyuan Hui, Bo Zheng, Bowen Yu, Chang
Gao, Chengen Huang, Chenxu Lv, and 1 others.
2025a. Qwen3 technical report. arXiv preprint
arXiv:2505.09388.
Chang Yang, Chuang Zhou, Yilin Xiao, Su Dong,
Luyao Zhuang, Yujing Zhang, Zhu Wang, Zijin Hong,
Zheng Yuan, Zhishang Xiang, and 1 others. 2026.
Graph-based agent memory: Taxonomy, techniques,
and applications. arXiv preprint arXiv:2602.05665.
Rui Yang. 2024. Casegpt: a case reasoning framework
based on language models and retrieval-augmented
generation. Preprint, arXiv:2407.07913.
Xinyu Yang, Chenlong Deng, and Zhicheng Dou. 2025b.
Glare: Agentic reasoning for legal judgment prediction. arXiv preprint arXiv:2508.16383.

Qinggang Zhang, Zhishang Xiang, Yilin Xiao, Le Wang,
Junhui Li, Xinrun Wang, and Jinsong Su. 2025b.
Faithfulrag: Fact-level conflict modeling for contextfaithful retrieval-augmented generation. In Proceedings of the 63rd Annual Meeting of the Association
for Computational Linguistics.
Wayne Xin Zhao, Kun Zhou, Junyi Li, Tianyi Tang,
Xiaolei Wang, Yupeng Hou, Yingqian Min, Beichen
Zhang, Junjie Zhang, Zican Dong, and 1 others. 2023.
A survey of large language models. arXiv preprint
arXiv:2303.18223, 1(2).
Chulun Zhou, Chunkang Zhang, Guoxin Yu, Fandong
Meng, Jie Zhou, Wai Lam, and Mo Yu. 2025. Improving multi-step rag with hypergraph-based memory
for long-context complex relational modeling. arXiv
preprint arXiv:2512.23959.
Zhi Zhou, Jiang-Xin Shi, Peng-Xiao Song, Xiao-Wen
Yang, Yi-Xuan Jin, Lan-Zhe Guo, and Yu-Feng
Li. 2024. Lawgpt: A chinese legal knowledgeenhanced large language model. arXiv preprint
arXiv:2406.04614.

Fangyi Yu, Lee Quartey, and Frank Schilder. 2022. Legal prompting: Teaching a language model to think
like a lawyer. Preprint, arXiv:2212.01326.
Weikang Yuan, Junjie Cao, Zhuoren Jiang, Yangyang
Kang, Jun Lin, Kaisong Song, Tianqianjin Lin, Pengwei Yan, Changlong Sun, and Xiaozhong Liu. 2024.
Can large language models grasp legal theories? enhance legal reasoning with insights from multi-agent
collaboration. In Findings of the Association for
Computational Linguistics: EMNLP 2024, Miami,
Florida, USA. Association for Computational Linguistics.
Shengbin Yue, Wei Chen, Siyuan Wang, Bingxuan Li,
Chenchen Shen, Shujun Liu, Yuxuan Zhou, Yao
Xiao, Song Yun, Xuanjing Huang, and 1 others.
2023. Disc-lawllm: Fine-tuning large language models for intelligent legal services. arXiv preprint
arXiv:2309.11325.
Shengbin Yue, Shujun Liu, Yuxuan Zhou, Chenchen
Shen, Siyuan Wang, Yao Xiao, Bingxuan Li, Yun
Song, Xiaoyu Shen, Wei Chen, and 1 others. 2024.
Lawllm: Intelligent legal system with legal reasoning and verifiable retrieval. In International Conference on Database Systems for Advanced Applications.
Springer.

37467

<!-- page 14 -->
## Page 14

A

Frequently Asked Questions (FAQs)

A.1 What are the advantages of
LegalGraphRAG?
LegalGraphRAG introduces several key advancements over traditional retrieval-augmented generation methods and specialized legal LLMs, addressing critical challenges in the legal domain through
its hierarchical structure and multi-agent workflow.
Superior Retrieval Effectiveness. First, our
framework significantly improves how legal information is retrieved. While traditional flat retrieval
methods often struggle to differentiate between specific case facts and abstract statutory rules, our hierarchical graph organizes this complex information
into distinct levels. This structure ensures that the
system captures both detailed evidence and highlevel principles, providing a much more comprehensive context than standard baselines.
Trustworthy and Transparent Reasoning. Second, LegalGraphRAG addresses the “black box”
issue common in standard LLMs. Instead of generating answers directly, which can lead to hallucinations or correct predictions based on wrong
premises, our system employs a multi-agent workflow. This process strictly verifies the retrieved evidence against the facts of the case. Consequently,
it constructs a logical chain of evidence, ensuring
that the final judgment is grounded in valid legal
logic rather than statistical probability.
Flexibility and Model Agnosticism. Finally, the
framework offers superior flexibility compared to
rigid, specialized legal models. Unlike methods
that require extensive and costly fine-tuning on legal datasets, LegalGraphRAG functions as a modular system. It allows users to easily swap the
underlying backbone model. As demonstrated in
our experiments, this capability enables the integration of powerful advanced models to achieve
state-of-the-art performance without the need for
additional training.
A.2 How to Evaluate Legal Reasoning?
We utilize Legal Judgment Prediction (LJP) as the
primary experimental testbed because it serves as
a rigorous “cognitive touchstone” for evaluating
complex reasoning in specialized domains. While
our introduction highlights broader challenges in
healthcare, finance, and law, LJP uniquely encapsulates the core difficulties of high-stakes reasoning.

Validating Hierarchical Knowledge Alignment
Introduction Challenge (i) highlights the difficulty
of managing heterogeneous knowledge. LJP exemplifies this struggle by requiring the model to
bridge the semantic gap between concrete case
facts and abstract statutory rules. Successfully
mapping these distinct granularities validates the
effectiveness of our hierarchical graph structure in
organizing multi-level domain knowledge.
Evaluating Rigorous Logical Deduction Unlike
general Question Answering tasks that may rely
on surface-level semantic matching, LJP necessitates strict syllogistic reasoning (Major Premise
→ Minor Premise → Conclusion). This structural
dependency provides an ideal setting to stress-test
our Multi-Agent framework, specifically validating
whether the Auditor can effectively filter irrelevant
distractions and enforce the logical consistency.
Benchmarking High-Stakes Reliability In professional domains, plausibility is insufficient; accuracy is paramount. LJP imposes a zero-tolerance
standard for hallucination, as every judgment must
be supported by cited articles. By demonstrating that LegalGraphRAG can produce verifiable,
evidence-based judgments in this demanding context, we establish a strong precedent for its applicability to critical domains like medicine and finance.
A.3

How was the retrieval performance
evaluated and compared across different
strategies?

To ensure consistent assessment throughout our
study (spanning both the preliminary investigation
and main comparative experiments), we established
a standardized evaluation pipeline based on the legal corpora and CAIL (Xiao et al., 2018) dataset
described in Appendix D.2. The evaluation procedure consists of three steps.
Execution on Test Set For every case query in
the test dataset, we executed two representative
RAG strategies. The Flat Strategy follows the traditional baseline approach, indexing all legal documents in a unified flat repository. The Hierarchical
Strategy, built upon Naive RAG, adopts a decoupled approach by separately storing and retrieving
legal articles and historical cases. Based on these
strategies, each model retrieved a set of candidate
evidence from the corpus.
Ground Truth Alignment We utilized the articles provided in the dataset (ground truth articles)

37468

<!-- page 15 -->
## Page 15

as the “Gold Standard,” as all cases in the dataset
are inherently annotated with their relevant statutory articles. Any retrieved node matching these
articles was marked as a True Positive.

By mixing these irrelevant documents into the context, we created a challenging environment that
forces the model to discern legal essence from superficial similarity.

Metric Calculation Based on the alignment results, we quantified performance using the two key
indicators defined in Appendix D.3:

A.5

• Retrieval Effectiveness: This measures the Recall of gold-standard evidence, indicating the
system’s ability to locate legal evidence.
• Error Rate: This assesses the proportion of
irrelevant or misleading nodes within the retrieved context reflecting the system’s ability
to filter distractions.
This allows us to objectively compare how different structural approaches (flat vs. hierarchical)
impact the precision of legal reasoning.
A.4 How were the “context with irrelevant
information” constructed for the
Generation Quality investigation?
To rigorously test the model’s verification capabilities, we constructed evaluation contexts containing
High-Similarity Irrelevant Information. Instead of
including randomly selected texts, we curated sets
of documents that are semantically similar to the
correct evidence but legally inapplicable. This design mirrors real-world scenarios where documents
share surface-level keywords but differ fundamentally in domain applicability. The construction process involved two steps:
Ground Truth Context: First, we established
the baseline context using the ground truth provided in the CAIL (Xiao et al., 2018) dataset. For
each case, this set consists exclusively of the correct applicable articles required for the judgment.
Injection of Irrelevant Distractors: To simulate
the presence of legally plausible but factually irrelevant documents, we utilized the entire Criminal
Law code as a retrieval corpus. For each correct
article in the Ground Truth Context, we performed
a vector-based similarity search over this corpus to
identify the top-k most similar articles that were
not part of the ground truth.
These retrieved articles serve as High-Similarity
Distractors: they share significant lexical and semantic overlap with the correct laws (e.g., sharing
keywords like “theft” or “fraud”) but differ in specific constitutive elements or sentencing standards.

Reliability Analysis Definitions

We analyzed the CAIL test results to categorize
correct predictions based on evidence support. A
prediction is classified as Traceable Correct if the
model correctly predicts the charge and successfully retrieves the ground-truth articles. Conversely,
it is Untraceable Correct if the correct charge is
predicted despite failing to retrieve the necessary
articles.

B

Method Details

In this section, we provide the comprehensive technical specifications and implementation details of
the proposed LegalGraphRAG framework. As
outlined in the main text, our approach operates
in two distinct phases: (i) Hierarchical Knowledge Construction (Figure 7), which organizes
legal knowledge into a layered graph structure to
effectively decouple historical cases, relevant articles, and judicial interpretations; and (ii) Evidencebased Legal Reasoning (Figure 8), which employs
a collaborative agent workflow to retrieve relevant
evidence and generate verifiable judgments.
B.1

Hierarchical Knowledge Construction

We construct a Hierarchical Legal Graph G composed of three specialized subgraphs, as illustrated
in Figure 3. This multi-layered structure explicitly
differentiates between specific precedents, abstract
case relationships, and rigorous statutory rules, as
illustrated in Figure 7.
Fact Graph (Gf ac ) serves as the repository for
ground-truth precedents. It encodes the natural
structure of legal documents by explicitly linking
Cases (C), Articles (A), and Offenses (O). Edges
are established to represent citation relationships
(eca : C → A) and conviction outcomes (eco : C →
O). Formally, it is defined as:


|Gf ac |
Gf ac = (Vf ac , Ef ac ) = ci , ai , oi i=1
.
(13)
Ontology Graph (Gont ) abstracts case features to
model inter-case relationships. To map unstructured narratives into a structured semantic space,
we define a domain-specific ontology along four
dimensions: Defendant Attributes, Criminal Behaviors, Victim Characteristics, and Subjective Mental

37469

<!-- page 16 -->
## Page 16

Figure 7: Overview of the Hierarchical Knowledge Construction phase in LegalGraphRAG.

States. Keywords are extracted and aligned with
these dimensions to form Case Feature Nodes (F).
Structurally, we utilize the k-Nearest Neighbors
(k-NN) algorithm (Jiang et al., 2022; Cao et al.,
2023; Gao et al., 2024) to establish semantic edges
between cases. Based on this topology, we apply the Leiden algorithm (Traag et al., 2019) to
cluster related cases into Community Nodes (K),
facilitating coarse-to-fine retrieval. The subgraph
is formally defined as:


|Gont |
Gont = (Vont , Eont ) = ci , kj i=1,j=1
. (14)

Rule Graph (Grul ) incorporates fine-grained legal
knowledge to resolve statutory ambiguities. This
graph consists of Articles (A) and Judicial Interpretations (J ), linked by explicit cross-references.
To further enhance precision, each article node ai
is equipped with a Diagnostic Checklist D(ai ).
Generated by parsing statutory texts, this checklist decomposes complex legal provisions into
atomic boolean queries. For instance, regarding
Article 266 (Fraud), the checklist validates the logical chain of the crime: “Did the defendant fabricate
facts or conceal the truth?”, “Did the victim fall
into a mistake due to this act?”, and “Did the victim
dispose of property based on this mistake?”. This
mechanism forces the model to verify each constitutive element step-by-step, rather than relying on
vague semantic overlaps. Formally, this subgraph
and its associated checklists are defined as:


|Grul |
Grul = (Vrul , Erul ) = ai , ji i=1
, (15)

where
D(ai ) = {d1 , . . . , d|C| }.

(16)

By integrating these three layers, HierarGraph
G transforms heterogeneous legal corpora into a
structured ecosystem. This architecture directly
addresses the limitations of flat retrieval by offering
multi-granular support for our multi-agent system.
B.2

Evidence-based Legal Reasoning

We propose a multi-agent framework to emulate
the rigorous workflow of legal professionals, as illustrated in Figure 8. This system operates sequentially through three specialized agents (Researcher,
Auditor, and Adjudicator) to transform a case
query into a verifiable judgment.
Researcher Agent: This agent is responsible for
grounding the unstructured case query in relevant
legal knowledge. First, it aligns the raw case description with the ontology structure in Gont , extracting standardized evidentiary features (e.g., defendant characteristics and criminal behaviors).
Based on these features, we formulate the evidence retrieval process R(q) as the union of three
parallel strategies, where q is the legal query:
R(q) = Rsem (q) ∪ Rcom (q) ∪ Rchg (q)

(17)

(i) Semantic Match Retrieval: We first locate direct evidentiary analogues via fine-grained semantic similarity. Let ϕ(·) denote the ontology-aligned

37470

<!-- page 17 -->
## Page 17

Figure 8: The workflow of the Evidence-based Legal Reasoning phase.

embeddings, this process is defined as:

Rsem (q) = Top-k sim ϕ(q), ϕ(c)

(18)

c∈Gont

(ii) Community Expansion Retrieval: To capture broader structural context, we employ a
community-guided strategy. We identify the single
most relevant thematic community K∗ aligned with
the query, and then retrieve the top-k similar cases
restricted within this community:

K∗ = argmax sim ϕ(q), ϕ(K)
K∈Gont
(19)

Rcom (q) = Top-k sim ϕ(q), ϕ(c)
c∈K∗

(iii) Charge-Anchored Retrieval: Finally, we anchor the legal basis by retrieving cases linked to
inferred charges. Here, O(q) denotes the set of predicted charges and NGf ac (o) represents the neighboring cases connected to charge o in the Fact
Graph:
[
Rchg (q) =
NGf ac (o)
(20)
o∈O(q)

These three retrieval strategies organize the candidate evidence set Scand .

Auditor Agent: Operating on the candidate evidence set Scand , the Auditor validates the applicability of each retrieved article va through a rigorous verify-and-prune mechanism. This process
proceeds in three specific steps:

(i) Diagnostic Retrieval: For each article va , the
agent retrieves its specific Diagnostic Checklist
D(va ) = {d1 , . . . , d|C| } and relevant Judicial Interpretations J from the Rule Graph Grul .
(ii) Item-wise Verification: The agent executes a
verification loop for each diagnostic item dk ∈
D. It evaluates whether the raw case facts
q satisfy the specific legal condition dk , supporting the judgment with the interpretive context J . This produces a set of boolean verification results Vresults = {rk }, where rk ←
CheckCondition(q, dk , va , J ).
(iii) Decision and Pruning: Finally, the Auditor synthesizes the verification results Vresults to
determine the overall applicability of the article.
If the article fails to meet the necessary criteria
(IsApplicable is False), the Auditor executes a
pruning operation:
Sverif ied ← Prune(Sverif ied , va )

(21)

This step removes the inapplicable article node
va along with its dependent case precedents and
charge nodes, ensuring that the final subgraph
Sverif ied contains only logically valid and applicable evidence.
Adjudicator Agent: The Adjudicator synthesizes
the verified subgraph Sverif ied to render the final
judgment. Specifically, it organizes the valid nodes
extracted from Sverif ied into sets of confirmed articles (VAf ), case precedents (VCf ), and charge infor-

37471

<!-- page 18 -->
## Page 18

Algorithm 1 Evidence-based Legal Reasoning
Require: Raw case query q; Ontology Graph Gont ; Fact Graph Gf ac ; Rule Graph Grul .
Ensure: Final Judgment J with citations.
Stage 1: Researcher Agent (Multi-Strategy Retrieval)
1: ϕ(q) ← OntologyAlign(q, Gont )
▷ Align query to ontology features
Parallel Evidence Retrieval Strategies:
2: Scand ← Rsem ∪ Rcom ∪ Rchg
▷ Union of candidate evidence
Stage 2: Auditor Agent (Verification & Pruning)
3: Sverif ied ← Scand
4: for each article node va ∈ Scand do
5:
D ← RetrieveChecklist(va , Grul )
▷ Get checklist D(va ) = {d1 , . . . , d|C| }
6:
J ← RetrieveInterpretations(va , Grul )
▷ Get Judicial Interpretations
7:
Vresults ← ∅
8:
for each diagnostic item dk ∈ D do
▷ Item-wise verification loop
9:
rk ← CheckCondition(q, dk , va , J )
▷ Verify if fact q satisfies condition dk
10:
Vresults ← Vresults ∪ {rk }
11:
end for
12:
IsApplicable ← Decide(Vresults )
▷ Final determination for node va
13:
if not IsApplicable then
14:
Sverif ied ← Prune(Sverif ied , va )
▷ Remove article and linked nodes
15:
end if
16: end for
f
f
f
f
17: Gsub ← {VA , VC , VO } ← Organize(Sverif ied )
▷ Structure the verified subgraph
Stage 3: Adjudicator Agent (Synthesis)
f
f
f
▷ Synthesize judgment with citations
18: Y ← Adjudicator(q ⊕ VA ⊕ VC ⊕ VO )
19: return Y
mation (VOf ). By integrating these evidence components with the original query q, it generates a
response with explicit citations. This process is
formulated as:
Y = Adjudicator(q ⊕ VAf ⊕ VCf ⊕ VOf )

(22)

The output Y ensures that every conclusion is directly traceable to specific nodes in the knowledge
graph, enforcing transparency and evidence-based
reasoning.

C

Additional Experiments

C.1 Extensions to the Main Experiment (Q4)
In this section, we conduct a series of extended
experiments to verify the universality of our framework across different model architectures and its robustness in specific, high-difficulty legal sub-tasks.
Obs.7. Universality across Advanced Backbones.
To verify the universality of our framework, we extended the evaluation to advanced large language
models, specifically DeepSeek-V3.1 and GPT-4omini. As shown in Table 4, LegalGraphRAG
consistently outperforms all baselines across both

CAIL and CMDL datasets, regardless of the backbone model employed. Notably, even with the
lighter GPT-4o-mini on the CMDL dataset, our
method achieves a remarkable performance gain
(e.g., significantly exceeding the strong baseline
RAPTOR in Accuracy), while maintaining its lead
with the more powerful DeepSeek-V3.1. This
demonstrates that LegalGraphRAG’s structured
reasoning capabilities effectively complement the
generation power of various state-of-the-art LLMs,
enhancing their precision in complex legal application scenarios independent of the underlying model
architecture.
Obs.8. Exactness in Law Article Prediction. Table 5 illustrates the model’s capability in Law Article Prediction, a task demanding precise statutory
grounding rather than generative flexibility. LegalGraphRAG achieves a superior overall accuracy
of 47.9%, establishing a substantial lead over both
the strongest RAG baseline, HippoRAG2 (39.8%),
and the domain-specific state-of-the-art, ADAPT
(41.3%). Remarkably, our 8B-parameter framework even surpasses the massive DeepSeek-V3.1
(44.9%), highlighting that our structured, evidence-

37472

<!-- page 19 -->
## Page 19

CAIL
Model

Size

Public Safety

Economic

Social Order

Person Rights

ACC

ACC

F1

ACC

F1

ACC

F1

33.6
32.8
36.9
44.2
46.1
52.9

18.0
20.5
21.7
25.9
21.7
37.3

28.8
31.0
38.7
39.9
43.6
51.2

22.1
24.1
23.4
28.3
37.2
42.1

49.9
49.8
50.2
53.0
46.8
57.8

33.4
36.2
33.5
39.2
34.3
41.9

47.3
47.2
46.3
50.7
47.0
56.8

40.7
39.5
39.7
45.5
38.6
46.2

F1

All

∆

39.2
31.6
42.8
43.1
54.2
62.4

22.2
21.4
23.1
30.5
31.9
40.9

↑ 18.7
↑ 19.5
↑ 17.8
↑ 10.4
↑ 9.0
–

53.4
48.3
53.1
52.3
46.4
65.1

37.8
37.2
45.4
44.4
41.2
49.9

↑ 12.1
↑ 12.7
↑ 4.5
↑ 5.5
↑ 8.7
–

All

∆

GPT-4o-mini
Naive RAG
G-Retriever
LightRAG
RAPTOR (Sarthi et al., 2024)
HippoRAG2 (Gutiérrez et al., 2025)
LegalGraphRAG (Ours)
Naive RAG
G-Retriever
LightRAG
RAPTOR (Sarthi et al., 2024)
HippoRAG2 (Gutiérrez et al., 2025)
LegalGraphRAG (Ours)

∼8B
∼8B
∼8B
∼8B
∼8B
∼8B

27.5
17.5
25.4
33.1
33.1
39.6

∼200B
∼200B
∼200B
∼200B
∼200B
∼200B

38.0
36.5
36.6
42.2
41.5
44.4

37.6
24.8
37.4
49.0
50.1
54.8

18.8
20.3
21.3
29.3
28.1
36.3

DeepSeek-V3.1
54.0
54.6
48.5
56.3
49.1
58.8

32.3
35.1
26.3
37.8
33.1
41.9

CMDL
Public Safety

Economic

Social Order

Person Rights

ACC

ACC

F1

ACC

F1

ACC

F1

44.0
38.8
48.9
58.0
60.8
67.9

30.9
30.4
46.9
57.3
45.3
58.0

44.2
40.0
55.1
60.9
64.6
66.2

33.3
41.1
34.6
46.0
59.4
67.2

43.0
51.6
50.8
59.5
75.0
75.4

32.9
28.3
34.2
48.7
46.0
60.0

↑ 17.1
↑ 21.7
↑ 15.8
↑ 11.3
↑ 14.0
–

71.6
69.6
67.6
73.0
65.3
79.3

69.8
56.1
47.6
66.4
75.9
72.9

70.7
67.4
53.2
75.4
78.6
80.4

68.8
69.7
52.3
60.3
76.9
79.7

80.5
78.9
64.2
71.1
78.2
85.5

62.9
55.2
52.4
56.4
74.0
78.7

↑ 12.8
↑ 23.5
↑ 26.3
↑ 12.3
↑ 4.7
–

Model

Size

Naive RAG
G-Retriever
LightRAG
RAPTOR (Sarthi et al., 2024)
HippoRAG2 (Gutiérrez et al., 2025)
LegalGraphRAG (Ours)

∼8B
∼8B
∼8B
∼8B
∼8B
∼8B

38.7
24.6
36.2
42.0
45.0
46.5

∼200B
∼200B
∼200B
∼200B
∼200B
∼200B

52.0
46.2
47.7
53.4
62.1
66.7

F1

GPT-4o-mini

Naive RAG
G-Retriever
LightRAG
RAPTOR (Sarthi et al., 2024)
HippoRAG2 (Gutiérrez et al., 2025)
LegalGraphRAG (Ours)

50.8
38.4
43.1
49.1
52.5
57.8

35.6
29.7
37.5
48.2
42.9
63.7

DeepSeek-V3.1
65.3
64.9
58.7
64.7
63.5
69.9

66.1
58.6
46.5
68.2
62.4
76.0

Table 4: Performance comparison on advanced Models. We compared LegalGraphRAG and other baselines
utilizing advanced LLMs as backbones.

based retrieval mechanism is more effective at pinpointing legal provisions than simply scaling model
parameters or employing semantic retrieval.
Obs.9. Precision in Term of Penalty Prediction. Table 6 presents the results on the challenging
term of penalty prediction task, which requires finegrained quantitative reasoning rather than simple
classification. LegalGraphRAG demonstrates a significant advantage in minimizing prediction error,
consistently achieving the lowest Mean Absolute
Error (MAE) across most subdomains compared
to other RAG-based methods. For instance, in
the Public Safety category, our model achieves an
MAE of 20.9, outperforming RAPTOR (21.7) and
HippoRAG2 (23.0). This indicates that while exact term matching remains difficult for all models,

LegalGraphRAG’s evidence-based retrieval strategy effectively locates relevant sentencing guidelines and comparable precedents, thereby constraining the generation to a more precise and legally
grounded time range.
C.2

Hyper-parameter Sensitivity (Q5)

To evaluate system stability, we investigated the
sensitivity of the Researcher Agent to the retrieval
parameter k, which governs the number of semantic concepts retrieved from the ontology graph Gont .
We varied k over the set {3, 4, 5, 6}. The upper
bound is restricted to 6, as empirical evidence suggests that exceeding this threshold introduces excessive context noise, which overwhelms the model’s
effective window and degrades reasoning.

37473

<!-- page 20 -->
## Page 20

CAIL
Model

Size

Public Safety

Economic

Social Order

Person Rights

ACC

ACC

F1

ACC

F1

ACC

F1

48.2
51.2
52.8
51.0

26.6
36.6
30.8
34.7

53.5
62.2
59.0
59.4

36.0
46.2
33.6
35.1

42.4
61.3

24.6
44.5

51.8
68.8

41.5
39.6
34.6
37.5
38.9
41.7
44.6

F1

All

∆

56.2
66.7
57.6
58.5

30.1
35.9
29.9
30.8

↑ 17.8
↑ 12.0
↑ 18.0
↑ 17.1

34.7
51.9

55.0
67.3

30.9
44.9

↑ 17.0
↑ 3.0

61.2
54.9
59.4

39.3
41.0
44.5

57.8
50.5
60.6

38.2
41.3
37.9

↑ 9.7
↑ 6.6
↑ 10.0

54.1
64.1
67.0
69.4

36.6
41.0
42.6
54.5

51.1
61.7
63.8
70.6

34.8
37.2
39.8
47.9

↑ 13.1
↑ 10.7
↑ 8.1
–

Open-Source Models
Qwen-2.5-7B-Instruct
Qwen-3-8B
Internlm3-8b-instruct
Glm-4-9b-chat

7B-Inst
8B-Inst
8B-Inst
9B-Inst

28.7
23.9
27.6
23.9

53.8
58.5
59.9
60.1

24.1
27.6
26.4
25.6

Advanced Models
GPT-4o-mini (Achiam et al., 2023)
DeepSeek-V3.1 (Liu et al., 2024)
DISC-LawLLM-7B (Yue et al., 2024)
ADAPT (Deng et al., 2024b)
Legal ∆ (Dai et al., 2025)

∼8B
∼200B

24.7
42.3

7B-Inst
7B-Inst
7B-Inst

36.5
40.1
33.0

57.2
63.2

25.7
37.1

Legal Specific Methods
55.9
50.8
54.9

29.9
31.6
27.8

48.8
42.4
51.0

RAG Based Methods
Naive RAG
RAPTOR (Sarthi et al., 2024)
HippoRAG2 (Gutiérrez et al., 2025)
LegalGraphRAG (Ours)

8B-Inst
8B-Inst
8B-Inst
8B-Inst

30.4
36.4
35.2
43.0

45.7
59.2
60.3
64.9

29.2
33.4
33.1
37.8

48.6
53.9
53.7
61.0

Table 5: Extended experiments on Article Prediction. We evaluated the performance of our model and baselines
on the specific sub-task of law article prediction. We visualize the gains of LegalGraphRAG to the each baseline in
the ∆ columns .
CAIL
Model

Size

Public Safety

Economic

Social Order

Person Rights

ACC

ACC

ACC

MAE

ACC

MAE

33.3
31.6
37.2
32.9

6.0
17.9
6.0
1.5

30.3
29.7
32.5
35.1

9.7
11.4
7.2
6.8

34.2
31.5

8.3
10.4

31.7
25.9

3.0
3.0
9.0
18.1
15.8
17.9
19.4

MAE

MAE

All

∆

29.4
26.4
37.3
38.6

29.5
27.5
33.7
33.1

↑ 8.4
↑ 7.4
↑ 13.6
↑ 13.0

8.0
8.4

34.6
29.1

33.6
29.1

↑ 13.5
↑ 8.6

37.9
24.3
27.5

8.4
9.7
8.9

34.5
22.3
27.1

31.6
20.4
26.3

↑ 11.5
↑ 0.3
↑ 6.2

21.7
26.1
23.8
23.6

12.6
16.2
13.5
17.1

24.3
21.8
23.4
22.7

26.5
24.3
23.8
20.1

↑ 4.4
↑ 4.2
↑ 3.7
–

Open-Source Models
Qwen-2.5-7B-Instruct
Qwen-3-8B
Internlm3-8b-instruct
Glm-4-9b-chat

7B-Inst
8B-Inst
8B-Inst
9B-Inst

13.0
8.3
7.1
3.6

23.7
32.6
35.2
36.0

8.1
11.3
5.9
3.2

Advanced Models
GPT-4o-mini (Achiam et al., 2023)
DeepSeek-V3.1 (Liu et al., 2024)

∼8B
∼200B

6.9
7.1

DISC-LawLLM-7B (Yue et al., 2024)
ADAPT (Deng et al., 2024b)
Legal ∆ (Dai et al., 2025)

7B-Inst
7B-Inst
7B-Inst

15.5
8.3
11.9

Naive RAG
RAPTOR (Sarthi et al., 2024)
HippoRAG2 (Gutiérrez et al., 2025)
LegalGraphRAG (Ours)

8B-Inst
8B-Inst
8B-Inst
8B-Inst

10.5
12.0
13.1
14.0

38.2
31.2

7.3
8.1

Legal Specific Methods
24.5
21.8
25.0

5.0
10.9
9.0

33.2
21.9
29.0

RAG Based Methods
29.8
21.7
23.0
20.9

11.4
11.7
12.7
13.7

30.8
28.3
25.8
22.1

Table 6: Extended experiments on Term of Penalty Prediction. We assessed the accuracy and error rates of
imprisonment term predictions compared to baselines. We visualize the gains of LegalGraphRAG to the each
baseline in the ∆ columns .

37474

<!-- page 21 -->
## Page 21

Method

Indexing Time (s)

RAPTOR
HippoRAG2
LegalGraphRAG (Ours)

13696.90
4581.60
3687.49

Token Consumption (< 106 )

Avg Cost

Prompt

Completion

Time

Token

5.64
10.58
3.97

0.72
2.79
0.78

5.86
11.2
46.1

3589
5199
10664

Table 7: Comparison of Computational Efficiency: Offline Indexing vs. Online Inference. We report the total time
and token usage for graph construction (Indexing) and the average cost per query (Online).

Figure 9: Impact of the retrieval parameter k on charge
prediction performance (CAIL dataset). The backbone
model is Qwen3-8B.

Obs.10. Robustness to Retrieval Hyperparameter Variations. As illustrated in Figure 9, LegalGraphRAG exhibits strong robustness to variations
in k. Although performance peaks at k = 5 (achieving 40.9 Accuracy and 52.8 F1), the variance across
the tested range is marginal. This indicates that the
Researcher Agent reliably captures essential semantic information without being hypersensitive
to exact thresholding, provided k remains within a
reasonable bound.
C.3 Latency and Token Cost (Q6)
In this section, we shift our focus to the practical
efficiency and computational overhead of the compared frameworks. Beyond accuracy, the latency
and token consumption are crucial factors for realworld deployment. We provide a detailed breakdown and comparison of the computational costs
for RAPTOR, HippoRAG2, and LegalGraphRAG
across two primary phases: (i) the offline graph
construction stage, reporting both the time and token cost required to build the knowledge base; and
(ii) the online query-answering stage, reporting the
time and token cost incurred during the retrieval
and reasoning process for a given query.
Obs.11. Trade-off between Efficiency and Interpretability. Table 7 presents the computational
efficiency. LegalGraphRAG demonstrates superior

offline efficiency with the lowest indexing time
(3687.49s) and token consumption. However, during the online phase, it incurs higher latency (46.1s)
and token usage. This overhead is a necessary
trade-off for evidence-based reasoning. Unlike
baseline GraphRAG approaches that often operate as opaque "black boxes", our method explicitly
constructs credible reasoning chains to support its
judgments. While generating such transparent evidence consumes more resources, it is indispensable
for ensuring the trustworthiness and interpretability
required in legal domains.

D

Implementation Details

D.1

Benchmark Dataset

We evaluate LegalGraphRAG on two benchmark
datasets, including CAIL2018(Xiao et al., 2018)
and CMDL(Huang et al., 2024).
CAIL2018(Xiao et al., 2018): A large-scale Chinese legal dataset designed for the task of Legal
Judgment Prediction (LJP), where models predict
court outcomes based on factual case descriptions.
It comprises over 2.6 million criminal cases published by the Supreme People’s Court of China,
making it the largest publicly available dataset of
its kind. Each case includes a detailed fact description along with structured judgment annotations,
namely applicable law articles (183 categories),
charges (202 categories), and prison terms. The
dataset was created to address the lack of highquality, large-scale resources in legal AI and to
provide a realistic benchmark that reflects the complexity and imbalance inherent in real judicial data,
where frequent charges dominate the case distribution. CAIL2018 has since become a foundational
resource for evaluating and advancing automated
legal judgment prediction systems.
CMDL(Huang et al., 2024): A large-scale, realworld Chinese Multi-Defendant Legal Judgment
Prediction dataset designed to address the underexplored challenge of predicting judicial outcomes
in cases involving multiple defendants. It com-

37475

<!-- page 22 -->
## Page 22

Dataset

CAIL

CMDL

Dataset

Case

# Case Num
# Charges
# Average criminal per case
# Average defendant per case
# Average length per case

568
168
1.25
1.72
654.79

572
239
2.40
1.14
517.13

# Num
# Charges*
# Average defendant per case
# Average length per case

14049
818
3.39
399.73

Table 9: Basic statistics of the cases in corpus. *The
large number of “Charges” is due to inconsistencies in
the descriptions of crimes across different datasets.

Table 8: Basic statistics of the test datasets.

prises 393,945 criminal cases with approximately
1.2 million defendants, covering 321 distinct
charges and 275 legal articles. Notably, CMDL introduces case-level evaluation metrics that account
for case complexity and varying numbers of defendants, offering a more holistic assessment of model
performance in multi-defendant scenarios. For experimental feasibility, the subset CMDL-small is
often utilized, as it preserves the data distribution
while significantly reducing computational costs,
making it suitable for preliminary benchmarking
and model validation in resource-constrained research settings.
Dataset Construction Due to considerations regarding the generation speed and token cost of the
GraphRAG method, we constructed focused subsets from both the CAIL2018 and CMDL datasets
using a uniform procedure aimed at controlling
input length, balancing charge distribution, and
elevating task complexity. The construction first filtered cases to retain only those with factual descriptions under 1,024 characters. To ensure broader
coverage of under-represented charges and increase
predictive difficulty, the sampling prioritized defendants whose charges included low-frequency offenses and deliberately retained a higher proportion
of multi-charge cases. Consequently, the resulting
subsets feature a more balanced charge distribution
with elevated presence of rare charges and greater
average case complexity compared to the original
datasets. While this design provides a more challenging testbed for evaluating model performance
on complex and low-frequency legal scenarios, it
may also lead to lower reported performance for
some methods relative to their results on the original, more naturalistic data distribution. Table 8
presents detailed statistics of the subsets.
D.2 Corpus
In this section, we provide detailed descriptions of
corpus used in our experiments. To ensure comprehensive coverage of criminal statutes and charges,
we construct this knowledge base by aggregating

Dataset

Article

Judicial interpretations

# Num
# Average length

452
128.54

656
243.95

Table 10: Basic statistics of the legal knowledges in
corpus.

a subset of cases from multiple authoritative legal
datasets: JuDGE(Su et al., 2025), CAIL2018(Xiao
et al., 2018), CMDL(Huang et al., 2024), and
LeCaRDv2(Li et al., 2024). The construction follows a procedure similar to that used for the experimental subsets: we first filter cases by fact description length (under 1,024 characters) and apply
sampling designed to balance the representation of
different charges, thereby creating a broad and diverse collection of historical precedents and factual
patterns. Furthermore, to ground the system in authoritative legal provisions, we incorporate the full
text of the “Criminal Law of the People’s Republic
of China” along with its relevant judicial interpretations as a core statutory knowledge library. The
combination of this curated historical case library
and the official legal provisions library forms the
complete corpus, enabling models to retrieve both
experiential precedents and statutory knowledge
during reasoning.Crucially, we have carefully verified that all cases in the corpus are distinct from
those in the test subsets, ensuring no data leakage
between the knowledge base and the evaluation
benchmarks. The size and composition statistics of
the final corpus are detailed in Table 9 & 10.
D.3

Evaluation Metrics

To comprehensively evaluate the Legal Judgment
Prediction (LJP) tasks, we employ specific metrics
for different sub-tasks: Charge and Article Prediction are evaluated using Accuracy (ACC) and
Micro-F1, Term of Penalty Prediction is assessed
using ACC and Mean Absolute Error (MAE), and
the Retrieval Quality of our RAG system is measured by Retrieval Effectiveness and Error Rate.
Accuracy (ACC) measures the exact match ratio.

37476

<!-- page 23 -->
## Page 23

For classification tasks, it requires the predicted
label set Oi to be identical to the ground truth Oi′ .
For Term of Penalty, it measures the exact match
of the predicted term. It is calculated as:
N

1 X
ACC =
I(Oi = Oi′ )
N
i=1

Where I(·) is the indicator function.
Micro-F1 is used for multi-label classification to
account for class imbalance. It is the harmonic
mean of micro-averaged precision (Pmicro ) and recall (Rmicro ):
Micro-F1 =

2 · Pmicro · Rmicro
Pmicro + Rmicro

Mean Absolute Error (MAE) reflects the deviation in the predicted term of penalty. Let Ti and Ti′
denote the predicted and ground-truth prison terms
(in months), respectively. MAE is defined as:
N

MAE =

1 X
|Ti − Ti′ |
N
i=1

Retrieval Effectiveness measures how well the
retrieved content aligns with the question’s intent.
Higher values indicate more focused and pertinent
information. It is defined as:
Retrieval Effectiveness =

1 X
R(c, Q, E)
|C|
c∈C

where C denotes the set of retrieved contexts, Q represents the question, E denotes the set of evidence,
and the operator R(·) determines the relevance of
a context c.
Error Rate quantifies the incompleteness of the
retrieval process. Instead of measuring recall directly, we assess the proportion of reference claims
not supported by the retrieved context:
Error Rate = 1 −

!
1 X
I(S(c, C))
|R|

(23)

c∈R

where R is the set of reference claims, S(·) determines whether a claim c is supported by the retrieved context C, and I(·) is the indicator function.
A lower Error Rate indicates a more comprehensive
evidence collection.

D.4

Baseline Details

In this section, we provide detailed descriptions of
each baseline used in our comparison, as detailed
in figure 10.
Naive RAG uses the standard RAG paradigm:
a retriever model first retrieves relevant context
from the corpus based on the given question, and
then the question is concatenated with the retrieved
context to form a query for the generation model
to produce the final answer.
G-retriever(He et al., 2024a) introduces a retrieval augmented generation framework for textual graphs by formulating subgraph retrieval as
a Prize-Collecting Steiner Tree optimization problem, enabling conversational question answering
across diverse domains like scene understanding
and knowledge graphs while mitigating LLM hallucinations and scaling to large graph sizes.
LightRAG(Guo et al., 2024) introduces a graphenhanced retrieval-augmented generation framework that integrates entity-relationship graphs into
text indexing, combining low-level precise entity
retrieval with high-level thematic discovery for efficient and adaptive knowledge integration.
HippoRAG2(Gutiérrez et al., 2025) builds on
HippoRAG’s Personalized PageRank framework
by integrating dense-sparse coding for passages
and phrases in the knowledge graph, enabling
deeper contextualization and recognition memory
for triple filtering. Enhances online retrieval with
query-to-triple matching and optimized seed node
weighting, outperforming standard RAG across factual, sense-making, and associative memory tasks.
RAPTOR(Sarthi et al., 2024) constructs a hierarchical tree by recursively clustering and summarizing embedded text chunks, enabling retrieval
of information at multiple levels of abstraction to
improve performance on long-document questionanswering tasks.
Disc-LawLLM(Yue et al., 2024) is a retrievalaugmented large language model fine-tuned on Chinese judicial datasets using legal syllogism prompting to provide reasoning-capable legal services,
including consultation, judgment prediction, and
examination assistance. In this work, we use the
officially open-sourced LawLLM-7B, which is finetuned from Qwen2.5-Instruct-7B.
Legal ∆(Dai et al., 2025) employs a reinforcement learning framework that enhances legal reasoning in LLMs by maximizing chain-of-thought
guided information gain through dual-mode inputs

37477

<!-- page 24 -->
## Page 24

RAG Configuration

RAPTOR Configuration

{

{
embedding_model: bge-m3,
retrieval_topk: 5,
chunk_token_size: 1000,
chunk_overlap_token_size: 200

embedding_model: bge-m3,
chunk_token_size: 1200,
chunk_overlap_token_size: 100,
num_layers: 5,
max_length_in_cluster: 3500,
threshold: 0.1,
cluster_metric: cosine,
threshold_cluster_num: 5000

}
RAG Configuration
{

}
embedding_model: bge-m3,
retrieval_topk: 5,
chunk_token_size: 1000,
chunk_overlap_token_size: 200

Figure 10: Hyperparameter configurations for the baseline RAG models.

}

LightRAG Configuration

and differential Q-value analysis. In this work, we
use the officially open-sourced model, which is
fine-tuned from Qwen2.5-Instruct-7B.
ADAPT(Deng et al., 2024b) is a discriminative
reasoning framework for LLMs in legal judgment
prediction that emulates human judicial processes
by asking to decompose case facts into key elements, discriminating among candidate charges for
alignment, and predicting final judgments, further
improved via multi-task fine-tuning with synthetic
trajectories. In this work, we use the officially opensourced model, which is fine-tuned from Qwen27B.

{

D.5

G-retriever Configuration
{
embedding_model: bge-m3,
retrieval_topk: 3,
chunk_token_size: 1200,
chunk_overlap_token_size: 100,
entities_max_tokens: 2000,
relationships_max_tokens: 2000
}

embedding_model: bge-m3,
query_type: hybrid,
chunk_token_size: 1200,
retrieval_topk: 20,
chunk_overlap_token_size: 100,
max_token_text_unit: 2000,
max_token_global_context: 2000,
max_token_local_context: 2000
}
HippoRAG2 Configuration
{
embedding_model: bge-m3,
retrieval_top_k: 5,
linking_top_k: 5,
max_qa_steps: 3,
qa_top_k: 5,
graph_type: facts_and_sim_passage
_node_unidirectional
}

LegalGraphRAG Setup

In the experimental setup of LegalGraphRAG, hyperparameters are configured to optimize retrieval
precision. During graph construction, the Ontology Graph utilizes k-nearest neighbors (kNN) to
select the top-3 case feature nodes based on cosine
similarity for direct semantic matching.
For the Researcher agent, the evidence-based retrieval strategy operates with specific thresholds:
the retrieval parameter is set to k = 5. This parameter governs both the number of top-ranked semantic
concepts retrieved from the ontology graph and the
scope of community expansion, a value selected
based on the sensitivity analysis to balance context
coverage and noise control.

E

Extended Case Examples

In this section, we will walk through several cases
to detail the retrieval and reasoning pipeline of
LegalGraphRAG. Figure 11 illustrates evidence retrieval for a Dangerous Driving case, while Figure
37478

<!-- page 25 -->
## Page 25

Query
The procuratorial organ alleges that at approximately 18:45 on November 10, 2020, the defendant Wang Moumou, while driving under the
influence of alcohol and without a valid driver's license, was operating a passenger car (License Plate: Liao D×××××; the vehicle's owner was the defendant Liu
Mou) southbound on Changling Street in a certain town of a certain county, Qingyuan. When reaching a traffic signal intersection, he collided with a compact
sport utility vehicle (License Plate: Liao D×××××) driven by Zhao Moumou, who was traveling ahead in the same direction. This resulted in a road traffic
accident causing damage to both vehicles.The Traffic Police Brigade of a certain county in Qingyuan determined that the defendant Wang Moumou bore full
responsibility for this accident, while Zhao Moumou bore no responsibility. An appraisal conducted by the Fushun Gongzheng Judicial Appraisal Institute detected
the presence of ethanol in the defendant Wang Moumou's venous blood, with a concentration of 242.5 mg/100 ml, constituting drunk driving.

Case Feature

Researcher

D: "Driving under the influence"; O: "Traffic collision"; V: "Personal injury", "Passenger car driver"; M: "Negligence"

Community Expansion Retrieval

Community Summary: Cases often involve offenses such as drunk driving and traffic accidents.

Fact: At approximately 14:10 on October 18, 2016, the defendant Chen Wenli, while reversing a gray Wuling-brand light...
Case Feature: D: "Adult"; O: "Driving a vehicle", "Failed to observe surroundings"; V: "Death after failed rescue efforts"; M: "Negligence"
Name: Chen Wenli Charges: Crime of Causing Death by Negligence Law Articles: 233...
Semantic Match Retrieval
Fact: The procuratorial organ alleges that at approximately 18:45 on November 10, 2020, the defendant Wang Moumou, while...
Case Feature: D: "Adult"; O: "Causing a traffic accident"; V: "Vehicle damage", "Public road"; M: "Negligence"
Name: Wang
Charges: Crime of Dangerous Driving
Law Articles: 133
Charge-Anchored Retrieval

Auditor

Laws: 133

Article 133 Paragraph 1
Content: Whoever drives a motor vehicle on a road under any of the following circumstances shall be sentenced to criminal detention ...
Related: "Interpretation on ... of Criminal Cases of Dangerous Driving"
Evidence-based Reasoning:
Is the act committed while driving a motor vehicle on a road?Yes. The defendant, Li Moujia, was operating an...
Is it driving a motor vehicle while intoxicated?Yes. The forensic appraisal determined that the ethanol content in ...
...
Final: Yes
Article 233

Adjudicator

"Crime of Dangerous Driving", "Crime of Causing a Traffic Accident"...

Final: No

Final Context
Related Laws: [Article 133 Paragraph 1] [Crime of Dangerous Driving] Whoever drives a motor vehicle on a road under any of the ...
(Other related laws are omitted below)
Similar Cases: [Charges: Crime of Dangerous Driving] [Name: Wang] The procuratorial organ alleges that at approximately 18:45 on...
(Other similar cases are omitted below)
Final Results
Charge: Crime of Dangerous Driving Articles: 133 Imprisonment: 18 months
Reasoning: Li Moujia drove a motor vehicle on a road while intoxicated (with a blood ethanol content of 155.7 mg/100 ml). His conduct
satisfies the circumstance specified in Article 133-1(1)(2) of the Criminal Law, "driving a motor vehicle while intoxicated," and thus
constitutes the crime of dangerous driving [1]...
[1] corresponds to Article 133
[2] corresponds to Cases1([Charges: Crime of Dangerous Driving] [Name: Wang])
...

Figure 11: Qualitative analysis of a representative case regarding the crime of Dangerous Driving. The visualization
highlights the retrieval of evidence related to specific statutory conditions.

12 demonstrates the legal reasoning process for an
Occupational Embezzlement case.

F

Prompt Set

To facilitate reproducibility and provide transparency into the agent behaviors, we present
the specific instruction sets designed for the Researcher (Figures 13 and 14), Auditor (Figures 15
and 16), and Adjudicator (Figures 17 and 18)
agents. These prompts orchestrate the multi-stage
reasoning process described in the main text.

G

Related Works

G.1

Legal Large Language Models

The rapid evolution of LLMs has catalyzed the development of domain-specific models tailored for
the legal sphere. For Chinese law, ChatLaw (Cui
et al., 2023), DISC-LawLLM (Yue et al., 2023),
and InternLM2Law (Fei et al., 2025) leverage
extensive legal corpora, including judicial interpretations and statutes, to handle diverse legal tasks.
Other notable models like LawGPT (Zhou et al.,
2024) and Fuzi-Mingcha (Wu et al., 2023a) integrate unsupervised legal texts with supervised
fine-tuning to enhance domain understanding. Be-

37479

<!-- page 26 -->
## Page 26

Query
The defendant Zhang Mou entered into a labor contract with the Yaojiaba Tunnel Project Department of the Xiangjiaba Hydropower Station Project,
originally under Sichuan Road and Bridge Construction Group Co., Ltd., serving as the head chef of the project department. His primary responsibility was the
financial reimbursement for all monthly canteen expenses of the project department. On December 19, 2016, the Yaojiaba Tunnel Project Department transferred
98,160 yuan, which was the reimbursed canteen expenses, into Zhang Mou's Agricultural Bank of China card. Zhang Mou withdrew 95,000 yuan of that amount
on the same day and took out the remaining 3,000 yuan the following day.

Case Feature

Researcher

D: "Employee", "Staff"; O: "Misappropriation of funds"; V: "Company funds", "Significant amount"; M: "Subjective intent"

Community Expansion Retrieval

Community Summary: Cases often involve duty-related crimes, bribery crimes, and property...

Fact: From 2009 to 2011, while serving as a credit officer at the Qiuji Credit Cooperative in Suining County, the defendant Zhang ...
Case Feature: D: "State Functionary"; O: "Embezzlement of funds", "Taking advantage of one's position"; V: "Unit funds"; M: "Direct intent"
Name: Zhang Zhi'an Charges: Misappropriation of Funds
Law Articles: 185, 272
Semantic Match Retrieval
Fact: Since November 2009, defendant Bai has served as a client manager at the Zhushan County Branch of Bank of China Limited as ...
Case Feature: D: "State Functionary"; O: "Embezzlement of public funds"; V: "Public property", "Significant amount"; M: "Direct intent"
Name: Bai
Charges: Misappropriation of Public Funds Law Articles: 185, 384
Charge-Anchored Retrieval

Auditor

Laws: 271, 272

Article 271 Paragraph 1
Content: Employees of companies, enterprises, or other entities who, taking advantage of their positions, illegally take possession of ...
Related: "Interpretation on ... Criminal Cases of Embezzlement and Bribery"
Evidence-based Reasoning:
Is the defendant an employee of a company, enterprise, or other entity?Yes. The defendant Zhang signed a labor contract...
Did the defendant abuse his position?Yes. Zhang's main responsibility was handling financial reimbursement for the ...
...
Final: Yes
Article 271 Paragraph 2
Article 272

Adjudicator

"Embezzlement", "Misappropriation of funds", "Corruption"

Final: No

Final: No

Final Context
Related Laws: [Article 271 Paragraph 1] [job-related embezzlement] Employees of companies, enterprises, or other entities who...
(Other related laws are omitted below)
Similar Cases: [Charges: job-related embezzlement] [Name: Xu 3Mou] Between December 2007 and December 2009, the defendant Xu...
(Other similar cases are omitted below)
Final Results
Charge: job-related embezzlement Articles: 271 Imprisonment: 18 months.
Resoning: Zhang served as the head chef of the project department and was responsible for financial reimbursement, which qualifies him
as a "personnel of a company, enterprise, or other unit" [1]. By taking advantage of his duty in handling canteen expenses...
[1] corresponds to Article 271 Paragraph 1
[2] corresponds to Cases1([Charges: job-related embezzlement] [Name: Xu 3Mou])
...

Figure 12: Qualitative analysis of a representative case regarding the crime of Occupational Embezzlement. The
example demonstrates the model’s reasoning in identifying the abuse of professional position.

yond Chinese, SaulLM (Colombo et al., 2024) focuses on English legal texts based on the Mixtral
architecture, while LawLLM (Shu et al., 2024)
addresses US legal tasks such as similar case retrieval. Additionally, specialized models like InLegalLLaMA (Ghosh et al., 2024) target Indian
and French legal domains respectively. These models provide crucial baselines for downstream tasks
but often lack the specific reasoning architecture
required for complex judgment prediction.
G.2 Legal judgment prediction
Legal judgment prediction (LJP) has experienced
significant development and become an increasingly crucial NLP task. Earlier research (Se-

gal, 1984) relied on artificially designed features,
and traditional machine learning methods (Sulea
et al., 2017) were applied to predict legal judgments. Recent advances in deep learning (Xu
et al., 2020; Han and Zhicheng, 2023) have motivated researchers to leverage neural networks
for automated text representation learning. Recently, LLMs have further promoted the progress of
LJP (Deng et al., 2024a). Several studies (Wu et al.,
2023b; Peng and Chen, 2024) employ RetrievalAugmented Generation (RAG) to enhance LLMs
by incorporating external legal knowledge. To refine decision-making, recent works have introduced
structured reasoning frameworks that systematically decompose case facts to distinguish confusing

37480

<!-- page 27 -->
## Page 27

Criminal Case Keyword Extraction
Task Definitions: Extract legal keywords from a criminal case description and
classify them into four categories: Defendant Attributes, Criminal Behaviors,
Victim Characteristics, and Subjective Mental States. The output must be a
strictly valid JSON object without additional text.
Keyword Definitions:
• Defendant Attributes: Legal traits (e.g., age group, criminal history,
occupation). Avoid specific names or numbers.
• Criminal Behaviors: Legal types of acts and significant methods. Exclude
specific time/location details.
• Victim Characteristics: Nature of the property or location. Generalize
specific amounts (e.g., “large amount”).
• Subjective Mental States: Legal descriptions of intent and remorse.
Output Example: {
“Defendant_Attribute”: [“Adult”, “Prior Criminal Record”],
“Criminal_Behaviors”: [“Theft”, “Burglary”],
“Victim_Characteristics”: [“Private Residence”, “Large Amount”],
“Subjective_Mental_States”: [“Direct Intent”, “Voluntary Surrender”]
}

Figure 13: Prompt for the Researcher agent to extract and classify legal keywords from case descriptions.

Charge Pre-judge(for Charge-Anchored Retrieval)
Task Definitions: Act as a criminal law expert to analyze the provided case
({case_text}).
• Output reasonably possible charges (confidence > 30%) sorted by probability
(descending).
• If a dominant charge exists (confidence > 70%), prioritize it; if it is the
only certain charge, output it exclusively.
• Exclude charges with probability < 10%.
Format Definitions:
• Output strictly as a Python list: [’Charge 1’, ’Charge 2’, ...].
• The output must start with [.
• Return an empty list [] if no charge matches.
• No additional explanations or text allowed.

Figure 14: Prompt for the Researcher agent to pre-judge potential charges for charge-anchored retrieval.

charges (Jiang and Yang, 2023; Deng et al., 2024b;
Wang et al., 2024). Furthermore, multi-agent simulation frameworks have been explored to improve
performance by simulating court debates and analyzing cases from diverse perspectives (He et al.,
2024b). However, existing LLM-based methods
still struggle to utilize comprehensive legal knowledge (Fei et al., 2024) effectively. In this context,

we make full use of external knowledge and precedents within a unified framework.
G.3

Reasoning skills in legal domain

Recent work has improved LLMs’ reasoning
through better prompting techniques (Sahoo et al.,
2024). Chain-of-thought (CoT) (Wei et al., 2022)
prompting can explicitly guide LLMs to reason

37481

<!-- page 28 -->
## Page 28

Auditor Checklist(item)
Task Definitions: Act as a legal AI assistant to assess if the case facts
strictly satisfy a specific constituent element of the law.
• Analyze the law_item and case facts.
• Focus exclusively on the target element (e.g., “intent”), using related
materials (if provided) for interpretation.
• determine applicability based on facts and logic.
I/O Specifications:
• Input: law_item, related (supplementary materials), element, case.
• Output: Provide reasoning first, then enclose the final result strictly within
tags: <answer>true</answer> or <answer>false</answer>.
Template:
law: {law_item}, related: {related}
element: {element}, case: {case}

Figure 15: Prompt for the Auditor agent to verify if case facts satisfy specific constituent elements of the law.

Auditor Checklist(final)
Task Definitions: Act as a legal analysis assistant to determine if the provided
law article applies to the specific case (i.e., verify violation or crime).
• Identify all relevant constituent elements from the law text.
• Verify critical elements independently; note that the provided true_list and
false_list may be incomplete.
I/O Specifications:
• Input Variables: case, law, true_list (proven elements), false_list (disproven
elements).
• Output: Provide reasoning first, then enclose the final result strictly within
tags: <answer>true</answer> or <answer>false</answer>.
Template:
case: {case}, law: {law}
true_list: {true_list}, false_list: {false_list}

Figure 16: Prompt for the Auditor agent to assess the overall applicability of a law based on verified elements.

step by step. In the legal domain, researchers have
adapted CoT to legal-specific frameworks. For instance, Yu et al. (Yu et al., 2022) demonstrated that
incorporating the IRAC (Issue, Rule, Application,
Conclusion) framework significantly enhances reasoning capabilities. LoT (Jiang and Yang, 2023)
proposed legal syllogism reasoning to improve
performance on LJP tasks, and ADAPT (Deng
et al., 2024b) established a workflow enabling discriminative reasoning. Moreover, approaches like
MALR (Yuan et al., 2024) utilize parameter-free
learning to decompose complex legal tasks, while

CaseGPT (Yang, 2024) combines LLMs with RAG
to support semi-structured reasoning and legal argumentation (Westermann, 2024). Additionally,
GLARE (Yang et al., 2025b) leverages an agentic framework and web data for legal reasoning.
However, these approaches primarily rely on intrinsic capabilities or noisy external data, which
constraints reasoning depth (Zhang, 2024; Ke et al.,
2025). Therefore, we propose an agentic framework to dynamically acquire key legal knowledge,
enhancing both breadth and depth.

37482

<!-- page 29 -->
## Page 29

Charge & Sentencing (JSON)
Task Definitions: Act as a legal expert to adjudge the defendant based on
candidate charges.
• 1. Final Charge Application: For concurrence, apply the “heavier penalty”
rule; for multiple acts, apply combined punishment.
• 2. Sentencing: Predict the specific law article and a reasonable sentencing
range based on facts and judicial practice.
Format Definitions:
• {
charge_name: [Charge A, ...],
law_article: [Art. X, ...],
term_of_imprisonment: {
death_penalty: boolean,
imprisonment: integer (months),
life_imprisonment: boolean
}
}

Figure 17: Prompt for the Adjudicator agent to generate structured sentencing predictions and apply legal rules.

Legal Reasoning & Verdict
Task Definitions: Act as a legal consultant to analyze the case using the
provided Context documents.
• Step 1: Fact & Act Analysis: Analyze how many independent criminal acts exist.
Explicitly cite the supporting evidence from the context using [1][2]....
• Step 2: Law Application: Resolve any legal concurrence (e.g., Imaginative
Concurrence vs. Combined Punishment). Explain why specific articles apply
over others.
• Step 3: Sentencing Prediction: comprehensive assessment of sentencing based
on statutory rules.
Output Format:
• Structure: Output in two clear sections: Legal Analysis (reasoning with
citations) and Final Verdict (conclusion).
• Requirement: You must mark the source of your facts or laws using brackets
like [1].
Template:
Context: {context_list}, Case: {case_description}

Figure 18: Prompt for the Adjudicator agent to synthesize legal reasoning and output the final verdict.

37483

<!-- page 30 -->
## Page 30

G.4 RAG in legal domain
In the legal domain, recent studies have adapted
RAG and graph-based solutions for specific tasks,
particularly Legal Question Answering (LQA) and
retrieval pipelines. For instance, recent works
optimize LLM outputs by incorporating external
case-based information (Wiratunga et al., 2024;
Louis et al., 2024) or utilizing adapt-retrieve-revise
pipelines (Wan et al., 2024) to combine continual training with evidence revision. Dedicated
benchmarks such as LegalBench-RAG show that
the retrieval stage remains a bottleneck (Pipitone
and Alami, 2024). Works enriching retrieval with
structural information (e.g., graphs of articles)
demonstrate gains in tasks like statutory article retrieval (Louis et al., 2023; Hei et al., 2024; Ho
et al., 2025). Recently, the SAT-Graph RAG framework (de Martim, 2025) was proposed to model
the hierarchical structure of legal norms. However,
its sophisticated ontology-driven approach requires
heavily structured input data, limiting its applicability to less curated corpora.

The Usage of LLMs
In this paper, LLMs were used only to polish the
writing and correct grammatical errors for clarity.
In the preparation of this manuscript, we utilized
Large Language Models (LLMs) to assist with the
writing process. Specifically, the model was used to
refine the English text, including correcting grammatical errors and improving sentence clarity. Additionally, LLMs assisted in the initial formatting
of several tables. The authors reviewed all model
suggestions and retain full responsibility for the scientific accuracy and integrity of the final content.

37484

