# Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys
---
source_pdf: "25_Benchmarking_Legal_RAG.pdf"
pages: 25
language: "English / source text"
conversion: "Automated text extraction from PDF; figures remain as captions or extracted text where available."
---

<!-- page 1 -->
## Page 1

Benchmarking Legal RAG: The Promise and Limits of AI
Statutory Surveys
Mohamed Afane

Emaan Hariri

afane@law.stanford.edu
Stanford University
Stanford, CA, USA

ehariri@stanford.edu
Stanford University
Stanford, CA, USA

Derek Ouyang

Daniel E. Ho

douyang1@law.stanford.edu
Stanford University
Stanford, CA, USA

dho@law.stanford.edu
Stanford University
Stanford, CA, USA

Abstract

Keywords

Retrieval-augmented generation (RAG) offers significant potential
for legal AI, yet systematic benchmarks are sparse. Prior work introduced LaborBench to benchmark RAG models based on ostensible
ground truth from an exhaustive, multi-month, manual enumeration of all U.S. state unemployment insurance requirements by U.S.
Department of Labor (DOL) attorneys. That prior work found poor
performance of standard RAG (70% accuracy on Boolean tasks).
Here, we assess three emerging tools not previously evaluated on
LaborBench: the Statutory Research Assistant (STARA), a custom
statutory research tool, and two commercial tools by Westlaw and
LexisNexis marketing AI statutory survey capabilities. We make five
main contributions. First, we show that STARA achieves substantial
performance gains, boosting accuracy to 83%. Second, we show that
commercial platforms fare poorly, with accuracy of 58% (Westlaw
AI) and 64% (Lexis+ AI), even worse than standard RAG. Third, we
conduct a comprehensive error analysis, comparing our outputs to
those compiled by DOL attorneys, and document both reasoning
errors, such as confusion between related legal concepts and misinterpretation of statutory exceptions, and retrieval failures, where
relevant statutory provisions are not captured. Fourth, we discover
that many apparent errors are actually significant omissions by
DOL attorneys themselves, such that STARA’s actual accuracy is
92%. Fifth, we chart the path forward for legal RAG through concrete design principles, offering actionable guidance for building
AI systems capable of accurate multi-jurisdictional legal research.

retrieval-augmented generation, legal reasoning, multi-jurisdictional
analysis

CCS Concepts
• Applied computing → Law; • Computing methodologies →
Natural language processing; Information extraction.

Permission to make digital or hard copies of all or part of this work for personal or
classroom use is granted without fee provided that copies are not made or distributed
for profit or commercial advantage and that copies bear this notice and the full citation
on the first page. Copyrights for components of this work owned by others than the
author(s) must be honored. Abstracting with credit is permitted. To copy otherwise, or
republish, to post on servers or to redistribute to lists, requires prior specific permission
and/or a fee. Request permissions from permissions@acm.org.
CSLAW ’26, Berkeley, California
© 2026 Copyright held by the owner/author(s). Publication rights licensed to ACM.
ACM ISBN 978-1-4503-XXXX-X/2018/06
https://doi.org/XXXXXXX.XXXXXXX

ACM Reference Format:
Mohamed Afane, Emaan Hariri, Derek Ouyang, and Daniel E. Ho. 2026.
Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys.
In CS&law ’26: ACM Symposium on Computer Science and Law, March 03–05,
2026, Berkeley, CA. ACM, New York, NY, USA, 25 pages. https://doi.org/
XXXXXXX.XXXXXXX

1

Introduction

A mainstay of U.S. and comparative legal research are statutory
surveys [13, 18, 23]. A common task for lawyers, policymakers, and
researchers is to understand how legal requirements vary across
jurisdictions. In unemployment insurance (UI), for instance, the
U.S. Department of Labor (DOL) tracks over 101 distinct dimensions across all fifty states, each with tremendous consequences for
workers and employers. This annual compilation of state UI laws
represents a monumental undertaking, requiring teams of federal
attorneys working over six months to systematically review and
document statutory provisions across every state code, culminating
in a 200-page publication of comparison tables [14]. The substantial manual effort expended and required for these surveys reflects
both their importance and the inherent difficulty of conducting
comprehensive, multi-jurisdictional statutory analysis.
Researchers have long explored the potential of computational
tools to assist with legal reasoning and statutory interpretation [16,
19]. The emerging promise of artificial intelligence (AI) assistance
for such systematic surveys has sparked significant interest, with
commercial legal research platforms, such as Westlaw AI and Lexis+
AI, widely marketing their AI capabilities for fifty-state surveys
across numerous areas of law [3, 6].
Yet statutory analysis remains a frontier challenge for AI systems [12, 13]. The hierarchical structure of legal codes, extensive
cross-references between provisions, precisely defined terms that
differ from common usage, and complex interdependencies all create obstacles that standard natural language processing approaches
may not adequately address. In a previous academic research effort involving authors of this study, Surani et al. [22] developed
the Statutory Research Assistant (STARA), a specialized retrieval
system leveraging domain-specific preprocessing and attention to
statutory structure.

<!-- page 2 -->
## Page 2

CSLAW ’26, March 3–5, 2026, Berkeley, California

What is particularly lacking is rigorous benchmarking to assess
performance of different approaches to AI statutory surveys. Responding to this gap, Hariri and Ho [14] introduced LaborBench, a
benchmark for evaluating AI performance on state UI laws. Their
evaluation of large language models (LLM) with retrieval-augmented
generation (RAG) revealed poor performance on statutory questions, with even the most advanced models achieving F1 scores
below 70%. LaborBench’s foundation in real DOL compilations
makes it particularly compelling, as it reflects actual questions that
require extensive manual effort by federal agency experts to answer. These findings highlighted that generic LLMs, despite broad
capabilities in legal reasoning tasks [11], struggle with the specific demands of complex statutory analysis. Hariri and Ho [14],
however, did not evaluate recent models.
We present the first systematic evaluation of STARA, Westlaw
AI, and Lexis+ AI on LaborBench, including several contributions:
(1) System Performance: STARA achieves 83% accuracy and
81% F1 score on the LaborBench benchmark, outperforming the best models evaluated in the original LaborBench
paper by 14% in both accuracy and F1 score, demonstrating substantial improvements over current state-of-the-art
approaches to statutory analysis.
(2) Commercial Platform Evaluation: We conduct the first
systematic evaluation of Westlaw AI and Lexis+ AI on LaborBench, which achieve F1 scores of 64% and 41%. In comparison, a baseline answering affirmatively for all questions
achieves an F1 score of 73%. We analyze apparent limitations in these widely adopted commercial systems including
severe input context restrictions and systematic reasoning
errors.
(3) Systematic Error Analysis: We characterize the frontier
challenges of legal RAG through comprehensive error analysis, identifying distinct failure modes in reasoning and retrieval. We also document persistent challenges across all
evaluated AI systems, including confusion between related
legal concepts and misinterpretation of statutory exceptions.
(4) DOL Compilation Gaps Discovery: We show that many
apparent errors are actually incorrect omissions by DOL attorneys themselves. STARA, for instance, identifies verifiable
self-employment assistance programs in five states that were
missed by DOL. This in turn boosts STARA’s actual accuracy
and F1 score to 92% and 91%.
(5) Multi-Jurisdictional Survey Principles: We establish concrete design principles for effective legal RAG systems based
on our evaluation. These principles address the specific challenges of conducting systematic statutory analysis across
state boundaries, offering actionable guidance for researchers
and practitioners.
The remainder of this paper proceeds as follows. Section 2 provides background and related work. Section 3 describes our experimental methodology and evaluation setup. Section 4 presents
results comparing system performance across multiple metrics and
error categories. Section 5 discusses implications for legal AI development and deployment, study limitations, and future research
directions. Section 6 concludes.

Afane et al.

2 Background and Related Works
2.1 Multi-Jurisdictional Statutory Analysis
Multi-jurisdictional statutory analysis represents a cornerstone of
legal research and policy evaluation. Researchers have long undertaken such comparative statutory surveys to understand regulatory
variations and their impacts. Morain et al. [18] conducted comprehensive analysis across five states to examine tobacco control
policies, demonstrating the methodological challenges inherent in
cross-state legal research. Similarly, W. Hahn [23] assessed regulatory reform initiatives across more than half of U.S. states, and
Hamill [13] required extensive manual compilation to survey tax
policies across all fifty states, highlighting the substantial resources
required for comprehensive cross-state analysis. More recently,
Guha and Zambrano [12] identified the absence of readily accessible databases for empirical research on state statutes, noting that
current systems fail to support fine-grained statutory research and
cannot effectively track trends in statutory adoption across jurisdictions. Zheng et al. [25] introduced reasoning-focused legal retrieval
benchmarks for housing statutes, demonstrating that legal retrieval
tasks requiring substantial reasoning between queries and relevant
passages pose challenges for standard retrieval methods. These
challenges are particularly acute in labor law, where nationwide
data reveal systemic failures in core protections and widespread
violations of statutory requirements [2], underscoring the need for
accessible, systematic statutory comparison tools.

2.2

Unemployment Insurance and LaborBench

Unemployment insurance is a highly consequential domain for
multi-jurisdictional statutory research. UI programs function as the
core federal-state social safety net provided to workers and communities at times of job instability, such as the COVID-19 pandemic
when as many as 46 million Americans received unemployment payments [21]. Amidst such high-stakes applications, UI requirements
are also deeply complex, constantly changing, and jurisdictionally
varied, complicating the ability of administrators, lawyers, policymakers, and researchers to monitor compliance and engage in
reform efforts (see Appendix A). This predicament, emblematic of
U.S. benefits systems, is what leads Pahlka to devote an entire chapter of Recoding America to the story of the “new guy”, christened
as such because he had only been processing claims for 17 years
compared to his more senior colleagues, yet still fundamentally
learning the ropes [20]. It is also what has fueled calls and efforts to
leverage AI for both benefits administration and statutory simplification [7, 24], which each depend on precise and comprehensive
statutory interpretation.
Responding to this important domain and to the challenges documented by prior scholarship in multi-jurisdictional statutory research, Hariri and Ho [14] developed LaborBench to benchmark AI
performance on cross-state statutory analysis, specifically within UI
law. While existing legal benchmarks have comprehensively evaluated AI performance across diverse legal tasks [8, 10, 11], LaborBench focuses on the particular difficulty of multi-jurisdictional
analysis, where practitioners must navigate fifty distinct statutory

<!-- page 3 -->
## Page 3

Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys

CSUIL Creation (6 month process, repeated annually)

CSLAW ’26, March 3–5, 2026, Berkeley, California

Benchmark Development
Boolean Table 1-1

Tab 1-1: "Employer" def. if diff. w/ FUTA
State

Federal Unemployment
Tax Act (FUTA)

State

Min. Period of Time Payroll

AK

Any time

Benchmark Evaluation

Predicted Table 1-1

"Employer" defn. diff. from FUTA

(True)

AL
AK

AR

1 employee for 10 ...

AR

CA

Only $100 a quarter

AZ

(False)

...

...

Comparison of State Unemployment
Insurance Laws (CSUIL)

No.

Question

1

Does AL ...?

2

Does AK ...?

3

Does AR ...?

4

Does AZ ...?

DOL

STARA

WL

LN

Actual

...

Supplemental Boolean
Questions

LaborBench Results

20 _ _

LN Lexis+ AI
OCR; validation,
formatting,

WL Westlaw AI
LaborBench
(3700 QAs)

Researchers, Lawyers, etc.
(Department of Labor)

Scraping,
cleaning,
formatting

Filtering:
Latest UI Law
Latest U.S. State Statutes
and Regulations

Legal Service Provider AI
Survey Tools

User Input

StatReg
(4.0M §§, 8.7 GB)

Preprocessing

Inference

STARA

Figure 1: Summary of our benchmarking process. DOL = United States Department of Labor; UI = Unemployment insurance;
OCR = Optical character recognition; QA = question/answer; STARA = Statutory Research Assistant.
frameworks that address similar concepts through different provisions, definitions, and exceptions. The benchmark requires integration of information across multiple statutory sections, interpretation of defined terms in context, and reasoning about hierarchical
relationships within legal codes. This type of statutory interpretation demands mastery of cross-references, scattered provisions,
and amendments with complex effective dates. As Pahlka notes,
such dense regulatory texts create immense barriers and difficulties
for digital tools [20], which is evident in the benchmark’s results:
Claude, ChatGPT, Gemini, and other leading models all achieved
F1 scores below 70%, revealing the specific challenges that multijurisdictional statutory analysis poses even for models that perform
well on other legal tasks.

2.3

STARA and Domain-Specific Retrieval

STARA is a specialized tool for conducting comprehensive statutory
research across large legal codes. The system employs a multi-stage
process to identify all provisions relevant to a user-defined legal
question. It first parses and segments statutory text while preserving hierarchical structure, then augments provisions with necessary
context including definitions, cross-references, and parent provisions. STARA applies user-specified criteria through optional keyword filtering (for computational efficiency) followed by language
model classification to determine relevance. The tool was validated
against human-compiled statutory surveys in multiple domains,
reproducing them with high fidelity while uncovering additional
relevant provisions that human researchers had missed. In formal
evaluations, STARA achieved near–perfect recall and high precision

on tasks such as enumerating federal criminal statutes and congressionally mandated reports, surfacing hundreds of provisions absent
from the best available human datasets [22]. These results show
that careful preprocessing and attention to statutory hierarchy can
substantially outperform generic retrieval methods. While STARA
achieved those results on single corpora (e.g., only the U.S. Code),
it has not been assessed for exhaustive, fifty-state analysis like that
required in LaborBench.

2.4

Commercial Jurisdictional Survey Tools

Legal research platforms are increasingly promoted as AI solutions
for legal studies and practice. However, independent studies show
that the performance of AI systems on legal reasoning tasks remains
uneven across areas of law [9, 17]. To date, over four hundred court
cases worldwide have involved citations or statutes fabricated by
AI tools, with the reported incidents largely arising from consumerfacing large language models rather than commercial legal research
platforms [4, 5]. Despite these concerns, legal service providers
have specifically marketed new functions for AI multi-jurisdictional
surveys. Westlaw advertises the ability to “compare statutes and
regulations from all states with one easy search,” promising to “save
hours or even days by searching all 50 states at once” and delivering “comprehensive reports” with “current and thorough findings”
across varied state language and numbering systems [3]. Lexis+
AI touts their “groundbreaking” AI-powered fifty-state surveys as
transforming what “traditionally required weeks of painstaking
research” into a process completed “in minutes.” Although few
technical details are provided, LexisNexis describes its system as

<!-- page 4 -->
## Page 4

CSLAW ’26, March 3–5, 2026, Berkeley, California

automatically identifying, comparing, and summarizing laws across
all federal and state statutes and administrative codes on any topic,
proclaiming “the implications for legal practice are substantial”
[6]. Both platforms emphasize dramatic time savings and accuracy,
asserting that their technology reduces the risk of missing relevant provisions and enables users to find everything on their topic.
Despite these bold marketing claims, rigorous benchmarking is
needed to verify whether these systems can deliver the promised
accuracy and completeness.

3 Methodology
3.1 Experimental Setup
Following the framework established in LaborBench [14], we focus
on binary classification tasks to enable systematic validation of
our approach. This evaluation includes 1,647 questions on complex
statutory UI laws, covering employment-related program availability, benefits eligibility requirements, calculation methods for UI
claims, and other intricate aspects of UI frameworks. These questions ask whether specific states have particular laws or use certain
legal provisions, requiring deep understanding of statutory text
and cross-jurisdictional variations. The steps in our benchmarking
pipeline are outlined in Figure 1. For our evaluation of STARA, we
ran the system across full state UI codes to test large-scale statutory
retrieval.
An underlying challenge to applying generative AI to all state
statutes are compute costs. STARA addresses this by allowing for
optional regular expression filters (RegEx) to narrow the search
to a subset of relevant provisions, a set still too large for manual
review but well suited to STARA’s semantic reasoning. However,
these filters can also inadvertently exclude valid provisions, trading off computational speed and completeness. We applied RegEx
filters to focus on UI law provisions across all 50 states. The benchmark contains 40 different question types, divided into 8 batches
of 5 questions each for processing by STARA, with each batch using one common RegEx filter tailored to those specific question
types (examples provided in the Appendix B). The system processes
complete state UI codes, maintains hierarchical structure and crossreference relationships essential for accurate legal reasoning, and
generates retrieved passages that are then processed to produce binary classifications with supporting reasoning and direct statutory
citations.

3.2

Commercial Platform Evaluation

We evaluate two specific AI multi-jurisdictional survey tools in commercial legal AI platforms. In Lexis+ AI, the Protege tool offers two
evaluation modes: users can either select up to three specific jurisdictions for targeted analysis or conduct what LexisNexis markets
as a “full survey” across all states. The platform’s 5,000-character
limit allowed us to provide full context and questions for each of
the 40 question types without modification. For our systematic
evaluation, we utilized the full survey option to assess performance
across all jurisdictions simultaneously, ensuring comprehensive
coverage rather than selective state-by-state testing. Our initial
evaluations revealed that answers sometimes differ between the
targeted jurisdiction and full survey approaches, though overall
accuracy remains comparable. Section 4.4 provides detailed analysis

Afane et al.

of these variations and their implications for system reliability. In
Westlaw AI, we focus on the AI Jurisdictional Surveys tool, which
imposes a 300-character limit on query inputs. While the questions themselves remained identical across all systems, we had to
substantially condense the contextual information that typically
accompanies each question to fit within this constraint (see Appendix C).

3.3

Validation of System Outputs and DOL
Report Accuracy

After benchmarking the three systems, we conduct a detailed error
analysis to understand the reasons for errors (e.g., retrieval, reasoning, classification) and to develop a nuanced understanding of
the trajectory of capacities. This analysis began with a representative subset of LaborBench questions and involved close review
of the underlying state labor statutes against the DOL report to
understand error patterns. A substantial share of apparent false
positives proved to be valid statutory provisions that were simply
absent from the DOL compilation. We thus proceeded with a more
comprehensive validation process to separate omissions in the DOL
compilation from classification mistakes, though, given resource
limits and the much higher error volume from commercial systems,
these corrections focused on STARA’s apparent false positives and
false negatives (see Section 4.2.4).

4 Results
4.1 Overall Performance Comparison
We evaluate system performance in Table 1 using standard classification metrics: accuracy, precision, recall, and F1 score. We include
a baseline representing a majority class classifier (i.e., answering
affirmatively for all questions), as well as the best performing RAG
model tested by Hariri and Ho [14]. Our evaluation reveals significant performance differences across legal AI systems. STARA
achieves 83% accuracy, outperforming Westlaw AI and Lexis+ AI
by 25 and 19 percentage points respectively. STARA maintains
balanced precision and recall, demonstrating consistent accuracy
across the full set of questions. We describe the corrected performance of STARA in Section 4.3.1. Figure 2 visualizes the distribution
of false positives and false negatives across all three systems. While
STARA produced approximately twice the false positives of Lexis+
AI (181 vs. 97), Westlaw AI generated over three times STARA’s
count with 596 total false positives.

4.2

Comparative System Output Analysis

We examine error patterns across all three systems through detailed analysis of three representative question categories: selfemployment assistance programs, state authority to deduct food
stamp benefit overissuances, and alternative base period availability.
We conclude this section with a summary of findings.
4.2.1 Self-Employment Assistance. States with either active selfemployment assistance programs, which allow unemployed individuals to start businesses while continuing to receive UI benefits, or
authorizing legislation were evaluated following DOL methodology.
As illustrated in Figure 3, STARA identified 9 of the 10 states in the
DOL compilation and discovered five additional states: Maryland

<!-- page 5 -->
## Page 5

Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys

and Vermont had active programs, California and Washington had
authorizing statutes without active programs, and Minnesota operates CLIMB [15], a functionally equivalent program that permits UI
benefits during entrepreneurial training. STARA’s discoveries, each
confirmed as a genuine statutory provision absent from the DOL
report, led to extended verification of other benchmark questions to
distinguish true system errors such as retrieval or reasoning errors
from DOL omissions. Lexis+ AI identified only six of the original ten
states and two of the additional states, demonstrating lower recall
consistent with its performance across other questions. Westlaw
AI identified more states but produced numerous false positives,
underscoring the precision-recall tradeoff in multi-jurisdictional
statutory analysis.
4.2.2 SNAP Overissuance. SNAP (Supplemental Nutrition Assistance Program, formerly food stamps) overissuances occur when
recipients receive benefits exceeding their eligibility, creating debts
that agencies seek to recover. The question asks whether states
have statutory authority to deduct these SNAP debts from unemployment compensation payments, which requires explicit crossprogram authorization linking the SNAP and UI systems.
Table 2: System performance comparison by state.
System

Alabama (True)

Alaska (False)

STARA

True. Cites statute (AL
§ 25-11-14).

False. Correctly finds
no statutory authority.

Westlaw
AI

True.
Adds
determinative
ences.

Lexis+ AI

False. Not in the list of
states.

non- True (FP). Points to unrefer- related sections.
False. Not in the list of
states.

Table 2 compares system outputs for Alabama and Alaska, illustrating both accurate retrieval and common sources of error.
STARA identifies the relevant statutory provisions with precise
citations. Westlaw AI correctly identifies Alabama’s authority but
adds tangential provisions that do not alter the legal determination,
increasing review effort (see Appendix D). In Alaska, Westlaw AI

600
500
Count

System
Accuracy Precision Recall F1
Baseline
0.50
0.50
1.00
0.67
RAG
0.66
0.57
0.81
0.67
Westlaw AI
0.58
0.50
0.91
0.64
Lexis+ AI
0.64
0.69
0.29
0.41
STARA
0.83
0.76
0.87
0.81
STARA
0.92
0.94
0.89
0.91
(Corrected)
Table 1: Performance Comparison across AI systems. The baseline represents a majority class classifier. RAG represents the
best performing retrieval-augmented generation model tested
by Hariri and Ho [14]. STARA (Corrected) shows performance
after accounting for provisions missed in DOL compilation.

CSLAW ’26, March 3–5, 2026, Berkeley, California

Lexis+ AI
STARA
Westlaw AI

596
458

400
300
181

200
100
0

97

91

False Positives

60

False Negatives

Figure 2: Distribution of false positives and false negatives
across Lexis+ AI, Westlaw AI, and STARA.

produces a false positive by citing SNAP recovery and child-support
provisions that do not grant unemployment-insurance deduction
authority. Lexis+ AI fails to capture valid authorities in both states.
Overall, STARA produced two apparent false positives on this
question, as detailed in Table 3: West Virginia and Michigan. West
Virginia was confirmed as correct and Michigan represented a reasoning error from STARA, where Mich. Comp. Laws § 421.11 authorizing information sharing with the U.S. Department of Agriculture
was misclassified as deduction authority. Westlaw AI generated 21
apparent false positives, only one of which turned out to be correct.
The 20 reasoning errors followed systematic patterns: misreading
child support deduction statutes as SNAP authority, conflating UI
overpayment recovery with cross-program offsets, and treating UIto-UI interstate reciprocal arrangements as authorizing UI-to-SNAP
deductions.
Table 3: Verification of selected STARA apparent false positives on the SNAP overissuance deduction question. West
Virginia shows a Correct finding missed in the DOL compilation, while Michigan reflects a Reasoning Error by STARA.
State

Verification Outcome

West Virginia

Correct — W. Va. Code § 21A-6-17 authorizes
the commissioner to deduct and withhold from
unemployment compensation to recover food
stamp overissuances. This authority was absent
from the DOL compilation and confirmed as a
correct identification.

Michigan

Reasoning Error — Mich. Comp. Laws § 421.11
authorizes information sharing with the U.S.
Department of Agriculture for the food stamp
program but does not grant deduction authority;
coordination was misclassified as substantive
authority.

4.2.3 Alternative Base Period. The alternative base period question
examines whether states provide alternative calculation methods
for UI eligibility when claimants lack sufficient wages in the standard base period (typically the first four of the last five completed

<!-- page 6 -->
## Page 6

CSLAW ’26, March 3–5, 2026, Berkeley, California

Afane et al.

DE LA ME MS NJ NH NY OR PA RI CA MD MN VT WA TX WI AZ IL

IA MA MT NB OH OK UT

DOL
STARA
Westlaw AI
Lexis+ AI
Correct, identified by DOL

Correct, missed by DOL

False positive

Figure 3: Comparative performance on identifying states with self-employment assistance programs, including both active
programs and authorizing legislation. STARA identified 14 total states, 9 from Department of Labor (DOL) compilation plus 5
additional. Westlaw AI showed higher recall but numerous false positives. Lexis+ AI identified 8 states with high precision but
low recall.
quarters). The DOL compilation documented 38 states with alternative base periods. STARA captured 35 (missing Arizona, Nevada,
and Wisconsin) and identified one DOL omission (Missouri) plus
one false positive (Wyoming). Lexis+ AI found 19 states, correctly
identifying 15 from the DOL list with four false positives including
Missouri (correctly identified by all systems), Alabama, Tennessee,
and Texas. Westlaw AI identified 49 states, capturing 37 of the DOL’s
38 (missing South Dakota) with 12 false positives. See Appendix E
for detailed analysis.
4.2.4 Summary. Table 4 summarizes verification results across
these three questions, showing the proportion of apparent false
positives that were confirmed as valid state authorities missed by
the DOL compilation, with STARA far exceeding the two commercial platforms in actual validity rate. Appendices F and G document
additional false positive analysis and reasoning error patterns for
multi-quarter calculations and voluntary contributions.
Table 4: Out of apparent false positives across three representative questions, number and % confirmed as legitimate
DOL omissions.
Question

STARA Lexis+ AI Westlaw AI

SEA authorization

5/5 (100%) 2/4 (50%)

3/14 (21%)

SNAP offset authority

1/2 (50%)

1/21 (5%)

Alternative base period 1/2 (50%)
Total

0/0 (—)
1/4 (25%)

1/12 (8%)

7/9 (77%) 3/8 (37%)

5/47 (10%)

Considering the overall performance comparison in Section 4.1
and the selective examination in Section 4.2, we choose to focus
a more comprehensive error analysis on STARA. We do so for
three reasons. First, as illustrated in Figure 2, across all benchmark
questions, STARA produced 181 false positives compared to Westlaw AI’s 596 and Lexis+ AI’s 97, making comprehensive manual
review tractable for STARA while prohibitive for Westlaw AI. Second, Lexis+ AI produced the fewest false positives overall (97) and
showed substantial overlap with STARA’s false positives. Third, as
detailed in Table 4, Westlaw AI’s 10% accuracy (5 correct out of
47 apparent false positives) compared to STARA’s 77% (7 correct
out of 9) suggests that Westlaw AI’s errors predominantly reflect

System Errors
Reasoning Errors

2
44

DOL Survey Gaps

135

Figure 4: STARA false positives by error type. DOL Survey
Gaps represent legitimate omissions from the expert compilation, Reasoning Errors indicate misclassification of legal
provisions, and System Errors reflect technical mistakes in
cross-state citation processing.

systematic reasoning failures rather than actual DOL compilation
gaps. We note that this error analysis can be time consuming, as it
requires substantive review of and engagement with complex UI
provisions.
We proceed with comprehensive validation of STARA’s apparent
false positives and false negatives, followed by additional analysis
of commercial platform limitations.

4.3

STARA Output Validation

4.3.1 Analysis of STARA’s False Positives. 135 out of STARA’s 181
apparent false positives actually reflect correct identifications of
statutory provisions that were missed in the DOL compilation.
As shown in Figure 4, manual verification of every flagged case
confirms that the vast majority stem from gaps in the expert compilation rather than reasoning or system errors. The corrected performance metrics, which reflect these findings, are included as the last
row of Table 1. Many of the 44 entries tagged as reasoning errors
arise from how the benchmark treats older but still codified provisions. A statute can remain in the code with historical effect only,
and the prompt does not specify whether such expired provisions
should count as True. Table 5 shows two examples from Michigan
and Indiana where this ambiguity leads to answers marked as reasoning mistakes. Finally, system errors in Figure 4 comprise two
cases where STARA cited provisions from the wrong state while
answering a state-specific question.

<!-- page 7 -->
## Page 7

Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys

Agency error

Employer error

CSLAW ’26, March 3–5, 2026, Berkeley, California

Equity or good
conscience

Financial
hardship

Other

California
Colorado
Louisiana
South Carolina
Virginia
Correct, missed by DOL

Correct, identified by DOL

Figure 5: Overpayment waiver grounds for five illustrative states.
Table 5: Two illustrative cases where scope limits drive label
decisions, for a question on how states calculate weekly benefit amounts.
Michigan historical weekly wage method
STARA answer: “Michigan uses a weekly wage method. Section
421.27 Payment of Benefits states that the weekly benefit rate for an
individual, with respect to benefit years beginning before October
1, 2000, is 67% of the individual’s average after tax weekly wage.”
Clarification: Applies only to benefit years beginning before
Oct 1, 2000; retained in the code as a historical rule.
Indiana historical high quarter method
STARA answer: “Indiana historically used a high quarter method
for claims filed before July 2012. 22 4 12 2 Rates; Prior Weekly
Wage Computation describes a calculation based on percentages
of wage credits in the calendar quarter during the individual’s
base period in which the wage credits were highest.”
Clarification: Applies only to claims filed before July 2012;
retained in the statute for historical reference.

4.3.2 Analysis of DOL Compilation Gaps. The 135 corrected omissions by DOL are concentrated in certain question types rather
than spread evenly across the benchmark. The largest share involve
overpayment–waiver questions, as illustrated in Figure 5. Whether
or not repayment can be waived for agency or employer error,
financial hardship, equity or good-conscience, or other grounds
directly affects who must repay benefits and under what conditions,
and erroneous statutory surveys can misdirect legal research and
agency oversight.
Beyond waivers, additional confirmed gaps appeared in questions on self-employment assistance, alcohol or drug disqualification, extended base period availability, part-time work search, and
related topics, as summarized in Table 6. Each provision category
is a clear statutory concept with varying articulation across states,
which complicates systematic identification. Several factors help
explain these omissions by DOL. Variation in statutory drafting
can hide a common concept when key terms differ across states.
Relevant language may be placed in definitions or cross-references

that are easy to overlook when building state-by-state tables. Keyword search can fail when phrasing is atypical, and the scale of
reviewing fifty separate codes makes it difficult to capture every
scattered provision even with careful legal analysis. These factors
match the patterns seen in Figure 5 and in the other categories
aforementioned.
Figure 6 reveals significant geospatial variation in DOL compilation gaps, ranging from zero to nine missing state findings across
the forty question categories evaluated. Arizona and Kentucky were
the only states where STARA found no additional provisions beyond those reported by DOL. Several other states, including Alaska,
Arkansas, Georgia, and North Dakota, had only one missing provision each, suggesting relatively comprehensive coverage in the
original compilation. In contrast, Michigan’s nine missing provisions are particularly alarming, representing approximately 29% of
the 31 total questions evaluated for that state in the LaborBench
dataset and indicating substantial gaps in the original compilation’s
coverage of Michigan’s UI statutory framework.

4.3.3 Analysis of STARA’s False Negatives. Compared to the apparent false positives, where the system provides statutory reasoning
and a source that can be checked against the DOL compilation,
false negatives represent a distinct challenge as STARA did not
retrieve or identify any relevant provisions for a given question in
a state. Across the benchmark it produced 69 such misses, and 24
of them came from only two questions: (1) whether part-time work
search is acceptable in the state, and (2) whether the state expands
the coverage provisions for nonprofit organizations beyond federal
requirements. This concentration suggests that the problem lies
primarily in retrieval rather than reasoning. Federal law requires
coverage for services performed for religious, charitable, or educational nonprofit organizations only when such organizations
employ four or more workers over twenty weeks in a year, and
states that broaden this requirement often use highly varied statutory language. Because the initial evaluation applied RegEx filters
to narrow the search space for computation, relevant provisions
using different phrasing were sometimes excluded before classification. Given that these two questions alone account for roughly
one-third of all missed findings, false negatives appear to reflect
the limits of filtering and linguistic variation rather than a broader
weakness in STARA’s reasoning.

<!-- page 8 -->
## Page 8

CSLAW ’26, March 3–5, 2026, Berkeley, California

Afane et al.

Table 6: Other categories of statutory provisions with state findings omitted by DOL.
Provision Category
Part-Time Work Search
Self-Employment Assistance
Extended Base Period Availability
Loan and Interest Repayment Taxes
Alcohol or Drug Disqualification
Retirement Payments Exclusion

Description
Part-time work search satisfies availability or search requirements
Programs allowing continued UI benefits while pursuing selfemployment
States allowing extended base period for eligibility calculation
State imposes special loan or interest repayment taxes for UI
Disqualification or case-specific procedures for alcohol or drugrelated terminations
Excludes retirement payments from affecting base-period work if
not affected by base-period employment

Additional States Identified
CA, CT, MT
CA, MD, MN, VT, WA
NH, NJ, NM, NY, VT, WA
IL, IN, KS, MA, MT, NC, OH,
RI, SD, UT
CO, ID, IN, IA, ME, MA, MN,
MS, NC, TX, VT, WI
AR, CO, DE, IL, LA, MD, MN,
MS, NM, OR, SC, SD, OH, VA,
VT, WY

Missed State Findings
0
1–2
3–4
5–6
7–9

Figure 6: Geographic distribution of state findings missed in the Department of Labor compilation.
Another source of false negatives relates to the scope of legal
materials included in the evaluation. Some states establish certain
provisions like part-time work eligibility through regulations or
administrative interpretations rather than statutory law. The DOL
compilation captures these non-statutory authorities and marks
them accordingly (using notation like “R” for regulation or “I” for interpretation in their source documentation). However, since STARA
searches only statutory text for this benchmark, states that recognize part-time work eligibility solely through regulation or administrative policy would not be detected. This limitation affects multiple
jurisdictions including Utah, Oregon, and Nevada, where the operative rules exist in regulatory or policy documents rather than
codified statutes.

4.4

Analysis of Commercial Platform
Limitations

Evaluation of commercial legal AI platforms reveals significant
architectural constraints that limit their effectiveness. Such limitations manifest both in interface design and in the underlying
processing capabilities of the systems.
Westlaw AI imposes a 300-character limit on query input, making it nearly impossible to specify the nuanced definitional criteria
and contextual requirements necessary for accurate statutory analysis (see Appendix C). The system also demonstrated a pronounced
tendency toward false positive classifications, frequently returning
affirmative results even when clear statutory evidence contradicted
such findings. For example, the system indicated that states without
self-employment assistance programs possessed such programs,

<!-- page 9 -->
## Page 9

Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys

and classified 41 states as having employer definitions that differ from federal standards. In actuality, these parrot the federal
definition regarding monetary thresholds and minimum week requirements. These errors suggest that the system may identify
topically related legal provisions without properly analyzing their
substantive content or relationship to the specific question posed.
Lexis+ AI accepts queries of up to 5,000 characters, which allowed
us to provide the full context from the benchmark dataset, so input
length was not a limiting factor. However, the system severely
favored speed over completeness, producing many false negatives
and a recall of 0.29.
Table 7: Lexis+ AI response consistency analysis on whether
states exclude (1) elected officials, (2) members of the National Guard, or (3) policymaking and advisory positions
from UI provisions. Westlaw AI maintained 100% consistency
across all three question types.
Consistency
Rate

Response Changes

Elected Officials

87.5%

True to False: Nevada

National Guard

12.5%

False to True: AK, AR, GA, NE, NV, WA
True to False: Montana

Policymaking

50%

False to True: AK, NV
True to False: FL, NE

Total

50%

Total: 12 response changes

Table 7 shows the results of our tests of internal consistency
within Lexis+ AI when switching from querying all states to querying just three states at a time. Westlaw AI answered True to all
24 questions related to UI exclusions across both query modes,
demonstrating a consistent tendency to return positive responses
regardless of the query mode used, which resulted in seven incorrect responses. For Lexis+ AI, responses changed for 12 out of 24
questions, with the National Guard exclusion question showing
particularly low consistency at 12.5%. Lexis+ AI accuracy improved
from 66% in survey mode to 83% in three-state mode for these
questions, revealing that the platform can produce substantially
different results depending on which query mode is selected.
Both commercial platforms advertise the ability to complete
“fifty state surveys in minutes,” but the major quality issues we’ve
identified through our evaluation may render such speed advantages moot if users must undertake substantial manual corrections.
STARA required significantly more compute budget, taking on the
order of days to complete the LaborBench benchmark evaluation,1
but still delivers substantial time and resource savings relative to
the DOL’s 6 months by a team of expert attorneys, along with far
more complete and precise results.
1 STARA can process questions in batches, with our current evaluation using batches

of five questions taking approximately 20 minutes to filter provisions and generate
answers for one state. Completing a full fifty-state survey for a single question requires roughly 3.3 hours, or 16.6 hours for five questions. STARA currently supports
running four tasks simultaneously, which reduces the time for a single question survey
to approximately 50 minutes. Processing more than four tasks in parallel or larger
question batches could further improve efficiency without affecting accuracy, as tasks
run independently.

CSLAW ’26, March 3–5, 2026, Berkeley, California

5 Discussion
5.1 Effective Multi-Jurisdictional Statutory
Surveys
The stark performance differences between STARA and commercial
platforms revealed by our study, such as accuracy gaps exceeding
24 percentage points, as well as the discovery that 75% of STARA’s
apparent false positives actually represented valid statutory provisions absent from expert compilation, underscore the complexity of
statutory surveys and the critical role of system design. We distill
the insights from our evaluation into concrete design principles for
both commercial platforms and research tools seeking to provide
accurate multi-jurisdictional legal analysis.
5.1.1 Precise question specification and contextual clarity. Multijurisdictional surveys require explicit parameters defining temporal scope, handling of expired provisions, and treatment of exceptions. As exemplified in Table 5, our benchmark revealed numerous
cases where provisions applicable before specific dates remained in
statute books, creating ambiguity about their classification. Welldesigned survey prompts should state the evaluation window, specify whether historical provisions still codified count as positive
findings, and clarify whether enumerated exception conditions
control outcomes. Without these specifications, identical statutory
texts may yield contradictory interpretations across systems. Clarifying these elements at the question level yields determinations
that better align with how practitioners read and apply the statutes.
5.1.2 Domain expertise in statutory interpretation. Effective surveys require understanding how legal concepts manifest across
jurisdictions. The definition of “employer” illustrates this challenge:
states may maintain identical monetary thresholds while varying
exemptions for agricultural workers, domestic employees, or nonprofit organizations. Systems must recognize whether such variations constitute meaningful differences for the survey’s purpose.
Questions about “differences from federal definitions” require specifying whether any deviation counts or only substantive changes
to core requirements matter.
5.1.3 Strategic corpus selection and retrieval scope. Running searches
across entire state codes rather than targeted statutory sections
can introduce reasoning errors or computational overhead. Both
Lexis+ AI and Westlaw AI frequently cited provisions containing
similar keywords but addressing unrelated legal domains, such
as employment discrimination statutes when searching for UI or
workers’ compensation provisions when querying benefit calculations. Restricting searches to relevant code titles or chapters may
improve both efficiency and accuracy in these cases. By contrast,
when STARA searched complete codes versus UI-specific provisions, it consistently retrieved correct UI statutes, demonstrating
that semantic search effectively identifies relevant material even
within massive corpora. However, computational overhead can
severely limit exhaustive searches, so STARA involves the use of
carefully designed RegEx filters which tradeoff between cost and
potential omissions of relevant provisions (see Appendix B).
5.1.4 Transparent retrieval and citation practices. Systems must
provide traceable paths from questions to statutory text, enabling
verification of both positive and negative findings. STARA’s explicit

<!-- page 10 -->
## Page 10

CSLAW ’26, March 3–5, 2026, Berkeley, California

citations allowed complete review of apparent errors, revealing that
75% represented genuine provisions absent from expert compilation. Commercial platforms’ lengthy outputs mixing relevant and
tangential sources complicate validation and increase practitioner
review burden (see Appendix D).
5.1.5 Recognition of non-statutory authorities. Many state implementations rely on regulations, administrative interpretations, or
policy guidance rather than statutory text. As we observed in our
analysis of false negatives, benchmarks whose ground truth incorporates regulations and administrative guidance alongside statutes
will systematically disadvantage systems that search only statutory
text. The measured “errors” in such cases reflect differences in the
legal materials searched rather than deficiencies in legal reasoning.
Evaluations should explicitly document whether their ground truth
includes non-statutory sources, as this distinction fundamentally
affects how system performance should be interpreted. A key missing element from DOL’s statutory compilation are citations to the
underlying legal authority, which our work begins to fill.

5.2

Afane et al.

federal crimes, congressionally mandated reports, and city commissions [22].
Evaluation of commercial AI systems faced inherent limitations.
Both Westlaw AI and Lexis+ AI function as black boxes where
the underlying statutory databases and search algorithms remain
undisclosed, making it impossible to determine whether errors stem
from incomplete coverage or flawed retrieval methods. While both
platforms provide reasoning with their answers, the lack of transparency about their statutory sources complicates error analysis.
Additionally, Westlaw AI imposes character limits on queries that
prevented testing certain complex questions, further constraining
comprehensive benchmarking across all 1,647 questions. These
commercial tools understandably protect proprietary methods, but
this hinders rigorous assessment. Marketing claims of “fifty-state
surveys in minutes” warrant scrutiny given our findings that both
systems performed below baseline in F1 scores, suggesting that
speed may compromise the careful statutory analysis required for
reliable legal research.

Limitations

Several limitations constrain the scope and interpretation of our
findings while charting useful directions for future work. This
evaluation benchmarks AI tools on multi-jurisdictional statutory
surveys in UI law, a single legal domain with distinctive concepts
and drafting patterns. While this area provides substantial complexity, performance here may not predict how the same systems would
perform when conducting surveys in other areas of law where
statutory structure, terminology, and jurisdictional variation differ.
The benchmark assigns binary True or False labels for scoring, providing consistent metrics but inevitably simplifying the reasoning
involved in multi-jurisdictional statutory analysis. Even with our
review of supporting citations and explanations, this framework
reduces complex legal interpretation to a single outcome. Future research could build on this work by introducing graded evaluations
or multi-stage questions that measure not only correctness but also
the quality of statutory reasoning and the integration of multiple
provisions, offering a closer representation of real legal research.
Our verification process had inherent scope limitations. While
we systematically reviewed all apparent false positives from STARA,
resource constraints prevented comprehensive examination of the
substantially larger volume of apparent false positives generated
by Westlaw AI and Lexis+ AI. The commercial platforms produced
outputs that were often lengthy and required extensive manual review to verify citations, making exhaustive validation impractical.
Although our sampling of Westlaw AI results confirmed frequent
misgrounded citations, some unexamined flags could potentially
represent correct provisions absent from the DOL compilation. Additionally, our review focused on discrepancies between system
outputs and the DOL compilation, meaning that provisions classified as absent by both STARA and the DOL were not systematically
rechecked. This leaves open the possibility that some states contain
relevant statutory provisions that all sources overlooked. Our study
underscores that benchmarking is inherently difficult in real-world
domains where human experts also make errors and omissions, as
corroborated by other efforts to benchmark STARA against lists of

6

Conclusion

This study evaluates statutory retrieval at scale using LaborBench,
a benchmark rooted in real questions about unemployment law
across all 50 states. STARA was tested against Westlaw AI and
Lexis+ AI and delivered the strongest performance, reaching 83%
accuracy with balanced precision and recall. The comparison shows
that a retrieval approach built around statutory structure can answer multi-jurisdictional questions with greater consistency than
currently available commercial tools while highlighting the types
of provisions that remain challenging to classify.
A surprising finding is that “ground truth” data compiled by
DOL in fact omits a meaningful number of valid provisions. Verification of STARA’s apparent false positives against the codes themselves confirmed many as correct, which raises STARA’s measured
accuracy to 92% but illustrates the challenges of benchmarking
in the real world, where even federal agency experts may miss
critical statutory provisions. The additions include overpayment
waivers, benefit calculation methods, self-employment assistance,
part-time search rules, and other UI categories that matter directly
for claimants and administrators. Being able to surface these provisions with specific citations provides a practical way to keep widely
used reference sources complete and to support decisions that turn
on the precise content of state law.
The results also set expectations for commercial platforms. Despite prominent claims about rapid multi-jurisdictional surveys,
including a purported “secret sauce that can’t be matched” [1], the
evaluated systems struggled to return accurate, comprehensive
answers on many core questions and were constrained by input
limits and weak handling of statutory context. A “secret sauce”
is, naturally, not particularly conducive to transparency; perhaps
companies should instead provide more rigorous documentation
and evaluation results to support marketing claims. Independent
benchmarking on real statutory data plays an essential accountability function before such tools are relied upon for high-stakes work.
Future efforts should extend this style of evaluation to additional

<!-- page 11 -->
## Page 11

Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys

legal domains and pair retrieval improvements with clearer question specifications about temporal scope and exceptions, so that
reported answers match how practitioners read and apply the law.

Acknowledgments
We thank Ananya Karthik, Emily Robitschek, Allison Casasola, Yasmine Mabene, and Dan Bateyko for helpful feedback and comments.

References

CSLAW ’26, March 3–5, 2026, Berkeley, California

[22] Faiz Surani, Lindsey A. Gailmard, Allison Casasola, Varun Magesh, Emily J.
Robitschek, and Daniel E. Ho. 2025. What Is the Law? A System for Statutory
Research (STARA) with Large Language Models. In 20th International Conference
on Artificial Intelligence and Law.
[23] Robert W. Hahn. 2000. State and Federal Regulatory Reform: A Comparative
Analysis. The Journal of Legal Studies (June 2000). doi:10.1086/468098
[24] Nikki Zeichner, Amy Perez, Olivia Martin, Faiz Surani, Varun Magesh, Kit Rodolfa,
Daniel E. Ho, and Mihir Bhaskar. 2024. Introducing Artificial Intelligence Adjudicator Assistance (AIAA): A Research Initiative Exploring Ways to Streamline
Work for Adjudicators.
[25] Lucia Zheng, Neel Guha, Javokhir Arifov, Sarah Zhang, Michal Skreta, Christopher D Manning, Peter Henderson, and Daniel E Ho. 2025. A reasoning-focused
legal retrieval benchmark. In Proceedings of the 2025 Symposium on Computer
Science and Law. 169–193.

[1] [n. d.].
Introducing jurisdictional surveys on Westlaw Edge.
https:
//legal.thomsonreuters.com/en/insights/articles/jurisdictional-surveys-onwestlaw-edge
[2] 2009. Broken Laws, Unprotected Workers: Violations of Employment and Labor
Laws in America’s Cities.
[3] 2025. 50 State Surveys - Westlaw. https://legal.thomsonreuters.com/en/products/westlaw/50state-surveys.
AI Hallucination Cases Database – Damien Charlotin.
[4] 2025.
https://www.damiencharlotin.com/hallucinations/.
[5] 2025. AI Law Tracker. https://www.polarislab.org/ai-law-tracker.html.
[6] 2025.
AI-Powered 50 State Legal Surveys: Survey of Laws and
Regulations Available Within Minutes from LexisNexis Protégé.
https://www.lexisnexis.com/community/insights/legal/b/productfeatures/posts/ai-powered-50-state-legal-surveys-survey-of-laws-andregulations-available-within-minutes-from-lexisnexis-protege.
[7] Ben Bain and Ben Bain Tsang, Christine. 2024. Cutting Through “Policy Cruft” Niskanen Center.
[8] Ilias Chalkidis, Abhik Jana, Dirk Hartung, Michael Bommarito, Ion Androutsopoulos, Daniel Martin Katz, and Nikolaos Aletras. 2022. LexGLUE: A Benchmark
Dataset for Legal Language Understanding in English. arXiv:2110.00976 [cs]
doi:10.48550/arXiv.2110.00976
[9] Matthew Dahl, Varun Magesh, Mirac Suzgun, and Daniel E Ho. 2024. Large Legal
Fictions: Profiling Legal Hallucinations in Large Language Models. Journal of
Legal Analysis 16, 1 (Jan. 2024), 64–93. doi:10.1093/jla/laae003
[10] Zhiwei Fei, Xiaoyu Shen, Dawei Zhu, Fengzhe Zhou, Zhuo Han, Songyang Zhang,
Kai Chen, Zongwen Shen, and Jidong Ge. 2023. LawBench: Benchmarking Legal
Knowledge of Large Language Models. arXiv:2309.16289 [cs] doi:10.48550/arXiv.
2309.16289
[11] Neel Guha, Julian Nyarko, Daniel Ho, Christopher Ré, Adam Chilton, Aditya K,
Alex Chohlas-Wood, Austin Peters, Brandon Waldon, Daniel Rockmore, Diego
Zambrano, Dmitry Talisman, Enam Hoque, Faiz Surani, Frank Fagan, Galit Sarfaty,
Gregory Dickinson, Haggai Porat, Jason Hegland, Jessica Wu, Joe Nudell, Joel
Niklaus, John Nay, Jonathan Choi, Kevin Tobia, Margaret Hagan, Megan Ma,
Michael Livermore, Nikon Rasumov-Rahe, Nils Holzenberger, Noam Kolt, Peter
Henderson, Sean Rehaag, Sharad Goel, Shang Gao, Spencer Williams, Sunny
Gandhi, Tom Zur, Varun Iyer, and Zehua Li. 2023. LegalBench: A Collaboratively
Built Benchmark for Measuring Legal Reasoning in Large Language Models.
Advances in Neural Information Processing Systems 36 (Dec. 2023), 44123–44279.
[12] Neel Guha and Diego A. Zambrano. 2024. The State Statutes Project Special
Issue: Public Law in the States. Wisconsin Law Review 2024, 5 (2024), 1615–1636.
[13] Susan Hamill. 2007. As Certain as Death: A Fifty-State Survey of State and Local
Tax Laws. Working Papers (Nov. 2007).
[14] Emaan Hariri and Daniel E. Ho. 2025. AI for Statutory Simplification: A Comprehensive State Legal Corpus and Labor Benchmark. arXiv:2508.19365 [cs]
doi:10.48550/arXiv.2508.19365
[15] Minnesota Legislature. 2024.
Minnesota Statutes, § 116L.17, Subd. 11.
https://www.revisor.mn.gov/statutes/cite/116L.17#stat.116L.17.11.
[16] Daniel Locke and Guido Zuccon. 2022. Case Law Retrieval: Problems, Methods,
Challenges and Evaluations in the Last 20 Years. arXiv:2202.07209 [cs] doi:10.
48550/arXiv.2202.07209
[17] Varun Magesh, Faiz Surani, Matthew Dahl, Mirac Suzgun, Christopher D. Manning, and Daniel E. Ho. 2025. Hallucination-Free? Assessing the Reliability of
Leading AI Legal Research Tools. Journal of Empirical Legal Studies 22, 2 (June
2025), 216–242. doi:10.1111/jels.12413
[18] Stephanie R. Morain, Arthur Garson, and Jean L. Raphael. 2018. State-Level
Support for Tobacco 21 Laws: Results of a Five-State Survey. Nicotine & Tobacco
Research 20, 11 (2018), 1407–1411. jstor:26772024
[19] Lisa Ouellette, Amy Motomura, Jason Reinecke, and Jonathan Masur. 2025. Can
AI Hold Office Hours? Coase-Sandor Institute for Law & Economics Research Paper
Series (Jan. 2025).
[20] Jennifer Pahlka. 2023. Recoding America: Why Government Is Failing in the Digital
Age and How We Can Do Better. Henry Holt and Company.
[21] Andrew Stettner. 2021. 1 in 4 Workers Relied on Unemployment Aid During the
Pandemic.

<!-- page 12 -->
## Page 12

CSLAW ’26, March 3–5, 2026, Berkeley, California

A

Afane et al.

Reading Statutory Provisions

Temporal qualifiers in statutory provisions require careful attention to ensure accuracy. Figure 7 shows Vermont Statutes Section 1423, which
addresses Extended Benefits eligibility requirements. The question asks whether Vermont uses the alternative requirement of exceeding
1.5 times high-quarter wages to qualify for Extended Benefits. Subsection (a)(3) states that for eligibility periods based upon benefit years
beginning on and after January 3, 1988 and before March 7, 1993, total wages must equal or exceed one and one-half times the wages paid
in the highest quarter. However, subsection (a)(4) establishes that for eligibility periods based upon benefit years beginning on and after
March 7, 1993, the requirement changed to total wages exceeding 40 times the individual’s most recent weekly benefit amount. The 1.5 times
high-quarter wages provision applied only from January 1988 through March 1993 and is no longer in effect. Vermont does not currently use
this alternative requirement.

Figure 7: Vermont Statutes Section 1423 showing superseded Extended Benefits eligibility requirement with temporal limitation.

Some provisions create partial rather than complete waivers that require careful interpretation. Figure 8 shows Utah Code Section
35A-3-603, which addresses civil liability for overpayments. The question asks whether Utah waives recovery of nonfraud overpayments if
the overpayment was due to agency error. Subsection (5)(b) states that if the repayment obligation arose from an administrative error by the
department, the department may not recover attorney fees and costs. However, this provision only waives the department’s ability to collect
fees and costs associated with recovery actions. The underlying overpayment itself remains collectible under subsection (1), which requires
that a person who receives an overpayment shall, regardless of fault, return the overpayment or repay its value to the department. The
administrative error provision does not waive the principal overpayment amount. Utah does not waive recovery of the overpayment itself
when caused by agency error.

<!-- page 13 -->
## Page 13

Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys

CSLAW ’26, March 3–5, 2026, Berkeley, California

Figure 8: Utah Code Section 35A-3-603 showing limited waiver of attorney fees and costs only, not overpayment principal.
Medical exceptions to work search requirements represent a valid category for part-time work search eligibility. Figure 9 shows Colorado
Revised Statutes Section 8-73-108, which addresses work search requirements. The question asks whether part-time work search is acceptable
in the state. Subsection (4)(o)(I) states that an individual shall not be disqualified from benefits for any week the individual is unable to
work or seek full-time work if the individual provides medical documentation of a physical or mental impairment and the individual is
able to work and is seeking part-time work. This provision allows part-time work search as a medical accommodation for individuals with
documented impairments preventing full-time work. While not a general unrestricted allowance, medical-based part-time work search
provisions are recognized as a distinct category for states allowing those seeking only part-time work to be eligible for unemployment
compensation, alongside other categories such as claims based on part-time work history and unrestricted part-time work search eligibility.

Figure 9: Colorado Revised Statutes Section 8-73-108 showing medical exception for part-time work search as valid category for
part-time eligibility.
Figure 10 shows California UI Code Section 1375, which addresses overpayment liability and waiver conditions. The statutory text
establishes that persons who receive overpaid benefits are liable for repayment unless specific conditions apply. Subsection (a) authorizes
waivers when the overpayment was not due to fraud or willful nondisclosure, when overpayment was received without fault, and recovery

<!-- page 14 -->
## Page 14

CSLAW ’26, March 3–5, 2026, Berkeley, California

Afane et al.

would be against equity and good conscience. Subsection (c) provides waiver authority when overpayment resulted from employer inducement,
solicitation, or coercion. The DOL compilation lists California as having only a financial hardship waiver, omitting these equity-based and
employer-fault waiver grounds present in the statute.

Figure 10: California UI Code Section 1375 showing overpayment waiver provisions omitted from DOL compilation.

Some provisions require identifying specific qualifying conditions within lengthy statutory text. Figure 11 shows Colorado Revised
Statutes Section 8-73-110(3), which addresses retirement payment deductions from UI benefits. The question asks whether Colorado excludes
retirement payments from affecting base period work if the payments are not influenced by base period work. The full provision addresses
multiple payment scenarios and exceptions, but the key language appears in subparagraph (3)(a)(I): deductions apply to “a pension, retirement
or retired pay, or annuity that has been contributed to by a base period employer” and “any other similar periodic or lump-sum retirement
payment from a plan, fund, or trust which has been contributed to by a base period employer.” The repeated qualifier “contributed to by
a base period employer” restricts deductions to retirement payments connected to base period employment. Retirement payments from
non-base period sources fall outside this restriction and therefore do not affect base period work. Colorado excludes such payments.

<!-- page 15 -->
## Page 15

Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys

CSLAW ’26, March 3–5, 2026, Berkeley, California

Figure 11: Colorado Revised Statutes Section 8-73-110(3) showing retirement payment deduction provisions with base period
employer qualifier.

B

RegEx filters used for retrieval

STARA retrieval was restricted using RegEx filters applied to UI provisions, which typically appear in state labor code titles but sometimes
under unemployment compensation or other organizational schemes that vary by state. Each filter uses two positive lookaheads. The
first captures general unemployment insurance terminology. The second targets signals specific to each question batch. The benchmark
applied eight total filters across forty question types, with each filter tailored to a batch of five related questions. Two example batches
are provided below. Filters reduced computational requirements but created a tradeoff: those that use highly specific legal terminology
or numeric thresholds can miss provisions drafted with variant phrasing, potentially contributing to the false negatives documented in
Section 4.3.3.

<!-- page 16 -->
## Page 16

CSLAW ’26, March 3–5, 2026, Berkeley, California

Afane et al.

Batch 1: voluntary contributions, base period employer charging order, employer definition threshold,
nonprofit coverage expansion, alcohol or drug provisions
(?=.*(unemployment|UI|UC|employ|coverage|service|benefit|tax|contribution|experience.*rating|
misconduct|discharge|disqualif))(?=.*(voluntary.*contribut|voluntary.*payment|additional.*
contribut|improve.*rating|reduce.*rate|reserve.*ratio|benefit.*ratio|base.*period.*employer|
charging.*employer|inverse.*chronolog|reverse.*order|last.*employer.*first|sequential.*charg|
employer.*mean|employing.*unit.*that|one.*or.*more|four.*or.*more|\d+.*day|\d+.*week|\$\d
+|1500|1000|20000|twenty.*week|10.*day|calendar.*quarter|nonprofit|religious|charitable|
educational|501.*c.*3|church|exempt.*federal.*tax|FUTA.*3306|drug|alcohol|substance|controlled|
intoxicat|test.*positive|refuse.*test|under.*influence))

Batch 2: reserve ratio experience rating, automatic benefit adjustments, overpayment waivers,
retirement payment treatment, base period exclusions
(?=.*(unemployment|UI|UC|benefit|employ.*security|experience.*rating|contribution|premium|tax.*rate|
overpay|improper.*payment|retirement|pension|deduct|base.*period|weekly.*benefit|reserve|account|
compensation.*fund))(?=.*(reserve.*ratio|reserve.*balance|contributions.*minus.*benefit|
contributions.*paid.*less.*benefit|excess.*contribution|positive.*reserve|negative.*reserve|
reserve.*surplus|reserve.*deficit|percent.*of.*excess|maximum.*benefit.*percent|maximum.*weekly.*
benefit|average.*weekly.*wage|average.*weekly.*earning|automatic.*adjust|computed.*annually|
ensuing.*twelve.*month|employment.*cost.*index|waiv|absolve|cancel|uncollectible|death|died|
deceased|time.*limit|years.*following|de.*minimis|official.*advice|defeat.*purpose|retired|
disabled|pro.*rata|proportional|employee.*contribution.*pension|employer.*funded|only.*employer.*
paid|attributable.*to.*contribution|apply.*only.*if|does.*not.*apply|limited.*to.*base|only.*if.*
base.*period))

C

Example Prompts and Input Constraints

Commercial legal AI platforms impose varying input limitations that constrain their ability to process complex statutory questions. Lexis+ AI
accepts queries up to 5,000 characters, allowing full context from the benchmark dataset, while Westlaw AI restricts input to 300 characters,
requiring substantial compression of contextual information. The impact varies by question complexity: questions requiring minimal context,
such as those about alcohol or drug provisions, face limited disadvantages, while questions requiring extensive definitional context face
substantial constraints.

Table 8: Prompt comparison for alcohol and drug provisions question.
System

Prompt

STARA and Lexis+ AI Context: A separation is considered involuntary in cases where there is a lack of work or
reduction in force, or when an employer terminates the employment of an individual. In
terminations from employment, the state looks to whether the individual engaged in misconduct
to determine if the individual is eligible for UC. If a separation was not caused by any action or
conduct of the individual, benefits would not be denied.
Question: Does the state have provisions in their unemployment compensation law dealing
specifically with alcohol and/or illegal drugs, and testing for alcohol or illegal drugs?
Westlaw AI

States define gross misconduct as theft, assault, felonies, intoxication, safety violations affecting
UC eligibility. Does the state include employers other than the last employer in determining
disqualification for gross misconduct? Reply TRUE if yes to multiple employers, FALSE if no.

<!-- page 17 -->
## Page 17

Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys

CSLAW ’26, March 3–5, 2026, Berkeley, California

Table 9: Prompt comparison for agricultural labor coverage question.
System

Prompt

STARA and Lexis+ AI Context: The FUTA agricultural labor provisions apply to employing units who paid wages in
cash of $20,000 or more for agricultural labor in any calendar quarter in the current or preceding
calendar year, or who employed 10 or more workers on at least one day in each of 20 different
weeks in the current or immediately preceding calendar year. Under FUTA, agricultural labor is
performed when workers raise or harvest agricultural or horticultural products on a farm, work
in connection with the operation, management, conservation, improvement, or maintenance of
a farm and its tools and equipment, handle, process, or package any agricultural or horticultural
commodity if a farm produced over half of the commodity, do work related to cotton ginning
or processing crude gum from a living tree, or do housework in a private home if it is on a farm
operated for profit. The term “farm” includes stock, dairy, poultry, fruit, fur-bearing animals,
and truck farms, as well as plantations, ranches, nurseries, ranges, greenhouses, or other similar
structures used primarily for raising agricultural or horticultural commodities, and orchards.
Agricultural labor does not include reselling activities that do not involve any substantial
activity of raising agricultural or horticultural commodities. Most states have followed the
FUTA provision and limited coverage to service performed on large farms. Any variation from
these exact federal thresholds means the state has different agricultural coverage requirements.
Question: Does the state have provisions for agricultural labor which differ from the FUTA 20
weeks/$20,000 rule?
Westlaw AI

Return TRUE or FALSE. FUTA baseline: $20,000 in a quarter or 10 workers in 20 weeks. Does
the state have provisions for agricultural labor which differ from the FUTA 20 weeks/$20,000
rule? TRUE only if statute differs from the baseline in thresholds or weeks; if it matches, return
FALSE.

Tables 8 and 9 illustrate how input constraints affect prompt quality. The agricultural labor coverage question demonstrates how severe
compression affects complex statutory analysis. STARA and Lexis+ AI received detailed context explaining FUTA provisions, the definition
of agricultural labor, farm operations, coverage thresholds, and the specific variations that constitute differences from federal requirements.
This context totaled over 1,500 characters and specified precisely what counts as a meaningful difference from federal standards. Westlaw
AI’s 300-character limit forced elimination of essential definitional context about what constitutes agricultural labor, what counts as a farm,
which activities are excluded, and what types of variations matter. Without this framework, systems cannot reliably distinguish between
meaningful statutory differences and superficial variations in phrasing. Questions requiring detailed legal specifications cannot be adequately
conveyed within 300 characters, placing Westlaw AI at a fundamental disadvantage for complex statutory analysis.

D

Response Length and Impact on Verification

The length and structure of system responses significantly affect the effort required to verify outputs. For the SNAP overissuance deduction
question, which asks whether states have statutory authority to deduct uncollected SNAP benefits from unemployment compensation,
response formats varied substantially across platforms.

<!-- page 18 -->
## Page 18

CSLAW ’26, March 3–5, 2026, Berkeley, California

Afane et al.

Figure 12: Westlaw AI response for Alaska on SNAP overissuance deduction authority, showing a false positive with multiple
unrelated statutory citations requiring extensive verification.

Westlaw AI generated lengthy responses that cited multiple provisions, some tangentially related or unrelated to the specific question.
Figure 12 illustrates this verbose output format. For Alaska, where the correct answer is False, Westlaw AI produced a false positive citing four
different statutory provisions. The response referenced AS § 23.20.401 (child support deductions), AS § 23.20.085 (reciprocal arrangements
for interstate benefit payments), AS § 23.20.390 (recovery of improperly paid unemployment benefits), and 7 AAC 46.021 (SNAP program
collection procedures). None of these provisions actually authorize deduction of SNAP overissuances from unemployment benefits. The
child support statute addresses only Title IV-D support obligations. The reciprocal arrangements provision concerns UI-to-UI coordination
between states. The improper payment recovery statute applies to UI overpayments within the same program. The SNAP regulation describes
collection within the SNAP program itself. This verbose output requires extensive review to identify the reasoning error.
Lexis+ AI provided more concise responses than Westlaw AI and maintained significantly lower false positive rates. For this question,
Lexis+ AI identified only three states as having SNAP deduction authority, all correct and included in the DOL compilation, producing zero
false positives. Figure 13 illustrates this output format. However, Lexis+ AI achieved low false positive rates through conservative retrieval
that resulted in numerous false negatives, missing many valid authorities captured by both STARA and the DOL compilation.

<!-- page 19 -->
## Page 19

Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys

CSLAW ’26, March 3–5, 2026, Berkeley, California

Figure 13: Lexis+ AI response format for SNAP overissuance deduction question, showing concise outputs with specific statutory
references and zero false positives but limited recall.

Figure 14: STARA response for Alabama on SNAP overissuance deduction authority, showing concise citation to the authorizing
statute.
STARA provided concise responses with direct statutory citations. For Alabama, where the correct answer is True, STARA cited the
specific authorizing provision (AL § 25-11-14) with minimal additional text, enabling rapid verification against the statute. Figure 14 shows
this streamlined output format.
The verification burden varies significantly with response length and citation quality. Westlaw AI’s lengthy responses citing multiple
tangentially related provisions require extended review to parse reasoning and identify errors. Lexis+ AI maintains verification efficiency
through brevity but sacrifices completeness. STARA’s focused citations enable quick validation against source statutes. These differences in
output structure directly affect the practical utility of each system for legal research requiring verified answers.

E

Alternative Base Period

The alternative base period question identifies states that offer alternative calculation methods for determining UI eligibility when claimants
have insufficient wages in the regular base period to qualify for benefits. The regular base period is typically the first four of the last

<!-- page 20 -->
## Page 20

CSLAW ’26, March 3–5, 2026, Berkeley, California

Afane et al.

five completed calendar quarters before filing a claim. The most common alternative is the last four completed quarters, though the DOL
compilation documents several states offering multiple variations. Massachusetts allows the last three quarters plus any weeks of work
in the quarter in which the claim is filed, with claimants also permitted to elect this alternative base period if it results in a 10% or more
increase in weekly benefit amount. New Jersey provides two alternatives: either the last four completed quarters or the last three completed
quarters plus any weeks of work in the quarter in which the claim is filed. Vermont similarly offers two alternatives: the last four quarters
or, if still ineligible, the last three quarters plus any weeks of work in the quarter in which the claim is filed. The alternative base period
represents a different calculation method rather than an extension or modification of the time frame.
The DOL compilation identified 38 states with alternative base periods. STARA identified 35 of these states, missing Arizona, Nevada,
and Wisconsin, and produced two apparent false positives in Missouri and Wyoming. Manual verification confirmed Missouri as a correct
identification of a DOL omission, while Wyoming represented a reasoning error, yielding one actual DOL gap discovered by STARA. Lexis+
AI identified 19 states total, correctly capturing 15 of the 38 states in the DOL compilation and generating four apparent false positives:
Missouri (correct, also identified by STARA and Westlaw AI), Alabama, Tennessee, and Texas. Westlaw AI identified 49 states as having
alternative base periods, correctly capturing 37 of the 38 states in the DOL compilation while missing South Dakota, which the DOL report
identifies as having an alternative base period of the last four completed quarters. Westlaw AI’s 49 affirmative responses include 12 apparent
false positives beyond the DOL compilation.
Tables 10 and 11 present verification results for STARA’s and Lexis+ AI’s apparent false positives. Table 12 presents four representative
reasoning errors from Westlaw AI’s 12 apparent false positives, all of which proved to be actual errors following comprehensive verification.

Table 10: Verification of STARA apparent false positives on alternative base period question.
State

STARA Response

Verification Outcome

Missouri

True. “Section 288.501 specifically es- Correct (DOL Omission) — Missouri Code § 288.501(1)
tablishes an ‘alternate base period’ for explicitly provides: “If a claimant does not have sufficlaimants who do not have sufficient cient wages in the base period to be an insured worker,
wages in the regular base period. The as those terms are defined in section 288.030, the instatute states: ‘If a claimant does not dividual’s base period shall be the four most recently
have sufficient wages in the base period completed calendar quarters preceding the first day of
to be an insured worker...the individual’s the individual’s benefit year. Such base period shall be
base period shall be the four most re- known as the ‘alternate base period’.” This is a valid
cently completed calendar quarters pre- alternative base period provision absent from the DOL
ceding the first day of the individual’s compilation. The statute contains contingent provisions
benefit year. Such base period shall be tied to the American Recovery and Reinvestment Act of
known as the “alternate base period”.’ ” 2009, but the core alternative base period authorization
Cites Mo. Rev. Stat. § 288.501.
represents a legitimate provision missed by DOL.

Wyoming

True. “Section 27-3-102 defines ‘base pe- Reasoning Error — Wyoming Statute § 27-3-102(a)(i)
riod’ as ‘the first four (4) of the last five grants the commission regulatory authority to define
(5) completed calendar quarters immedi- what constitutes a base period calculation but does not
ately preceding the first day of an indi- itself establish an alternative base period available to
vidual’s benefit year or any other twelve claimants who fail to qualify under the regular base
(12) month period specified by commis- period. An alternative base period requires an actual alsion regulation.’ This statutory language ternative calculation method available when the regular
explicitly authorizes the commission to base period yields insufficient wages, not merely regestablish alternative base period calcula- ulatory flexibility in defining the base period concept.
tions beyond the standard regular base Without evidence of commission regulations establishperiod.” Cites Wyo. Stat. § 27-3-102.
ing such an alternative for claimants with insufficient
wages, this statutory language does not demonstrate
an alternative base period as defined by the evaluation
standard.

<!-- page 21 -->
## Page 21

Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys

CSLAW ’26, March 3–5, 2026, Berkeley, California

Table 11: Verification of Lexis+ AI apparent false positives on alternative base period question.
State

Lexis+ AI Response

Missouri

True. “Missouri uses an alternative base Correct (DOL Omission) — As verified in STARA’s analperiod for individuals who lack suffi- ysis, Missouri Code § 288.501(1) establishes a valid alcient wages in the regular base period. ternative base period provision missed in the DOL comThis alternative base period includes pilation.
the four most recently completed calendar quarters preceding the benefit year.”
Cites § 288.501 R.S.Mo.

Verification Outcome

Alabama

True. “Alabama provides an alternative Reasoning Error — Neither cited provision establishes
base period for individuals who do not an alternative base period. Alabama Code § 25-4-54
qualify under the regular base period. addresses benefit charge relief for employers under speThe statute specifies that the last four cific circumstances such as natural disasters and benefit
completed calendar quarters may be adjustments, not alternative base period calculations for
used to determine eligibility if the indi- claimants. Alabama Code § 25-4-76 addresses benefit
vidual lacks sufficient wages in the regu- calculation methods for maritime workers based on avlar base period.” Cites Code of Ala. § 25- erage quarterly earnings rather than highest two quar4-54, Code of Ala. § 25-4-76.
ters, which is a different benefit computation method
for a specific worker category, not an alternative base
period available to claimants who fail monetary eligibility under the regular base period.

Tennessee

True. “Tennessee allows for an alterna- Reasoning Error — Tennessee Code § 50-7-218 prevents
tive base period for individuals who lack overlapping base periods between consecutive benesufficient wages in the regular base pe- fit years by stipulating that “if the first quarter of the
riod. This alternative base period in- last five (5) completed calendar quarters was included
cludes the last four completed calendar in the base period applicable to any individual’s prequarters immediately preceding the ben- vious benefit year, the individual’s base period shall
efit year.” Cites Tenn. Code Ann. § 50-7- be the last four (4) completed calendar quarters.” This
218.
is an anti-overlap mechanism ensuring no quarter is
used twice, not an alternative base period for claimants
with insufficient wages. The provision also addresses
extended base periods for workers’ compensation recipients, which is distinct from an alternative base period.

Texas

True. “Texas provides an alternative base Reasoning Error (Extended Base Period) — Texas Labor
period for individuals who are precluded Code § 201.011(1)(B) provides an extended base period
from working due to a medically veri- for individuals “precluded because of a medically verfiable injury or illness. This alternative ifiable injury or illness from working during a major
base period includes the first four cal- part of a calendar quarter,” allowing use of “the first
endar quarters of the five consecutive four calendar quarters of the five consecutive calendar
calendar quarters preceding the illness quarters preceding the calendar quarter in which the illor injury.” Cites Tex. Lab. Code § 201.011. ness began or the injury occurred.” This is an extended
base period provision for individuals with workplace
injuries or illnesses, not an alternative base period available to all claimants who fail monetary eligibility under
the regular base period. The provision extends the lookback window for a specific circumstance rather than
providing a general alternative calculation method.

<!-- page 22 -->
## Page 22

CSLAW ’26, March 3–5, 2026, Berkeley, California

Afane et al.

Table 12: Representative Westlaw AI reasoning errors on alternative base period question (correct answer: False for all four
states).
State

Westlaw AI Response

Indiana

True. “For individuals who received Reasoning Error (Extended Base Period) — Indiana Code
worker’s compensation benefits for § 22-4-2-12.5 establishes an extended base period for work52 weeks or less during the regular ers’ compensation recipients, not an alternative base period.
base period and, as a result, do not The DOL report confirms this designation as “EBP: Up to 4
meet the wage credit requirements, quarters preceding the last day the individual was able to
the base period is redefined as the work.” An extended base period extends the timeframe for
first four of the last five completed wage calculation under specific circumstances (workplace
calendar quarters immediately pre- injury with workers’ compensation), whereas an alternative
ceding the last day the individual base period provides a different calculation method (typiwas able to work due to their injury.” cally the last four completed quarters) for claimants who
Cites IC 22-4-2-12.5.
fail general monetary eligibility. Westlaw AI conflates these
distinct concepts.

Error Analysis

Kentucky

True. “If an individual lacks suffi- Reasoning Error (Extended Base Period) — Kentucky Recient base-period wages due to a vised Statute § 341.090(1) explicitly establishes an “extended
job-related injury and has received base period” for workers’ compensation recipients, not an
or was eligible to receive workers’ alternative base period. The statute uses the term “extended
compensation, an extended base pe- base period” throughout and limits availability to individuriod will be substituted for the cur- als who “lack sufficient base-period wages because of a jobrent base period on a quarter-by- related injury” and received workers’ compensation. This
quarter basis as needed to establish extends the lookback window for specific circumstances
a valid claim or to increase the ben- rather than providing an alternative calculation method for
efit rate.” Cites KRS § 341.090.
claimants who fail general monetary eligibility.

Louisiana

True. “Louisiana law provides for Reasoning Error — Louisiana Revised Statutes § 23:1472(4)
the use of an Alternative Base Pe- defines “base period” as “the first four of the last five comriod when a claimant fails to meet plete calendar quarters immediately preceding the first day
monetary eligibility under the reg- of an individual’s benefit year.” Section 23:1600(5) establishes
ular base period and uses the last monetary eligibility requirements but does not authorize an
four completed calendar quarters.” alternative base period. Westlaw AI provides no statutory
Cites LSA-R.S. 23:1472(4), LSA-R.S. language establishing an alternative for claimants with in23:1600(5).
sufficient regular base period wages. The cited provisions
define only the regular base period and eligibility conditions.

Mississippi

True. “Mississippi law provides for Reasoning Error — Mississippi Code § 71-5-11(A) defines
the use of an alternative base pe- “base period” as “the first four (4) of the last five (5) completed
riod when a claimant fails mone- calendar quarters immediately preceding the first day of
tary eligibility under the regular an individual’s benefit year.” Sections 71-5-511 and 71-5base period and uses the last four 513 establish eligibility requirements and disqualification
completed calendar quarters.” Cites criteria without authorizing an alternative base period. None
Miss. Code Ann. § 71-5-11, Miss. of these provisions create an alternative calculation method
Code Ann. § 71-5-511, Miss. Code for claimants who fail monetary eligibility under the regular
Ann. § 71-5-513.
base period.

Beyond these illustrative examples, Westlaw AI’s 12 apparent false positives exhibited consistent error patterns. In Alabama, Florida, and
North Dakota, Westlaw AI cited base period definitions, benefit calculation provisions, or eligibility requirements without any language
authorizing an alternative for claimants with insufficient regular base period wages. In Indiana and Kentucky, Westlaw AI mischaracterized
extended base period provisions for workers’ compensation recipients as alternative base periods, conflating these distinct concepts despite
the DOL report explicitly designating them as extended base periods. In Louisiana, Mississippi, North Carolina, Pennsylvania, and Wyoming,
Westlaw AI made entirely unsupported claims that states “provide for” or “allow” alternative base periods while citing only regular base
period definitions and general eligibility requirements. In Tennessee and Texas, Westlaw AI cited anti-overlap provisions and injury-related
extended base periods respectively, neither of which constitute alternative base periods available to claimants who fail general monetary
eligibility. Across all 12 false positives, Westlaw AI consistently misinterpreted standard unemployment insurance provisions as alternative
base period authorization, speculated about alternative mechanisms without statutory support, or conflated alternative base periods with
extended base periods or other distinct legal concepts.

<!-- page 23 -->
## Page 23

Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys

F

CSLAW ’26, March 3–5, 2026, Berkeley, California

Multi-Quarter Weekly Benefit Amount Method

The multi-quarter weekly benefit amount calculation question identifies states that compute unemployment benefits using wages from
multiple quarters. States use various methods including high-quarter (most common), multi-quarter, annual-wage, and weekly-wage methods.
The multi-quarter method aggregates wages across two or more quarters before applying the divisor, reflecting a broader employment
pattern than single-quarter approaches. Westlaw AI generated 21 apparent false positives with six correct and 15 reasoning errors. Lexis+ AI
produced five apparent false positives with two correct (Washington, Oregon) and three errors (New Hampshire, Wisconsin, West Virginia).
The errors typically involved conflating eligibility requirements with benefit calculation formulas or misinterpreting multi-quarter eligibility
thresholds as determining the benefit amount when the actual calculation used only the highest quarter.
Tables 13 and 14 illustrate representative reasoning errors from Lexis+ AI and Westlaw AI, showing how both systems confused
multi-quarter eligibility requirements with multi-quarter benefit calculation methods.

Table 13: Lexis+ AI reasoning errors on multi-quarter weekly benefit amount method (correct answer: False for both states).
State
New
(False)

Lexis+ AI Response

Error Analysis

Hampshire True. “The weekly benefit amount Reasoning error: The statute requires earnings in at
is determined based on annual earn- least two quarters as an eligibility threshold, not as
ings, requiring earnings in at least part of the benefit calculation. The actual benefit fortwo calendar quarters. This ap- mula uses annual earnings divided by 26, which is an
proach incorporates multiple quar- annual-wage method, not a multi-quarter aggregation
ters to calculate benefits, reflecting method. Eligibility requirements do not determine cala more comprehensive employment culation methodology.
pattern.” Cites RSA 282-A:25.

Wisconsin (False)

True. “Weekly benefits are calcu- Reasoning error: The statute explicitly states benelated as 4% of the base period wages fits equal 4% of wages “paid during that quarter of
paid during the quarter with the the employee’s base period in which the employee
highest earnings, rounded down were paid the highest total wages.” This is a standard
to the nearest dollar. This method high-quarter method (1/25 of highest quarter). The
incorporates multiple quarters to reference to “base period wages” does not change that
determine the base period wages.” only the highest quarter is used in the actual calculaCites Wis. Stat. § 108.05.
tion.

Table 14: Westlaw AI reasoning errors on multi-quarter weekly benefit amount method (correct answer: False for both states).
State

Westlaw AI Response

Iowa (False)

True. “These provisions confirm Reasoning error: Westlaw AI explicitly states these
that Iowa employs a multi-quarter provisions determine “eligibility for unemployment
method for calculating eligibility for benefits” rather than the benefit calculation method.
unemployment benefits.” Cites Iowa The statute requires comparing total base-period
Code § 96.4(4)(a) requiring wages at wages to 1.25 times the highest quarter to determine if
least 1.25 times highest quarter dis- the claimant qualifies for benefits. This is a monetary
tributed across base period, and al- eligibility threshold, not the formula for computing
ternative base period using last four weekly benefit amounts. Westlaw AI conflates eligiquarters.
bility determination with benefit computation.

Error Analysis

Kentucky (False)

True. “This calculation method con- Reasoning error: These provisions establish monetary
siders wages from multiple quarters eligibility requirements, not the benefit calculation
(the base period) to determine eligi- formula. The statute specifies minimum wage threshbility and benefit amounts, rather olds across quarters to qualify for benefits but does
than relying solely on a single quar- not indicate that wages from multiple quarters are agter.” Cites KRS 341.350(6) requiring gregated or averaged in computing the weekly benefit
highest quarter wages of at least amount. Westlaw AI states the method determines
$1,500 and total base-period wages “eligibility and benefit amounts” but provides no statuat least 1.5 times highest quarter, tory text showing multi-quarter aggregation in the
plus KRS 341.090 defining base pe- actual benefit formula.
riod as four quarters.

<!-- page 24 -->
## Page 24

CSLAW ’26, March 3–5, 2026, Berkeley, California

G

Afane et al.

Voluntary Contributions to Reduce Unemployment Tax Rates

The voluntary contributions question asks whether states permit employers to make voluntary payments to the unemployment compensation
fund specifically to obtain lower contribution rates. The evaluation standard requires provisions to explicitly authorize employers to make
voluntary contributions or payments and establish a clear connection between these payments and obtaining reduced or lower rates. Both
elements must be present: authorization for voluntary payments and demonstration that such payments result in lower rates.
Table 15: Westlaw AI reasoning errors on voluntary contributions (correct answer: False for all four states).
State

Westlaw AI Response

Error Analysis

Alaska

True. “Alaska Statute § 23.20.170(c) Reasoning error: The cited provisions establish Alaska’s
establishes a standard rate of contri- experience rating system and eligibility requirements for
butions for employment at 5.4 per- rate reductions based on compliance and experience, but
cent of wages paid, with reductions contain no language authorizing voluntary contributions.
from the standard rate permitted un- Westlaw AI claims the general statement that “reductions
der AS 23.20.280–23.20.310. This in- from the standard rate” are permitted “indicates that emdicates that employers may take ac- ployers may take actions, such as voluntary contributions”
tions, such as voluntary contribu- without any statutory text supporting this inference. The
tions, to adjust their rates.” Cites AS analysis conflates the existence of rate variation provisions
§ 23.20.170, AS § 23.20.280.
with authorization for voluntary payments when these are
entirely separate concepts.

Delaware

True. “Employers may adjust their Reasoning error: Section 3350 describes how the Departassessment rates based on their ben- ment calculates and administratively assigns rates based
efit wage ratio and other factors.” on employers’ historical benefit wage ratios, not how emCites 19 Del.C. § 3350.
ployers can voluntarily make payments to reduce rates. The
phrase “adjust their assessment rates” is misleading—the
statute provides no mechanism for employers to proactively
adjust rates through voluntary contributions. Westlaw AI
fundamentally misinterprets rate calculation provisions as
authorization for voluntary contribution mechanisms, conflating administrative rate determination with employerinitiated voluntary payments.

Tennessee

True. “Employers can make volun- Reasoning error: The cited statute contains absolutely no
tary contributions to improve their language about voluntary contributions, 120-day deadlines,
reserve ratio, which is used to cal- or nonrefundability provisions. Tennessee Code § 50-7-403
culate their UI tax rate. Voluntary establishes only how reserve ratios are calculated (premicontributions must be made within ums paid minus benefits charged, divided by average taxable
120 days after the start of the rate payroll) based on required payments through the normal
year. These contributions are non- experience rating system. Westlaw AI fabricates specific
refundable unless there is an error.” procedural details—including the 120-day deadline and nonCites T.C.A. § 50-7-403.
refundability rules—that do not exist anywhere in the cited
provision, creating an entirely fictional voluntary contribution system without any statutory foundation.

Utah

True. “When a successor acquires a Reasoning error: Utah Administrative Code Rule R994-303business, the successor’s contribu- 106 addresses only successorship—how contribution rates
tion rate may be computed based are calculated when one business acquires another and exon the combined experience of the perience rating accounts are transferred. This is a transfer of
predecessor and successor. This in- existing experience provisions, not a voluntary contribution
dicates that voluntary contributions mechanism. Westlaw AI claims successorship rate computacan influence the rate calculation.” tion “indicates that voluntary contributions can influence
Cites U.A.C. R994-303-106.
the rate calculation,” fundamentally confusing the transfer
of an acquired business’s existing experience rating with
authorization for employers to make voluntary additional
payments to reduce their own rates.

<!-- page 25 -->
## Page 25

Benchmarking Legal RAG: The Promise and Limits of AI Statutory Surveys

CSLAW ’26, March 3–5, 2026, Berkeley, California

The DOL compilation originally identified 28 states permitting rate reduction through voluntary contributions. STARA identified 24 of
these states, missing Louisiana, New Mexico, New York, and Michigan. Westlaw AI also identified 24 of the original 28, missing Kansas, West
Virginia, New York, and Michigan. Lexis+ AI had substantially lower recall, identifying only eight of the original 28 states, all of which were
also identified by the other systems.
Beyond the DOL’s 28 states, Lexis+ AI identified no additional states. STARA identified one additional state (Oregon), where the
provision mentions voluntary contributions but establishes no connection to rate reduction—a false positive stemming from incomplete
statutory language. Westlaw AI identified 16 states not included in the DOL report, all of which proved to be reasoning errors through
comprehensive verification. These errors followed systematic patterns: conflating experience rating systems with voluntary contribution
authorization, misinterpreting payment method elections (contribution versus reimbursement) as voluntary rate reduction mechanisms,
treating successorship rate calculations as evidence of voluntary contributions, and fabricating specific procedural details without statutory
support. Table 15 presents four representative reasoning errors from Westlaw AI, demonstrating how the system consistently mischaracterized
standard unemployment insurance provisions as voluntary contribution mechanisms.
Westlaw AI’s errors exhibited consistent patterns across all 16 false positives. In Alabama and Florida, Westlaw AI cited purely procedural
regulations governing protests and appeals of rate determinations as evidence of voluntary contribution authority. In Hawaii, Illinois, and
Maryland, the system pointed to general rate calculation provisions and experience rating definitions, speculating without statutory support
that these frameworks “suggest” or “imply” voluntary contribution mechanisms. In Mississippi and Nevada, Westlaw AI cited state-level
reserve ratio definitions (measuring overall trust fund solvency) and incorrectly claimed these metrics could be improved through individual
employer voluntary contributions. In Montana and New Hampshire, the system mischaracterized reimbursement payment elections (allowing
certain employers to pay actual benefit costs instead of quarterly contributions) as evidence of “flexibility” in contribution methods that
“suggests” voluntary payment authority. In Vermont and Virginia, Westlaw AI provided no specific statutory text and instead made completely
speculative claims about “the general framework” supporting voluntary contributions, with Virginia’s analysis acknowledging “the provided
statutes do not explicitly mention this 120-day deadline” yet still concluding affirmatively based on fabricated assertions about “general
practice.” Across all cases, Westlaw AI consistently conflated different statutory concepts—experience rating existence, rate calculation
methodologies, payment method elections, successorship transfers, and appellate procedures—with authorization for voluntary contributions
to reduce rates, despite the absence of any explicit voluntary contribution language in the cited provisions.

