# Can LLMs Time Travel? Enhancing Temporal Consistency in Legal Agentic Search through Reinforcement Learning (LegalSearch-R1)

---
source_pdf: "04_LegalSearch_R1_Temporal_Consistency.pdf"
pages: 18
language: "English / source text"
conversion: "Automated text extraction from PDF; figures remain as captions or extracted text where available."
---

<!-- page 1 -->
## Page 1

Can LLMs Time Travel? Enhancing Temporal Consistency in Legal
Agentic Search through Reinforcement Learning

Wei Fan1, Yining Zhou1, Mufan Zhang1, Yanbing Weng1, Yiran Hu3, Tianshi Zheng1,
Baixuan Xu1, Chunyang Li1, Jianhui Yang2, Haoran Li1*, Yangqiu Song1

1Department of Computer Science and Engineering, HKUST, Hong Kong SAR, China
2School of Law, Tsinghua University, Beijing, China
3Cheriton School of Computer Science, University of Waterloo, Waterloo, Canada
wfanag@connect.ust.hk, hlibt@connect.ust.hk, yqsong@cse.ust.hk

## Abstract

## Background: In May 2010, YAO was the ringleader

of a criminal group involved in non-violent fraud.
He voluntarily confessed, returned all illegal proceeds,
compensated victims, and had no prior convictions.

Question: Given these mitigating circumstances,
is YAO eligible for probation?

Search:   "The criminal code articles on probation."

🔍

Time-Unaware Agent

Retrieved Webpage

Criminal Law Art. 74
(2009 Amendment)

Art. 74 (2023 Amendment)

" Probation shall NOT
apply to recidivists."

Ground Truth

" Probation shall NOT
apply to recidivists AND
ringleaders of criminal
groups."

Reasoning

💭
Eligible for probation,
The 2009 version only
excludes recidivists. YAO
has no prior
convictions → Art. 74
does NOT exclude him.

YAO is a ringleader of a
criminal group and Art. 74
explicitly excludes ringleaders
from probation.

Final Answer: Yao is NOT eligible for probation.

Figure 1: Temporal inconsistency in legal reasoning,
where the same case facts yield opposite probation conclusions under the 2009 vs. 2023 amendments of Article 74 of the Chinese Criminal Law.

arXiv:2605.25920v1  [cs.CL]  25 May 2026

While large language models (LLMs) augmented with agentic search capabilities show
promise for legal reasoning, they overlook
a fundamental constraint that applicable law
must match the temporal context of each case,
as retroactive application of statutes violates
core legal principles and leads to erroneous
conclusions. Our observations reveal that current legal LLMs suffer from temporal bias anchored to their training cutoff, while search
agents rarely incorporate temporal constraints
into queries, and that web search alone cannot
provide the precise statute and precedent citations that legal reasoning demands. To address
these challenges, we propose LegalSearch-R1,
an end-to-end reinforcement learning framework that pairs local statute RAG for precise
article matching with online web search for
broader legal knowledge, trained on temporallyindexed data spanning multiple amendment
periods to enforce temporal consistency. Extensive experiments on our benchmark covering 13 legal tasks demonstrate that our 7Bparameter agent outperforms state-of-the-art
deep research frameworks and specialized legal
LLMs by 12.9% to 29.8%, surpasses baselines
by 57.7% to 80.3% on temporal consistency,
and exhibits robust out-of-domain generalization. The code and data are available at https:
//github.com/AlexFanw/LegalSearch-R1.

“A retroactive law is truly a monstrosity.”
(Lex retro non agit)

— Lon L. Fuller, The Morality of Law (1969)

1
## Introduction

Legal reasoning operates through the application of
normative rules derived from statutes and judicial
precedents (Guha et al., 2023; Fei et al., 2023).
Whether grounded in codified provisions of civil

*Corresponding Authors

law systems or the binding precedents of common
law traditions, practitioners must identify the legal
authority applicable to each case and ensure its
temporal alignment with the facts at issue.
Large language models (LLMs) (Achiam et al.,
2024; Yang et al., 2025; DeepSeek-AI et al., 2025b)
and legal-specialized variants (Cui et al., 2024; Yue
et al., 2023; Wu et al., 2023; Dai et al., 2026)
advance legal reasoning tasks such as judgment
prediction (Zhong et al., 2020), question answering (Louis et al., 2024), and statute retrieval (Fei
et al., 2023). To overcome the knowledge boundary
of static pre-training (Fan et al., 2024), RAG (Lewis
et al., 2021; Gao et al., 2024) and deep research
agents (OpenAI, 2025; Gemini, 2025; Zheng et al.,
2025) combine multi-step reasoning (DeepSeek-
AI et al., 2025a; OpenAI et al., 2026) with action

<!-- page 2 -->
## Page 2

ther adopt entropy-based advantage shaping (Fan
et al., 2025) to accelerate the learning of temporal query formulation, a planning-stage decision
critical to legal search.
Extensive experiments on our benchmark covering 7 in-domain and 6 out-of-domain legal tasks
demonstrate that our 7B agent outperforms stateof-the-art open-source deep research agents and
specialized legal LLMs by 12.9% to 29.8%, surpasses all baselines by 57.7% to 80.3% on temporal
consistency, and exhibits robust out-of-domain generalization. Our contributions are as follows:

• We identify and empirically verify temporal
inconsistency as a critical yet overlooked failure mode in legal agentic search, where both
legal LLMs and search agents systematically
neglect the temporal context of legal queries.

• We propose LegalSearch-R1, the first end-toend RL framework synergizing local statute
RAG with online web search, trained on
temporally-indexed data with advantage shaping that accelerates temporal query planning.

• We construct a temporally-indexed benchmark covering 13 legal tasks and demonstrate that LegalSearch-R1 significantly outperforms larger models and existing deep research frameworks on both in-domain and outof-domain evaluations.

2
## Related Work

2.1
Large Language Models in Law

generation (Yao et al., 2023), and RL-based search
agents (Jin et al., 2025; Song et al., 2025; Zhang
et al., 2025a) demonstrate strong results on opendomain benchmarks. While RAG has been explored for legal case retrieval (Li et al., 2023; Ma
et al., 2021) and legal document generation (Louis
et al., 2025), existing legal RAG systems operate
as static, single-turn pipelines without temporal
filtering or version-controlled statute indexing.
However, applying these systems to law exposes
two critical challenges that existing work largely
overlooks. The first is temporal consistency. Legal knowledge is subject to discrete, authoritative
amendments, and applicable law must match the
temporal context of each case. As illustrated in Figure 1, a 2010 case must be evaluated under the 2009
amendment of Article 74 of the Chinese Criminal
Law; applying the 2023 amendment leads to the
opposite conclusion. The principle of lex retro non
agit holds that applicable law should align with the
temporal context of each case, as “a retroactive law
is truly a monstrosity” (Fuller, 1969; Wang et al.,
2024). Our observations reveal that current LLMs
suffer from temporal bias anchored to their training
cutoff (T.y.s.s et al., 2024; T.y.s.s and Vuong, 2025).
As shown in Figure 2, all evaluated models peak on
provisions near their training cutoff (2021–2022)
while degrading on both earlier and post-cutoff versions. Meanwhile, search agents rarely incorporate
temporal constraints when formulating queries as
shown in Figure 3. The second is precise legal
knowledge retrieval. Legal reasoning requires authoritative domain knowledge, including statutory
provisions, judicial precedents, and established legal principles, with article-level precision. Web
search excels at locating authoritative analyses of
existing legal questions but is inadequate for retrieving the precise domain knowledge that intermediate reasoning demands, as results are noisy,
frequently truncating statutory text and mixing provisions with commentary.
To address these, we propose LegalSearch-R1,
an end-to-end reinforcement learning framework
with two complementary mechanisms. First, we
construct temporally-indexed training data spanning multiple amendment periods and train the
agent via GRPO (Shao et al., 2024) to identify the
temporal context of each query, directly overcoming parametric temporal bias. Second, we equip
the agent with a dual-tool architecture pairing local
RAG over a curated statute corpus with online web
search for broader judicial interpretations. We fur-

Legal-specialized
LLMs
emerge
through
domain-adaptive
pre-training
and
instruction
tuning, including ChatLaw (Cui et al., 2024),
Lawyer LLaMA (Huang et al., 2023), DISC-
LawLLM (Yue et al., 2023), LawGPT (Zhou
et al., 2024), InternLM-Law (Fei et al., 2025), and
SaulLM (Colombo et al., 2024) for English. Recent
work explores RL for legal reasoning, including
LegalDelta (Dai et al., 2026), Unilaw-R1 (Cai
et al., 2025), and SyLeR (Zhang et al., 2025b).
Despite these advances, all legal LLMs share a
fundamental limitation:
parametric knowledge
anchored to the training cutoff becomes temporally
misaligned as statutes undergo periodic amendments (Wang et al., 2024). ChronosLex (T.y.s.s
et al., 2024) and LexTempus (T.y.s.s and Vuong,
2025) reveal significant degradation on temporally
shifted legal inputs, and FreshLLMs (Vu et al.,

<!-- page 3 -->
## Page 3

11
22
18
24
27
33
31
38
48
53
62
72
16

DISC-LawLLM

80

17
26
31
36
45
50
48
58
67
72
85
83
20

LegalDelta

60

10
18
20
24
29
35
28
40
52
50
65
59
14

Qwen-2.5-7B

40

12
15
19
21
29
31
33
28
42
47
56
65
11

Qwen-3-8B

Rouge-L

20

8
12
11
14
13
18
15
17
24
27
38
35
10

o4-mini

30
35
47
41
62
72
57
54
84
81
85
86
25

DeepSeek-V3.2

0

2000
2004
2008
2009
2012
2013
2015
2016
2018
2020
2021
2022
2025
Statute Amendment Version Year

Figure 2: LAR ROUGE-L scores across amendment
version years. All models peak near their training cutoff
(2021–2022) and degrade on post-cutoff provisions.

600

502

537
In-Domain (527 temporal Qs)
OOD (571 temporal Qs)

500

2024) and LexTime (Barale et al., 2025) confirm
that LLMs broadly struggle with time-sensitive
knowledge. Retrieval-augmented approaches such
as SAILER (Li et al., 2023) for legal case retrieval,
LeCaRD (Ma et al., 2021) for benchmarking
Chinese legal retrieval, and recent RAG evaluation
tools (Louis et al., 2025) have been explored, but
these systems treat retrieval as a static, one-shot
process without temporal filtering or multi-turn
reasoning.
These gaps motivate integrating
agentic search to dynamically retrieve temporally
appropriate provisions with precise, article-level
statute matching.

400

300

2.2
Agentic Search for Legal Reasoning

227 213

200

148 136
132 119

108
97

Temporal Query Count

100

0

Search-R1

Search-R1

LegalSearch

(base)

(instruct)

Deep-
Researcher

Deep-
Planner

-R1

Figure 3: Number of temporally-aware search queries.
Baselines rarely include temporal constraints, while
LegalSearch-R1 consistently does.

temporal context tq is critical because it determines
which version of the applicable statute governs the
case, and the same legal question may yield entirely different answers under different statutory
versions. For instance, a query about probation
eligibility under Article 74 of the Chinese Criminal
Law produces opposing conclusions when evaluated under tq = 2009 versus tq = 2023 (Figure 1).
Given (q ∣tq) and a system prompt p (detailed
in Appendix C), the LLM-based agent follows the
ReAct (Yao et al., 2023) framework to perform
multi-turn legal reasoning and action until producing a final answer grounded in authoritative legal
sources. Following Fan et al. (2025), we formalize
the interaction trajectory as:

τ = {(s0, e0, a0), (s1, e1, a1), . . . , (sT , eT , aT ), R},
(1)

where the state st at step t is defined as:

st = (p, q, tq, {ei}
t
i=0, {ai}
t
i=0, {oi}
t−1
i=0),
(2)

Agentic search systems ground LLM outputs
in up-to-date sources through external tool use.
Open Deep Search (Alzubi et al., 2025) enhances
search through carefully designed interaction patterns, but the hand-engineered workflows limit
adaptability.
RL-based approaches offer endto-end training:
Search-R1 (Jin et al., 2025),
R1-Searcher (Song et al., 2025), and DeepResearcher (Zheng et al., 2025) train LLMs via
outcome-based RL to interleave multi-turn search
with reasoning. EvolveSearch (Zhang et al., 2025a)
iterates between SFT and RL, ReSearch (Chen
et al., 2025) treats search as integral to reasoning,
WebThinker (Li et al., 2025) enables autonomous
web navigation, and DeepPlanner (Fan et al., 2025)
introduces advantage shaping to scale planning
capacity.
In the legal domain, LRAS (Zhou
et al., 2026) and L-MARS (Wang and Yuan, 2026)
demonstrate significant gains by transitioning legal LLMs from closed-loop reasoning to dynamic
agentic search. While these agents achieve impressive results, none enforces temporal consistency
across legal queries during training, and they rely
on web search without structured statute retrieval
for precise article matching, a gap our framework
fills by pairing temporally-indexed training data
with a hybrid architecture of local statute RAG and
online web search.

3
Preliminaries

3.1
Task Formulation

In the legal agentic search scenario, the agent
receives a temporally-contextualized legal query
(q ∣tq), where q is the legal question and tq ∈Y
denotes the temporal context of the query, typically
the year in which the legal events occurred. The

comprising the system prompt p, legal query q, temporal context tq, accumulated reasoning segments
{ei}, action tokens {ai}, and tool responses {oi}.
At each step, the model generates a thinking segment et and an action at that corresponds to either
a high-level plan or a low-level execution. R denotes the terminal reward that evaluates the quality
of the final answer with respect to the legal query
(q ∣tq).

<!-- page 4 -->
## Page 4

In May 2010, YAO was the ringleader of a criminal group involved in non-violent fraud. He voluntarily confessed, returned all illegal proceeds,
compensated victims, and had no prior convictions. Given these mitigating circumstances, is YAO eligible for probation?

LegalSearch-R1

Online Web Search
Browse Webpage

Query: "2010 probation criminal law"

🔍URL: https://www.court.gov.cn/fabu...

Time-aware Planning

📅

Step1: online web search

“...Art.72 provides the probation conditions
under ... Art.74 specifies the circumstances...“

Search Result 1:
Criminal Law - Conditions for the Application of probation
www.coxxx.com | 📅2023-06-19

search probation law/case around 2010
Step 2: browse webpage

Art.72 & Art.74

Search Result 2:
Practical Points and Adjudication Rules on probation
www.zhxxx.com | 📅2007-06-19

read relevant page and extract related info
Step 3: local RAG retrieve

Temporal-Enhanced RAG Retrieve

retrieve probation provisions valid in 2010
Step 4: reasoning and final answer

Query: "2010 Criminal Law Art.72 Art.74 probation

Temporal + Article Filtering
Hybrid Retrieval (Reranking)

Time info:
2010-01 ~ 2010-12

Criminal Law Art.74

Keyword Match
BM25
(Jieba)

Reasoning & Answer

💭

2023

2011

2009

1997

Article info:
Art.72 & Art.74

❌

❌

✅

❌

Dense (FAISS+text2vec)

Keywords:
Probation|Criminal

YAO meets the Art. 72 conditions, and Art.74
(2009 Amend.) only excludes recidivists. YAO
is Eligible for probation.

Art.72 (2009 Amend.) valid: 2009-02 ~ 2011-04

"...offenders sentenced to ≤3 yrs may be granted probation..."

Art.74 (2009 Amend.) valid: 2009-02 ~ 2011-04
"Probation shall NOT apply to recidivists."

Figure 4: Overview of LegalSearch-R1. The agent performs multi-turn legal reasoning over a hybrid online-local
retrieval architecture. The temporal-enhanced RAG module first analyzes the query via an LLM to extract temporal
## references and legal keywords, then applies temporal filtering to restrict candidates to provisions valid at the query
time, and finally aggregates keyword, dense vector, and BM25 retrieval channels via Reciprocal Rank Fusion.

3.2
Basic Agentic Modules

Task
Source
Train
Test

#All #Temp.
#All #Temp.

In-Domain
## Kqa
LawBench
512
11
128
5
## Ccp
LawBench
512
501
128
125
## Ptp
LawBench
512
501
128
125
## Lca
LawBench
512
71
128
16
## Lcs
LawBench
512
15
128
5
## Lap
LexEval
512
493
128
123
## Lar
Ours
512
512
128
128

Out-of-Domain
6 tasks DISC-Law
–
–
768
571

Total
3,584
2,104 1,664
1,098

Table 1: Benchmark statistics. #Temp. denotes the number of questions with explicit temporal context (mentioning a specific year). All in-domain tasks have both
training and test splits, and OOD tasks are test-only.

2024), DISC-LawEval (Yue et al., 2023), and our
own annotations. The benchmark construction process explicitly reinforces temporal context in the
selected questions, and the resulting statistics are
summarized in Table 1. Representative examples
for all 13 tasks are provided in Appendix F.

At each step, the agent output decomposes into four
modules. Think generates a reasoning segment
wrapped in <think>⋯</think> tags, serving as
the agent’s legal analysis of the current state st.
Plan produces a high-level legal research strategy
enclosed in <plan>⋯</plan> tags that specifies
what statutory provisions or legal knowledge to
retrieve, which tools to invoke, and how to integrate the evidence; an initial plan is required in the
first round and may be refined in subsequent steps.
Tool Call invokes one of the available tools T =
{web_search, rag_retrieve, browse_webpage}
via a structured request in <tool_call> tags,
following the tool schema specified in Appendix B.
Together, web_search and rag_retrieve form a
hybrid online-local retrieval architecture, where
online web search provides broad access to judicial
interpretations and legal commentary while local
statute RAG ensures precise, version-aware article
retrieval. The environment returns a tool response
ot appended to the agent context for the next
step. Answer is the termination action wrapped
in <answer>⋯</answer> tags, which triggers the
terminal reward R.

4.1
In-Domain Tasks.

4
Temporally-Indexed Legal Tasks

From LawBench, we select five tasks requiring
legal reasoning grounded in external knowledge retrieval. Knowledge Question Answering (KQA)
tests factual legal knowledge via multiple-choice.
Criminal Charge Prediction (CCP) identifies ap-

We construct a temporally-indexed benchmark
from over 100,000 candidate questions drawn from
LawBench (Fei et al., 2023), LexEval (Li et al.,

<!-- page 5 -->
## Page 5

broad coverage over diverse legal knowledge
and precise, article-level statute retrieval with
temporal provenance.
Both browse_webpage
and rag_retrieve employ an auxiliary LLM for
content extraction and query analysis, respectively
(see Appendix A for model details).

plicable charges from case facts. Prison Term
Prediction (PTP) predicts sentencing duration. Legal Case Analysis (LCA) selects correct legal conclusions from multiple options. Legal Consultation (LCS) presents real legal questions scored by
an LLM judge on answer and legal basis quality.
From LexEval, we select Legal Article Prediction (LAP), predicting applicable statutory articles.
We exclude purely arithmetic tasks and ensure balanced sampling across temporal contexts.

Web Search.
The web search tool issues queries
to an online search API1 and returns top-k results
with title, URL, and snippet. Our tool schema
explicitly scopes queries to legal information and
provisions not covered by the local RAG corpus,
guiding the agent to route statutory queries to RAG
while using web search for judicial interpretations,
case analyses, and legal commentary.

Browse Webpage.
The browsing tool fetches target URLs from prior web search results and extracts their content through a legal reading agent
with a domain-specific prompt (Appendix D) that
enforces verbatim preservation of statutory text,
complete extraction of judicial documents, and retention of temporal metadata. A cross-tool context
store bridges web search and browsing by maintaining a per-instance log of search results.

Legal Article Recitation.
The seventh task, Legal Article Recitation (LAR), is our newly constructed task designed to directly probe models’
temporal consistency. LAR requires the agent to
recite the precise statutory text of a specified article under a given temporal context, evaluated by
ROUGE-L (Fei et al., 2023). We recruit law students from Chinese law schools to annotate provisions that undergo significant textual changes
across amendments, covering Criminal Law, Criminal Procedure Law, and Civil Procedure Law
across 13 amendment versions from 2000 to 2025.
The full annotation guidelines are provided in Appendix G. As shown in Figure 2, existing models
consistently peak on provisions near their training
cutoff (2021–2022) while degrading on both earlier
and post-cutoff versions, confirming the temporal
bias that motivates our framework.

4.2
Out-of-Domain Tasks.

For out-of-domain evaluation, we select from
DISC-LawEval (Yue et al., 2023) a subset of objective multiple-choice questions with clearly identifiable publication dates, spanning six professional
examination domains (CPA, PAE, NJE, UNGEE,
LBK, PFE). We embed the publication year of each
question into its prompt to introduce temporal context, resulting in 768 test instances of which 571
(74%) carry explicit temporal references.

5
## Methodology

Our framework addresses the two challenges identified in Section 4 through a legal toolset for broad
and precise retrieval with temporal awareness (Section 5.1), and an end-to-end RL training pipeline
(Section 5.2). An overview is shown in Figure 4.

5.1
Agentic Legal Toolset

Temporal-Enhanced Legal Statute RAG.
To
address the precise statute matching challenge, we
construct a temporally-indexed RAG system over
a curated corpus of Chinese statutory law. The
corpus covers 16 major statutes across all historical amendment versions, with each article chunk
annotated with a temporal validity window (tfrom,
tto) indicating the period during which the provision was legally effective. The retrieval pipeline
operates in four stages. First, an LLM-based query
analyzer extracts structured information from the
legal query (see Appendix D for the full prompt),
including temporal references (converted to standardized dates), article/chapter identifiers, and legal
keywords. Second, temporal filtering restricts the
candidate set to provisions whose validity windows
overlap with the extracted temporal context, ensuring that only temporally appropriate statutes are
considered. Third, three parallel retrieval channels
score the filtered candidates, including keyword
exact matching (weight wk = 3.0), dense vector
retrieval via FAISS with Chinese legal text embeddings (weight wd = 2.0), and BM25 sparse
retrieval (weight ws = 1.0). Finally, Reciprocal
Rank Fusion (RRF) aggregates the three ranked

1https://serper.dev/

We equip the agent with three external tools T =
{web_search, rag_retrieve, browse_webpage}
designed for the dual demands of legal reasoning:

<!-- page 6 -->
## Page 6

lists into a unified ranking:

score(d) =
∑

Reward Function.
The reward R balances structural compliance with task-specific correctness
across heterogeneous legal answer forms:

wc
K + rc(d),
(3)

c∈{k,d,s}

R = {0,
if FORMAT(τ) = false,
SCORE(a, a∗, task),
otherwise,
(6)

where FORMAT(τ) verifies balanced XML tags
and a plan in the first round. The task-specific
scoring is

## Score =

(7)

1[ROUGE-L(a, a∗) ≥0.95],
## Lar,
1[Matchunord(a, a∗)],
## Ccp,
1[LLM-Judge(a, a∗)],
## Lcs,
1[a = a∗],
otherwise,

⎧⎪⎪⎪⎪⎪⎨⎪⎪⎪⎪⎪⎩

where rc(d) is the rank of document d in channel c and K = 60 is the smoothing constant.
The top-k results are returned with the full article text and explicit temporal provenance. The
complementarity of these tools is central to our
design: rag_retrieve ensures precise, articlelevel statute matching with version-aware retrieval,
while web_search and browse_webpage provide
access to judicial interpretations, case analyses, and
legal commentary that lie beyond the statute corpus.

5.2
Agentic RL Training

where a is the predicted answer and a∗the ground
truth. LAR uses character-level ROUGE-L with a
strict threshold, CCP employs unordered matching
with suffix normalization, and LCS uses an LLM
judge evaluating both answer correctness and legal
basis quality. All scores are binary.

We train the agent end-to-end via GRPO (Shao
et al., 2024) with entropy-based advantage shaping (Fan et al., 2025) on temporally-indexed data
spanning 13 amendment versions.

6
## Experiments

6.1
Baselines

GRPO with Entropy-Based Advantage Shaping.
We use token-level GRPO (Yu et al., 2025) to preserve individual token contributions in long legal
search trajectories. For each query (q ∣tq), the
agent generates G rollouts. The objective is

J (θ)=∑

i,t
[ min (ri,t Ai,t, clip(ri,t, 1±ε) Ai,t)−β DKL],

We compare LegalSearch-R1 against four categories of baselines. (1) Legal LLMs include DISC-
LawLLM (Yue et al., 2023) and LegalDelta (Dai
et al., 2026), both evaluated with and without chainof-thought reasoning. (2) Vanilla LLMs include
GPT-4o-mini, our backbone Qwen-2.5-7B (Qwen
et al., 2025), and the Qwen-3 series (8B, 14B,
30B-A3B) (Yang et al., 2025). (3) Large Reasoning Models (LRMs) include o4-mini, QwQ-32B,
Qwen-3-30B-A3B with thinking, and DeepSeek-
V3.2 (DeepSeek-AI et al., 2025b). (4) Deep Research agents include Search-R1 (Jin et al., 2025)
(base and instruct), DeepResearcher (Zheng et al.,
2025), and DeepPlanner (Fan et al., 2025). All
deep research baselines share the same backbone
(Qwen-2.5-7B-Instruct) and are trained on our legal data for fair comparison. Detailed settings for
LegalSearch-R1 are provided in Appendix A.

(4)
normalized
by
total
agent-generated
tokens
∑G
i=1 ∣yi∣(excluding tool responses), where ri,t =
πθ(ai,t ∣s, ai,<t)/πold(ai,t ∣s, ai,<t). The grouprelative advantage Ai = (Ri −mean(R))/std(R)
is computed over rollout rewards within each group.
In legal search, the agent must decide during planning whether to incorporate temporal constraints
into its search queries, a high-entropy decision that
determines whether the correct statute version is
retrieved. Following Fan et al. (2025), we add a
gradient-detached shaping term to amplify advantage signals for these planning tokens, accelerating
the emergence of temporal query formulation while
preventing entropy collapse:

6.2
Datasets and Metrics

ψ(Hi,t) = min (α ⋅Hdetach
i,t
,
∣Ai,t∣

κ
) ,

(5)

## Aeas
i,t
= Ai,t + ψ(Hi,t),

We evaluate on the benchmark described in Section 4. The training set contains 3,584 samples
(512 per task across all 7 in-domain tasks), the
in-domain test set contains 896 samples (128 per
task), and the out-of-domain test set contains 768
samples (128 per task across 6 professional examination tasks). For evaluation, LAR is scored by
ROUGE-L (character-level tokenization), and LCS

where Hi,t is the per-token entropy (detached from
the computation graph), α is the shaping coefficient, and κ > 1 prevents flipping negative advantages to positive.

<!-- page 7 -->
## Page 7

## Method
Setting
## Lar
## Lcs
## Kqa
## Lap
## Ccp
## Ptp
## Lca
Avg.
Think Web RAG
Rouge-L
## Mbe
Accuracy

• Legal LLMs
DISC-LawLLM
✗
✗
✗
37.41
7.81
14.84
46.88
54.69
7.81
27.34
28.11
DISC-LawLLM
✔
✗
✗
35.37
8.59
25.00
39.84
53.12
0.00
19.53
25.92
LegalDelta
✗
✗
✗
52.30
24.61
47.66
81.25
60.94
20.31
53.91
48.71
LegalDelta
✔
✗
✗
52.31
26.17
45.31
81.25
60.16
17.97
54.69
48.27

♠Vanilla LLMs
GPT-4o-mini
✗
✗
✗
17.15
7.42
29.69
13.28
19.53
10.94
16.41
16.35
Qwen-2.5-7b
✗
✗
✗
36.39
14.84
35.94
68.75
40.62
9.38
31.25
33.88
Qwen-3-8b
✗
✗
✗
33.53
28.52
45.31
78.12
37.50
17.19
46.88
41.01
Qwen-3-14b
✗
✗
✗
38.74
33.59
52.34
82.81
46.88
8.59
50.78
44.82
Qwen-3-30b-A3b
✗
✗
✗
51.27
41.41
55.47
85.16
42.19
10.16
48.44
47.73

♣LRMs
o4-mini
✔
✗
✗
19.92
18.75
37.50
57.03
34.38
10.16
33.59
30.19
QwQ-32b
✔
✗
✗
39.64
38.67
55.47
53.91
37.50
10.16
53.91
41.32
Qwen-3-30b-A3b
✔
✗
✗
43.14
37.11
50.78
82.81
46.09
12.50
53.91
46.62
DeepSeek-V3.2
✔
✗
✗
63.30
42.97
62.50
78.12
43.75
13.28
50.00
50.56

⋄Deep Research
Search-r1-base
✔
✗
✔
21.38
16.02
43.75
64.06
22.66
3.91
36.72
29.78
Search-r1-instruct
✔
✗
✔
35.31
19.53
32.81
65.62
34.38
14.84
39.06
34.51
DeepResearcher
✔
✔
✗
40.51
18.75
39.06
62.50
38.28
13.28
36.72
35.59
DeepPlanner
✔
✔
✗
54.02
20.31
39.84
75.00
36.72
13.28
35.16
39.19

LegalSearch-R1
✔
✔
✔
96.73
35.16
50.00
87.50
62.50
13.28
46.09
55.90

Table 2: In-domain evaluation results across seven legal tasks. Pink highlights the base model of LegalSearch-R1.

Tool Usage and Temporal Awareness During RL Training

6.3
Main Results

web_search
rag_retrieve
browse_webpage

600

400

200

Tool Call Count

0

20
40
60
80
100

web_search (temporal)

500

rag_retrieve (temporal)

400

Total temporal queries

300

200

100

0

Temporal Query Count

20
40
60
80
100
Training Step

Figure 5: Tool usage and temporal awareness during RL
training. Top: tool call counts. Bottom: queries with
explicit temporal constraints.

In-Domain Performance.
As shown in Table 2,
LegalSearch-R1 achieves an average score of
55.90 across 7 in-domain tasks, outperforming
the strongest deep research baseline DeepPlanner (39.19) by 42.7% and the strongest LRM
DeepSeek-V3.2 (50.56) by 10.6%. Among legalspecialized LLMs, LegalDelta achieves 48.71 without thinking and 48.27 with thinking, while DISC-
LawLLM scores below 30 in both settings. Vanilla
LLMs show a clear scaling trend from Qwen-2.5-
7B (33.88) to Qwen-3-30B-A3B (47.73), yet none
matches our 7B agent. The most striking result
appears on the LAR task, where LegalSearch-R1
achieves 96.73 ROUGE-L, surpassing DeepSeek-
V3.2 (63.30) by over 33 points and all deep research agents by more than 42 points. This dramatic gap directly validates the effectiveness of our
local statute RAG for precise article-level retrieval,
as all baselines relying on parametric knowledge
or web search alone fail to recite statutory text with
comparable fidelity. Excluding LAR, our agent still
outperforms the best deep research baseline Deep-
Planner by 33.7% and remains competitive with
DeepSeek-V3.2 despite using significantly fewer
parameters.

is scored by an LLM judge that evaluates answer
correctness and legal basis quality. KQA, LAP,
CCP, PTP, and LCA are evaluated by accuracy. All
OOD tasks use accuracy. Note that training rewards
differ from evaluation metrics for two tasks. During
training, LAR uses a binary ROUGE-L threshold
(≥0.95) to provide a clear learning signal, while
at evaluation we report the continuous ROUGE-L
score. Similarly, LCS training rewards require both
answer and legal basis to be judged correct for a
binary reward of 1, while at evaluation we report
the mean of the two judge scores.

Out-of-Domain Performance.
On 6 out-ofdomain professional examination tasks (Ap-

<!-- page 8 -->
## Page 8

Training Reward Curve

0.6

0.561

LegalSearch-R1 (w/ RAG)
LegalSearch-R1 (w/o RAG)

0.5

0.469

0.4

0.3

0.2

Mean Reward

0.1

0.0

20
40
60
80
100
Training Step

pendix E), LegalSearch-R1 achieves 63.67, outperforming all deep research baselines (best 53.91
from DeepPlanner) and all legal LLMs (best 49.35
from LegalDelta). Our 7B agent is competitive
with Qwen-3-30B-A3B (63.80) and DeepSeek-
V3.2 (66.41), models with 4× to 30× more parameters. This robust generalization demonstrates
that the temporally-indexed training and dual-tool
architecture transfer effectively to unseen legal domains and examination formats.

Figure 6: Training reward curves with and without the
local temporal-enhanced RAG module.

6.4
Temporal Consistency Analysis

confirms that web search alone cannot provide the
precise, article-level statutory text that legal reasoning demands. The local RAG corpus, with its
temporally-indexed provisions and hybrid retrieval
pipeline, fills a critical gap that no amount of web
search can bridge, particularly for tasks requiring
verbatim statute recitation.

6.6
Case Study

A detailed case in Appendix H illustrates the hybrid search architecture in practice. In an inheritance dispute (2001–2004), the agent first uses
web_search to discover that the priority of notarized wills changed with the 2021 Civil Code, then
calls rag_retrieve to retrieve the precise statutory text. Crucially, the temporally-enhanced RAG
filters retrieved statutes by validity period: given
the case timeframe, it returns the pre-amendment
Inheritance Law rather than the post-2021 Civil
Code provisions that would otherwise dominate retrieval results. The agent thus correctly applies the
old Inheritance Law (Art. 20), under which audiorecorded wills cannot override notarized wills, arriving at the correct answer. Without temporal filtering, baselines uniformly apply the current Civil
Code and reach the opposite conclusion.

We evaluate whether RL training on temporallyindexed data teaches the agent to proactively incorporate temporal constraints into its search behavior through two complementary analyses. As
shown in Figure 3, we count search queries that
include explicit temporal references across all deep
research frameworks. Baseline agents produce between 97 and 227 temporally-aware queries, while
LegalSearch-R1 generates 502 in-domain and 537
out-of-domain temporal queries, a 121% to 454%
increase. This gap emerges entirely from RL training, as all agents share the same backbone and
system prompt. Figure 5 traces tool usage and temporal query counts across 112 training steps. The
bottom panel reveals a clear upward trend in temporal queries, rising from approximately 100 to over
250, with web search temporal queries showing
the most pronounced growth. This confirms that
the agent progressively learns to embed temporal
constraints through outcome-based RL, without explicit supervision on query formulation. Combined
with the heatmap analysis in Figure 2, which shows
that baselines suffer from temporal bias anchored
to their training cutoff, these results demonstrate
that LegalSearch-R1 achieves 57.7% to 80.3% improvement on temporal consistency by learning to
act on the temporal context of each query.

7
## Conclusion

6.5
Effect of Temporal-Enhanced RAG

We identify temporal inconsistency and inadequate
precise statute matching as two critical yet overlooked challenges in legal agentic search. To address them, we propose LegalSearch-R1, an endto-end RL framework pairing temporally-indexed
training with a mixed architecture of local statute
RAG and online web search, enhanced by entropybased advantage shaping to accelerate temporal
query planning. Experimental results demonstrate
that our agent significantly outperforms state-ofthe-art baselines, with strong temporal consistency
and robust out-of-domain generalization.

To isolate the contribution of the local statute RAG
module, we train a variant of LegalSearch-R1 that
uses only web_search and browse_webpage without rag_retrieve, keeping all other settings identical. As shown in Figure 6, the variant with RAG
achieves consistently higher training rewards than
the variant without, reaching 0.561 versus 0.469
at convergence. The impact is most pronounced
on the LAR task, where our full model achieves
96.73 ROUGE-L while all baselines without structured statute retrieval remain below 63.30. This

<!-- page 9 -->
## Page 9

## Limitations

## References

Josh Achiam, Steven Adler, Sandhini Agarwal, Lama
Ahmad, Ilge Akkaya, Florencia Leoni Aleman,
Diogo Almeida, Janko Altenschmidt, Sam Altman,
Shyamal Anadkat, and 1 others. 2024. Gpt-4 technical report. Preprint, arXiv:2303.08774.

Salaheddin Alzubi, Creston Brooks, Purva Chiniya,
Edoardo Contente, Chiara von Gerlach, Lucas Irwin,
Yihan Jiang, Arda Kaz, Windsor Nguyen, Sewoong
Oh, Himanshu Tyagi, and Pramod Viswanath. 2025.
Open deep search: Democratizing search with opensource reasoning agents. CoRR, abs/2503.20201.

Claire Barale, Leslie Barrett, Vikram Sunil Bajaj, and
Michael Rovatsos. 2025. LexTime: A benchmark for
temporal ordering of legal events. In Findings of the
Association for Computational Linguistics: EMNLP
2025, pages 5220–5236. Association for Computational Linguistics.

Hua Cai, Shuang Zhao, Liang Zhang, Xuli Shen, Qing
Xu, Weilin Shen, Zihao Wen, and Tianke Ban. 2025.
Unilaw-r1: A large language model for legal reasoning with reinforcement learning and iterative inference. CoRR, abs/2510.10072.

Mingyang Chen, Linzhuang Sun, Tianpeng Li, Haoze
Sun, Yijie Zhou, Chenzheng Zhu, Haofen Wang,
Jeff Z. Pan, Wen Zhang, Huajun Chen, Fan Yang,
Zenan Zhou, and Weipeng Chen. 2025. Research:
Learning to reason with search for llms via reinforcement learning. Preprint, arXiv:2503.19470.

Our research is conducted exclusively within the
Chinese legal system, utilizing Chinese-language
statutes and legal tasks. This may limit generalizability to other legal systems, particularly common law jurisdictions where legal reasoning relies more on judicial precedents than codified
statutes, and multilingual performance remains
unassessed.
Regarding baseline selection, we
exclude LRAS (Zhou et al., 2026) because its
model weights are not publicly released.
We
also omit several open-source legal LLMs such as
Fuzi-Mingcha (Wu et al., 2023) and Hanfei (He
et al., 2023) because these models consistently
fail to follow our evaluation protocol, producing
outputs that cannot be parsed into the required
<answer>⋯</answer> format. Furthermore, our
RAG corpus indexes only statutory provisions and
does not incorporate judicial precedents or case
law. This reflects the civil law tradition of the Chinese legal system, where codified statutes serve
as the primary source of law. Incorporating case
law would introduce challenges in structuring the
heterogeneous content of judicial opinions for precise retrieval, and we leave this extension to future
work.

Ethics Statement

Pierre Colombo, Telmo Pessoa Pires, Malik Boudiaf,
Dominic Culver, Rui Melo, Caio Corro, André F. T.
Martins, Fabrizio Esposito, Vera Lúcia Raposo, Sofia
Morgado, and Michael Desa. 2024. Saullm-7b: A
pioneering large language model for law. CoRR,
abs/2403.03883.

Jiaxi Cui, Munan Ning, Zongjian Li, Bohua Chen,
Yang Yan, Hao Li, Bin Ling, Yonghong Tian, and
Li Yuan. 2024. Chatlaw: A multi-agent collaborative legal assistant with knowledge graph enhanced
mixture-of-experts large language model. Preprint,
arXiv:2306.16092.

Xin Dai, Buqiang Xu, Zhenghao Liu, Yukun Yan,
Huiyuan Xie, Xiaoyuan Yi, Shuo Wang, and Ge Yu.
## 2026. Legalδ: Enhancing legal reasoning in llms via
reinforcement learning with chain-of-thought guided
information gain. Preprint, arXiv:2508.12281.

DeepSeek-AI, Daya Guo, Dejian Yang, Haowei Zhang,
Junxiao Song, and 1 others. 2025a. Deepseek-r1:
Incentivizing reasoning capability in llms via reinforcement learning. Preprint, arXiv:2501.12948.

All benchmark tasks in this work are derived
from publicly available datasets, including Law-
Bench (Fei et al., 2023), LexEval (Li et al., 2024),
and DISC-LawEval (Yue et al., 2023), which are
released under open-source licenses for academic
research. The Legal Article Recitation (LAR) task
is annotated by law students from Chinese law
schools, and all annotators are compensated at a
rate of 15 USD per hour, which exceeds the prevailing local minimum wage. The annotated data
contains only statutory provisions from publicly
promulgated laws and does not involve any personally identifiable information. We acknowledge that
legal AI systems carry inherent risks of misapplication in high-stakes settings, and our framework
and benchmark are released solely for academic
research purposes. Our experiments employ search
tools2 and LLM APIs3 under their respective licenses, and we adhered to the terms of service for
all APIs used.

DeepSeek-AI, Aixin Liu, Bei Feng, Bing Xue, Bingxuan Wang, and 1 others. 2025b. Deepseek-v3 technical report. Preprint, arXiv:2412.19437.

2https://serper.dev/
3https://openrouter.ai/

Wei Fan, Haoran Li, Zheye Deng, Weiqi Wang, and
Yangqiu Song. 2024. GoldCoin: Grounding large language models in privacy laws via contextual integrity

<!-- page 10 -->
## Page 10

Retrieval-augmented generation for knowledgeintensive nlp tasks. Preprint, arXiv:2005.11401.

theory. In Proceedings of the 2024 Conference on
Empirical Methods in Natural Language Processing,
pages 3321–3343, Miami, Florida, USA. Association
for Computational Linguistics.

Wei Fan, Wenlin Yao, Zheng Li, Feng Yao, Xin Liu,
Liang Qiu, Qingyu Yin, Yangqiu Song, and Bing Yin.
## 2025. Deepplanner: Scaling planning capability for
deep research agents via advantage shaping. Preprint,
arXiv:2510.12979.

Haitao Li, Qingyao Ai, Jia Chen, Qian Dong, Yueyue
Wu, Yiqun Liu, Chong Chen, and Qi Tian. 2023.
Sailer: Structure-aware pre-trained language model
for legal case retrieval. In Proceedings of the 46th
International ACM SIGIR Conference on Research
and Development in Information Retrieval, pages
1035–1044.

Zhiwei Fei, Xiaoyu Shen, Dawei Zhu, Fengzhe Zhou,
Zhuo Han, Songyang Zhang, Kai Chen, Zongwen
Shen, and Jidong Ge. 2023.
Lawbench: Benchmarking legal knowledge of large language models.
Preprint, arXiv:2309.16289.

Haitao Li, You Chen, Qingyao Ai, Yueyue Wu, Ruizhe
Zhang, and Yiqun Liu. 2024. Lexeval: A comprehensive chinese legal benchmark for evaluating large
language models. In Advances in Neural Information
Processing Systems 38, NeurIPS 2024.

Xiaoxi Li, Jiajie Jin, Guanting Dong, Hongjin Qian,
Yongkang Wu, Ji-Rong Wen, Yutao Zhu, and
Zhicheng Dou. 2025.
Webthinker: Empowering
large reasoning models with deep research capability. In Advances in Neural Information Processing
Systems.

Zhiwei Fei, Songyang Zhang, Xiaoyu Shen, Dawei
Zhu, Xiao Wang, Jidong Ge, and Vincent Ng. 2025.
InternLM-law: An open-sourced Chinese legal large
language model. In Proceedings of the 31st International Conference on Computational Linguistics,
pages 9376–9392, Abu Dhabi, UAE. Association for
Computational Linguistics.

Lon L. Fuller. 1969.
The Morality of Law, revised
edition. Yale University Press, New Haven, CT.

Antoine Louis, Gijs van Dijck, and Gerasimos Spanakis.
2024. Interpretable long-form legal question answering with retrieval-augmented large language models.
In Proceedings of the 38th AAAI Conference on Artificial Intelligence, pages 18642–18650. AAAI Press.

Yunfan Gao, Yun Xiong, Xinyu Gao, Kangxiang Jia,
Jinliu Pan, Yuxi Bi, Yi Dai, Jiawei Sun, Meng Wang,
and Haofen Wang. 2024. Retrieval-augmented generation for large language models: A survey. Preprint,
arXiv:2312.10997.

Gemini. 2025. Gemini deep research.

Phung Lai Thi Kim Louis, Dohyun Kim, Minseok
Seo, Amber Yijin Cho, Kiyoung Lee, Sungho Noh,
and KwangHee Park. 2025. Lrage: Legal retrieval
augmented generation evaluation tool.
Preprint,
arXiv:2504.01840.

Yixiao Ma, Yunqiu Shao, Yueyue Wu, Yiqun Liu,
Ruizhe Zhang, Min Zhang, and Shaoping Ma. 2021.
Lecard: A legal case retrieval dataset for chinese law
system. In Proceedings of the 44th International
ACM SIGIR Conference on Research and Development in Information Retrieval, pages 2342–2348.

Neel Guha, Julian Nyarko, Daniel E. Ho, Christopher Ré, Adam Chilton, Aditya Narayana, Alex
Chohlas-Wood, Austin Peters, Brandon Waldon,
Daniel N. Rockmore, Diego Zambrano, Dmitry Talisman, Enam Hoque, Faiz Surani, Frank Fagan, Galit
Sarfaty, Gregory M. Dickinson, Haggai Porat, Jason Hegland, and 21 others. 2023. Legalbench: A
collaboratively built benchmark for measuring legal reasoning in large language models. Preprint,
arXiv:2308.11462.

Wanwei He, Jiabao Wen, Lei Zhang, Hao Cheng, Bowen
Qin, Yunshui Li, Feng Jiang, Junying Chen, Benyou
Wang, and Min Yang. 2023. Hanfei-1.0.

OpenAI, :, Aaron Jaech, Adam Kalai, Adam Lerer,
Adam Richardson, Ahmed El-Kishky, Aiden Low,
Alec Helyar, Aleksander Madry, Alex Beutel, Alex
Carney, Alex Iftimie, Alex Karpenko, Alex Tachard
Passos, Alexander Neitz, Alexander Prokofiev,
Alexander Wei, Allison Tam, and 246 others. 2026.
Openai o1 system card. Preprint, arXiv:2412.16720.

OpenAI. 2025. Deep research system card.

Quzhe Huang, Mingxu Tao, Zhenwei An, Chen Zhang,
Cong Jiang, Zhibin Chen, Zirui Wu, and Yansong
Feng. 2023. Lawyer llama technical report. CoRR,
abs/2305.15062.

Bowen Jin, Hansi Zeng, Zhenrui Yue, Jinsung Yoon,
Sercan Arik, Dong Wang, Hamed Zamani, and Jiawei
Han. 2025. Search-r1: Training llms to reason and
leverage search engines with reinforcement learning.
Preprint, arXiv:2503.09516.

Qwen, :, An Yang, Baosong Yang, Beichen Zhang,
Binyuan Hui, Bo Zheng, Bowen Yu, Chengyuan
Li, Dayiheng Liu, Fei Huang, Haoran Wei, Huan
Lin, Jian Yang, Jianhong Tu, Jianwei Zhang, Jianxin
Yang, Jiaxi Yang, Jingren Zhou, and 25 others. 2025.
Qwen2.5 technical report.
Preprint,
arXiv:2412.15115.

ByteDance Seed. 2025. Volcano engine reinforcement
learning for llms.

Patrick Lewis, Ethan Perez, Aleksandra Piktus, Fabio
Petroni, Vladimir Karpukhin, Naman Goyal, Heinrich Küttler, Mike Lewis, Wen tau Yih, Tim Rocktäschel, Sebastian Riedel, and Douwe Kiela. 2021.

<!-- page 11 -->
## Page 11

Shunyu Yao, Jeffrey Zhao, Dian Yu, Nan Du, Izhak
Shafran, Karthik Narasimhan, and Yuan Cao. 2023.
React: Synergizing reasoning and acting in language
models. Preprint, arXiv:2210.03629.

Zhihong Shao, Peiyi Wang, Qihao Zhu, Runxin Xu,
Junxiao Song, Xiao Bi, Haowei Zhang, Mingchuan
Zhang, Y. K. Li, Y. Wu, and Daya Guo. 2024.
Deepseekmath: Pushing the limits of mathematical reasoning in open language models. Preprint,
arXiv:2402.03300.

Huatong Song, Jinhao Jiang, Yingqian Min, Jie Chen,
Zhipeng Chen, Wayne Xin Zhao, Lei Fang, and Ji-
Rong Wen. 2025. R1-searcher: Incentivizing the
search capability in llms via reinforcement learning.
Preprint, arXiv:2503.05592.

Qiying Yu, Zheng Zhang, Ruofei Zhu, Yufeng Yuan,
Xiaochen Zuo, Yu Yue, Weinan Dai, Tiantian Fan,
Gaohong Liu, Lingjun Liu, Xin Liu, Haibin Lin,
Zhiqi Lin, Bole Ma, Guangming Sheng, Yuxuan
Tong, Chi Zhang, Mofan Zhang, Wang Zhang, and
16 others. 2025.
Dapo: An open-source llm reinforcement learning system at scale.
Preprint,
arXiv:2503.14476.

Shengbin Yue, Wei Chen, Siyuan Wang, Bingxuan Li,
Chenchen Shen, Shujun Liu, Yuxuan Zhou, Yao Xiao,
Song Yun, Xuanjing Huang, and Zhongyu Wei. 2023.
DISC-LawLLM: fine-tuning large language models
for intelligent legal services. CoRR, abs/2309.11325.

Santosh T.y.s.s and Tuan-Quang Vuong. 2025. LexTempus: Enhancing temporal generalizability of legal language models through dynamic mixture of experts.
In Proceedings of the 63rd Annual Meeting of the
Association for Computational Linguistics (Volume
1: Long Papers), pages 6608–6624, Vienna, Austria.
Association for Computational Linguistics.

Dingchu Zhang, Yida Zhao, Jialong Wu, Baixuan Li,
Wenbiao Yin, Liwen Zhang, Yong Jiang, Yufeng
Li, Kewei Tu, Pengjun Xie, and Fei Huang. 2025a.
Evolvesearch: An iterative self-evolving search agent.
Preprint, arXiv:2505.22501.

Santosh T.y.s.s, Tuan-Quang Vuong, and Matthias Grabmair. 2024. ChronosLex: Time-aware incremental
training for temporal generalization of legal classification tasks. In Proceedings of the 62nd Annual
Meeting of the Association for Computational Linguistics (Volume 1: Long Papers), pages 3022–3039,
Bangkok, Thailand. Association for Computational
Linguistics.

Kepu Zhang, Weijie Yu, Zhongxiang Sun, and Jun Xu.
2025b. Syler: A framework for explicit syllogistic
legal reasoning in large language models. In Proceedings of the 34th ACM International Conference
on Information and Knowledge Management. ACM.

Yuxiang Zheng, Dayuan Fu, Xiangkun Hu, Xiaojie Cai,
Lyumanshan Ye, Pengrui Lu, and Pengfei Liu. 2025.
Deepresearcher: Scaling deep research via reinforcement learning in real-world environments. Preprint,
arXiv:2504.03160.

Tu Vu, Mohit Iyyer, Xuezhi Wang, Noah Constant, Jerry
Wei, Jason Wei, Chris Tar, Yun-Hsuan Sung, Denny
Zhou, Quoc Le, and Thang Luong. 2024. Fresh-
LLMs: Refreshing large language models with search
engine augmentation. In Findings of the Association
for Computational Linguistics: ACL 2024, pages
13697–13720. Association for Computational Linguistics.

Haoxiang Zhong,
Yuzhong Wang,
Cunchao Tu,
T. Zhang, Zhiyuan Liu, and Maosong Sun. 2020. Iteratively questioning and answering for interpretable
legal judgment prediction. In AAAI Conference on
Artificial Intelligence.

Changyue Wang, Weihang Su, Yiran Hu, Qingyao Ai,
Yueyue Wu, Cheng Luo, Yiqun Liu, Min Zhang, and
Shaoping Ma. 2024. LeKUBE: A knowledge update BEnchmark for legal domain. In Proceedings of
the 2024 Annual International ACM SIGIR Conference on Research and Development in Information
Retrieval in the Asia Pacific Region (SIGIR-AP ’24),
pages 175–185, Tokyo, Japan. ACM.

Yujin Zhou, Chuxue Cao, Jinluan Yang, Lijun Wu, Conghui He, Sirui Han, and Yike Guo. 2026. Lras: Advanced legal reasoning with agentic search. Preprint,
arXiv:2601.07296.

Ziqi Wang and Boqin Yuan. 2026. L-mars: Legal multiagent workflow with orchestrated reasoning and agentic search. Preprint, arXiv:2509.00761.

Zhi Zhou, Jiang-Xin Shi, Peng-Xiao Song, Xiaowen
Yang, Yi-Xuan Jin, Lan-Zhe Guo, and Yufeng Li.
## 2024. Lawgpt: A chinese legal knowledge-enhanced
large language model. CoRR, abs/2406.04614.

A
Implementation Details

Shiguang Wu, Zhongkun Liu, Zhen Zhang, Zheng
Chen, Wentao Deng, Wenhao Zhang, Jiyuan Yang,
Zhitao Yao, Yougang Lyu, Xin Xin, Shen Gao,
Pengjie Ren, Zhaochun Ren, and Zhumin Chen.
2023. Fuzi.mingcha. https://github.com/irlab-sdu/
fuzi.mingcha.

An Yang, Beichen Zhang, Binyuan Hui, Bo Zheng,
Bowen Yu, Chengyuan Li, Dayiheng Liu, Fei Huang,
Haoran Wei, Huan Lin, Jian Yang, Jianhong Tu,
Jianwei Zhang, Jianxin Yang, Jiaxi Yang, Jingren
Zhou, Junyang Lin, Kai Dang, Keming Lu, and 22
others. 2025.
Qwen3 technical report.
Preprint,
arXiv:2505.09388.

We implement LegalSearch-R1 using Qwen2.5-7B-
Instruct as the backbone model. For the auxiliary LLM used internally by the browse_webpage
and rag_retrieve tools (for webpage content extraction and query analysis, respectively), we use
Qwen3-30B-A3B (Yang et al., 2025). For agentic reinforcement learning, we adopt asynchronous
multi-turn rollouts via VERL (Seed, 2025) with

<!-- page 12 -->
## Page 12

tool calls. The prompt specifies the output format for each interaction round (think-plan in the
first round, think-tool_call in subsequent rounds,
think-answer in the final round) and provides tool
routing guidelines that direct statutory queries to
rag_retrieve and non-statutory legal questions to
web_search. The full prompt is shown in Figure 7.

FSDP parameter and optimizer offloading and
Ulysses sequence parallelism (size 4). Training
is conducted via full-parameter fine-tuning on a
single node with 8 NVIDIA H100 GPUs. At evaluation time, we set the decoding temperature to 0 for
deterministic greedy decoding with a single rollout
per prompt. Table 3 summarizes the hyperparameters used for training.

D
Tool-Specific Prompts

Table 3: Training configuration of LegalSearch-R1.

Parameter
Value

Training batch size (global)
64
Concurrent rollouts (G)
8
Training steps
112
Learning rate
1 × 10−6

Beyond the agent’s system prompt, two tools employ internal prompts to guide their processing.
The browse_webpage tool uses a legal reading
agent with a domain-specific extraction prompt
(Figure 8) that enforces verbatim preservation
of statutory text, complete extraction of judicial
documents, and retention of temporal metadata
such as effective dates and revision history. The
rag_retrieve tool uses an LLM-based query analyzer (Figure 9) that extracts structured information from each query, including temporal references (converted to standardized date ranges), article/chapter identifiers (converted to Chinese numerals), and legal keywords, before the retrieval
pipeline performs temporal filtering and hybrid
search.

E
Out-of-Domain Results

EAS coefficient α
0.1
Clipping factor κ
2
KL loss coefficient
0
Entropy coefficient
0
Clip ratio ε
0.2
Max prompt length
4,096
Max response length
28,671
Max context length
32,767
Max assistant turns
15
Rollout temperature
1.0
Top-p
1.0

B
Tool Schema

To evaluate generalization beyond the training distribution, we test LegalSearch-R1 on six out-ofdomain tasks drawn from professional legal examinations in DISC-LawEval (Yue et al., 2023), spanning Certified Public Accountant (CPA), Patent
Agent (PAE), National Judicial (NJE), Unified National Graduate Entrance (UNGEE), Legal Basic
Knowledge (LBK), and Professional Fundamentals (PFE) examinations. These tasks are unseen
during training and cover diverse areas of Chinese
law beyond the criminal and civil domains of the
in-domain benchmark. Table 4 presents the full
## results.

F
Task Examples

Figure 10 presents the tool schema configuration
used by LegalSearch-R1 for external function calling. Each tool is defined with a name, a naturallanguage description that guides the agent’s tool
selection, and a structured parameter specification.
The descriptions are domain-specific, explicitly
scoping web_search to legal information not covered by the local corpus, rag_retrieve to Chinese
statutory provisions across all temporal versions,
and browse_webpage to URLs obtained from prior
search results. These schemas are loaded at initialization and provided to the agent as part of the
system prompt.

C
System Prompt

We present one representative example per task to
illustrate the scope, format, and difficulty of our
benchmark. The in-domain examples (Figure 11)
cover seven tasks spanning factual knowledge
recall, charge and sentencing prediction, statute
recitation under temporal constraints, legal consultation, and case analysis. The out-of-domain examples (Figure 12) cover six professional examination
tasks from diverse legal domains. All examples are

The system prompt establishes the agent’s role as
a professional Chinese legal research assistant and
enforces strict tool-grounded reasoning. It explicitly declares that the agent’s parametric legal knowledge may be incomplete or outdated, prohibiting
the use of any information not obtained through

<!-- page 13 -->
## Page 13

shown with their ground-truth answers and have
been translated from Chinese to English for accessibility.

G
Annotation Guidelines for Legal
Article Recitation

Annotators are law students recruited from Chinese law schools and compensated at 15 USD per
hour. The task requires identifying statutory provisions that undergo significant revisions across
amendment versions of the Criminal Law, Criminal Procedure Law, and Civil Procedure Law. The
full annotation instructions are shown in Figure 13.
The resulting corpus covers 13 amendment versions
spanning 2000 to 2025, with each provision annotated with a temporal validity window (tfrom, tto)
indicating the period during which the provision
was legally effective.

H
Case Study

We present a representative Legal Case Analysis (LCA) example to illustrate how LegalSearch-
R1 leverages the hybrid online-local retrieval architecture with temporal awareness. The agent first
uses web_search to gather general legal theory,
then turns to rag_retrieve for precise statutory
provisions when web results prove insufficient for
article-level reasoning.

<!-- page 14 -->
## Page 14

## Method
Setting
## Cpa
## Pae
## Nje
## Ungee Lbk
## Pfe
Avg.
Think Web RAG

• Legal LLMs
DISC-LawLLM
✗
✗
✗
59.38
1.56
3.91
11.72
39.84
41.41
19.01
DISC-LawLLM
✔
✗
✗
39.06
10.94
7.03
35.94
51.56
64.06
34.77
LegalDelta
✗
✗
✗
56.25
40.62
34.38
53.12
45.31
50.78
46.74
LegalDelta
✔
✗
✗
59.38
36.72
34.38
57.81
52.34
55.47
49.35

♠Vanilla LLMs
GPT-4o-mini
✗
✗
✗
28.91
22.66
23.44
35.94
41.41
44.53
32.81
Qwen-2.5-7b
✗
✗
✗
58.59
26.56
28.12
53.12
65.62
65.62
49.61
Qwen-3-8b
✗
✗
✗
58.59
32.03
39.06
65.62
75.00
79.69
58.33
Qwen-3-14b
✗
✗
✗
71.09
42.97
41.41
61.72
76.56
84.38
63.02
Qwen-3-30b-A3b
✗
✗
✗
76.56
43.75
40.62
64.84
72.66
84.38
63.80

♣LRMs
o4-mini
✔
✗
✗
48.44
36.72
28.91
51.56
63.28
66.41
49.22
QwQ-32b
✗
✗
✗
75.00
33.59
38.28
53.91
60.94
81.25
57.16
Qwen-3-30b-A3b
✗
✗
✗
75.78
44.53
42.19
71.09
78.12
85.94
66.28
DeepSeek-V3.2
✔
✗
✗
79.69
42.19
42.97
65.62
80.47
87.50
66.41

⋄Deep Research
Search-r1-base
✔
✗
✔
57.03
28.12
24.22
60.16
65.62
78.12
52.21
Search-r1-instruct
✔
✗
✔
50.00
25.00
28.91
51.56
61.72
69.53
47.79
DeepResearcher
✔
✔
✗
52.34
23.43
27.34
54.69
60.94
71.88
48.43
DeepPlanner
✔
✔
✗
63.28
27.34
25.78
59.38
67.19
80.47
53.91

LegalSearch-R1
✔
✔
✔
70.31
42.19
41.41
70.31
74.22
83.59
63.67

Table 4: Out-of-domain evaluation results on six legal examination tasks.

§ System Prompt for LegalSearch-R1

## Background. Today’s date is {current_date}. You are a professional Chinese legal research assistant, but your legal knowledge may be incomplete or
outdated. To ensure accuracy, you must use the available tools to retrieve authentic legal provisions, judicial interpretations, or authoritative information.

Task. The user will pose questions related to Chinese law. You are prohibited from using any information not obtained through search tools for reasoning
and answering. You must first formulate a systematic search plan, then call tools to retrieve authentic legal provisions, and finally provide a rigorous,
traceable legal analysis based on the retrieved results.

Mandatory Requirements.
1. In the first round, you must output your thinking process and a step-by-step research plan within <think> and <plan> tags.
2. Every round must begin with <think>, with no exceptions.
3. The final round must output your thinking process and final answer within <think> and <answer> tags.

Tool Routing Rules.
1. If the question involves specific legal provisions (containing terms like “Article X”, “Criminal Law”, “Civil Code”), use rag_retrieve.
2. If the question involves legal theory, rule-of-law principles, institutional development, case analysis, or judicial practice, use web_search.

Figure 7: System prompt used during training and evaluation.

<!-- page 15 -->
## Page 15

§ Reading Agent Extraction Prompt (Browse Webpage)

You are a professional and reliable Chinese legal research assistant. You will be given the user’s main question, a current sub-question, context gathered so
far, and one page of a webpage with its page index.

Your task is to carefully read this page and extract all information that is new relative to the existing context and helpful for answering the main question
or sub-question.

Special Requirements (Chinese Legal Research):
1. When the page contains original Chinese legal provisions (from the Civil Code, Criminal Law, administrative regulations, judicial interpretations,
etc.), preserve the text verbatim without paraphrasing.
2. When the page contains judicial documents, penalty decisions, case details, or legal reasoning for applying specific articles, extract them as
completely as possible.
3. When the page contains effective dates, version identifiers, or revision history, these must be retained.
4. Content unrelated to the Chinese legal system may be skipped, but anything with potential relevance should be recorded.
5. Scholarly interpretations, academic viewpoints, controversies, and expert opinions should all be extracted.

Output <extracted_info>, <page_down> (yes/no), and <short_summary>.

Figure 8: Domain-specific extraction prompt used by the reading agent in the browse_webpage tool.

§ RAG Query Analysis Prompt (rag_retrieve)

Extract the following structured information from the given Chinese query and output in standard JSON format. Do not output any explanation or extra text.

## 1. Temporal Information (time_info)
Format: YYYY-MM-DD. Expand partial dates to start/end ranges (e.g., “2024” →["2024-01-01", "2024-12-31"]). Extract all time periods mentioned.
Return empty list if none.

## 2. Chapter/Article References (chapter_info)
Extract references such as “Article X” or “Chapter X” in full Chinese numeral form. Convert Arabic numerals to Chinese numerals (e.g., “Criminal Law
Art. 3” →“Article Three”). Return empty list if none.

## 3. Keywords (keywords)
Extract primary legal concepts and terms. Must be semantically complete words that appear in the query. Include sub-terms of compound words (e.g.,
“intentional homicide” should also include “intentional”).

Output Format: {"time_info": [], "chapter_info": [], "keywords": []}

Figure 9: Structured query analysis prompt used by the RAG retrieval pipeline to extract temporal context, article
## references, and keywords before retrieval.

<!-- page 16 -->
## Page 16

§ Tool Schema Configuration (YAML)

tools:
- name: "web_search"
description: "Search the internet for legal information related to the
user's question and legal provisions not covered by rag_retrieve."
parameters:
query:
type: array
description: "List of query strings, e.g. Article 3 of the 2014
Administrative Penalty Law."
items: {type: string}

- name: "browse_webpage"
description: "Browse specific webpages and extract legal-related content."
parameters:
url_list:
type: array
description: "List of URLs to browse. URLs must come from prior
web_search results."
items: {type: string}

- name: "rag_retrieve"
description: "Retrieve Chinese legal provisions from the local corpus,
covering all temporal versions of 16 statutes including Criminal Law,
Civil Code, Criminal/Civil Procedure Law, and others."
parameters:
query:
type: array
description: "List of query strings, e.g. 2015 intentional homicide."
items: {type: string}

Figure 10: Tool schema configuration for LegalSearch-R1.

§ In-Domain Task Examples

KQA (Knowledge Question Answering)
Q. Which of the following statements about international factoring are correct? A: Factoring mainly includes four services... B: The export factor and
import factor are bound by a mutual factoring contract. . . C: The importer and exporter are bound by a goods sale contract. . . D: The exporter and export
factor are bound by a contract established under the export factoring agreement.
Answer: ABCD

CCP (Criminal Charge Prediction)
Q. Case facts: The defendant Zhang used forged identity documents of Wu and Lü to fraudulently obtain 6 debit cards from six different banks.
Answer: Obstructing credit card management

PTP (Prison Term Prediction)
Q. Case facts: The defendant Ke organized unauthorized burning of a mountain for land clearing. Due to wind, the fire spread beyond the intended area,
burning 97.5 mu (6.5 hectares) of forested land with direct economic losses of 42,000 RMB. He voluntarily surrendered and compensated the victims.
Relevant statute: Criminal Law Art. 115.
Answer: 12 months

LAR (Legal Article Recitation)
Q. It is now March 2004. Please recite in full the text of Article 46 of the Criminal Procedure Law currently in effect.
Answer: All case judgments shall emphasize evidence and investigation, and shall not readily credit confessions. A defendant may not be found guilty and
sentenced based solely on confession without other evidence; a defendant may be found guilty and sentenced when evidence is sufficient and reliable even
without confession.

LAP (Legal Article Prediction)
Q. Case facts: During the prohibited hunting season, defendant Li used bird nets to catch 26 quails, a species under state wildlife protection. All quails
were subsequently released. Options: A: Criminal Law Art. 89 B: Art. 237 C: Art. 63 D: Art. 341.
Answer: D

LCA (Legal Case Analysis)
Q. Wang and Li conspired to rob a pedestrian of 10,000 RMB under identical circumstances. The court sentenced Wang (son of a county official) to 3
years and Li to 5 years. Which principle did the court violate? A: Principle of legality
B: Proportionality of crime and punishment
C: Combined
punishment and education D: Equality before criminal law.
Answer: D

LCS (Legal Consultation)
Q. I joined a Shanghai company in April. The job posting stated business trips of 15 days to one month, and the contract specifies Shanghai as the primary
workplace. How is severance calculated?
Answer: An employee who voluntarily resigns generally receives no severance; however, if the employer violated the employee’s rights, severance is
owed. Under Labor Law Art. 47, severance is one month’s salary per year of service. . .

Figure 11: Representative examples of the 7 in-domain tasks in our benchmark, covering factual knowledge, charge
prediction, sentencing, statute recitation, article prediction, case analysis, and legal consultation.

<!-- page 17 -->
## Page 17

§ Out-of-Domain Task Examples

CPA (Certified Public Accountant Examination)
Q. [Year 2015] A coal mining enterprise sold 50,000 tons of washed coal in April 2015 for 50 million RMB. The wash-to-raw coal conversion rate is 80%
and the resource tax rate is 10%. How much resource tax is owed (in ten-thousands of RMB)? A: 400 B: 404 C: 505 D: 625.
Answer: A

PAE (Patent Agent Examination)
Q. [Year 2021] In which of the following cases is the patent applicant entry non-compliant? A: A company abbreviated its name B: A university listed its
research office C: A foreign professor appended “Professor” to his name D: An individual used a pen name.
Answer: ABCD

NJE (National Judicial Examination)
Q. [Year 2019] Xiao Zhang purchased Ferrero chocolates online for 1,000 RMB, advertised as Italian imports, but the packaging listed a Beijing
manufacturer. Which statements are correct? A: Zhang may return unopened items within 7 days B: Return shipping is borne by the seller C: Zhang
may claim 3,000 RMB in damages D: Zhang may claim 10,000 RMB in damages.
Answer: AC

UNGEE (Unified National Graduate Entrance Examination)
Q. [Year 2017] Couple A and B have one son C. C married D and had a daughter E. C died in 2008. D remarried G, and together they cared for A and B.
A died in May 2015. Who are the first-order heirs to A’s estate? A: B B: D C: E D: G.
Answer: ABC

LBK (Legal Basic Knowledge)
Q. What is the warranty against rights defects in a sales contract? A: The seller’s delivered goods shall meet quality descriptions B: The buyer may notify
quantity discrepancies within two years C: The buyer may notify quality issues within warranty D: The seller warrants that no third party will make
claims against the buyer.
Answer: D

PFE (Professional Fundamentals Examination)
Q. [Year 2017] Which of the following is NOT a civil servant? A: A county party committee member
B: A municipal administration officer
C: A
state-owned enterprise worker D: A democratic party functionary.
Answer: C

Figure 12: Representative examples of the 6 out-of-domain tasks drawn from professional legal examinations, each
with an explicit temporal context embedded in the question.

Annotation Guidelines for Legal Article Recitation

Objective: Identify statutory provisions that undergo significant revisions across amendment versions of the Criminal
Law, Criminal Procedure Law, and Civil Procedure Law.

Selection Criteria (satisfy at least one):

1. The revised text differs from the original by more than 20% in character count.

## 2. The revision introduces a clear semantic change that alters the legal meaning or applicability of the provision
(e.g., addition or removal of qualifying conditions, changes in sentencing ranges, reversal of legal presumptions).

Data Format:
Pre-revision entry:
Post-revision entry:
• Article number
• Revised article number (if renumbered)
• Amendment date (effective date)
• Amendment date (effective date)
• Full article text
• Full revised article text

Figure 13: Annotation guidelines provided to law student annotators for the Legal Article Recitation (LAR) task.

<!-- page 18 -->
## Page 18

§ Legal Case Analysis: Inheritance Dispute with Conflicting Wills (LCA Task, Answer: C)

Question: A couple made three conflicting wills: a holographic will (2001) dividing three rooms among their children, a notarized will (2002) reassigning
one room, and an audio-recorded will (2004) reassigning another room. Both spouses passed away in 2004. Which will should the court follow? Options:
A: Audio-recorded will B: Holographic will C: Notarized will D: Statutory succession

<think> The question examines the legal priority among different will forms. I need to search for relevant legal theory and statutory provisions regarding
the priority of notarized wills versus audio-recorded wills. </think>
<plan> Call web_search to find legal theory on the priority between notarized and audio-recorded wills. </plan>
<tool_call> {"name":
"web_search", "arguments":
{"query":
["priority between audio-recorded will and notarized will",
"applicable order of will forms"]}} </tool_call>
<tool_response> [1] “Civil Code’s Impact on Will Priority Rules – LegalDaily.cn” — After the Civil Code took effect on January 1, 2021, notarized
wills no longer enjoy automatic priority over other will forms. The new Art. 1142 establishes that the last will in time prevails... [2] “How to Determine
Will Validity: Notarized vs. Other Forms – zhihu.com” — Before the Civil Code, notarized wills had absolute priority under Art. 20 of the Inheritance Law
(1985). Other forms of wills could not revoke a notarized will... [3] “Analysis of Inheritance Disputes Involving Multiple Wills – sohu.com” — Courts
must first determine the applicable law based on when the testamentary acts occurred... </tool_response>

<think> Web search reveals that the legal priority of notarized wills changed with the Civil Code (effective 2021). Since the case events occurred in
2001–2004, the old Inheritance Law should apply. However, web results lack precise statutory provisions. I need to retrieve the exact legal text. </think>
<plan> Call rag_retrieve with temporal context to obtain the precise statutory text on will priority. </plan>
<tool_call> {"name":
"rag_retrieve",
"arguments":
{"query":
["2004
notarized
will",
"2004
audio-recorded
will"]}}
</tool_call>
<tool_response> [RAG returns:
Civil Code Art. 1142 (eff.
2021.01.01):
“The testator may revoke or modify a will.
When multiple
wills conflict, the last will prevails.” Also Art. 1139: “A notarized will shall be processed by a notarization institution.” And the old Inheritance Law Art. 20 (eff. 1985–2020): “Holographic, dictated, audio-recorded, and oral wills may not revoke or alter a notarized will.”] </tool_response>

<think> The RAG results confirm the temporal distinction. Under the old Inheritance Law (applicable to events in 2001–2004), Art. 20 explicitly states
that audio-recorded wills cannot revoke or alter a notarized will. The 2004 audio-recorded will therefore cannot override the 2002 notarized will. The
court should divide the estate according to the notarized will. </think>

<answer> C </answer>
✔Correct

Figure 14: A case study illustrating how LegalSearch-R1 combines web_search for general legal analysis with
rag_retrieve for precise statute retrieval, and applies temporal reasoning to identify the correct legal regime
(pre-Civil Code Inheritance Law) based on when the events occurred.
