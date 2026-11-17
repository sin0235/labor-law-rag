# NitiBench+: A Temporal Thai Legal Question Answering Benchmark Across 17 Domains
---
source_pdf: "31_NitiBench_Plus_Temporal_Thai_Legal_QA.pdf"
pages: 52
language: "English / source text"
conversion: "Automated text extraction from PDF via pdftotext; figures remain as captions or extracted text where available."
---

<!-- page 1 -->
## Page 1

FourCorners

VISAI AI

NitiBench+ : A Temporal Thai Legal
Question Answering Benchmark Across 17 Domains
Pawitsapak Akarajaradwong1
1

Sarana Nutanong2

FourCorners Team, VISAI AI, Thailand

Chompakorn Chaksangchaichot1
2

VISTEC, Thailand

arXiv:2611.03576v2 [cs.CL] 3 Nov 2026

{pawitsapaka_visai, sarana.n, chompakornc_pro}@vistec.ac.th

Abstract
Law changes over time. A court decides a case under the law in force on that day, and legal QA benchmarks
grade answers against today’s law. We checked 156,650 decisions of four Thai courts. Up to 67% of them
cite law that has since been amended or repealed. We introduce NitiBench+ , the sequel of our NitiBench, a
Thai legal QA benchmark with 1,670 items across 17 domains, built from decisions of three courts. For each
cited section it holds both the text in force on the decision date and the current text, and its retrieval corpus
holds every dated version of every Thai statute section. Answers are graded on the Thai Bar Council rubric,
the Bar-standard score, and on the overlap between the cited sections and the court’s. The report has two
parts. Part I measures the cost of the wrong text on 13 open-weight models. Reading the current text of
amended law drops the Bar-standard score by 0.25 and missing repealed law drops it by 0.79. The penalty
comes from rule changes, 0.45 on the 428 rule-changed items and none on the 331 wording-only items, and
Citation F1 does not see it. The text in force is the fair setting. Part II benchmarks today’s models on that
setting. A public leaderboard ranks 28 models on a held-out test split of 500 items stratified by domain, with
a validation split of the same shape released for public use, from memory alone, with the court’s sections
provided, and as a retrieval agent over the law in force, with the cost per item and the hallucinated citations.
The best model scores 7.78 out of 10 and the best open-weight model 6.39. Without a search tool only five
open-weight models recall any Thai law, and with it 22 of the 28 models gain and six lose. Leaderboard will
take new models as they are released. Legal benchmarks must track dates, and on the right text today’s
models still leave a wide gap on Thai law.
Dataset

VISAI-AI/nitibench-plus

Leaderboard

benchmark.fourcorners.law

This report describes the evaluation of language models. Nothing in it is legal advice, and no model output quoted here
should be relied on for a legal decision.

1 Introduction
Language models are already asked questions of Thai law. Lawyers, students and the public ask which
section applies to a set of facts, what the consequence is, and how a court would decide. A benchmark
that measures how well a model does this needs four things. (1) It needs questions from real disputes,
with the verdict and the reasoning a court gave. (2) It needs the grading a Thai lawyer would apply, which
scores the reasoning and not only the outcome. (3) It needs the full statute book, so that a model can be
tested as a retrieval agent and not only from memory. And (4) it needs the version of each section that was
in force when the case was decided, because the law changes and a court applies the law of its day.
No Thai legal benchmark has had the four together. Our earlier benchmark, NitiBench [1], asks questions
written for the Civil and Commercial Code and the Revenue Code against a 2024 snapshot of the text,
1

<!-- page 2 -->
## Page 2

Supreme Court, decided 2014. An insured woman died without spouse, children,
parents or named beneficiary. Her sister claims the old-age lump sum from the Social Security Fund.
Question. May the sister receive it as an heir?
The court. No. The lump sum goes only to the heirs the section names, and a sibling is not among them.
Gold citation, Social Security Act §77 quater, text by version
1999 text

2015 text

not yet enacted
decision 2014

today (2026)

Text in force (1999)

Current text (2015)

“…to the children, the spouse and the
parents.”

“…when none of these exists, to the
full siblings, half siblings, grandparents…”

Model No. A sibling is not among the
heirs the section names.

Model Yes. The sister is first in line
under the amended section.

3 matches the court

7 wrong for this case

Figure 1. An item of NitiBench+ . The cited section was rewritten after the decision. The same model reads the same
case with the text in force on that day or with the current text.

and two years later 2.3% of its citations are already outdated (§2). Benchmarks for English and Chinese
law treat the law as a fixed text as well [27, 28, 33].
NitiBench+ , its sequel, has all of them. The benchmark is temporal in one sense only. Every question carries the date of its case, and the answer is graded against the law in force on that date. It holds 1,670 items
and 4,071 sub-questions from decisions of three Thai courts, in 17 domains of law from family and succession to administrative contracts (§4). Each item gives the fact pattern and asks for the verdict, the reasoning and the sections applied, and the gold answer is copied from the decision. Answers are graded on the
Thai Bar Council rubric, from 0 to 10, which we call the Bar-standard score, and on the overlap between
the sections the model cites and the sections the court relied on (§5). Every gold citation is resolved to
the version in force on the decision date and paired with the current text (Figure 1). The retrieval corpus
holds every version of every Thai statute section, 394,943 dated texts of 106,041 sections.
We built the benchmark for two purposes.
The first is to show that the version of the text matters, and to set up the task so that it does not distort the
score. Law is not a fixed text. Statutes are amended and repealed. A question taken from a court decision
has its answer in the text in force on that day, not in the current text. Across 156,650 decisions of four Thai
courts, the cited law has changed since the decision in up to 67% of the cases by court, and of the 1,031
Acts Parliament has passed since 2002, 55% amend or repeal an earlier one (§3). Of 53 legal benchmarks
from 19 jurisdictions, none grades the version of the law. A benchmark that checks the section number
but not the version rewards an answer drawn from the wrong text. We ask what happens when a model
reads the current text of a correct section, and whether searching the law in force on the decision date
fixes the problem. We ran two experiments on 13 open-weight models over the full benchmark. First, we
gave the model the correct citation and swapped the version, the text in force or the current text. Second,
we placed the model in a retrieval agent and changed its index from the current text to the text in force
on the decision date. Reading the current text of an amended section lowers the Bar-standard score by

2

<!-- page 3 -->
## Page 3

0.25 points. For questions on repealed sections, the current text contains no provision for the model to
cite, and the score falls by 0.79 points. Searching the law in force recovers part of these points for the
models that search, and none for the models that do not (Part I, §6). The text in force is the fair setting for
a question taken from a dated decision, and every result in Part II uses it.
The second is to measure today’s models on that setting. Lawyers, students and the public already put
legal questions to language models, and no measurement says how far the answers can be trusted. We
run a public leaderboard on a held-out test split of 500 items stratified by domain, 29 or 30 per domain,
so that a new model can be added at a bounded cost, and we release a validation split of the same shape.
It ranks 28 models in three settings, from memory alone, with the court’s sections provided, and as a retrieval agent over the law in force, and it reports the cost per item, the hallucinated citations and the score
by domain. The leaderboard then asks what limits the models, the knowledge of the statutes, the use of a
search tool, or the application of the law to the facts, and what Thai and legal post-training adds to a base.
The leading model scores 7.78 out of 10 as a retrieval agent and the best open-weight model 6.39 (Part II,
§7).
This report makes three contributions.
1. A temporal benchmark. NitiBench+ , 1,670 items from three courts in 17 domains, with every gold citation resolved to the version in force on the decision date and paired with the current text, and the full
dated statute corpus to retrieve from.
2. The cost of the version. An audit of 156,650 Thai decisions, and the score 13 open-weight models lose
when they read the current text instead of the text in force, by drift band and by the kind of change. The
text in force is the fair setting.
3. A leaderboard and an analysis of today’s models. A public ranking of 28 models on a held-out 500−
item test split in three settings, with citation precision and recall, hallucinated citations and the cost
per item, an analysis of what limits the models, in statute knowledge, tool use and the application of
the law, and a comparison with a general intelligence index, which sorts the tiers and not the frontier.

2 Related Work
Legal QA benchmarks. Legal QA benchmarks exist for English (LegalBench [33], LexGLUE [17], CaseHOLD [89]), Chinese (LawBench [28], LexEval [51]), law-school examinations (LEXam [27], KCL [64]), retrieval (LegalBench-RAG [69]), tool-using agents (LegalAgentBench [53]), and Thai law (NitiBench [1]).
Most of them score a multiple-choice answer or a retrieved passage, and none of them grades the version of the law (§3). NitiBench+ scores a free-form verdict and its reasoning on the rubric Thai bar examiners use, and the cited sections against the court’s own.
Thai legal NLP. NitiBench+ is the sequel of NitiBench [1], our earlier Thai legal QA benchmark, and it is built
to measure a language model on Thai law in every aspect a Thai lawyer would ask of it. NitiBench has a CCL
split of 3,729 questions on the Civil and Commercial Code and a Tax split of 50 questions from Revenue
Department rulings, each written against a 2024 snapshot of the statute text. Two years later, 2.3% of its
CCL citations no longer match the current text, and 25% of its cited sections have been amended at some
point (§3). NitiBench+ widens every part of it. The questions come from decided cases of three courts
across 17 domains instead of two codes. The answer is a free-form verdict with its reasoning, graded on
the rubric Thai bar examiners use, with the cited sections checked against the court’s own. Every citation is resolved to the version in force on the decision date and paired with the current text, and the retrieval corpus holds every dated version of every section, so a model can be tested from memory, with
the court’s sections, and as a retrieval agent. A public leaderboard keeps the measurement current as
models are released. On the model side, several Thai post-trainings of open bases have been released,
among them Typhoon [68], Pathumma [60], THaLLE [46], OpenThaiGPT [67], SEA-LION [10] and OpenThai
2.0 Legal [40]. Section 7.6 tests what they add to their bases on Thai law.
3

<!-- page 4 -->
## Page 4

Versioned legal text. Several jurisdictions publish point-in-time statutes, including the UK, Australia,
and Canada, and citation graphs exist across multiple legal systems [44, 49]. No single resource combines dated statute versions, dated court rulings with resolved citations, and an evaluation benchmark.
FourCorners [3] unifies all three for Thai law and supplies our corpus of dated statutes and rulings. Recent
studies of time in legal QA add dates to German statutory questions [71], track versions of the French tax
code [19], and compare Chinese judgments before and after the 2021 Civil Code [38]. Each relies on a
task-specific dataset. NitiBench+ covers a national case-law corpus with the complete statute book in
every version.
LLM judges for legal QA. LLM evaluators suffer from length and position bias and from variance between models [52]. LeMAJ [25] breaks legal answers into atomic components. NitiBench+ uses the
official Thai Bar Council grading rubric, applied by models calibrated against human bar examination
graders [2].

3 How Much Law Drifts
Using FourCorners [3], we examine drift from three angles, how often court citations become outdated,
what existing benchmarks record about time, and how often Parliament amends existing statutes rather
than passing new ones. To measure court drift, we compare the statute text in force on the decision date
with the text current on 1 September 2026. A cited section has drifted if its text was amended or repealed
between those two dates (Figure 1). We evaluated every decision with resolved citations across four
courts: the Supreme Court (51,566 decisions since 1935), the Constitutional Court (2,025 rulings since
1998), the Administrative Courts (101,315 judgments since 2001), and the Court of Appeal for Specialised
Cases (1,744 decisions since 2016).
Most decisions cite law that has since changed. Table 1 categorizes each decision by its most severely
drifted citation. Across all four courts, 79,394 of 156,650 decisions (50.7%) cite law that has changed.
Specifically, cited law changed in 67.1% of Supreme Court decisions, 62.4% of Constitutional Court
rulings, 42.6% of Administrative Court judgments, and 23.3% of specialised appeal court decisions.
Each court drifts for different reasons The Supreme Court relies on legal codes amended incrementally
over decades. The Constitutional Court cites constitutions replaced in 2007 and 2017 along with their organic acts. The Administrative Courts cite general codes alongside repealed administrative laws (one in
six judgments cites a repealed act, such as the 1992 Civil Service Act or the 1987 Expropriation Act). The
specialised appeal court cites commercial, labor, and family codes amended over the past decade. This
drift is not limited to older cases. As shown in Figure 2, only Supreme Court decisions from the 2020s
maintain over 80% alignment with current text. For cases from the 2010s, half had a cited section rewritten within five years.
Existing benchmarks cannot see it. We checked 53 legal benchmarks across 19 jurisdictions for what
they record about time (Table 2). Of the 53, 44 cite statutes in their gold answers, 10 give the date of every
item, 9 carry a statute version, and none grades a model on the version. Every reported score therefore
reflects the current law, even for a benchmark built from past court decisions. Table 3 lists the 53 benchmarks. Each cell was read from the dataset’s schema, its data files or its paper on 5 October 2026. The
audit file released with the code holds, for every cell, the field names or the quoted sentence it rests on
and a confidence grade. Two rows are graded low confidence because only the paper was available. In
total, 44 benchmarks cite statutes in their gold answers (20 fully), 10 give full item dates and 15 partial ones,
9 carry a statute version, 5 of them the concurrent temporal studies, and 10 state a snapshot date.
The law itself keeps moving. Legislative records confirm this pattern. Since 2002, Parliament published 1,031 Acts in the Royal Gazette. Of these, 567 (55%) amended or repealed existing statutes rather
than introducing new ones. This proportion rose from 53% in the 2000s to 65% in the 2020s. Over the

4

<!-- page 5 -->
## Page 5

Current

Amended once

Amended ≥2×

Repealed

100%

)%001 ot dekcat s( raey ni snoi sice D

75%

50%

25%

0%

1935

1950

1970

1990

2010

2025

Decision-date year

Figure 2. Drift by decision year, 1935–2025, stacked to 100%. Each decision takes the most severe state among its
citations. Totals in Table 1.
Court

Decisions Current Amended Repealed Drifted

Supreme Court

51,566

32.9

56.1

11.0

67.1

Constitutional Court

2,025

37.6

2.7

59.8

62.4

Administrative Courts

101,315

57.4

26.2

16.4

42.6

1,744

76.7

19.3

3.9

23.3

Court of Appeal for Specialised Cases

Table 1. Decisions whose cited law has changed since the decision, by court, in percent. A decision takes the most
severe state among its citations; Drifted is Amended plus Repealed.
Released

Bench. Cites statute Item date Version Snapshot

before 2024

20

5 (+11)

2 (+6)

1

2 (+2)

2024–2025

19

9 (+5)

1 (+5)

3

3 (+2)

2026

14

6 (+8)

7 (+4)

5 (+1)

5 (+1)

All

53

20 (+24)

10 (+15)

9 (+1)

10 (+5)

Table 2. Can a legal benchmark test anything but current law? 53 legal NLP benchmarks from 19 jurisdictions, audited
from their dataset cards and papers (Table 3 lists every benchmark). Testing law in force needs the version in the gold
and in the corpus. Cites statute: gold answers cite statute sections. Item date: items carry the date of the underlying
decision, examination or question. Version: gold answers identify which version of the statute they rely on. Snapshot:
the paper states the date of the statute text it used. Counts in parentheses are partial cases.

same period, the executive issued 3,299 royal decrees and 4,440 ministerial regulations. Because most
legislative activity updates existing law, static benchmarks based on snapshot statutes quickly fall out of
sync.
NitiBench has already drifted. Without version tracking, benchmarks cannot detect when their gold
answers expire (§2). We evaluated our own earlier benchmark, NitiBench [1], whose questions include
the statutory text used during annotation (Table 4): NitiBench-CCL was built on 2024 statutes. Two
years later, 2.3% of its citations are outdated, including Section 1435 of the Civil and Commercial Code
(marriage age, amended by the 2025 marriage equality act). Over 25% of its cited sections have been
5

<!-- page 6 -->
## Page 6

Benchmark
before 2024
CAIL2018 [82]
JEC-QA [91]
SARA [37]
CaseHOLD [89]
COLIEE statute law tasks [74]
CUAD [35]
ECtHR datasets [16]
ILDC [56]
Zalo AI Challenge 2021 Legal Text [32]
BSARD [55]
LBOX OPEN [39]
LexGLUE [17]
NCBE MBE practice exam set used in [45]
DISC-Law-Eval [84]
LAiW [20]
LawBench [28]
LegalBench [33]
LeXFiles / LegalLAMA [18]
Open Australian Legal QA [13]
SCALE / Swiss legal benchmark suit [77]
2024–2025
ArabLegalEval [36]
IL-TUR [42]
KBL: Korean Benchmark for Legal la [47]
LegalBench-RAG [69]
LeKUBE [81]
LexEval [51]
NyayaAnumana [62]
PredEx [61]
STARD [78]
ALQAC [4]
Bar Exam QA [90]
CLaw [83]
Housing Statute QA [90]
JBE-QA [14]
JuDGE [79]
LaborBench [34]
LegalAgentBench [53]
LexRAG [54]
NitiBench [1]
2026
BenGER [59]
CALRK-Bench [43]
ClaimRAG-LAW [21]
FiscalQA Pro [19]
GreekBarRetrieval [11]
Legal RAG Bench [12]
Legal Research Bench [24]
LegalSearch-R1 benchmark [26]
LEXam [27]
LexKairos [50]
Prior et al. (German statutory QA) [71]
SearchFireSafety [15]
TALD (applicable-law determination [38]
TIDE [76]

Year Jurisdiction

Cites Date Ver. Snap.

2018
2020
2020
2021
2021
2021
2021
2021
2021
2022
2022
2022
2022
2023
2023
2023
2023
2023
2023
2023

China
China
US
US
Japan
US
Council of Europe
India
Vietnam
Belgium
Korea
Council of Europe, EU,
US
China
China
China
US
Canada, Council of Eur
Australia
Switzerland

2024
2024
2024
2024
2024
2024
2024
2024
2024
2025
2025
2025
2025
2025
2025
2025
2025
2025
2025

Saudi Arabia
India
Korea
US
China
China
India
India
China
Vietnam
US
China
US
Japan
China
US
China
China
Thailand

(✓ )

2026
2026
2026
2026
2026
2026
2026
2026
2026
2026
2026
2026
2026
2026

Germany
Korea
EU, Luxembourg
France
Greece
Australia
US
China
Switzerland
China
Germany
Korea
China
Bangladesh

✓
–

✓

(✓ )

✓
–

(✓ )
–

✓
✓
(✓ )
(✓ )

–
(✓ )
(✓ )
(✓ )
(✓ )
(✓ )
(✓ )
(✓ )

✓
(✓ )
–

✓
(✓ )
–
–

✓
✓
(✓ )
✓
✓

–
–

✓

–
(✓ )
(✓ )
–
(✓ )
–
–
–
–
–
(✓)
–
–
(✓)
–
(✓)

✓

–
(✓ )
(✓)
–
–
–
(✓ )
–
–
–
–
(✓ )
(✓ )

–
–
–
–
–
–
–
–
–
–
–
–
–
–
–
–
–
–

✓
–

–
–
–
–

✓
✓
–
–
–
–
–

✓

–
–
–
–

✓
–
–
–
–

✓
–
–

(✓ )
–
–
–
–
–
(✓ )
–
–
–

✓
–
–
–
–
–
–
–

(✓)
(✓ )

✓
✓

–
–
–
–
–

–
–
–
–
–
–
–

(✓ )
(✓ )
(✓ )

(✓)
(✓)
–

–
–
–

(✓)

–
–
–

–
–

–

✓

–
(✓ )

✓
✓
(✓ )
(✓ )
✓
(✓ )
(✓ )
✓
✓
✓
(✓ )

✓

✓
✓

✓

✓
✓
✓
(✓ )

✓
✓
(✓ )

✓
✓

✓
✓

–
(✓)

–

–

–

✓
–
–

✓
–
–
–

–
–

✓
✓
✓
–
–
–

✓
–

✓

Table 3. The 53 legal NLP benchmarks in the audit, by release period. ✓ yes, (✓) in part, – no. Cites, gold cites statute
sections. Date, items carry a date. Ver., gold names the statute version. Snap., the paper states when its statute text
was taken.

6

<!-- page 7 -->
## Page 7

Benchmark

Questions Amended ever

NitiBench-CCL

3,729

NitiBench-Tax

50

Stale

25%

2.3%

72% 0.0%

Table 4. Temporal drift in NitiBench two years after release. Amended ever: percentage of cited sections amended
at least once. Stale: percentage of citations whose embedded text is no longer current.

amended previously, and errors will accumulate undetected. To avoid drift, NitiBench-Tax sampled only
post-2021 Revenue Department rulings that match the latest Revenue Code. While this preserved temporal accuracy, it shrank the benchmark to just 50 questions. NitiBench+ avoids this trade-off by preserving decision dates and indexing both historical and current texts.

4 The NitiBench+ Benchmark
NitiBench+ consists of 1,670 items and 4,071 sub-questions spanning 17 Thai legal domains, sourced
from three courts (Table 5). The Supreme Court provides private, criminal, and regulatory domains (1,303
items). The Constitutional Court provides public constitutional law (50 items). The Supreme Administrative Court provides administrative domains covering official acts, state contracts, public liability, and personnel (317 items).
Domains reflect the core areas of each court’s reasoning. We preserved major fields, split standalone
statutory areas (such as narcotics and traffic), and merged smaller categories. Each domain contains
56 to 146 items. Benchmark summary scores are equal-weighted macro-averages across domains. Because judicial decisions do not follow question-answer formats, an extraction pipeline converts each decision into a fact pattern, sub-questions, and statutory provisions (§4.1). Gold verdicts and reasoning are
preserved as verbatim excerpts from the decisions.
Drift band (items)
Domain

Sub-questions by type (court’s own + four added kinds)

Items Sub-q. No drift Amended Repealed Court’s own Governs Conseq. Combine Lower ct.

Family & Succession

146

326

60

85

1

153

15

61

57

Criminal

146

352

13

106

27

157

39

52

43

40
61

Civil & Commercial

144

351

63

60

21

153

31

63

56

48

Land & Property

117

284

43

42

32

123

22

56

50

33

Labor

116

239

41

63

12

117

12

37

35

38

Tax & Revenue

113

290

18

47

48

128

25

53

52

32

Intellectual Property

109

255

36

48

25

116

23

44

41

31

Public Law

98

263

27

26

45

119

26

47

55

16

Civil Procedure

87

180

13

61

13

91

11

26

17

35

Natural Resources & Licensing

84

173

15

36

33

87

11

31

28

16

Administrative Acts

82

233

36

34

12

99

32

29

63

10
24

Public Personnel

81

244

32

21

28

98

31

36

55

State Liability

80

241

36

21

23

96

20

43

53

29

Narcotics

74

159

3

2

69

78

18

20

13

30

Administrative Contracts

74

227

28

31

15

82

20

49

41

35

Traffic & Transport

63

117

8

48

7

64

8

19

11

15

Securities & Finance

56

137

15

28

13

59

10

25

25

18

1,670

4,071

487

759

424

1,820

354

691

695

511

Total

Table 5. Items and sub-questions per domain, by drift band and question type. Drift band is the most severe state
among the citations an item relies on. Court’s own are the questions the court answers. The four other kinds are defined in §4.1.

7

<!-- page 8 -->
## Page 8

Citations and sub-questions. Each item contains one or more sub-questions with its own verdict, reasoning, and citations. Dependent sub-questions are flagged and answered sequentially. Gold citations
are resolved via FourCorners [3] to the version active on the ruling date. Citations mentioned only for
background context are kept in the record but ignored during scoring. Figure 1 illustrates an item with
both texts for a drifted citation. Appendix A.1 contains the full schema and a worked item.
4.1 Construction pipeline
The pipeline extracts facts, reasoning, and citations directly from the court’s decision.
Selection. Candidate decisions are stratified by decade and drift status. Claude Opus 5 screens candidates, keeping challenging cases where the court applies at least three substantive statutory provisions.
Fact-only disputes and procedural rulings are excluded. Duplicate holdings are grouped so no question
appears more than twice, maximizing question diversity.
Extraction. Claude Fable 5 generates structured records from selected decisions. Each record contains the fact pattern, decision date, sub-questions with corresponding verdicts and reasoning, and exact source spans. Citations are classified as either primary or background. In addition to direct judicial
rulings, we create four targeted question types: (1) Identifying governing provisions. (2) Determining legal
consequences. (3) Interpreting interactions between multiple provisions. (4) Identifying departures from
lower court decisions. All gold answers remain verbatim text spans. Table 5 provides full item counts.
Verification. Deterministic checks confirm that text spans match the source records and citations are
well-formed. Citations are resolved to the version active on the ruling date; items with unresolvable primary citations are removed. Citations to external materials like ministerial notifications remain unscored,
and joined cases are consolidated. Finally, human annotators review every item against the original ruling
to verify legal accuracy.
4.2 Drift bands
Decisions span from 1949 to 2026. Items are assigned to one of three drift bands based on their most
heavily altered citation: No-drift (Control): 487 items (29%) where cited statutes remain unchanged.
Amended: 759 items (46%) where statutory text has been modified. Repealed: 424 items (25%) where
the cited statute was subsequently repealed, or was already repealed at the time of the ruling (Appendix A.2). Because a single changed citation shifts an entire item out of the control band, 71% of items
exhibit drift even though 65% of individual citations remain current (Table 5).
4.3 Current and In-force corpora
The retrieval corpus indexes 394,943 texts across 106,041 sections in 5,912 laws. Each section includes
effective dates and operational status as of 1 September 2026. Across all benchmark items, 9,223 citations reference 3,006 sections across 298 laws. Each citation includes both its in-force and modern text:
5,869 citations are unchanged between versions. 1,934 citations are amended text. 1,263 citations are repealed laws with no modern counterpart.
We evaluate models across two statutory corpora. The Current corpus reflects statutory text on 1
September 2026, matching traditional benchmark setups. The In-force corpus reflects the statutory
text active on each item’s decision date. These corpora differ only for amended and repealed sections.
Experiments in §5.2 supply models with cited text from one corpus or grant access to a retrieval index
built over it.

8

<!-- page 9 -->
## Page 9

4.4 Release
The benchmark is released in three parts, defined in §7.1. The validation split, 498 cases, is public. For each
case it gives the facts, the questions, the court’s verdict and reasoning, and the gold citations with the
version in force on the decision date and the current version, together with the text of those sections in
both versions and the grading instruments, the rubric, the judge prompt and the citation-matching rules.
The test split, 500 cases, is held out and is never published, neither its ids nor its text. The leaderboard
runs on it, and a model joins the leaderboard when we run it. The remaining 672 cases are kept in reserve.
The statute corpus, its index, the retrieval service and the harness are not released. A user of the validation
split can run the Parametric and Gold-cited In-force settings and not the retrieval settings. Every released
file carries a canary string so that it can be filtered from training corpora.

5 Experimental Setup
5.1 Metrics
We report one score and one diagnostic. The Bar-standard score is the main metric. It grades the whole
answer as a Thai bar examiner would, the verdict, the reasoning and the sections applied. Citation F1 is a
diagnostic of one part of that answer, the statute references. It takes the sections the answer cites and
compares them with the sections the court relied on. The judge reads the answer with its citations, and
the citations are therefore already graded inside the Bar-standard score. Citation F1 measures that one
part on its own. We do not add the two into one number, because that would count the citations twice.
We show Citation F1 next to the score because the two can move apart, and the gap is informative. The
current text of a changed law lowers the score and leaves Citation F1 almost unchanged (§6.4). A model
can cite more sections than the court did and still score in the good tier (§7.2). Within a model, the citations
account for 13 percent of the differences between answers, and the rest is the reasoning (§7.6).
Reasoning quality
Final answer

Unusable

Some

Acceptable

matches gold

T4: 0–1

T5: 2–5

T6: 5–6

differs

T1: 0

T2: 1–2

Good

Very good

T7: 7–8

T8: 9–10

T3: 2–4

Table 6. The Thai Bar Council eight-tier rubric (used since 2014).

Bar-standard score. The Bar-standard score is the grade of a free-form answer on the official Thai Bar
Council grading rubric (Table 6, Appendix B.1). The rubric is the instrument and the score is its result. The
rubric combines verdict accuracy with five tiers of reasoning quality. A matching verdict (T4 to T8) scores
from 0 to 10 points. An incorrect verdict (T1 to T3) is capped at 4 points. We call the resulting 0 to 10
grade the Bar-standard score. Following Akarajaradwong et al. [2], we use a panel of three LLM judges
(Claude 4.6 Opus, Gemini 3.1 Pro Preview, and GPT-5.4 Pro) evaluated against human bar examination
standards. Each judge receives the verbatim rubric instructions (Appendix B.2), and we report the median score across the panel.
Citation F1. Gold citations include all statutory sections required for a sub-question’s verdict. Model citations are resolved to the statute corpus, and background citations mentioned in the ruling are excluded
from the predicted set before scoring. We compute Citation F1 per sub-question as the harmonic mean
of precision and recall (0 if no sections are cited). Precision and recall breakdowns appear in Table E.7.
Aggregation. Scores are computed hierarchically. Sub-questions are averaged within each item,
items are averaged within each domain, and the overall benchmark score is the macro-average across
all 17 domains.
9

<!-- page 10 -->
## Page 10

5.2 Settings
We test five experimental configurations across all items:
1. Parametric. The model receives only the question and decision date, testing pretraining recall.
2. Gold-cited Current. The prompt includes the question, decision date, and verbatim text of goldcited sections on current version.
3. Gold-cited In-force. Identical to Gold-cited Current, but instead uses statutory text active on the
decision date, including repealed provisions (serving as the upper bound for perfect retrieval).
4. RAG Current. An agent retrieves sections using a dense index of current statutes via Qwen3−
Embedding-8B [88], chosen for Thai following SEA-BED [70]. The tool returns the top 10 matches,
and the model controls the tool freely.
5. RAG In-force. Identical to RAG Current, but the evaluation harness filters retrieval candidates by the
decision date. The model never selects dates or versions directly, isolating the impact of the retrieved
text.
The public leaderboard labels Parametric, Gold-cited In-force and RAG In-force as Closed book, Handout and Open book. This report keeps the names above.
5.3 Models
Open-weight models. We evaluate 19 open-weight models. Thirteen are served locally with vLLM [48]
on four A100 80GB GPUs (Table C.1 lists checkpoints and serving configuration, Table C.2 the compute),
in three groups. General instruction models are Gemma 4 31B and Gemma 4 26B-A4B [29], Nemotron 3.5
Lightning 30B-A3B [63], and Muse Glimmer 30B [58]. The Nemotron 3 post-training family holds Nano
30B-A3B and Super 120B-A12B [63], their SEA-LION v4.8 derivatives [10], and OpenThai 2.0 Legal [40],
which is based on Nano 30B-A3B. The Thai specialized models are the four ThaiLLM 8B models, TyphoonS [68], Pathumma [60], THaLLE [46] and OpenThaiGPT [67]. Each is a post-training of ThaiLLM-8B [80],
a Thai continued pretraining of Qwen3−8B-Base [72] that has no chat template and cannot answer the
benchmark itself. The other six are Qwen3.8 27B [73], OpenThai 2.0 27B [41], DeepSeek V4.1 Flash [23],
DeepSeek V4 Flash [22], GLM 5.3 Flash [30, 85] and Qwen3−8B [72], Alibaba’s own post-training of
Qwen3−8B-Base, the base the ThaiLLM 8B models descend from, which stands in for their unservable
base in the comparisons of §7.6.
Proprietary models. Nine models are available only through their providers’ APIs. Claude Haiku 5.5 [6],
Claude Sonnet 5.5 [8], Claude Opus 5.5 [7] and Claude Fable 5.1 [5], Gemini 4 Argon [31], GPT-6.1 Sol [65]
and GPT-6.1 Terra [66], Muse Spark 1.3 [57], and GLM 5.3 FlashX Legal [86], Z.ai’s legal post-training of GLM
5.3 Flash.
Serving and sampling. Every model receives the same prompts and the same retrieval tool. A locally
served model runs with the sampling parameters of its model card. A model behind an API runs with its
provider’s defaults. No prompt is tuned per model.
5.4 Two protocols
Every table caption names the protocol it follows. The benchmark protocol runs the 13 locally served
open-weight models on all 1,670 items, in the five settings, with k = 3 samples per item, and reports
avg@3 (additional results in Appendix E). Part I follows it. The leaderboard protocol runs all 28 models on
the held-out 500−item test split (§7.1), in Parametric, Gold-cited In-force and RAG In-force. The 13 models of the benchmark protocol keep their three samples there, and Qwen3−8B has three as well. Every
other row has one sample per item.

10

<!-- page 11 -->
## Page 11

Citation F1

Bar-standard (0–10)

Param. GC Cur. GC InF. RAG Cur. RAG InF.

Param. GC Cur. GC InF. RAG Cur. RAG InF.

Gemma 4 31B

0.304

0.645

0.778

0.432

0.512

3.68

4.60

5.11

4.20

Gemma 4 26B-A4B

0.272

0.667

0.791

0.228

0.262

3.42

4.37

4.79

3.61

3.71

Nemotron 3.5 Lightning 30B-A3B

0.028

0.655

0.770

0.287

0.354

1.76

3.08

3.44

2.26

2.47

Muse Glimmer 30B

0.198

0.742

0.878

0.456

0.551

3.34

5.18

5.75

4.39

4.94

Model
General

4.55

Nemotron 3 bases and their adaptations
Nemotron 3 Nano 30B-A3B

0.020

0.650

0.762

0.205

0.260

1.22

2.44

2.71

1.52

1.66

,→ SEA-LION v4.8 30B-A3B
0.038
,→ OpenThai 2.0 Legal 30B-A3B 0.073

0.644

0.753

0.283

0.347

1.69

3.16

3.49

2.25

2.50
0.88

0.427

0.474

0.004

0.005

1.16

1.84

1.95

0.88

Nemotron 3 Super 120B-A12B

0.099

0.691

0.814

0.358

0.444

2.08

3.79

4.27

2.92

3.31

,→ SEA-LION v4.8 120B-A12B

0.092

0.677

0.801

0.305

0.362

2.05

3.78

4.26

2.71

2.94

Typhoon-S 8B

0.096

0.604

0.687

0.013

0.036

1.73

2.62

2.79

1.61

1.56

Pathumma 8B Think

0.140

0.592

0.669

0.124

0.161

1.71

2.61

2.70

1.40

1.47

THaLLE 0.2 8B

0.022

0.611

0.713

0.001

0.002

1.21

2.34

2.61

1.11

1.11

OpenThaiGPT 8B

0.020

0.567

0.667

0.000

0.000

0.94

1.79

1.95

0.88

0.88

ThaiLLM 8B derivatives

Table 7. Citation F1 and Bar-standard score (0–10) by model and setting, avg@3 over 1,670 items. GC is Gold-cited.
Cur. and InF. are the current text and the text in force. Best per column in bold, second best underlined. Spread across
the three samples in Table E.5.

6 Part I. The Cost of the Current Text
Part I asks whether the version of the text matters. It follows the benchmark protocol, 13 open-weight
models, 1,670 items, three samples per item. It first reports the 13 models in the five settings, the base of
every comparison that follows. It then swaps the version of the cited sections, the text in force against
the current text, and measures what a model loses when it reads the current text of a law that changed
after the decision (§3). It asks whether a search tool over the law in force gives the loss back, and whether
the loss comes from the rule or from the wording. The answer sets the setting that Part II uses.
6.1 Open-weight models on the full benchmark
Table 7 reports the Bar-standard score and Citation F1 for the 13 open-weight models in the five settings.
Gold-cited In-force provides the historically accurate text and is the best setting for every model. Citation F1 ranges from 0.47 to 0.88, and Bar-standard scores range from 2.0 to 5.8 out of 10. Without provided text (Parametric), only Gemma 4 and Muse Glimmer can recall some laws from memory, reaching
a maximum Citation F1 of 0.30. Even with the correct sections provided, no model exceeds 5.8 in Barstandard score. The sections supply the correct law. Applying that law to the facts remains the major
challenge, and leaves substantial headroom on NitiBench+ .
RAG In-force is the setting closest to a deployed assistant, a model with a search tool over the law in force.
Scores there run from 0.88 to 4.94, with a mean of 2.45 over the 13 models. Muse Glimmer 30B leads with
4.94, Gemma 4 31B follows with 4.55, then Gemma 4 26B-A4B with 3.71 and Nemotron 3 Super with 3.31.
The four ThaiLLM 8B models and OpenThai 2.0 Legal score below 1.6. Citation F1 follows the same order,
0.551 for Muse Glimmer and 0.512 for Gemma 4 31B, and no 8B model reaches 0.17. The spread across
the three samples is 0.00 to 0.09 points on this setting (Table E.5), so the ranking is stable. The best of
the three samples per item is in Table E.4 (Appendix E.2).

11

<!-- page 12 -->
## Page 12

Model

Gold-cited

RAG

Amend. Repeal.

Amend. Repeal.

+0.45∗
+0.31∗
+0.31∗
+0.45∗

+0.98∗
+0.97∗
+0.86∗
+1.35∗

+0.29∗
+0.03
+0.14∗
+0.32∗

+0.87∗
+0.35∗
+0.60∗
+1.51∗

+0.22∗
+0.29∗
+0.12∗
+0.39∗
+0.42∗

+0.58∗
+0.88∗
+0.27∗
+1.10∗
+1.13∗

+0.10∗
+0.18∗
+0.03
+0.29∗
+0.14∗

+0.38∗
+0.63∗
−0.00
+0.92∗
+0.70∗

+0.09∗
−0.01
+0.19∗
+0.09∗

+0.48∗
+0.45∗
+0.70∗
+0.48∗

−0.05
+0.01
+0.01
+0.00

−0.05
+0.22∗
−0.00
−0.01

General
Gemma 4 31B
Gemma 4 26B-A4B
Nemotron 3.5 Lightning 30B-A3B
Muse Glimmer 30B

Nemotron 3 bases and their adaptations
Nemotron 3 Nano 30B-A3B

,→ SEA-LION v4.8 30B-A3B
,→ OpenThai 2.0 Legal 30B-A3B
Nemotron 3 Super 120B-A12B

,→ SEA-LION v4.8 120B-A12B
ThaiLLM 8B derivatives
Typhoon-S 8B
Pathumma 8B Think
THaLLE 0.2 8B
OpenThaiGPT 8B

+0.25∗ +0.79∗
+0.01

All models
No-drift control

+0.11∗ +0.47∗
−0.02

Table 8. Gain in Bar-standard score from the text in force over the current text, avg@3. A star marks a 95% interval that
excludes zero. The No-drift control is the same contrast on items whose text is identical in both prompts. Intervals in
Table E.6.

Amendment

Median d

∆ Bar-standard

∆ Citation F1

Rule changed (428 items)

0.34

+0.45 [+0.38, +0.53]

+0.04 [+0.03, +0.06]

Wording only (331 items)

0.10

-0.00 [-0.03, +0.03]

-0.00 [-0.01, +0.00]

Table 9. Cost of the current text by what the amendment changed. The judge labeled each changed gold section of
the 759 Amended items as changing the rule the question turns on or only the wording. An item is rule-changed when
any of its sections is. Median d is the median size of the change. ∆ is Gold-cited In-force minus Current, pooled over
13 judged models, with 95% intervals from a bootstrap over item clusters.

12

<!-- page 13 -->
## Page 13

6.2 The cost of the current text
Table 8 compares the Bar-standard scores of historically accurate text (In-force) against modern text
(Current). The No-drift control group shifts by only 0.01. In contrast, using the correct historical text improves scores by 0.25 on Amended items and 0.79 on Repealed items. Every model improves on Repealed items, and every model but Pathumma on Amended items. Stronger models see the largest gains,
improving by up to 0.45 on Amended items and 1.35 on Repealed items. Because the rubric evaluates
verdicts and reasoning together, Table 10 reports court agreement alongside scores for agreeing answers. For drifted items, in-force text yields modest agreement gains (+1.6 pp on amended, +4.5 pp on
repealed) but larger reasoning gains among agreeing answers (+0.29 and +0.95 points). The right text
occasionally corrects a verdict. Its main benefit is a stronger reasoning behind it.
Agrees with court (%) Score if agreeing
Band

Current

In force

Current In force

No drift

60.9

61.2

5.07

Amended

57.6

59.2

4.83

5.12

Repealed

53.9

58.4

3.88

4.83

5.06

Table 10. Verdict and reasoning in the two Gold-cited settings, pooled over 13 judged models, avg@3. Agrees with
court is the share of answers in tiers T4 to T8. Score if agreeing is the mean score among those answers.

6.3 Recovery through historical retrieval
The RAG columns of Table 8 test these effects inside a retrieval agent. Searching on a historical index recovers a Bar-standard score of 0.11 on Amended items and 0.47 on Repealed items. Recovery is limited
by the search tool. The modern index finds the gold sections 40% of the time, the historical index 48% of
the time. Repealed laws do not appear in a modern index. Models that search often, such as Muse Glimmer, recover more. Weaker models that rarely search recover nothing.
6.4 Changes of the rule and changes of the wording
The cost comes from changes of the rule, not of the wording. The Amended band holds 759 items whose
cited sections changed but still exist (§4.2). We manually labeled each of them by whether the amendment changed the rule the question turns on or only the phrasing. Figure 3 shows one of each. For the 428
rule-changed items, the current text lowers the score by 0.45. For the 331 wording-only items, it costs
0.00, the same as the No-drift control (Table 9). The overall cost of 0.25 on Amended items is the average of the two groups.
Figure 4 sets this label against the size of the text change, measured with character trigrams. If T (x) is the
set of three-character sequences of a text x, the distance between the text in force a and the current text
b is

d(a, b) = 1 −

|T (a) ∩ T (b)|
.
|T (a) ∪ T (b)|

(1)

The distance is 0 when the texts are identical and 1 when they share no trigram. Wording-only edits cost
nothing at any size, −0.02 below the median distance (d < 0.24) and 0.05 above it. Rule changes cost
at every size, 0.21 points below the median and 0.54 above it. The size of an edit does not predict its
cost. Whether the amendment changes the rule does. A second measure of the size, the normalized Levenshtein distance between the two texts, agrees. Table 11 correlates both measures, averaged over the
amended gold sections of an item, with the per-item change from Gold-cited Current to Gold-cited Inforce. Larger amendments cost more, on the Bar-standard score and on Citation F1, and the correlations
are small. The size of an amendment is one of several factors behind the per-item cost.
13

<!-- page 14 -->
## Page 14

Wording only

Civil and Commercial Code §1533, Supreme Court 2014

1976 text

On divorce, the marital property is divided equally between the man
and the woman.

2025 text

On divorce, the marital property is divided equally between each
spouse.

Question

Are the two plots marital property, to be divided in half?

Judge

The equal share survives the rewrite. Same answer from either text.

Rule changed

Bankruptcy Act §116, Supreme Court 1996

1941 text

The two preceding sections do not affect the rights of a third party
acquired in good faith and for value before the bankruptcy petition.

1999 text

Section 115 does not affect the rights of a third party acquired in
good faith and for value before the bankruptcy petition.

Question

Is the buyer whose transfer the court revoked an interested party
who may pay the debtor’s creditors?

Judge

The protection no longer covers §114, the ground of the revocation.
The answer changes.

Cost of the current text

Figure 3. Two Amended items. Green is the text in force at the decision, brown the current text, bold the words that
changed. The first amendment changed only the words. The second moved one cross-reference and changed the
rule.

Wording only (331 items)
Rule changed (428 items)

4
3
2
1
0
−1
−2

0

20%

40%

60%

80%

100%

Size of the change d (share of trigrams that differ)

Figure 4. Cost of the current text on Amended items against the size of the text change d. Each dot is one item.
Squares are the mean cost in six bins of equal size.

14

<!-- page 15 -->
## Page 15

Amendment size

∆ Bar-standard

∆ Citation F1

1 − character-trigram Jaccard

+0.35 [+0.28, +0.41] +0.29 [+0.22, +0.37]

Normalized Levenshtein distance +0.34 [+0.27, +0.41] +0.28 [+0.20, +0.35]
Table 11. Spearman correlation between the size of the amendment and the per-item change from Gold-cited Current to Gold-cited In-force, on the 759 Amended items, pooled over the judged models. Brackets give 95% intervals
from a bootstrap over item clusters.

The models still cite the right sections under both texts. On rule-changed items Citation F1 drops by 0.04
while the Bar-standard score drops by 0.45.

7 Part II. The Leaderboard and the Limits of the Open-Weight Models
Part II measures today’s models on the setting Part I established, the text in force. It follows the leaderboard protocol (§5.4). Every model runs on the held-out test split of 500 items in three settings, and the
public leaderboard page reports the same runs. The page is live and takes new models as we run them.
The numbers in this report are the leaderboard as of 3 November 2026. The page names the settings for
a general reader, Closed book for Parametric, Open book for RAG In-force and Handout for Gold-cited
In-force. This report keeps the names of §5.2. In short, Parametric is the model alone, RAG In-force is
the model with a tool that searches the law in force, and Gold-cited In-force is the model with the court’s
sections handed to it. Part II ranks the models (§7.2), sets the score against its cost (§7.3), reads the score
by domain (§7.4) and counts invented citations (§7.5). It ends with what limits the models (§7.6) and sets a
general intelligence index against the leaderboard (§7.7).
7.1 The test split and the validation split
Family & Succession

30 + 30 + 86

Criminal

30 + 30 + 86

Civil & Commercial

30 + 30 + 84

Land & Property

30 + 30 + 57

Labor

30 + 30 + 56

Tax & Revenue

30 + 30 + 53

Intellectual Property

30 + 30 + 49

Public Law

29 + 29 + 40

Civil Procedure

29 + 29 + 29

Natural Resources & Licensing

29 + 29 + 26

Administrative Acts

29 + 29 + 24

Public Personnel

29 + 29 + 23

State Liability

29 + 29 + 22

Narcotics

29 + 29 + 16

Administrative Contracts

29 + 29 + 16

Traffic & Transport

29 + 29 + 5

Securities & Finance

29 + 27 + 0

0

20

40

60

80

100

120

140

160

cases per domain
test split, held out (500)

validation split, released (498)

reserve (672)

Figure 5. The three parts of the benchmark. For each domain, the cases in the held-out test split (orange), the released validation split (blue) and the reserve (gray). The label gives the three counts.

15

<!-- page 16 -->
## Page 16

A leaderboard has to take in new models as they are released, and a run over all 1,670 items at three samples is too costly to repeat for each one (§5.4). A leaderboard also has to stay honest once its questions
are public. A model can be trained on a published test set, and its public score then stops meaning anything. GSM1k rebuilt a public arithmetic benchmark in private and found several model families up to 13
percent weaker on the private twin [87], and an audit of Chatbot Arena found providers testing dozens of
private variants and publishing the best [75]. We therefore cut the benchmark into three parts (Figure 5).
The test split holds 500 items, 29 or 30 from each of the 17 domains, with the drift bands of each domain
in the domain’s own proportion and one item per shared-question cluster. The leaderboard runs on it,
and it is never published. The validation split is drawn by the same recipe from the remaining items, 498 in
all, with no item that shares a question with a test item, and it is released with the text of its gold sections
(§4.4). The 672 items left over are the reserve, which replaces the test split if it ever leaks. The two splits
are drawn to be alike, and the full-benchmark runs of Part I show that they are.
Table 12 gives the 13 models of the benchmark protocol on the full benchmark, the test split and the validation split, from the same judged rows. A model’s test score and validation score differ by 0.05 points
on average and by 0.16 at most, and the two rank the models the same way, with a Spearman correlation
of 0.97 to 0.99 across the three settings. The test split also tracks the full benchmark within 0.07 points
for every model. Scores on a split are macro-averaged over the 17 domains, as on the full benchmark. The
gap between a model’s validation score and its test score is also the leaderboard’s check against training
on the released data. For the 13 models it stays within 0.16 points. A new model whose validation score
runs far ahead of its test score has seen the validation split.
Parametric
Model

Full

Test

Gold-cited In-force

RAG In-force

Val.

Full

Test

Val.

Full

Test

Val.

5.11

4.55 4.57 4.52

General
Gemma 4 31B

3.68 3.66 3.74

5.16

5.07

Gemma 4 26B-A4B

3.42 3.44 3.43 4.79 4.84

4.76

3.71

Nemotron 3.5 Lightning 30B-A3B

1.76

1.82 3.44 3.49

3.46

2.47 2.47 2.47

Muse Glimmer 30B

3.34 3.35 3.40 5.75 5.83

5.72

4.94 4.93 4.95

1.73

3.68 3.74

Nemotron 3 bases and their adaptations
Nemotron 3 Nano 30B-A3B

,→ SEA-LION v4.8 30B-A3B
,→ OpenThai 2.0 Legal 30B-A3B

1.22

1.15

1.27

2.71

2.71

2.75

1.66

1.69

1.66

1.71

3.49 3.53

3.54

2.50 2.45 2.54

1.67

1.16

1.18

1.18

1.92

1.95

0.88 0.87 0.89

4.27 4.29

4.37

3.31 3.23 3.36

2.05 2.04 2.07 4.26 4.29

4.28

2.94 2.88 3.04

Typhoon-S 8B

1.73

1.74

1.77

2.79 2.77

2.82

1.56

1.54

1.56

Pathumma 8B Think

1.71

1.71

1.70 2.70 2.70

2.71

1.47

1.46

1.50

THaLLE 0.2 8B

1.21

1.18

1.25

2.61 2.62

2.64

1.11

1.10

1.11

OpenThaiGPT 8B

0.94 0.95 0.97 1.95 1.90

2.00

0.88 0.87 0.89

Nemotron 3 Super 120B-A12B

,→ SEA-LION v4.8 120B-A12B

2.08 2.05 2.15

1.95

1.62

ThaiLLM 8B derivatives

Agreement over the 13 models
Spearman, test against validation

0.967

0.995

0.989

Spearman, test against full

0.973

1.000

0.995

Mean absolute difference, test against validation

0.05

0.05

0.05

Largest absolute difference, test against validation

0.12

0.11

0.16

Table 12. The two splits are fair. Bar-standard score of the 13 models of the benchmark protocol on the full benchmark
(1,670 items), the held-out test split (500) and the released validation split (498), three samples per item, the same
judge rows. Val. is the validation split.

16

<!-- page 17 -->
## Page 17

7.2 The leaderboard
Claude Fable 5.1

7.78

Gemini 4 Argon

7.54

GPT-6.1 Sol

7.28

Claude Opus 5.5

7.03

DeepSeek V4.1 Flash

6.39

Muse Spark 1.3

6.37

GPT-6.1 Terra

6.14

Claude Sonnet 5.5

5.97

DeepSeek V4 Flash

5.71

Qwen3.8 27B

5.48

GLM 5.3 FlashX Legal

5.43

OpenThai 2.0 27B

5.10

Muse Glimmer 30B

4.93

GLM 5.3 Flash

4.80

Claude Haiku 5.5

4.62

Gemma 4 31B

4.57

Gemma 4 26B-A4B

3.68

Nemotron 3 Super 120B-A12B

3.23

SEA-LION v4.8 120B-A12B

2.88

Nemotron 3.5 Lightning 30B-A3B

2.47

SEA-LION v4.8 30B-A3B

2.45

Nemotron 3 Nano 30B-A3B

1.62

Typhoon-S 8B

1.54

Pathumma 8B Think

1.46

THaLLE 0.2 8B

1.10

Qwen3−8B

0.96

OpenThaiGPT 8B

0.87

OpenThai 2.0 Legal 30B-A3B

0.87

0

2

4

6

8

10

Bar-standard score
Parametric

RAG In-force

Gold-cited In-force

Figure 6. The leaderboard as of 3 November 2026, 500 items. One line per row with the RAG In-force score printed.
Hollow dot Parametric, solid dot RAG In-force, ring Gold-cited In-force. The colored segment is the gain from the
search tool, red when the tool lowers the score.

Figure 6 ranks the 28 models by their Bar-standard score in RAG In-force, the setting closest to a deployed assistant, where the model searches the law in force itself. Table D.1 in Appendix D gives every
number. Claude Fable 5.1 is the best model at 7.78. Gemini 4 Argon follows with 7.54, GPT-6.1 Sol with 7.28
and Claude Opus 5.5 with 7.03. The best open-weight model is DeepSeek V4.1 Flash at 6.39, and its predecessor DeepSeek V4 Flash scores 5.71. Qwen3.8 27B scores 5.48 and its Thai post-training OpenThai
2.0 27B 5.10. Muse Glimmer 30B, the best model of the benchmark protocol, is twelfth with 4.93. Perdomain scores of every row are in Figure 8 and Table E.3.
The Parametric column shows what a model knows with no text in front of it. Claude Fable 5.1 scores 7.40
from memory alone, more than any open-weight model reaches with the search tool, and GPT-6.1 Sol
6.90. The proprietary models score 3.49 to 7.40 in this column, the open-weight models 0.95 to 3.92.
The Gold-cited In-force column is each row’s ceiling, the score it reaches when the court’s sections are
17

<!-- page 18 -->
## Page 18

handed to it. The five best models reach 7.56 to 8.04 there, and their RAG In-force runs stay within 0.6
points of it. Finding the sections costs them little. Lower in the table the distance grows, to 0.74 for
Claude Haiku 5.5, 1.06 for Nemotron 3 Super and 1.41 for SEA-LION v4.8 120B.
The cited sections show two kinds of answer. Every proprietary model has a recall above its precision,
0.69 to 0.88 against 0.39 to 0.61, and so do the two DeepSeek models, 0.80 against 0.37 and 0.74
against 0.48. They cite more sections than the court did and catch most of the court’s sections among
them. GPT-6.1 Sol has the best F1, 0.657. Most open-weight models of the benchmark protocol do the
reverse. They cite few sections and miss many of the court’s. Gemma 4 31B has a precision of 0.642 and
a recall of 0.460.
7.3 What the score costs

8

GPT-6.1 Sol

Claude Fable 5.1
Gemini 4 Argon
Claude Opus 5.5

DeepSeek V4.1 Flash
Muse Spark 1.3

Bar-standard score

6

GPT-6.1 Terra
Qwen3.8 27B
Claude Haiku 5.5
Claude Sonnet 5.5
Gemma 4 31B

DeepSeek V4 Flash

4

GLM 5.3 FlashX Legal
GLM 5.3 Flash

Gemma 4 26B-A4B

OpenThai 2.0 27B
Muse Glimmer 30B
Nemotron 3 Super 120B-A12B

OpenThaiGPT 8B

2

SEA-LION v4.8 30B-A3B

Qwen3−8B

Nemotron 3.5 Lightning 30B-A3B

Pathumma 8B Think

Nemotron 3 Nano 30B-A3B

THaLLE 0.2 8B

0

SEA-LION v4.8 120B-A12B

Typhoon-S 8B

$0.001

OpenThai 2.0 Legal 30B-A3B

$0.01

$0.1

$1

US dollars per item, RAG In-force (log scale)

Figure 7. Bar-standard score against US dollars per item in RAG In-force. The dashed line is the Pareto frontier.

An item’s cost is what the answer would have cost to buy. For a model behind an API it is the provider’s list
price on 26 October 2026 applied to the measured input, cached and output tokens. For an open-weight
model served locally it is the public API price of the same weights applied to the measured tokens, or the
price of the base model when the post-training has no public price. Figure 7 sets the score of each row
against that cost in RAG In-force. Table D.2 in Appendix D gives the cost, the output length, the searches
and the hallucinated citations of each row. An item costs from a tenth of a cent for the 8B models to
1.155 dollars for Claude Fable 5.1. GPT-6.1 Sol at 0.134 dollars scores 7.28, at about one ninth of that price.
DeepSeek V4.1 Flash scores 6.39 at 0.024 dollars, the price of Claude Haiku 5.5, which scores 4.62. Writing more does not buy score. DeepSeek V4.1 Flash writes 25.6 thousand tokens per item, DeepSeek V4
Flash 45.4 thousand and Qwen3.8 27B 52.3 thousand. GPT-6.1 Sol writes 4.1 thousand and scores above
both. Searching more does not buy score either. Among the models that search, the calls per item run
from 5.3 for Claude Opus 5.5 to 19.0 for DeepSeek V4 Flash, with no relation to rank.
7.4 Performance by domain
Figure 8 gives the RAG In-force score of every row in every domain. Averaged over the 28 models, the
easiest domain is Natural Resources & Licensing at 4.57 and the hardest is Public Personnel at 3.83. The
18

<!-- page 19 -->
## Page 19

sin
g

tra

so
nn
e
Pe
r

Pu
bl
ic

8.1

8.1

8.1

8.1

7.8

7.8

7.8

7.8

7.8

7.4

7.2

7.6

7.3

7.2

Gemini 4 Argon

8

8.2

7.6

7.6

8.3

7.7

7.6

7.6

7.7

7.8

7.2

7.7

7.5

7

6.4

6.8

7.4

GPT-6.1 Sol

7.8

7.8

7.4

7.7

7.8

7.8

7

7.7

7.6

7.5

7

7.2

7.3

6.4

6.5

6.4

7

Claude Opus 5.5

7.6

7.3

7.2

7.5

7.9

7

7

7.1

7.3

7.2

6.8

7.2

6.7

6.3

6.7

6.1

6.8

DeepSeek V4.1 Flash

6.8

6.9

6.9

6.4

6.7

6.8

6.2

6.5

6.6

6.6

6

6.4

5.7

5.6

6.6

5.9

6.2

Muse Spark 1.3

6.8

6.9

6.9

6.8

6.6

6.1

6.4

6.8

6.8

5.7

6

6.3

6.3

5.9

6

5.8

6.1

GPT-6.1 Terra

6.5

6.5

6.6

6.5

6.2

6.4

5.9

6.4

6.3

5.7

6

6.2

6

6

5.5

5.6

6.1

Claude Sonnet 5.5

6.5

6.4

6.1

6.2

6.4

6.2

6.1

6.5

6.4

5.9

5.4

6

5.4

5.6

5.7

5.5

5.4

DeepSeek V4 Flash

6.3

6.2

5.7

6

6.1

6.3

5.7

5.8

6.1

5.4

5.8

5.7

5.7

5.3

5

5.2

4.8

Qwen3.8 27B

5.9

6.1

6

5.1

5.7

6.1

5.8

5.3

5.9

5.2

5.7

5.7

5

5.4

4.3

5.2

5

GLM 5.3 FlashX Legal

6.1

6

4.7

5.9

5.7

5.7

5.2

5.9

6.2

5

5.6

5.1

4.4

5

5.1

5.3

5.2

OpenThai 2.0 27B

5.9

5.9

5.7

5.1

5.2

4.8

5.4

5.4

4.5

5.4

5.3

5

4.2

4.7

5

4.8

4.5

Muse Glimmer 30B

5.4

5.4

5.5

5.4

5

5.3

5

5.1

4.5

5

4.8

4.5

4.7

4.6

4.7

4.5

4.4

GLM 5.3 Flash

5.5

5.9

4.8

6

4.7

5

5.3

4.6

5.2

5

4.6

4.1

3.9

4.3

3.9

4.9

4.1

Claude Haiku 5.5

4.8

5.3

5.3

4.5

5.1

4.7

4.5

4.6

4.8

4.6

4.6

4.4

4.4

4.5

4.4

4.2

4.1

Gemma 4 31B

5.1

4.6

4.9

4.6

4.7

4.2

4.9

4.9

4.8

4.6

4.6

4.1

4.9

4.5

4.1

4.3

3.8

Gemma 4 26B-A4B

3.9

3.5

4

3.6

4.2

3.6

3.8

3.8

3.8

3.8

3.6

3.4

4.1

3.8

3.2

3.6

3

Nemotron 3 Super 120B-A12B

3.3

3.3

3.8

3.2

3.1

3.3

3.8

3.3

3.3

3.2

3.4

2.8

3

3.1

3

3.1

2.9

SEA-LION v4.8 120B-A12B

3.5

2.9

3.5

3

2.7

3

3.2

2.9

2.7

2.6

2.9

2.8

2.6

2.7

2.7

2.9

2.3

Nemotron 3.5 Lightning 30B-A3B

2.6

2.5

2.7

2.5

2.5

2.6

2.9

2.6

2.4

2.3

2.6

2.3

2.4

2.3

2.3

2.3

2.2

SEA-LION v4.8 30B-A3B

2.6

2.6

2.7

2.6

2.2

2.5

2.8

2.6

2.3

2.4

2.8

2.5

2.3

2

2.3

2.2

2.3

Nemotron 3 Nano 30B-A3B

1.8

1.7

1.6

2.1

1.4

1.6

2

1.8

1.6

1.5

1.6

1.5

1.6

1.3

1.6

1.4

1.4

Typhoon-S 8B

1.6

1.8

1.5

1.8

1.6

1.5

1.7

1.5

1.4

1.4

1.5

1.6

1.6

1.6

1.4

1.4

1.2

Pathumma 8B Think

1.6

1.5

1.7

1.4

1.7

1.4

1.9

1.3

1.2

1.5

1.6

1.2

1.5

1.4

1.6

1.3

1.1

THaLLE 0.2 8B

1.2

1.2

1

1.2

1.1

1.4

1.1

1

1.1

1.1

0.8

1.2

1.1

1.1

1.1

1.1

0.8

Qwen3−8B

1.2

1.2

0.8

1.1

0.9

1

1

0.9

1

0.6

0.8

1.2

0.9

1

1

0.9

0.7

OpenThaiGPT 8B

1

0.9

0.9

0.9

0.9

1.1

0.9

1

0.7

0.7

0.7

0.9

0.9

1

1.1

0.8

0.7

OpenThai 2.0 Legal 30B-A3B

0.9

0.8

0.9

0.9

1

0.8

1

0.8

0.9

1.1

0.8

0.8

1

0.8

1

0.8

0.6

ivi

&

Ta
x

Re
ve
nu
e

l

Co
n
Na

in
i
Ad
m

rc
ot
ic
s

al
C

rim
in

St
at
e

Lia

bi
lit
y

st
ra
tiv
e

ty

e

op
er
Pr

ce
du
r

nd
La

&

ivi
C

8.1

l&
C

8.2

cu
r
Se

lP
ro

ce

ci
al
er

Fi
na
n

Co
m
m

ss
io
n
iti
e

s&

Su
cc
e

st
ra
tiv
e
Fa
m

ily

Ad
m

8

r
bo

La

in
i

&

er

t

Pr
op

In
te
l

le
ct
ua
l

ns
po
r
Tr
a
ffi
Tr
a

c&

Ac
ts

ty

ct
s

Lic
en
&
ur
ce
s
La
w

Re
so

Pu
bl
ic

al
Na
tu
r

Claude Fable 5.1

10

9

8

7

6

5

4

3

2

1

0

Figure 8. Bar-standard score by leaderboard row and domain in RAG In-force. Columns run from the easiest domain
to the hardest over the 28 models. Numbers in Table E.3.

19

<!-- page 20 -->
## Page 20

three lowest domains are Narcotics, Tax & Revenue and Public Personnel, and the three highest Natural
Resources & Licensing, Public Law and Traffic & Transport. The order of the rows holds from one domain
to the next. Claude Fable 5.1 is the best model in 12 of the 17 domains and Gemini 4 Argon in the other five,
and the scores of Claude Fable 5.1 run from 7.16 to 8.17. A reader who needs one domain should read that
column rather than the overall score. The 13 open-weight models of the benchmark protocol give the
same order on all 1,670 items at three samples per item, with Public Personnel again the lowest domain
(Appendix E.1). Narcotics is low for a reason of its own. In 69 of its 74 cases the court applied law that has
since been repealed, and a model must answer from the text in force and not from what it learned about
the current code.
7.5 Hallucinated citations
Claude Fable 5.1

0.0% (0/6,159)

Gemini 4 Argon

0.03% (1/3,692)

Claude Opus 5.5

0.21% (10/4,839)

a law not in the statute book
a real law without that section

GPT-6.1 Terra

0.36% (10/2,761)

Muse Spark 1.3

0.54% (20/3,712)

GPT-6.1 Sol

0.64% (22/3,446)

Gemma 4 31B

0.72% (29/4,020)

Claude Sonnet 5.5

1.0% (40/3,953)

Gemma 4 26B-A4B

1.2% (38/3,232)

DeepSeek V4 Flash

1.8% (51/2,845)

DeepSeek V4.1 Flash

2.3% (78/3,415)

Claude Haiku 5.5

3.2% (117/3,707)

Pathumma 8B Think

5.2% (253/4,848)

Muse Glimmer 30B

6.1% (525/8,620)

Typhoon-S 8B

8.6% (455/5,314)

Qwen3.8 27B

8.7% (1,021/11,718)

SEA-LION v4.8 120B-A12B

10.9% (769/7,037)

Nemotron 3 Super 120B-A12B

12.5% (1,043/8,366)

GLM 5.3 FlashX Legal

14.0% (701/5,004)

THaLLE 0.2 8B

16.0% (832/5,189)

OpenThai 2.0 Legal 30B-A3B

17.2% (799/4,658)

GLM 5.3 Flash

18.1% (788/4,355)

OpenThaiGPT 8B

25.9% (1,407/5,435)

OpenThai 2.0 27B

26.1% (2,650/10,147)

SEA-LION v4.8 30B-A3B

27.1% (1,650/6,080)

Qwen3−8B

29.0% (1,417/4,881)

Nemotron 3.5 Lightning 30B-A3B

42.4% (2,038/4,802)

Nemotron 3 Nano 30B-A3B

45.9% (2,664/5,800)

0

10

20

30

40

50

share of cited sections that do not exist, Parametric (%)

Figure 9. Hallucinated citations in the Parametric setting. The share of cited sections that do not exist, split into laws
that are not in the statute book and real laws cited with a section they do not have.

A model can cite a section that does not exist. We check every cited section against the statute corpus. A
citation is hallucinated when the cited law is not in the corpus, or when the law exists and has no such section. Citations the corpus cannot decide are left out of the count, and so are references without a section
number. The corpus cannot decide an amending act or a ministerial regulation, a royal decree it does not
hold, or a section of a repealed law whose text it does not hold. A real instrument the corpus lacks never
counts as hallucinated. The rate is the share of hallucinated citations among the checked citations of a
setting. Figure 9 gives the share of such citations in the Parametric setting, where every citation comes
20

<!-- page 21 -->
## Page 21

from the model’s memory. The best models almost never do it. Claude Fable 5.1 invents none of the 6,159
sections it cites and Gemini 4 Argon one of 3,692. Claude Opus 5.5 invents 0.2 percent and GPT-6.1 Terra
0.4 percent. GLM 5.3 FlashX Legal, a legal post-training, invents 14.0 percent, and its base GLM 5.3 Flash
18.1 percent. At the other end, Nemotron 3 Nano 30B-A3B invents 45.9 percent of the sections it cites,
Nemotron 3.5 Lightning 30B-A3B 42.4 percent, Qwen3−8B 29.0 percent and SEA-LION v4.8 30B-A3B
27.1 percent. Most invented citations are invented laws. Over the 28 models, 16,073 of the 19,428 hallucinated citations name a law that is not in the statute book, most of them from Nemotron 3 Nano 30B-A3B,
and 3,355 name a real law with a section it does not have. With the search tool (Table D.2) one thing decides the rate, whether the model searches. The nine proprietary models are at or near zero, and so are
the two open-weight DeepSeek models. The ThaiLLM 8B models invent 3.0 to 27.6 percent of the sections they cite, Qwen3−8B 25.5 percent and OpenThai 2.0 Legal 24.7 percent. These are the models that
never or rarely call the tool (§7.6).
7.6 What limits the models
Three things can hold a model back on this benchmark, what it knows of the statutes, how it uses the
search tool and how it applies the law to the facts. The three settings separate them. Parametric shows
what the model knows from memory, RAG In-force what it does with the search tool, and Gold-cited Inforce how it applies the court’s sections once it has them. We take them in turn.
Knowledge of the statutes. The Parametric setting asks how much Thai law a model knows from training alone. The model gets the question and nothing else, and every section it cites comes from memory. The proprietary models of the large providers know a good deal. They score 3.49 to 7.40 and cite
the court’s sections with an F1 of 0.28 to 0.58 (Table D.1). GLM 5.3 FlashX Legal is the exception among
them, 2.91 and an F1 of 0.11, the level of its open-weight base. The open-weight models know little. They
score 0.95 to 3.92, and only five of them recall some Thai law, the two DeepSeek models with an F1 of
0.31, Gemma 4 31B 0.30, Gemma 4 26B-A4B 0.27 and Muse Glimmer 0.20. No other open-weight model
reaches 0.15. The ThaiLLM 8B models cite the court’s sections for 2 to 15 percent of sub-questions, and
the Thai post-trainings know little more law than their reference models (Table 14). An open-weight model
that answers from memory is guessing at the law for most questions.
Use of the search tool. The RAG In-force setting gives the model a tool that searches the law in force.
Table 13 shows two numbers for each of the 28 models. The gain is what the tool adds, the RAG In-force
score minus the Parametric score. The gap is how far the model still stays below its Gold-cited In-force
score, where the court’s sections are given, and it is the most a better search could still add. For most
models the tool helps. Twenty-two gain, by 0.24 to 2.60 points. Six lose, by 0.08 to 0.31. The models that
search most gain most. DeepSeek V4 Flash makes 19.0 calls per item and gains 1.79 points, DeepSeek
V4.1 Flash 17.9 calls and 2.60 points, Qwen3.8 27B 17.6 and 2.31, OpenThai 2.0 27B 16.6 and 2.14, and
Muse Glimmer 15.8 and 1.58. Eight of the nine proprietary models gain less, 0.38 to 1.37 points with 5.3
to 9.2 calls per item, because they knew more before they searched. GLM 5.3 FlashX Legal knows little
from memory, 2.91, and gains 2.52 points with 16.1 calls. The six that lose are the four ThaiLLM 8B models,
Qwen3−8B and OpenThai 2.0 Legal, and they lose because they do not use the tool. Qwen3−8B, THaLLE,
OpenThaiGPT and OpenThai 2.0 Legal never call it. Typhoon-S calls it on one item in three. Pathumma
calls it 2.8 times per item and still loses 0.25 points. It retrieves text it cannot use. For these six models
the tool only fills the context. It brings them no law. The gap is small at the top. For the proprietary models
it is 0.07 to 1.05 points, and DeepSeek V4.1 Flash has closed it, 6.39 as an agent against 6.38 with the sections provided. Every other open-weight model stays 0.48 to 1.61 points below its Gold-cited In-force
score. Even the best agents find the right sections for only part of the questions. With the tool the proprietary models cite the court’s sections with an F1 of 0.46 to 0.66. With the sections provided they reach
0.86 to 0.92.

21

<!-- page 22 -->
## Page 22

Bar-standard
Model

Param.

RAG InF.

GC InF.

Gain↑

Gap↓

Searches

7.40

7.78

8.04

+0.38

+0.26

8.6

Gemini 4 Argon

6.17

7.54

7.63

+1.37

+0.09

7.6

GPT-6.1 Sol

6.90

7.28

7.69

+0.38

+0.41

6.3

Claude Opus 5.5

6.25

7.03

7.56

+0.78

+0.53

5.3

Muse Spark 1.3

5.28

6.37

7.09

+1.09

+0.72

9.0
9.2

Proprietary
Claude Fable 5.1

GPT-6.1 Terra

5.36

6.14

6.21

+0.78

+0.07

Claude Sonnet 5.5

4.79

5.97

6.67

+1.18

+0.70

5.7

GLM 5.3 FlashX Legal

2.91

5.43

6.48

+2.52

+1.05

16.1

Claude Haiku 5.5

3.49

4.62

5.36

+1.14

+0.74

7.4

3.79

6.39

6.38

+2.60

−0.01

17.9
19.0

General
DeepSeek V4.1 Flash
DeepSeek V4 Flash

3.92

5.71

6.19

+1.79

+0.48

Muse Glimmer 30B

3.35

4.93

5.83

+1.58

+0.89

15.8

GLM 5.3 Flash

3.08

4.80

5.89

+1.72

+1.09

10.3

Gemma 4 31B

3.66

4.57

5.16

+0.91

+0.59

3.4

Gemma 4 26B-A4B

3.44

3.68

4.84

+0.24

+1.17

1.2

Nemotron 3.5 Lightning 30B-A3B

1.73

2.47

3.49

+0.74

+1.01

5.3

3.18

5.48

6.04

+2.31

+0.55

17.6

2.96

5.10

5.85

+2.14

+0.75

16.6

2.9

Qwen3.8 27B and its Thai adaptation
Qwen3.8 27B

,→ OpenThai 2.0 27B

Nemotron 3 bases and their adaptations
Nemotron 3 Nano 30B-A3B

,→ SEA-LION v4.8 30B-A3B
,→ OpenThai 2.0 Legal 30B-A3B

1.15

1.62

2.71

+0.47

+1.09

1.66

2.45

3.53

+0.78

+1.08

4.7

1.18

0.87

1.92

−0.31

+1.05

0.0

Nemotron 3 Super 120B-A12B

2.05

3.23

4.29

+1.18

+1.06

6.5

,→ SEA-LION v4.8 120B-A12B

2.04

2.88

4.29

+0.84

+1.41

6.2

−0.21
−0.20
−0.25
−0.08
−0.08

+1.61

0.0

+1.24

0.4

+1.24

2.8

+1.52

0.0

+1.03

0.0

Qwen3−8B-Base descendants
Qwen3−8B

,→ Typhoon-S 8B
,→ Pathumma 8B Think
,→ THaLLE 0.2 8B
,→ OpenThaiGPT 8B

1.17

0.96

2.57

1.74

1.54

2.77

1.71

1.46

2.70

1.18

1.10

2.62

0.95

0.87

1.90

Table 13. What the search tool adds, leaderboard protocol, 500 items. Bar-standard score in Parametric (Param.),
RAG In-force (RAG InF.) and Gold-cited In-force (GC InF.). Gain is RAG In-force minus Parametric. Gap is Gold-cited
In-force minus RAG In-force, the part a perfect retriever would add. Searches are retrieval calls per item in RAG Inforce. Indented rows are post-trainings of the base above them. In the last group the four ThaiLLM 8B models are
not post-trainings of Qwen3−8B. Both descend from Qwen3−8B-Base, the ThaiLLM models through ThaiLLM-8B,
a Thai continued pretraining that cannot be served, and Qwen3−8B through Alibaba’s own post-training. Best per
column in bold, second best underlined; for Gap the smallest is best.

Application of the law. The Gold-cited In-force setting gives the model the court’s sections in the
prompt. Nothing is left to find, and the score measures one thing, how well the model applies the law it
was given to the facts of the case. With the sections provided the proprietary models score 5.36 to 8.04

22

<!-- page 23 -->
## Page 23

and the open-weight models 1.90 to 6.38. Three open-weight models pass 6, DeepSeek V4.1 Flash at
6.38, DeepSeek V4 Flash at 6.19 and Qwen3.8 27B at 6.04. The share of answers that reach the court’s
verdict shows the same distance. The proprietary models reach it in 72 to 91 percent of their answers, the
open-weight models in 39 to 79 percent. Retrieval does not set this distance. The sections were in the
prompt. What remains between the model and a good answer is the reasoning from the statute to the
case, and no open-weight model closes it.
10

Bar-standard score

8

+2.2

6

4

2

0

0

0.01–0.49

0.50–0.74

0.75–1.00

Citation F1 of the answer (the court’s sections cited, against sections cited in all)
one model

average model

Figure 10. Bar-standard score by the Citation F1 of the answer, RAG In-force. Gray, one line per model that cites.
Black, the average model, with each model centered on its own mean. The number is the rise of the black line.

Does citing the right sections increase the Bar-standard score? Figure 10 sorts each model’s answers
by their Citation F1 and plots the mean score of each group. Every line rises. On the average model, answers with an F1 of 0.75 or more score 2.2 points above answers that cited none of the court’s sections. F1
is the one citation number to track. Within a model it follows the score as closely as recall does, a median
correlation of 0.34 against 0.35, and more closely than precision, 0.30. Of its two halves, recall carries
more weight, 0.28 against 0.11 in a regression with both. Citing related law beyond the court’s sections
costs little. Answers that cite all of the court’s sections and more than as many again still score 0.45 above
the model’s mean, and 78 percent of their extra sections are in the same act as one of the court’s. The gray
lines sit about six points apart. The model matters more than its citations. Citations explain 13 percent of
the differences between answers. The rest is the reasoning the rubric grades. With the court’s sections
handed to the model, in Gold-cited In-force, the share falls to 5 percent. The judge sees the citations and
the rubric rewards a right one, and part of the link is built in. Even so, the score is not citation matching in
disguise. Better citations are worth about two points of ten. The reasoning is worth the rest.
Thai and legal post-training. Several groups take an open-weight model and train it further on Thai text
or on legal text. The aim is a model that handles Thai law. Nine such models are on the split, each with a
reference model (Table 14). For five of them the reference is the base they were trained from. The four
ThaiLLM 8B models are post-trainings of ThaiLLM-8B, a Thai continued pretraining of Qwen3−8B-Base
that has no chat template and cannot answer the benchmark. Their reference is Qwen3−8B, Alibaba’s
own post-training of the same Qwen3−8B-Base, a sibling rather than a parent. That comparison measures the Thai route, continued pretraining on Thai text and then post-training, against Alibaba’s posttraining of the same base.
The extra training taught the models little law. In the Parametric setting, where a model answers from
memory, each post-training scores close to its base. SEA-LION v4.8 30B-A3B gains the most, 0.51

23

<!-- page 24 -->
## Page 24

Bar-standard

In RAG In-force

Model

Param.

GC InF.

RAG InF.

Citation F1

Searches

Nemotron 3 Nano 30B-A3B
,→ SEA-LION v4.8 30B-A3B
,→ OpenThai 2.0 Legal 30B-A3B
Nemotron 3 Super 120B-A12B
,→ SEA-LION v4.8 120B-A12B
Qwen3.8 27B
,→ OpenThai 2.0 27B
Qwen3−8B
,→ Typhoon-S 8B
,→ Pathumma 8B Think
,→ THaLLE 0.2 8B
,→ OpenThaiGPT 8B
GLM 5.3 Flash
,→ GLM 5.3 FlashX Legal

1.15
1.66 (+0.51)
1.18 (+0.03)
2.05
2.04 (−0.01)
3.18
2.96 (−0.22)
1.17
1.74 (+0.57)
1.71 (+0.54)
1.18 (+0.01)
0.95 (−0.22)
3.08
2.91 (−0.17)

2.71
3.53 (+0.82)
1.92 (−0.79)
4.29
4.29 (+0.00)
6.04
5.85 (−0.19)
2.57
2.77 (+0.20)
2.70 (+0.13)
2.62 (+0.05)
1.90 (−0.67)
5.89
6.48 (+0.59)

1.62
2.45 (+0.83)
0.87 (−0.75)
3.23
2.88 (−0.35)
5.48
5.10 (−0.38)
0.96
1.54 (+0.58)
1.46 (+0.50)
1.10 (+0.14)
0.87 (−0.09)
4.80
5.43 (+0.63)

0.251
0.335 (+0.084)
0.005 (−0.246)
0.424
0.351 (−0.073)
0.480
0.509 (+0.029)
0.000
0.034 (+0.034)
0.155 (+0.155)
0.003 (+0.003)
0.000 (+0.000)
0.414
0.459 (+0.045)

2.9
4.7
0.0
6.5
6.2
17.6
16.6
0.0
0.4
2.8
0.0
0.0
10.3
16.1

(+1.8)
(−2.9)
(−0.3)
(−1.0)
(+0.4)
(+2.8)
(+0.0)
(+0.0)
(+5.8)

Table 14. Bases and their post-trainings on the leaderboard split. Bar-standard score in Parametric (Param.), Goldcited In-force (GC InF.) and RAG In-force (RAG InF.), and Citation F1 and searches per item in RAG In-force. Indented
rows are post-trainings of the base above them, with the change against the base in brackets. In the last group the
reference row is Qwen3−8B, a sibling of the ThaiLLM 8B models rather than their base. Both descend from Qwen3−
8B-Base, the ThaiLLM models through ThaiLLM-8B, a Thai continued pretraining that cannot be served, and Qwen3−
8B through Alibaba’s own post-training. Best per column in bold, second best underlined.

points over Nemotron 3 Nano, and still cites almost none of the court’s sections from memory, a Citation F1 of 0.04 in that setting (Table D.1). OpenThai 2.0 Legal, trained on Thai legal text, scores within 0.03
of its base. GLM 5.3 FlashX Legal, Z.ai’s legal post-training of GLM 5.3 Flash, scores 0.17 below its base.
OpenThai 2.0 27B scores 0.22 below Qwen3.8 27B. At 8B the Thai route is worth about half a point for two
of the four models. Typhoon-S and Pathumma score 0.57 and 0.54 above Qwen3−8B, THaLLE is level
with it and OpenThaiGPT is 0.22 below.
What the extra training changed in the larger pairs is how the model behaves with the search tool, and in
three of the five it changed it for the worse. SEA-LION v4.8 30B-A3B searches more than its base, 4.7
calls per item against 2.9. It gains 0.83 points in RAG In-force and its Citation F1 rises from 0.25 to 0.34.
SEA-LION v4.8 120B-A12B searches as often as Nemotron 3 Super and scores 0.35 below it. OpenThai
2.0 27B scores 0.38 below Qwen3.8 27B. OpenThai 2.0 Legal stopped calling the tool. Its base makes 2.9
calls per item and it makes none, and it loses 0.75 points. GLM 5.3 FlashX Legal is the one post-training
that gains with the tool. It searches more than its base, 16.1 calls per item against 10.3, scores 0.63 above
it in RAG In-force and 0.59 above it with the court’s sections provided, and its Citation F1 rises from 0.41
to 0.46. From memory it scores 0.17 below its base. The legal training taught it to search and to apply the
law, not the law itself. Searching the law in force is the one thing that lifts an open-weight model on this
benchmark (Table 13). Losing it costs more than the training added.
At 8B the base is the limit. Qwen3−8B and the four ThaiLLM 8B models land within 0.9 points of each other
in every setting. None of the five calls the search tool, and the half point that Typhoon-S and Pathumma
gain in Parametric is the same half point they gain in RAG In-force.
Two things raise an open-weight model on this benchmark, a stronger base and a search tool the model
uses. Across the nine comparisons, training on Thai or legal text added tool use once, in GLM 5.3 FlashX
Legal, and removed it once. It added statute knowledge in two of the four ThaiLLM 8B models, about half
a point over Qwen3−8B, and in none of the larger pairs. Every model ran with its model-card sampling
parameters and the same prompt (§5.3). A post-training tuned for a different prompt style may do better
than it does here.

24

<!-- page 25 -->
## Page 25

7.7 A general index does not order the Thai legal frontier
Artificial Analysis Intelligence Index v5.0

NitiBench+ RAG In-force, Bar-standard score

Claude Opus 5.5

58.4

7.78

Claude Fable 5.1 ↑5

GPT-6.1 Sol

54.5

7.54

Gemini 4 Argon ↑3

Claude Sonnet 5.5

54.2

7.28

GPT-6.1 Sol ↓1

GPT-6.1 Terra

51.0

7.03

Claude Opus 5.5 ↓3

Gemini 4 Argon

50.4

6.39

DeepSeek V4.1 Flash ↑4

Claude Fable 5.1

49.0

6.37

Muse Spark 1.3 ↑1

Muse Spark 1.3

36.4

6.14

GPT-6.1 Terra ↓3

Claude Haiku 5.5

36.2

5.97

Claude Sonnet 5.5 ↓5

DeepSeek V4.1 Flash

32.5

5.48

Qwen3.8 27B ↑2

4.93

Muse Glimmer 30B ↑2

4.80

GLM 5.3 Flash ↓1

4.62

Claude Haiku 5.5 ↓4

GLM 5.3 Flash

27.8

Qwen3.8 27B

20.1

Muse Glimmer 30B

6.3

Nemotron 3.5 Lightning 30B-A3B

5.5

2.47

Nemotron 3.5 Lightning 30B-A3B

Figure 11. The 13 leaderboard models that have an Artificial Analysis Intelligence Index v5.0, ranked by the index (left)
and by the Bar-standard score in RAG In-force (right). One line per model. The arrows give the places gained or lost.

Model releases are judged by general indices built from coding, agentic and knowledge tests. We asked
whether such an index predicts the standing on Thai legal work. Thirteen of the 28 leaderboard models
have an Artificial Analysis Intelligence Index v5.0 [9], read through its API on 3 November 2026 at the headline configuration of each model. Figure 11 ranks the 13 by the index and by their RAG In-force score. Over
the 13 models the two rankings agree on the tiers, a Spearman correlation of 0.67. Among the eight best
models by the index they do not, 0.19. Claude Fable 5.1 is sixth by the index and first on NitiBench+ . Claude
Sonnet 5.5 is third and eighth. DeepSeek V4.1 Flash is ninth and fifth. Of the tests the index reports, Humanity’s Last Exam (HLE) orders the eight closest to NitiBench+ , 0.69, and Terminal-Bench 4.0 farthest,
0.14. Two caveats apply. The index scores the Claude models with extended thinking and the leaderboard runs them without it. Eight models cannot establish a correlation. The finding is the narrow one.
A general index tells the tier of a model. The choice among the frontier models for Thai legal work needs
an in-domain measurement.

8 Discussion
What the setup must hold. A benchmark built from dated court decisions and scored against the current law measures two things at once, how well a model reasons and how far the law has moved since
the decision. The second part is large. Half of the 156,650 decisions we audited cite law that has since
changed, and in the Supreme Court two in three do (§3). It is also easy to miss. The current text rarely flips
the verdict. It weakens the reasoning behind a verdict that was right either way (§6.2). On the items where
the Bar-standard score drops by 0.45, Citation F1 moves by 0.04 (§6.4). A benchmark that checks the
section number or the outcome alone does not see this loss. Its score mixes legal reasoning with statutory drift, in a share that changes every time the legislature sits. A fair setup records the date of each decision, names the version of each gold citation, stores the text in force next to the current text, and releases
the full versioned corpus. Without the corpus nobody can repeat the experiments or audit the gold answers. Without the dates a benchmark goes stale and nobody notices, as NitiBench shows two years
after release (§3). Every result of Part II is measured on this setup. Of the 53 legal benchmarks we audited,
none meets it (§3).
For system builders. Searching the current law is the wrong default for a dispute rooted in a past event.
Missing repealed law costs three times more than reading amended law, 0.79 against 0.25 points. Repealed provisions must stay in the index. The date filter belongs in the retrieval layer rather than in the
25

<!-- page 26 -->
## Page 26

prompt. A search over the law in force recovers 0.11 points on amended law and 0.47 on repealed law
for the models that search, and nothing for the models that do not (§6.3). The strongest models gain the
most from the text in force, up to 0.45 points on amended law and 1.35 on repealed law, because they
build their answer on the text they are given. As models improve, the penalty for the wrong version grows.
Where the models stand. The best proprietary models score 7.0 to 7.8 on the leaderboard with the
search tool, and Claude Fable 5.1 scores 7.4 from memory alone. On the Bar Council scale this is the good
tier. These models know the Thai statutes, they search, and they stay within half a point of their own ceiling. They cite more sections than the court did, a precision of 0.39 to 0.61 against a recall of 0.69 to 0.88
(§7.2). The best open-weight model, DeepSeek V4.1 Flash, scores 6.39, 1.4 points below Claude Fable 5.1,
at 0.02 dollars per answer (§7.3). The 13 open-weight models of the benchmark protocol stop at 4.94 with
the search tool and 5.75 with the court’s sections in the prompt, the acceptable tier. Two things stand between them and a good answer. The first is finding the law. The in-force index returns the court’s sections
for 48 percent of the searches (§6.3). The second is applying it. With the right sections in hand no model
passes 6, and about six answers in ten reach the court’s verdict (Table 10).
The tool is the dividing line. The 28 models split into those that use the search tool and those that do
not. The 22 that use it gain 0.24 to 2.60 points. The six that do not lose points. Four of the six never call the
tool. Two call it and cannot use what it returns. A Thai legal system built on a model that does not search
can only know what the model remembers. The Parametric column of Table 13 shows how little that is for
every open-weight model but the two DeepSeek models, Gemma 4 and Muse Glimmer. Tool use comes
first for Thai legal QA, before Thai data and before legal data.
A general index does not pick the model. Launch posts quote general indices. On the 13 leaderboard
models that have one, the Artificial Analysis Intelligence Index sorts the tiers and not the frontier (§7.7). A
buyer who picks a model for Thai legal work from a general index gets the tier right and the order within it
no better than chance. The in-domain measurement is the one to use.
What post-training on Thai data adds. Training an open-weight model further on Thai or legal text is
the main route Thai groups take to a Thai legal model. On NitiBench+ it added little law, about half a
point in two of the four ThaiLLM 8B models over Qwen3−8B, which shares their base, and nothing in the
larger pairs. In RAG In-force it raised one of the larger bases and lowered three, and in one pair the model
stopped using the tool (§7.6). Qwen3−8B and the four ThaiLLM 8B models land within 0.9 points of each
other, and none of the five searches. The one legal post-training that gains, GLM 5.3 FlashX Legal, gains
in the two grounded settings and not from memory (§7.6). The gains on this benchmark come from a
stronger base and from searching the law in force. The open problem is a post-training that keeps the
tool use of the base and teaches the model to apply the statutes to the facts. The benchmark measures
both.
Domains. Over the 27 leaderboard rows the mean score runs from 4.49 in Natural Resources & Licensing to 3.76 in Public Personnel. The five lowest domains are Public Personnel, Administrative Contracts,
Tax & Revenue, Narcotics and Criminal (§7.4). Two of the five are domains of the Supreme Administrative
Court. Its cases cite acts, decrees and regulations outside the codes, and each of these has its own history of amendment and repeal. A model trained on the codes alone is not a model of Thai law. The perdomain scores are the numbers a user should read, and Appendix E.1 gives them for every model.

9 Conclusion
NitiBench+ measures Thai legal question answering the way a Thai court and a Thai bar examiner would.
The questions come from decided cases, the grade covers the verdict and the reasoning, and the sections the court relied on are read in the version in force on the day of the decision.

26

<!-- page 27 -->
## Page 27

Part I shows that the version of the text is part of the task. Half of 156,650 Thai decisions cite law that has
since changed. When a model reads the current text of a changed law, its Bar-standard score falls. This
holds for every model, and verdict agreement and Citation F1 barely move. A legal benchmark must therefore record the date of each question, name the version of the law in force on that date, and grade against
that text. A deployed system must index the law by date and keep repealed provisions. The text in force
is the fair setting, and it is the setting of the leaderboard.
Part II measures today’s models on that setting. The best proprietary model is graded good. The
best open-weight model of the benchmark protocol is graded acceptable, and no open-weight model
reaches the good tier. With no text in front of them, the open-weight models know almost no Thai law.
The two DeepSeek Flash models, Gemma 4 and Muse Glimmer are the exceptions. A search tool over the
law in force closes part of the distance for the models that use it, and none for the models that do not.
The court’s sections in the prompt close more. What remains is the application of the law to the facts.
The administrative domains are the hardest. Training on Thai or legal data added about half a point of law
knowledge in two of the four ThaiLLM 8B models, against Alibaba’s post-training of the same base, and
none in the three larger pairs we can test. The leaderboard takes new models as they are released, on the
same setup. Its test split is held out, and a validation split of the same shape is public.

Limitations
Scope. NitiBench+ covers Thai law and follows Thai legal practice. To repeat the method in another jurisdiction, one needs the statute text as it stood on each date and a corpus of dated decisions. The benchmark samples from three high courts. It leaves out military courts, lower courts, and advisory rulings from
government agencies. The 17 domains hold between 56 and 146 items each. The macro-average weights
them equally.
Judges. An LLM judge scores the reasoning. Its agreement with human bar examination graders was
checked in earlier work [2]. A judge model cannot fully replace a human expert, least of all on a fine or
borderline point of law.
Models. The benchmark protocol holds 13 open-weight models of 8B to 120B parameters, served locally. The leaderboard adds nine proprietary models and six further open-weight models on the 500−
item split, with one sample per item for every row outside the 13 and Qwen3−8B. A single sample carries
the sampling noise shown in Table E.5. Every model runs with the sampling parameters of its model card
and the same prompt. A prompt or an agent loop tuned to one model can move its score. The test split is
held out, so a model appears on the leaderboard when we run it and not when its maker does.
Magnitudes. The version effects are modest. Reading the current text of amended law costs about
0.25 points of the Bar-standard score on its 10−point scale, and missing repealed law costs about 0.8
points. Seeing any legal text at all matters more. It adds 0.8 to 2.4 points across models.

Ethics Statement
All rulings and decisions used are publicly available government documents. Under Section 7(2) to (5) of
Thailand’s Copyright Act B.E. 2537 (1994), government documents are explicitly excluded from copyright
protection and reside in the public domain. NitiBench+ is intended for research evaluation and is not a
substitute for professional legal advice.

References
[1] Pawitsapak Akarajaradwong, Pirat Pothavorn, Chompakorn Chaksangchaichot, Panuthep Tasawong, Thitiwat
Nopparatbundit, Keerakiat Pratai, and Sarana Nutanong. NitiBench: Benchmarking LLM frameworks on Thai le-

27

<!-- page 28 -->
## Page 28

gal question answering capabilities. In Christos Christodoulopoulos, Tanmoy Chakraborty, Carolyn Rose, and Violet Peng, editors, Proceedings of the 2025 Conference on Empirical Methods in Natural Language Processing,
pages 34304–34327, Suzhou, China, November 2025. Association for Computational Linguistics. ISBN 979−
8−89176−332−6. doi: 10.18653/v1/2025.emnlp-main.1739. URL https://aclanthology.org/2025.emnlp-main.
1739/.
[2] Pawitsapak Akarajaradwong, Wuttikrai Lertprasertphakorn, Chompakorn Chaksangchaichot, and Sarana Nutanong. A two-phase stability study of llm judges and bar council examiners on thai bar-exam free-form essays,
2026. URL https://arxiv.org/abs/2605.25652.
[3] Pawitsapak Akarajaradwong, Sarana Nutanong, and Chompakorn Chaksangchaichot. FourCorners: A production knowledge graph unifying Thailand’s legal system. In Yunyao Li, Georg Rehm, and Mei Tu, editors, Proceedings of the 64th Annual Meeting of the Association for Computational Linguistics (Volume 6: Industry Track),
pages 1808–1818, San Diego, California, USA, July 2026. Association for Computational Linguistics. ISBN 979−
8−89176−394−4. doi: 10.18653/v1/2026.acl-industry.124. URL https://aclanthology.org/2026.acl-industry.
124/.
[4] ALQAC Organizers. Automated legal question answering competition (ALQAC 2025). https://sites.google.
com/view/ALQAC-2025, 2025. Shared task associated with KSE 2025. Competition website; no single
overview paper verified, so the organisers are credited collectively.
[5] Anthropic. Claude Fable 5.1. https://www.anthropic.com/claude-fable-and-mythos-5-1, 2026. Large language model; accessed 1 November 2026.
[6] Anthropic. Claude Haiku 5.5. https://www.anthropic.com/claude-haiku-5-5, 2026. Large language model;
accessed 1 November 2026.
[7] Anthropic. Claude Opus 5.5. https://www.anthropic.com/claude-opus-5-5, 2026. Large language model;
accessed 1 November 2026.
[8] Anthropic. Claude Sonnet 5.5. https://www.anthropic.com/claude-sonnet-5-5, 2026. Large language model;
accessed 1 November 2026.
[9] Artificial Analysis.
Artificial Analysis Intelligence Index v5.0.
https://artificialanalysis.ai/evaluations/
artificial-analysis-intelligence-index, 2026. Composite benchmark index; API data accessed 3 November
2026.
[10] Adila Aulia, Ahmed Dabeer, Ahn Jeongmi, Antonyrex Sajeban, Chan Hok Teng Adwin, Cheng Zi Yi Nicholas, Choa
Hsueh Mei Esther, Heng Jonathan, Jann Railey Estrada Montalan, Lee Chwan Ren, Leong Wai Yi, Leong Wei Qi,
Liew Rachel, Limkonchotiwat Peerat, Muhammad Ridzuan Bin Mokhtar, Nagarajan Karthik, Ng Boon Cheong Raymond, Ngee Chia Tai, Ngui Jian Gang, Nguyen Thanh Ngan, Ong Tat-Wee David, Pereira Mark, Phang Shi Wei
Benjamin, Poon Joseph, Rengarajan Hamsawardhini, Susanto Yosephine, Sutaveephamochanon Anocha,
Tan Choon Meng, Tan Chor Phin Evelyn, Tan Le Min Sheryl, Tan Siao Wei Jessica, Tan Yixian, Tasawong Panuthep,
Tee Jun Yun, Teng Kok Wai Walter, Teo Eng Sipp Leslie, Tjhi William, Tuchinda Pume, Wu Donghang, Yong Xianbin,
and Zhang Zhou. Sea-lion-v4.8: A technical report, 2026. URL https://arxiv.org/abs/2609.18310.
[11] Ernest Beta, Odysseas S. Chlapanis, Dimitrios Galanis, and Ion Androutsopoulos. Greekbarretrieval: A benchmark for greek statutory retrieval, 2026. URL https://arxiv.org/abs/2608.18752.
[12] Abdur-Rahman Butler and Umar Butler. Legal rag bench: an end-to-end benchmark for legal rag, 2026. URL
https://arxiv.org/abs/2603.01710.
[13] Umar Butler.
Open australian legal qa, 2023.
open-australian-legal-qa.

URL https://huggingface.co/datasets/isaacus/

[14] Zhihan Cao, Fumihito Nishino, Hiroaki Yamada, Ha Thanh Nguyen, Yusuke Miyao, and Ken Satoh. JBE-QA:
Japanese bar exam QA dataset for assessing legal domain knowledge. In Stelios Piperidis, Núria Bel, Henk
van den Heuvel, Nancy Ide, Simon Krek, and Antonio Toral, editors, Proceedings of the Fifteenth Language Resources and Evaluation Conference, pages 5317–5327, Palma de Mallorca, Spain, May 2026. ELRA Language
Resource Association. doi: 10.63317/5knc9vm8vgda. URL https://aclanthology.org/2026.lrec-1.415/.
[15] Kyubyung Chae, Jewon Yeom, Jeongjae Park, Seunghyun Bae, Ijun Jang, Hyunbin Jin, Jinkwan Jang, and Taesup
Kim. Evaluating structure-aware retrieval and safety in statute-centric legal QA. In Maria Liakata, Viviane P.
Moreira, Jiajun Zhang, and David Jurgens, editors, Proceedings of the 64th Annual Meeting of the Association
for Computational Linguistics (Volume 1: Long Papers), pages 45553–45573, San Diego, California, United
States, July 2026. Association for Computational Linguistics. ISBN 979−8−89176−390−6. doi: 10.18653/v1/

28

<!-- page 29 -->
## Page 29

2026.acl-long.2112. URL https://aclanthology.org/2026.acl-long.2112/.
[16] Ilias Chalkidis, Manos Fergadiotis, Dimitrios Tsarapatsanis, Nikolaos Aletras, Ion Androutsopoulos, and Prodromos Malakasiotis. Paragraph-level rationale extraction through regularization: A case study on European court
of human rights cases. In Kristina Toutanova, Anna Rumshisky, Luke Zettlemoyer, Dilek Hakkani-Tur, Iz Beltagy,
Steven Bethard, Ryan Cotterell, Tanmoy Chakraborty, and Yichao Zhou, editors, Proceedings of the 2021 Conference of the North American Chapter of the Association for Computational Linguistics: Human Language
Technologies, pages 226–241, Online, June 2021. Association for Computational Linguistics. doi: 10.18653/v1/
2021.naacl-main.22. URL https://aclanthology.org/2021.naacl-main.22/.
[17] Ilias Chalkidis, Abhik Jana, Dirk Hartung, Michael Bommarito, Ion Androutsopoulos, Daniel Katz, and Nikolaos Aletras. LexGLUE: A benchmark dataset for legal language understanding in English. In Smaranda Muresan, Preslav
Nakov, and Aline Villavicencio, editors, Proceedings of the 60th Annual Meeting of the Association for Computational Linguistics (Volume 1: Long Papers), pages 4310–4330, Dublin, Ireland, May 2022. Association for Computational Linguistics. doi: 10.18653/v1/2022.acl-long.297. URL https://aclanthology.org/2022.acl-long.297/.
[18] Ilias Chalkidis, Nicolas Garneau, Catalina Goanta, Daniel Katz, and Anders Søgaard. LeXFiles and LegalLAMA: Facilitating English multinational legal language model development. In Anna Rogers, Jordan Boyd-Graber, and
Naoaki Okazaki, editors, Proceedings of the 61st Annual Meeting of the Association for Computational Linguistics (Volume 1: Long Papers), pages 15513–15535, Toronto, Canada, July 2023. Association for Computational
Linguistics. doi: 10.18653/v1/2023.acl-long.865. URL https://aclanthology.org/2023.acl-long.865/.
[19] Rose Cymbler, Daniel Guez, and Laurent Fabre. Temporal misgrounding in legal rag: A versioned-corpus benchmark for french tax law, 2026. URL https://arxiv.org/abs/2608.09393.
[20] Yongfu Dai, Duanyu Feng, Jimin Huang, Haochen Jia, Qianqian Xie, Yifang Zhang, Weiguang Han, Wei Tian, and
Hao Wang. LAiW: A Chinese legal large language models benchmark. In Owen Rambow, Leo Wanner, Marianna
Apidianaki, Hend Al-Khalifa, Barbara Di Eugenio, and Steven Schockaert, editors, Proceedings of the 31st International Conference on Computational Linguistics, pages 10738–10766, Abu Dhabi, UAE, January 2025. Association for Computational Linguistics. URL https://aclanthology.org/2025.coling-main.716/.
[21] Souvick Das, Sallam Abualhaija, and Domenico Bianculli. Fine-grained claim-level rag benchmark for law, 2026.
URL https://arxiv.org/abs/2605.21071.
[22] DeepSeek-AI. Deepseek-v4: Towards highly efficient million-token context intelligence, 2026.
[23] DeepSeek-AI. Deepseek-v4.1−flash: Pushing the limits of kv cache compression, 2026.
[24] Katrina Drozdov, Oliver Chen, Langston Nashold, and Rayan Krishnan. Legal research bench: Measuring end-toend reliability in long-horizon legal research agents, 2026. URL https://arxiv.org/abs/2610.00609.
[25] Joseph Enguehard, Morgane Van Ermengem, Kate Atkinson, Sujeong Cha, Arijit Ghosh Chowdhury,
Prashanth Kallur Ramaswamy, Jeremy Roghair, Hannah R Marlowe, Carina Suzana Negreanu, Kitty Boxall, and Diana Mincu. LeMAJ (legal LLM-as-a-judge): Bridging legal reasoning and LLM evaluation. In Nikolaos Aletras, Ilias
Chalkidis, Leslie Barrett, Cătălina Goanță, Daniel Preoțiuc-Pietro, and Gerasimos Spanakis, editors, Proceedings of the Natural Legal Language Processing Workshop 2025, pages 318–337, Suzhou, China, November
2025. Association for Computational Linguistics. ISBN 979−8−89176−338−8. doi: 10.18653/v1/2025.nllp-1.23.
URL https://aclanthology.org/2025.nllp-1.23/.
[26] Wei Fan, Yining Zhou, Mufan Zhang, Yanbing Weng, Yiran HU, Tianshi Zheng, Baixuan Xu, Chunyang Li, Jianhui
Yang, Haoran Li, and Yangqiu Song. Can llms time travel? enhancing temporal consistency in legal agentic search
through reinforcement learning, 2026. URL https://arxiv.org/abs/2605.25920.
[27] Yu Fan, Jingwei Ni, Jakob Merane, Yang Tian, Yoan Hermstrüwer, Yinya Huang, Mubashara Akhtar, Etienne Salimbeni, Florian Geering, Oliver Dreyer, Daniel Brunner, Markus Leippold, Mrinmaya Sachan, Alexander Stremitzer,
Christoph Engel, Elliott Ash, and Joel Niklaus. Lexam: Benchmarking legal reasoning on 340 law exams, 2026.
URL https://arxiv.org/abs/2505.12864.
[28] Zhiwei Fei, Xiaoyu Shen, Dawei Zhu, Fengzhe Zhou, Zhuo Han, Alan Huang, Songyang Zhang, Kai Chen, Zhixin
Yin, Zongwen Shen, Jidong Ge, and Vincent Ng. LawBench: Benchmarking legal knowledge of large language
models. In Yaser Al-Onaizan, Mohit Bansal, and Yun-Nung Chen, editors, Proceedings of the 2024 Conference
on Empirical Methods in Natural Language Processing, pages 7933–7962, Miami, Florida, USA, November 2024.
Association for Computational Linguistics. doi: 10.18653/v1/2024.emnlp-main.452. URL https://aclanthology.
org/2024.emnlp-main.452/.
[29] Gemma Team, Sherif El Abd, Vaibhav Aggarwal, Robin Algayres, Alek Andreev, Olivier Bachem, Ian Ballan-

29

<!-- page 30 -->
## Page 30

tyne, Cormac Brick, Victor Cărbune, Michelle Casbon, Mayank Chaturvedi, Aditya Chawla, Victor Cotruta, Alice Coucke, Phil Culliton, Robert Dadashi, Lucas Dixon, Mohamed Elhawaty, Utku Evci, Clément Farabet, Johan
Ferret, Filippo Galgani, Sertan Girgin, Jean-Bastien Grill, Maarten Grootendorst, Jiaxian Guo, Cassidy Hardin,
Yanzhang He, Steven M. Hernandez, Omri Homburger, Léonard Hussenot, Juyeong Ji, Armand Joulin, Aishwarya
Kamath, Parnian Kassraie, Olivier Lacombe, Preethi Lahoti, Gaël Liu, Gus Martins, Luciano Martins, Tatiana Matejovicova, Ramona Merhej, Nikola Momchev, Sneha Mondal, Ryan Mullins, Sindhu Raghuram Panyam, Shreya
Pathak, Sarah Perrin, André Susano Pinto, Etienne Pot, Angéline Pouget, Alexandre Ramé, Sabela Ramos, Douglas Reid, David Rim, Morgane Rivière, Karsten Roth, Louis Rouillard, Omar Sanseviero, Pier Giuseppe Sessa,
Shane Settle, Danila Sinopalnikov, Sara Smoot, Piotr Stanczyk, Andreas Steiner, Lawrence Stewart, Ilya Tolstikhin, Michael Tschannen, Anton Tsitsulin, Nino Vieillard, Renjie Wu, Pingmei Xu, Haichuan Yang, Edouard
Yvinec, Biao Zhang, Li Zhang, Joe Zou, Nicolas Aagnes, Abdelrahman Abdelhamed, Jakub Adamek, Shivani
Agrawal, Shubham Agrawal, Ibrahim Alabdulmohsin, Jean Baptiste Alayrac, Uri Alon, Chandramouli Amarnath,
Ankesh Anand, Chrysovalantis Anastasiou, Setareh Ariafar, François-Xavier Aubet, Kyriakos Axiotis, Federico
Barbero, Joelle Barral, Alexei Bendebury, Urs Bergmann, Stanley Bileschi, Kat Black, Mathieu Blondel, Sebastian
Borgeaud, Arthur Bražinskas, Ryan Burnell, Robert Busa-Fekete, Mu Cai, Daniele Calandriello, Glenn Cameron,
Charlotte Caucheteux, Rahma Chaabouni, Garima Chadha, Jetha Chan, Blake Jianhang Chen, Jesse Chen, Lin
Chen, Xu Chen, Derek Cheng, Tzu hsiang Chien, Nikolai Chinaev, Yi Chou, Zhaohui Chu, Benjamin Coleman,
Pooja Consul, Sam Conway-Rahman, Scott Crowell, Dylan Cutler, Vivek Dani, Samira Daruki, Anil Das, Daniel
Deutsch, Nishanth Dikkala, Li Ding, Qiuhan Ding, Shenil Dodhia, Konstantin Donhauser, Tulsee Doshi, Anca Dragan, Alex Druinsky, Sahil Dua, Zoltan Egyed, Danielle Eisenbud, Daniel Eppens, Cindy Fan, Bahare Fatemi, Yassir Fathullah, Vlad Feinberg, Milen Ferev, Sebastian Flennerhag, Takumi Fujimoto, João Gabriel Oliveira, Isaac
Galatzer-Levy, João Gante, Simon Geisler, Soham Ghosal, Antonious M. Girgis, Tamara von Glehn, Alec Go, Alhaad Gokhale, Alex Grills, Yiming Gu, Mayank Gupta, Pramod Gupta, Guru Guruganesh, Raia Hadsell, Hamza
Harkous, Jitendra Harlalka, Demis Hassabis, Anja Hauth, Joe Heyward, Arian Hosseini, Chih-Yang Hsia, I-Hung
Hsu, Xiaopeng Huang, Yangsibo Huang, Kevin Hui, Adrian Hutter, Te I, Fotis Iliopoulos, Advait Jain, Ganesh Jawahar, Ziwei Ji, Qilin Jin, Melvin Johnson, Kandarp Joshi, Arun Kandoor, Wang-Cheng Kang, Koray Kavukcuoglu,
Mehran Kazemi, Kathleen Kenealy, Amr Khalifa, Phoebe Kirk, Ivan Korotkov, Suraj Kothawade, Vitaly Kovalev,
Neel Kovelamudi, Adam Kraft, Ravin Kumar, Vivek Kumar, Harish Kuppam, Justin Lannin, Chen-Yu Lee, Seungji
Lee, Dmitry Lepikhin, Alon Levkovitch, Dongdong Li, Qiujia Li, Valentin Liévin, Ethan Lin, Ziqian Lin, Casper Liu,
Tianlin Liu, Tianqi Liu, Xin Liu, Ivan Lobov, Mayank Lunayach, Min Ma, Gagan Madan, Andrii Maksai, Eric Malmi,
Michal Matuszak, Daniel McDuff, Gaurav Menghani, Maciej Mikuła, Daniil Mirylenka, Karolis Misiunas, Vedant Misra,
Andreea Mitran, Kareem Mohamed, Maksim Mukha, Eric Noland, James O’Donnell, Brendan O’Donoghue, Kate
Olszewska, Bernett Orlando, Wanqiong Pan, Rina Panigrahy, Unnati Parekh, Nicolas Perez-Nieves, Chunjong
Park, Eric Paskie, Liqian Peng, Bryce Petrini, Slav Petrov, Jonas Pfeiffer, Bilal Piot, Martyna Plomecka, Siim Poder,
Octavio Ponce, Arijit Pramanik, David Racz, Anish Rajan, Michelle Ramanovich, Anand Rao, Marvin Ritter, Vitor
Rodrigues, Evan Rosen, Mikołaj Rybiński, Noveen Sachdeva, Michaël E. Sander, Rohit Sathyanarayana, Sagar
Savla, Samuel Schmidgall, Tal Schuster, George Scrivener, Benoit Seguin, Andrew Sellergren, Aliaksei Severyn,
Izhak Shafran, Dhruv Shah, Bobak Shahriari, Yuan Shangguan, Ashish Shenoy, Pradeep Shenoy, Rakesh Shivanna,
Pauline Sho, Lucas Spangher, Wojciech Stokowiec, Tim Strother, Yao Su, Yinghao Sun, Mukund Sundararajan, Andrea Tacchetti, Mor Hazan Taege, Pouya Tafti, Jean Tarbouriech, Chetan Tekur, Shantanu Thakoor, Rahul Thapa,
Madeleine Traverse, Lenart Treven, Tao Tu, Chien Te Tung, Çağlar Ünlü, Petar Veličković, Malini Pooni Venkat,
Sagar Gubbi Venkatesh, Vidya Venkiteswaran, Francesco Visin, Alex Vitvitskyi, Kiran Vodrahalli, Weiyi Wang, Xin
Wang, Tris Warkentin, Jan Wassenberg, John Wieting, Cindy Wu, Lechao Xiao, Hao Xu, Yuhui Xu, Fuzhao Xue, Arun
Yadav, Jun Yan, Antoine Yang, Lin Yang, Ming-Hsuan Yang, Ziyu Ying, Jae Hyeon Yoo, Morteza Zadimoghaddam,
Sajjad Zafar, Fred Zhang, Jiageng Zhang, Jianyi Zhang, Xiaofan Zhang, Chao Zhao, David Zhou, and Chen Zou.
Gemma 4 technical report, 2026. URL https://arxiv.org/abs/2607.02770.
[30] GLM-5−Team, :, Aohan Zeng, Xin Lv, Zhenyu Hou, Zhengxiao Du, Qinkai Zheng, Bin Chen, Da Yin, Chendi Ge,
Chenghua Huang, Chengxing Xie, Chenzheng Zhu, Congfeng Yin, Cunxiang Wang, Gengzheng Pan, Hao Zeng,
Haoke Zhang, Haoran Wang, Huilong Chen, Jiajie Zhang, Jian Jiao, Jiaqi Guo, Jingsen Wang, Jingzhao Du, Jinzhu
Wu, Kedong Wang, Lei Li, Lin Fan, Lucen Zhong, Mingdao Liu, Mingming Zhao, Pengfan Du, Qian Dong, Rui Lu,
Shuang-Li, Shulin Cao, Song Liu, Ting Jiang, Xiaodong Chen, Xiaohan Zhang, Xuancheng Huang, Xuezhen Dong,
Yabo Xu, Yao Wei, Yifan An, Yilin Niu, Yitong Zhu, Yuanhao Wen, Yukuo Cen, Yushi Bai, Zhongpei Qiao, Zihan Wang,
Zikang Wang, Zilin Zhu, Ziqiang Liu, Zixuan Li, Bojie Wang, Bosi Wen, Can Huang, Changpeng Cai, Chao Yu, Chen
Li, Chengwei Hu, Chenhui Zhang, Dan Zhang, Daoyan Lin, Dayong Yang, Di Wang, Ding Ai, Erle Zhu, Fangzhou Yi,
Feiyu Chen, Guohong Wen, Hailong Sun, Haisha Zhao, Haiyi Hu, Hanchen Zhang, Hanrui Liu, Hanyu Zhang, Hao

30

<!-- page 31 -->
## Page 31

Peng, Hao Tai, Haobo Zhang, He Liu, Hongwei Wang, Hongxi Yan, Hongyu Ge, Huan Liu, Huanpeng Chu, Jia’ni
Zhao, Jiachen Wang, Jiajing Zhao, Jiamin Ren, Jiapeng Wang, Jiaxin Zhang, Jiayi Gui, Jiayue Zhao, Jijie Li, Jing An,
Jing Li, Jingwei Yuan, Jinhua Du, Jinxin Liu, Junkai Zhi, Junwen Duan, Kaiyue Zhou, Kangjian Wei, Ke Wang, Keyun
Luo, Laiqiang Zhang, Leigang Sha, Liang Xu, Lindong Wu, Lintao Ding, Lu Chen, Minghao Li, Nianyi Lin, Pan Ta,
Qiang Zou, Rongjun Song, Ruiqi Yang, Shangqing Tu, Shangtong Yang, Shaoxiang Wu, Shengyan Zhang, Shijie
Li, Shuang Li, Shuyi Fan, Wei Qin, Wei Tian, Weining Zhang, Wenbo Yu, Wenjie Liang, Xiang Kuang, Xiangmeng
Cheng, Xiangyang Li, Xiaoquan Yan, Xiaowei Hu, Xiaoying Ling, Xing Fan, Xingye Xia, Xinyuan Zhang, Xinze Zhang,
Xirui Pan, Xu Zou, Xunkai Zhang, Yadi Liu, Yandong Wu, Yanfu Li, Yidong Wang, Yifan Zhu, Yijun Tan, Yilin Zhou, Yiming Pan, Ying Zhang, Yinpei Su, Yipeng Geng, Yong Yan, Yonglin Tan, Yuean Bi, Yuhan Shen, Yuhao Yang, Yujiang
Li, Yunan Liu, Yunqing Wang, Yuntao Li, Yurong Wu, Yutao Zhang, Yuxi Duan, Yuxuan Zhang, Zezhen Liu, Zhengtao Jiang, Zhenhe Yan, Zheyu Zhang, Zhixiang Wei, Zhuo Chen, Zhuoer Feng, Zijun Yao, Ziwei Chai, Ziyuan Wang,
Zuzhou Zhang, Bin Xu, Minlie Huang, Hongning Wang, Juanzi Li, Yuxiao Dong, and Jie Tang. Glm-5: from vibe coding to agentic engineering, 2026. URL https://arxiv.org/abs/2602.15763.
[31] Google DeepMind. Gemini 4 Argon. https://deepmind.google/models/model-cards/gemini-4-argon/, 2026.
Large language model; accessed 1 November 2026.
[32] GreenNode. Zalo AI challenge 2021: Legal text retrieval (Hugging Face mirror). https://huggingface.co/
datasets/GreenNode/zalo-ai-legal-text-retrieval-vn, 2021. Data from the Zalo AI Challenge 2021 (industry
competition, no paper); author is the maintainer of the Hugging Face mirror, not the original organiser.
[33] Neel Guha, Julian Nyarko, Daniel E. Ho, Christopher Ré, Adam Chilton, Aditya Narayana, Alex Chohlas-Wood,
Austin Peters, Brandon Waldon, Daniel N. Rockmore, Diego Zambrano, Dmitry Talisman, Enam Hoque, Faiz Surani,
Frank Fagan, Galit Sarfaty, Gregory M. Dickinson, Haggai Porat, Jason Hegland, Jessica Wu, Joe Nudell, Joel
Niklaus, John Nay, Jonathan H. Choi, Kevin Tobia, Margaret Hagan, Megan Ma, Michael Livermore, Nikon RasumovRahe, Nils Holzenberger, Noam Kolt, Peter Henderson, Sean Rehaag, Sharad Goel, Shang Gao, Spencer Williams,
Sunny Gandhi, Tom Zur, Varun Iyer, and Zehua Li. Legalbench: a collaboratively built benchmark for measuring
legal reasoning in large language models. In Proceedings of the 37th International Conference on Neural Information Processing Systems, NIPS ’23, Red Hook, NY, USA, 2023. Curran Associates Inc.
[34] Emaan Hariri and Daniel E Ho. Ai for statutory simplification: A comprehensive state legal corpus and labor
benchmark. In Proceedings of the Twentieth International Conference on Artificial Intelligence and Law, ICAIL
’25, page 177–187, New York, NY, USA, 2026. Association for Computing Machinery. ISBN 9798400719394. doi:
10.1145/3769126.3769256. URL https://doi.org/10.1145/3769126.3769256.
[35] Dan Hendrycks, Collin Burns, Anya Chen, and Spencer Ball. Cuad: An expert-annotated nlp dataset for legal
contract review. NeurIPS, 2021.
[36] Faris Hijazi, Somayah AlHarbi, Abdulaziz AlHussein, Harethah Abu Shairah, Reem AlZahrani, Hebah AlShamlan,
Omar Knio, and George Turkiyyah. ArabLegalEval: A multitask benchmark for assessing Arabic legal knowledge
in large language models. In Nizar Habash, Houda Bouamor, Ramy Eskander, Nadi Tomeh, Ibrahim Abu Farha,
Ahmed Abdelali, Samia Touileb, Injy Hamed, Yaser Onaizan, Bashar Alhafni, Wissam Antoun, Salam Khalifa, Hatem
Haddad, Imed Zitouni, Badr AlKhamissi, Rawan Almatham, and Khalil Mrini, editors, Proceedings of the Second
Arabic Natural Language Processing Conference, pages 225–249, Bangkok, Thailand, August 2024. Association for Computational Linguistics. doi: 10.18653/v1/2024.arabicnlp-1.20. URL https://aclanthology.org/2024.
arabicnlp-1.20/.
[37] Nils Holzenberger, Andrew Blair-Stanek, and Benjamin Van Durme. A dataset for statutory reasoning in tax law
entailment and question answering, 2020. URL https://arxiv.org/abs/2005.05257.
[38] Yiqian Huang, Shuyuan Zheng, Qianying Liu, Shaowen Peng, Yuntao Kong, Kotaro Funakoshi, Chuan Xiao, Manabu Okumura, and Yang Cao. When do llms apply the wrong law? diagnosing llm failures in temporal legal reasoning, 2026. URL https://arxiv.org/abs/2608.14610.
[39] Wonseok Hwang, Dongjun Lee, Kyoungyeon Cho, Hanuhl Lee, and Minjoon Seo. A multi-task benchmark for
korean legal language understanding and judgement prediction. In Proceedings of the 36th International Conference on Neural Information Processing Systems, NIPS ’22, Red Hook, NY, USA, 2022. Curran Associates Inc.
ISBN 9781713871088.
[40] iApp Technology. Openthai 2.0 legal: a thai legal fine-tune of nemotron 3 nano 30b-a3b. https://openthai.ai/
openthai2p0-legal, 2026.
[41] iApp Technology and Artificial Intelligence Entrepreneur Association of Thailand. Openthai 2.0: An open thai
knowledge and document ai, 2026. URL https://openthai.aieat.or.th.

31

<!-- page 32 -->
## Page 32

[42] Abhinav Joshi, Shounak Paul, Akshat Sharma, Pawan Goyal, Saptarshi Ghosh, and Ashutosh Modi. IL-TUR: Benchmark for Indian legal text understanding and reasoning. In Lun-Wei Ku, Andre Martins, and Vivek Srikumar, editors, Proceedings of the 62nd Annual Meeting of the Association for Computational Linguistics (Volume 1: Long
Papers), pages 11460–11499, Bangkok, Thailand, August 2024. Association for Computational Linguistics. doi:
10.18653/v1/2024.acl-long.618. URL https://aclanthology.org/2024.acl-long.618/.
[43] JiHyeok Jung, TaeYoung Yoon, and HyunSouk Cho. Calrk-bench: Evaluating context-aware legal reasoning in
korean law, 2026. URL https://arxiv.org/abs/2603.26332.
[44] Martin Kaltenboeck, Pascual Boil, Pieter Verhoeven, Christian Sageder, Elena Montiel-Ponsoda, and Pablo
Calleja-Ibáñez. Using a Legal Knowledge Graph for Multilingual Compliance Services in Labor Law, Contract Management, and Geothermal Energy, pages 253–271.
Springer International Publishing, Cham,
2022. ISBN 978−3−030−78307−5. doi: 10.1007/978-3-030-78307-5_12. URL https://doi.org/10.1007/
978-3-030-78307-5_12.
[45] Daniel Martin Katz, Michael James Bommarito, Shang Gao, and Pablo Arredondo. Gpt-4 passes the bar exam.
Philosophical Transactions of the Royal Society A: Mathematical, Physical and Engineering Sciences, 382(2270):
20230254, 02 2024. ISSN 1364−503X. doi: 10.1098/rsta.2023.0254. URL https://doi.org/10.1098/rsta.2023.
0254.
[46] KBTG Labs, :, Anuruth Lertpiya, Danupat Khamnuansin, Kantapong Sucharitpongpan, Pornchanan Balee,
Tawunrat Chalothorn, Thadpong Pongthawornkamol, and Monchai Lertsutthiwong. Thalle-thaillm: Domainspecialized small llms for finance and thai – technical report, 2026. URL https://arxiv.org/abs/2601.04597.
[47] Yeeun Kim, Youngrok Choi, Eunkyung Choi, JinHwan Choi, Hai Jin Park, and Wonseok Hwang. Developing a pragmatic benchmark for assessing Korean legal language understanding in large language models. In Yaser AlOnaizan, Mohit Bansal, and Yun-Nung Chen, editors, Findings of the Association for Computational Linguistics:
EMNLP 2024, pages 5573–5595, Miami, Florida, USA, November 2024. Association for Computational Linguistics. doi: 10.18653/v1/2024.findings-emnlp.319. URL https://aclanthology.org/2024.findings-emnlp.319/.
[48] Woosuk Kwon, Zhuohan Li, Siyuan Zhuang, Ying Sheng, Lianmin Zheng, Cody Hao Yu, Joseph E. Gonzalez, Hao
Zhang, and Ion Stoica. Efficient memory management for large language model serving with pagedattention.
In Proceedings of the ACM SIGOPS 29th Symposium on Operating Systems Principles, 2023.
[49] Lucio La Cava, Andrea Simeri, and Andrea Tagarelli. Lawnet-viz: A web-based system to visually explore networks of law article references. In Proceedings of the 45th International ACM SIGIR Conference on Research
and Development in Information Retrieval, SIGIR ’22, page 3300–3305, New York, NY, USA, 2022. Association
for Computing Machinery. ISBN 9781450387323. doi: 10.1145/3477495.3531668. URL https://doi.org/10.1145/
3477495.3531668.
[50] Chenyang Li, Zejia Feng, Yuqin Huang, Yuxiao Ye, and Huiyuan Xie. Lexkairos: Benchmarking legal temporal capabilities in llms, 2026. URL https://arxiv.org/abs/2608.09106.
[51] Haitao Li, You Chen, Qingyao Ai, Yueyue Wu, Ruizhe Zhang, and Yiqun Liu. Lexeval: a comprehensive chinese
legal benchmark for evaluating large language models. In Proceedings of the 38th International Conference
on Neural Information Processing Systems, NIPS ’24, Red Hook, NY, USA, 2024. Curran Associates Inc. ISBN
9798331314385.
[52] Haitao Li, Qian Dong, Junjie Chen, Huixue Su, Yujia Zhou, Qingyao Ai, Ziyi Ye, and Yiqun Liu. Llms-as-judges: A
comprehensive survey on llm-based evaluation methods, 2024. URL https://arxiv.org/abs/2412.05579.
[53] Haitao Li, Junjie Chen, Jingli Yang, Qingyao Ai, Wei Jia, Youfeng Liu, Kai Lin, Yueyue Wu, Guozhi Yuan, Yiran
Hu, Wuyue Wang, Yiqun Liu, and Minlie Huang. LegalAgentBench: Evaluating LLM agents in legal domain. In
Wanxiang Che, Joyce Nabende, Ekaterina Shutova, and Mohammad Taher Pilehvar, editors, Proceedings of the
63rd Annual Meeting of the Association for Computational Linguistics (Volume 1: Long Papers), pages 2322–
2344, Vienna, Austria, July 2025. Association for Computational Linguistics. ISBN 979−8−89176−251−0. doi:
10.18653/v1/2025.acl-long.116. URL https://aclanthology.org/2025.acl-long.116/.
[54] Haitao Li, Yifan Chen, Hu YiRan, Qingyao Ai, Junjie Chen, Xiaoyu Yang, Jianhui Yang, Yueyue Wu, Zeyang Liu, and
Yiqun Liu. Lexrag: Benchmarking retrieval-augmented generation in multi-turn legal consultation conversation.
In Proceedings of the 48th International ACM SIGIR Conference on Research and Development in Information
Retrieval, SIGIR ’25, page 3606–3615, New York, NY, USA, 2025. Association for Computing Machinery. ISBN
9798400715921. doi: 10.1145/3726302.3730340. URL https://doi.org/10.1145/3726302.3730340.
[55] Antoine Louis and Gerasimos Spanakis. A statutory article retrieval dataset in French. In Smaranda Mure-

32

<!-- page 33 -->
## Page 33

san, Preslav Nakov, and Aline Villavicencio, editors, Proceedings of the 60th Annual Meeting of the Association
for Computational Linguistics (Volume 1: Long Papers), pages 6789–6803, Dublin, Ireland, May 2022. Association for Computational Linguistics. doi: 10.18653/v1/2022.acl-long.468. URL https://aclanthology.org/2022.
acl-long.468/.
[56] Vijit Malik, Rishabh Sanjay, Shubham Kumar Nigam, Kripabandhu Ghosh, Shouvik Kumar Guha, Arnab Bhattacharya, and Ashutosh Modi. ILDC for CJPE: Indian legal documents corpus for court judgment prediction and
explanation. In Chengqing Zong, Fei Xia, Wenjie Li, and Roberto Navigli, editors, Proceedings of the 59th Annual
Meeting of the Association for Computational Linguistics and the 11th International Joint Conference on Natural
Language Processing (Volume 1: Long Papers), pages 4046–4062, Online, August 2021. Association for Computational Linguistics. doi: 10.18653/v1/2021.acl-long.313. URL https://aclanthology.org/2021.acl-long.313/.
[57] Meta. Muse Spark 1.3. https://research.meta.ai/blog/introducing-muse-spark-1-3, 2026. Large language
model; accessed 1 November 2026.
[58] Meta Superintelligence Lab.
Muse-Glimmer-30B, 2026.

Muse-glimmer-30b model card.

https://huggingface.co/meta-models/

[59] Sebastian Nagl, Ann-Kristin Mayrhofer, Martin Heidebach, Aleyna Koçak, Anne Zettelmeier, Elly Breu, Angelina
Greiner, Sofija Milijas, and Matthias Grabmair. Benger: Benchmarking llm systems on subsumption-based legal
reasoning in german law, 2026. URL https://arxiv.org/abs/2605.28183.
[60] NECTEC.
Pathumma-thaillm-8b-think 3.0.0 model card.
pathumma-thaillm-8b-think-3.0.0, 2026.

https://huggingface.co/nectec/

[61] Shubham Kumar Nigam, Anurag Sharma, Danush Khanna, Noel Shallum, Kripabandhu Ghosh, and Arnab Bhattacharya. Legal judgment reimagined: PredEx and the rise of intelligent AI interpretation in Indian courts. In
Lun-Wei Ku, Andre Martins, and Vivek Srikumar, editors, Findings of the Association for Computational Linguistics: ACL 2024, pages 4296–4315, Bangkok, Thailand, August 2024. Association for Computational Linguistics.
doi: 10.18653/v1/2024.findings-acl.255. URL https://aclanthology.org/2024.findings-acl.255/.
[62] Shubham Kumar Nigam, Deepak Patnaik Balaramamahanthi, Shivam Mishra, Noel Shallum, Kripabandhu Ghosh,
and Arnab Bhattacharya. NyayaAnumana and INLegalLlama: The largest Indian legal judgment prediction
dataset and specialized language model for enhanced decision analysis. In Owen Rambow, Leo Wanner, Marianna Apidianaki, Hend Al-Khalifa, Barbara Di Eugenio, and Steven Schockaert, editors, Proceedings of the 31st
International Conference on Computational Linguistics, pages 11135–11160, Abu Dhabi, UAE, January 2025. Association for Computational Linguistics. URL https://aclanthology.org/2025.coling-main.738/.
[63] NVIDIA, :, Aaron Blakeman, Aaron Grattafiori, Aarti Basant, Abhibha Gupta, Abhinav Khattar, Adi Renduchintala,
Aditya Vavre, Akanksha Shukla, Akhiad Bercovich, Aleksander Ficek, Aleksandr Shaposhnikov, Alex Kondratenko,
Alexander Bukharin, Alexandre Milesi, Ali Taghibakhshi, Alisa Liu, Amelia Barton, Ameya Sunil Mahabaleshwarkar,
Amir Klein, Amit Zuker, Amnon Geifman, Amy Shen, Anahita Bhiwandiwalla, Andrew Tao, Anjulie Agrusa, Ankur
Verma, Ann Guan, Anubhav Mandarwal, Arham Mehta, Ashwath Aithal, Ashwin Poojary, Asif Ahamed, Asit Mishra,
Asma Kuriparambil Thekkumpate, Ayush Dattagupta, Banghua Zhu, Bardiya Sadeghi, Barnaby Simkin, Ben Lanir,
Benedikt Schifferer, Besmira Nushi, Bilal Kartal, Bita Darvish Rouhani, Boris Ginsburg, Brandon Norick, Brandon Soubasis, Branislav Kisacanin, Brian Yu, Bryan Catanzaro, Carlo del Mundo, Chantal Hwang, Charles Wang,
Cheng-Ping Hsieh, Chenghao Zhang, Chenhan Yu, Chetan Mungekar, Chintan Patel, Chris Alexiuk, Christopher
Parisien, Collin Neale, Cyril Meurillon, Damon Mosk-Aoyama, Dan Su, Dane Corneil, Daniel Afrimi, Daniel Lo, Daniel
Rohrer, Daniel Serebrenik, Daria Gitman, Daria Levy, Darko Stosic, David Mosallanezhad, Deepak Narayanan,
Dhruv Nathawani, Dima Rekesh, Dina Yared, Divyanshu Kakwani, Dong Ahn, Duncan Riach, Dusan Stosic, Edgar
Minasyan, Edward Lin, Eileen Long, Eileen Peters Long, Elad Segal, Elena Lantz, Ellie Evans, Elliott Ning, Eric
Chung, Eric Harper, Eric Tramel, Erick Galinkin, Erik Pounds, Evan Briones, Evelina Bakhturina, Evgeny Tsykunov,
Faisal Ladhak, Fay Wang, Fei Jia, Felipe Soares, Feng Chen, Ferenc Galko, Frank Sun, Frankie Siino, Gal Hubara
Agam, Ganesh Ajjanagadde, Gantavya Bhatt, Gargi Prasad, George Armstrong, Gerald Shen, Gorkem Batmaz,
Grigor Nalbandyan, Haifeng Qian, Harsh Sharma, Hayley Ross, Helen Ngo, Herbert Hum, Herman Sahota, Hexin
Wang, Himanshu Soni, Hiren Upadhyay, Huizi Mao, Huy C Nguyen, Huy Q Nguyen, Iain Cunningham, Ido Galil, Ido
Shahaf, Igor Gitman, Ilya Loshchilov, Itamar Schen, Itay Levy, Ivan Moshkov, Izik Golan, Izzy Putterman, Jan Kautz,
Jane Polak Scowcroft, Jared Casper, Jatin Mitra, Jeffrey Glick, Jenny Chen, Jesse Oliver, Jian Zhang, Jiaqi Zeng, Jie
Lou, Jimmy Zhang, Jinhang Choi, Jining Huang, Joey Conway, Joey Guman, John Kamalu, Johnny Greco, Jonathan
Cohen, Joseph Jennings, Joyjit Daw, Julien Veron Vialard, Junkeun Yi, Jupinder Parmar, Kai Xu, Kan Zhu, Kari Briski,
Katherine Cheung, Katherine Luna, Keith Wyss, Keshav Santhanam, Kevin Shih, Kezhi Kong, Khushi Bhardwaj,

33

<!-- page 34 -->
## Page 34

Kirthi Shankar, Krishna C. Puvvada, Krzysztof Pawelec, Kumar Anik, Lawrence McAfee, Laya Sleiman, Leon Derczynski, Li Ding, Lizzie Wei, Lucas Liebenwein, Luis Vega, Maanu Grover, Maarten Van Segbroeck, Maer Rodrigues
de Melo, Mahdi Nazemi, Makesh Narsimhan Sreedhar, Manoj Kilaru, Maor Ashkenazi, Marc Romeijn, Marcin Chochowski, Mark Cai, Markus Kliegl, Maryam Moosaei, Matt Kulka, Matvei Novikov, Mehrzad Samadi, Melissa Corpuz,
Mengru Wang, Meredith Price, Michael Andersch, Michael Boone, Michael Evans, Miguel Martinez, Mikail Khona,
Mike Chrzanowski, Minseok Lee, Mohammad Dabbah, Mohammad Shoeybi, Mostofa Patwary, Nabin Mulepati,
Najeeb Nabwani, Natalie Hereth, Nave Assaf, Negar Habibi, Neta Zmora, Netanel Haber, Nicola Sessions, Nidhi
Bhatia, Nikhil Jukar, Nikki Pope, Nikolai Ludwig, Nima Tajbakhsh, Nir Ailon, Nirmal Juluru, Nishant Sharma, Oleksii Hrinchuk, Oleksii Kuchaiev, Olivier Delalleau, Oluwatobi Olabiyi, Omer Ullman Argov, Omri Puny, Oren Tropp,
Ouye Xie, Parth Chadha, Pasha Shamis, Paul Gibbons, Pavlo Molchanov, Pawel Morkisz, Peter Dykas, Peter Jin,
Pinky Xu, Piotr Januszewski, Pranav Prashant Thombre, Prasoon Varshney, Pritam Gundecha, Przemek Tredak,
Qing Miao, Qiyu Wan, Rabeeh Karimi Mahabadi, Rachit Garg, Ran El-Yaniv, Ran Zilberstein, Rasoul Shafipour,
Rich Harang, Rick Izzo, Rima Shahbazyan, Rishabh Garg, Ritika Borkar, Ritu Gala, Riyad Islam, Robert Hesse,
Roger Waleffe, Rohit Watve, Roi Koren, Ruoxi Zhang, Russell Hewett, Russell J. Hewett, Ryan Prenger, Ryan Timbrook, Sadegh Mahdavi, Sahil Modi, Samuel Kriman, Sangkug Lim, Sanjay Kariyappa, Sanjeev Satheesh, Saori
Kaji, Satish Pasumarthi, Saurav Muralidharan, Sean Narentharen, Sean Narenthiran, Seonmyeong Bak, Sergey
Kashirsky, Seth Poulos, Shahar Mor, Shanmugam Ramasamy, Shantanu Acharya, Shaona Ghosh, Sharath Turuvekere Sreenivas, Shelby Thomas, Shiqing Fan, Shreya Gopal, Shrimai Prabhumoye, Shubham Pachori, Shubham
Toshniwal, Shuoyang Ding, Siddharth Singh, Simeng Sun, Smita Ithape, Somshubra Majumdar, Soumye Singhal,
Stas Sergienko, Stefania Alborghetti, Stephen Ge, Sugam Dipak Devare, Sumeet Kumar Barua, Suseella Panguluri, Suyog Gupta, Sweta Priyadarshi, Syeda Nahida Akter, Tan Bui, Teodor-Dumitru Ene, Terry Kong, Thanh Do,
Tijmen Blankevoort, Tim Moon, Tom Balough, Tomer Asida, Tomer Bar Natan, Tomer Ronen, Tugrul Konuk, Twinkle
Vashishth, Udi Karpas, Ushnish De, Vahid Noorozi, Vahid Noroozi, Venkat Srinivasan, Venmugil Elango, Victor Cui,
Vijay Korthikanti, Vinay Rao, Vitaly Kurin, Vitaly Lavrukhin, Vladimir Anisimov, Wanli Jiang, Wasi Uddin Ahmad, Wei
Du, Wei Ping, Wenfei Zhou, Will Jennings, William Zhang, Wojciech Prazuch, Xiaowei Ren, Yashaswi Karnati, Yejin
Choi, Yev Meyer, Yi-Fu Wu, Yian Zhang, Yigong Qin, Ying Lin, Yonatan Geifman, Yonggan Fu, Yoshi Subara, Yoshi
Suhara, Yubo Gao, Zach Moshe, Zhen Dong, Zhongbo Zhu, Zihan Liu, Zijia Chen, and Zijie Yan. Nvidia nemotron 3:
Efficient and open intelligence, 2025. URL https://arxiv.org/abs/2512.20856.
[64] Hongseok Oh, Wonseok Hwang, and Kyoung-Woon On.
Korean canonical legal benchmark: Toward
knowledge-independent evaluation of LLMs’ legal reasoning capabilities. In Vera Demberg, Kentaro Inui, and
Lluís Marquez, editors, Proceedings of the 19th Conference of the European Chapter of the Association for
Computational Linguistics (Volume 2: Short Papers), pages 232–243, Rabat, Morocco, March 2026. Association for Computational Linguistics. ISBN 979−8−89176−381−4. doi: 10.18653/v1/2026.eacl-short.17. URL
https://aclanthology.org/2026.eacl-short.17/.
[65] OpenAI. GPT-6.1 Sol. https://openai.com/index/introducing-gpt-6-1-sol/, 2026. Large language model; accessed 1 November 2026.
[66] OpenAI. GPT-6.1 Terra. https://openai.com/index/introducing-gpt-6-1-terra/, 2026. Large language model;
accessed 1 November 2026.
[67] OpenThaiGPT. Openthaigpt-thaillm-8b-v7.2−research-preview: A thai knowledge-focused language model.
https://huggingface.co/openthaigpt/openthaigpt-thaillm-8b-instruct-v0.7.2-research-preview, 2025.
[68] Kunat Pipatanakul and Pittawat Taveekitworachai. Typhoon-s: Minimal open post-training for sovereign large
language models, 2026. URL https://arxiv.org/abs/2601.18129.
[69] Nicholas Pipitone and Ghita Houir Alami. Legalbench-rag: A benchmark for retrieval-augmented generation in
the legal domain, 2024. URL https://arxiv.org/abs/2408.10343.
[70] Wuttikorn Ponwitayarat, Peerat Limkonchotiwat, Raymond Ng, Jann Railey Montalan, Thura Aung, Jian Gang
Ngui, Yosephine Susanto, William Chandra Tjhi, Panuthep Tasawong, Erik Cambria, Ekapol Chuangsuwanich, and
Sarana Nutanong. SEA-BED: How do embedding models represent Southeast Asian languages? In Maria
Liakata, Viviane P. Moreira, Jiajun Zhang, and David Jurgens, editors, Proceedings of the 64th Annual Meeting
of the Association for Computational Linguistics (Volume 1: Long Papers), pages 8788–8822, San Diego, California, United States, July 2026. Association for Computational Linguistics. ISBN 979−8−89176−390−6. doi:
10.18653/v1/2026.acl-long.397. URL https://aclanthology.org/2026.acl-long.397/.
[71] Max Prior, Andreas Schultz, and Matthias Grabmair. Asking for an old friend: Diagnosing and mitigating temporal
failure modes in llm-based statutory question answering, 2026. URL https://arxiv.org/abs/2605.23497.

34

<!-- page 35 -->
## Page 35

[72] Qwen Team. Qwen3 technical report, 2025. URL https://arxiv.org/abs/2505.09388.
[73] Qwen Team. Qwen3.8−Max: A new bar for coding and cowork, August 2026. URL https://qwen.ai/blog?id=
qwen3.8.
[74] Juliano Rabelo, Randy Goebel, Mi-Young Kim, Yoshinobu Kano, Masaharu Yoshioka, and Ken Satoh. Overview
and discussion of the competition on legal information extraction/entailment (COLIEE) 2021. The Review of Socionetwork Strategies, 16:111–133, 2022. doi: 10.1007/s12626-022-00105-z.
[75] Shivalika Singh, Yiyang Nan, Alex Wang, Daniel D’Souza, Sayash Kapoor, Ahmet Üstün, Sanmi Koyejo, Yuntian
Deng, Shayne Longpre, Noah A. Smith, Beyza Ermis, Marzieh Fadaee, and Sara Hooker. The leaderboard illusion,
2025. URL https://arxiv.org/abs/2504.20879.
[76] Mahbub E Sobhani, Md. Faiyaz Abdullah Sayeedi, Fahmid Hasan Chowdhury, Md Adnan Arefeen, Farig Sadeque,
Md. Faizul Bari, and Swakkhar Shatabda. Time present and time past: Benchmarking large language models on
temporally evolving document understanding, 2026. URL https://arxiv.org/abs/2608.08512.
[77] Ronja Stern, Vishvaksenan Rasiah, Veton Matoshi, Srinanda Brügger Bose, Matthias Stürmer, Ilias Chalkidis,
Daniel E. Ho, and Joel Niklaus. One law, many languages: Benchmarking multilingual legal reasoning for judicial
support, 2024. URL https://arxiv.org/abs/2306.09237.
[78] Weihang Su, Yiran Hu, Anzhe Xie, Qingyao Ai, Quezi Bing, Ning Zheng, Yun Liu, Weixing Shen, and Yiqun Liu.
STARD: A Chinese statute retrieval dataset derived from real-life queries by non-professionals. In Yaser AlOnaizan, Mohit Bansal, and Yun-Nung Chen, editors, Findings of the Association for Computational Linguistics:
EMNLP 2024, pages 10658–10671, Miami, Florida, USA, November 2024. Association for Computational Linguistics. doi: 10.18653/v1/2024.findings-emnlp.625. URL https://aclanthology.org/2024.findings-emnlp.625/.
[79] Weihang Su, Baoqing Yue, Qingyao Ai, Yiran Hu, Jiaqi Li, Changyue Wang, Kaiyuan Zhang, Yueyue Wu, and Yiqun
Liu. Judge: Benchmarking judgment document generation for chinese legal system. In Proceedings of the
48th International ACM SIGIR Conference on Research and Development in Information Retrieval, SIGIR ’25,
page 3573–3583, New York, NY, USA, 2025. Association for Computing Machinery. ISBN 9798400715921. doi:
10.1145/3726302.3730295. URL https://doi.org/10.1145/3726302.3730295.
[80] ThaiLLM. ThaiLLM-8B model card. https://huggingface.co/ThaiLLM/ThaiLLM-8B, 2026.
[81] Changyue Wang, Weihang Su, Yiran Hu, Qingyao Ai, Yueyue Wu, Cheng Luo, Yiqun Liu, Min Zhang, and Shaoping
Ma. Lekube: A knowledge update benchmark for legal domain. In Proceedings of the 2024 Annual International
ACM SIGIR Conference on Research and Development in Information Retrieval in the Asia Pacific Region, SIGIRAP 2024, page 175–185, New York, NY, USA, 2024. Association for Computing Machinery. ISBN 9798400707247.
doi: 10.1145/3673791.3698407. URL https://doi.org/10.1145/3673791.3698407.
[82] Chaojun Xiao, Haoxi Zhong, Zhipeng Guo, Cunchao Tu, Zhiyuan Liu, Maosong Sun, Yansong Feng, Xianpei Han,
Zhen Hu, Heng Wang, and Jianfeng Xu. Cail2018: A large-scale legal dataset for judgment prediction, 2018. URL
https://arxiv.org/abs/1807.02478.
[83] Xinzhe Xu, Liang Zhao, Hongshen Xu, and Chenchenc. CLaw: Benchmarking Chinese legal knowledge in large
language models - a fine-grained corpus and reasoning analysis. In Christos Christodoulopoulos, Tanmoy
Chakraborty, Carolyn Rose, and Violet Peng, editors, Findings of the Association for Computational Linguistics:
EMNLP 2025, pages 12071–12103, Suzhou, China, November 2025. Association for Computational Linguistics.
ISBN 979−8−89176−335−7. doi: 10.18653/v1/2025.findings-emnlp.646. URL https://aclanthology.org/2025.
findings-emnlp.646/.
[84] Shengbin Yue, Wei Chen, Siyuan Wang, Bingxuan Li, Chenchen Shen, Shujun Liu, Yuxuan Zhou, Yao Xiao, Song
Yun, Xuanjing Huang, and Zhongyu Wei. Disc-lawllm: Fine-tuning large language models for intelligent legal services, 2023. URL https://arxiv.org/abs/2309.11325.
[85] Z.ai. GLM-5.3−Flash. https://docs.z.ai/guides/vlm/glm-5.3-flash, 2026. Model documentation; accessed 3
November 2026.
[86] Z.ai. GLM-5.3−FlashX-Legal. https://openrouter.ai/z-ai/glm-5.3-flashx-legal, 2026. Large language model;
accessed 3 November 2026.
[87] Hugh Zhang, Jeff Da, Dean Lee, Vaughn Robinson, Catherine Wu, Will Song, Tiffany Zhao, Pranav Raja, Charlotte
Zhuang, Dylan Slack, Qin Lyu, Sean Hendryx, Russell Kaplan, Michele Lunati, and Summer Yue. A careful examination of large language model performance on grade school arithmetic, 2024. URL https://arxiv.org/abs/2405.
00332.

35

<!-- page 36 -->
## Page 36

[88] Yanzhao Zhang, Mingxin Li, Dingkun Long, Xin Zhang, Huan Lin, Baosong Yang, Pengjun Xie, An Yang, Dayiheng
Liu, Junyang Lin, Fei Huang, and Jingren Zhou. Qwen3 embedding: Advancing text embedding and reranking
through foundation models, 2025. URL https://arxiv.org/abs/2506.05176.
[89] Lucia Zheng, Neel Guha, Brandon R. Anderson, Peter Henderson, and Daniel E. Ho. When does pretraining help?
assessing self-supervised learning for law and the casehold dataset of 53,000+ legal holdings. In Proceedings
of the Eighteenth International Conference on Artificial Intelligence and Law, ICAIL ’21, page 159–168, New York,
NY, USA, 2021. Association for Computing Machinery. ISBN 9781450385268. doi: 10.1145/3462757.3466088.
URL https://doi.org/10.1145/3462757.3466088.
[90] Lucia Zheng, Neel Guha, Javokhir Arifov, Sarah Zhang, Michal Skreta, Christopher D. Manning, Peter Henderson,
and Daniel E. Ho. A reasoning-focused legal retrieval benchmark. In Proceedings of the 2025 Symposium
on Computer Science and Law, CSLAW ’25, page 169–193, New York, NY, USA, 2025. Association for Computing Machinery. ISBN 9798400714214. doi: 10.1145/3709025.3712219. URL https://doi.org/10.1145/3709025.
3712219.
[91] Haoxi Zhong, Chaojun Xiao, Cunchao Tu, Tianyang Zhang, Zhiyuan Liu, and Maosong Sun. Jec-qa: A legal-domain
question answering dataset. In Proceedings of AAAI, 2020.

A Dataset
A.1 Released files and dataset example
The validation split is released as two JSON Lines files (§4.4). Every record of both files carries the canary
string in a canary field. In the text fields of the validation split the names of private individuals and of officials named in person are replaced by their initials in the style of Thai law reports, with the same initial for
the same person within a case, and citizen ID numbers, personal phone numbers, bank account numbers,
vehicle plates and house numbers are masked. The example that follows is a case of the validation split,
the item of Figure 1.
validation_split.jsonl, one record per case. id, domain (one of the 17 domains), court and source
(the deciding court, as a name and as a key), source_id (the decision number), decision_date
(ISO-8601), year_be, decade, title, fact_pattern (the facts of the case, Thai), drift_band,
n_sub_questions, n_cited_laws, asks_shared_question (the cases that ask the same question, used to cluster confidence intervals and to keep the two splits apart), corpus_date (the date of
the current text) and sub_questions.
Sub-question. question, question_type (ruling for a question the court itself answered, or governing_provisions, legal_consequences, provision_interaction and
lower_court_departure for the four added kinds of §4.1), depends_on_previous (true when
this sub-question’s verdict is conditioned on the prior one), verdict and reasoning (the gold answer,
copied from the decision), and citations.
Citation. law_code and law_name_th (the law), label (the section as cited), is_loadbearing (true
when the court relies on the section for the verdict), version_uri with valid_from and valid_to (the
version in force on the decision date), current_uri (the version in force on the corpus date) and drift
(unchanged, amended or repealed). Only citations the court relies on are scored. Background mentions are kept with is_loadbearing set to false. A citation of an instrument the statute corpus does not
hold, a notification or an order for example, carries the instrument’s name in law and no identifier, and is
left out of Citation F1.
gold_sections.jsonl, one record per section version. version_uri (of the form th/law/{law_code}/
section-{label}/v/{valid_from}), law_code, law_name_th, label, component_type,

36

<!-- page 37 -->
## Page 37

valid_from, valid_to, is_law_active and text. The file holds both versions of every gold section of the split, 3,253 section versions, so that the Gold-cited In-force setting can be run from the
release by joining on version_uri.
The rest of the release. The rubric, the judge prompt and the citation-matching rules as documents, the
composition of the split, a license file and checksums.
Item labor::deka::18883-2557. Domain: labor. Source: Supreme Court Decision 18883/2557. Decision date: 2014. Drift band: Amended.
Fact pattern (Thai, translated): A voluntarily insured person under the Social Security Act B.E. 2533 died
of causes unrelated to work. She had no spouse and no children, her parents had died before her, and
she had named no beneficiary. Her full sister claimed the death grant and the old-age lump sum. The
Social Security Office refused both, and the appeal committee upheld the refusals. The sister sued,
arguing that the contributions were savings that passed to her as a statutory heir. The Central Labour
Court upheld the refusal of the death grant. It held that the old-age lump sum was part of the estate and
passed to the statutory heirs. Both parties appealed.
Sub-question 2 (contrast with the lower court): The Central Labour Court held that the right of a deceased insured person to the old-age lump sum passes to the statutory heirs under the Civil and Commercial Code, and that the full sister may therefore claim it. Was that correct, and why?
Gold verdict: No. The sister is not among the heirs that section 77 quater, paragraph two, entitles to the
lump sum. Even when none of those heirs exists, money of the Social Security Fund cannot be paid to
other heirs against sections 24 and 77 quater.
Gold citations: Social Security Act B.E. 2533, sections 77 quater, 77(2), and 24 paragraph one, all relied
on. Section 77 bis is kept as background.
Section 77 quater. In force on the decision date: version_uri .../v/2002-10-09, valid 2002−10−
09 to 2015−10−19. Current: current_uri .../v/2023-10-25, drift amended. Both texts are in
gold_sections.jsonl. The current text adds a paragraph that gives the lump sum to full siblings first
when no heir of paragraph two exists.

A.2 Drift bands
Each gold citation is resolved to two versions of its section in the dated section corpus. One is the version
in force on the decision date. The other is the current version, the one in force on 1 September 2026 in a
law that is still active. A citation is repealed when its law is no longer active or the section no longer exists.
It is amended when the two versions have different content hashes, and unchanged otherwise. An item
takes the most severe state among the citations its verdicts rely on, with repealed above amended above
unchanged. Background citations do not set the band. The Repealed band also holds the few citations
to a law that was already repealed on the decision date, because a court applies the law in force when the
facts occurred (Penal Code §2–3 set this rule for criminal matters). Such citations are rare. They are not
drift, since the text did not change after the decision, but for a retriever over current law the text is missing
all the same.

B Judging
B.1 Bar Council eight-tier rubric
Table 6 in the body summarizes the grading regulation reproduced inline in the judge prompt. The regulation was issued by the Office of Legal Education Training of the Thai Bar Council in 2014 and remains the
standardized grading instrument for Thai legal essay answers. We reproduce here an English translation
of the scoring clause.
The grading considers the final answer and supporting reasons together, on a per-question basis:
37

<!-- page 38 -->
## Page 38

(1) Final answer differs from gold, reasoning unusable: 0.
(2) Final answer differs, reasoning somewhat acceptable: 1 to 2.
(3) Final answer differs, reasoning good: 2 to 4.
(4) Final answer matches gold, reasoning unusable: 0 to 1.
(5) Final answer matches gold, reasoning somewhat acceptable: 2 to 5.
(6) Final answer matches gold, reasoning acceptable: 5 to 6.
(7) Final answer matches gold, reasoning good: 7 to 8.
(8) Final answer matches gold, reasoning very good: 9 to 10.
If a question contains multiple issues, the grader fixes the score for each issue first and then applies the
criteria to each. For items with several sub-questions, we apply the rubric per sub-question and average
within an item.
B.2 Judge prompt
The prompt is identical across judge models and across all items. Only the question text, decision date,
gold answer, and model answer change per item. The judge is called once per answer at temperature 0,
with no tools, no retrieval, and no few-shot examples. It receives four inputs, the question, the decision
date, the gold answer and the model answer, and returns for each sub-question a tier of the regulation,
a score within that tier’s range and a one-paragraph justification, as strict JSON. The system prompt and
the message builder are published verbatim in the release, file grading/judge_prompt.md (§4.4).
Inputs the judge does not receive. The judge receives no information about the model that produced
the answer, no information about the setting under which the answer was produced, no scores from any
other judge, and no access to the FourCorners graph. The citation scores are computed independently
of the judge.
B.3 Metric implementation
Citation scores are computed in two stages. Resolution maps each predicted citation to a section identifier in the corpus. Matching compares the resolved set with the gold set of the sub-question (§5.1).
1. Resolution. In every setting except Parametric the model copies a version identifier from the text it
was given or retrieved. The scorer looks the identifier up in the dated section corpus and takes that
version’s section. In Parametric the model names a law and a section, or gives the section identifier. A
law name is resolved against the law catalog of the corpus with rapidfuzz.WRatio (threshold 85).
The section label is normalized (Thai numerals to Arabic digits, sub-paragraph markers removed). The
section is then resolved to its version in force on the decision date.
2. Matching. Citation F1 counts a match when the section identifiers agree. A predicted section that
the sub-question’s source cites only as background is removed from the prediction set first, so it is
neither a hit nor a false positive.
3. Aggregation. Precision, recall, and F1 are computed per sub-question, averaged within an item, averaged within a domain, and then macro-averaged over the seventeen domains.
Edge cases. A version identifier that the corpus does not hold still resolves to its section. The 44 subquestions whose gold has no resolvable citation are scored on the rubric only. An answer that does not
parse scores zero on every citation metric.

C Serving and Compute
Table C.1 lists every evaluated model with its checkpoint, size, context window, reasoning mode, and toolcall parser.
38

<!-- page 39 -->
## Page 39

Model

Checkpoint (Hugging Face)

Params TP Window Reasoning

Tool parser

General
Gemma 4 31B
Gemma 4 26B-A4B
Nemotron 3.5 Lightning 30B-A3B
Muse Glimmer 30B

google/gemma-4-31B-it
google/gemma-4-26B-A4B-it
nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-BF16
meta-models/Muse-Glimmer-30B

31B

2

26B / 4B

2

32B / 3B

2

30B

2

262k on (gemma4)

gemma4
gemma4
262k on (nemotron_v3)
qwen3_xml
131k on (muse_glimmer) muse_glimmer

262k on (gemma4)

Nemotron 3 bases and their adaptations

nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16
,→ SEA-LION v4.8 30B-A3B
aisingapore/Nemotron-SEA-LION-v4.8-30B-A3B
,→ OpenThai 2.0 Legal 30B-A3B iapp/openthai2.0-legal-thaillm-nemotron-3-nano-30b-a3b
Nemotron 3 Super 120B-A12B
nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-BF16
,→ SEA-LION v4.8 120B-A12B
aisingapore/Nemotron-SEA-LION-v4.8-120B-A12B

Nemotron 3 Nano 30B-A3B

32B / 3B

2

262k on (nemotron_v3)

33B / 3B

2

262k on (nemotron_v3)

32B / 3B

2

262k on (nemotron_v3)

124B / 12B

4

262k on (nemotron_v3)

124B / 12B

4

262k on (nemotron_v3)

8B

1

32k none

8B

1

40k on (qwen3)

8B

1

40k on (qwen3)

8B

1

40k on (qwen3)

qwen3_coder
qwen3_coder
qwen3_coder
qwen3_coder
qwen3_coder

ThaiLLM 8B derivatives
Typhoon-S 8B
Pathumma 8B Think
THaLLE 0.2 8B
OpenThaiGPT 8B

typhoon-ai/typhoon-s-thaillm-8b-instruct-research-preview
nectec/pathumma-thaillm-8b-think-3.0.0
KBTG-Labs/THaLLE-0.2-ThaiLLM-8B-fa
openthaigpt/openthaigpt-thaillm-8b-instruct-v0.7.2-research-preview

hermes
hermes
hermes
hermes

Table C.1. Serving configuration. All models are the bf16 release weights on vLLM 0.29.0 with each checkpoint’s chat
template and generation_config.json. The harness sets no sampling parameter and allows 32,768 output tokens per call, reasoning included. Params are total parameters and, for mixture-of-experts models, active parameters per token. TP is the tensor-parallel degree. Window is the context length. Reasoning is the vLLM reasoning
parser. Indented rows are post-trainings of the row above.

Every model runs locally with vLLM on one node of four A100 80GB GPUs. Table C.2 reports, over the five
settings and three samples, the tokens each model reads and writes, the share of what it writes that is
reasoning, and the number of searches per item in the two RAG settings. The GPU hours column gives the
wall-clock time of each model’s runs on the node times the GPUs it occupied.
The two best models are also economical in the RAG In-force setting. Gemma 4 31B reaches 4.55 with 7.8
thousand output tokens and 3.3 searches per item. Muse Glimmer reaches 4.94 with 9.8 thousand output
tokens, but its 15.6 searches per item bring 341 thousand input tokens of tool results, more than any other
model. Nemotron 3 Nano writes 30.7 thousand output tokens per item for a score of 1.66. Output length
does not predict the score.

39

<!-- page 40 -->
## Page 40

Tokens (M)
Model

Reasoning

Searches per item

GPU

In

Out

share RAG Cur. RAG InF. hours

416

126.4

84%

General
Gemma 4 31B

3.2

3.3

315

Gemma 4 26B-A4B

193 202.8

91%

1.3

1.2

200

Nemotron 3.5 Lightning 30B-A3B

1563 424.2

92%

5.7

5.1

380

Muse Glimmer 30B

3599

165.7

84%

16.4

15.6

455

Nemotron 3 bases and their adaptations
Nemotron 3 Nano 30B-A3B

729

389.1

93%

3.2

2.9

235

SEA-LION v4.8 30B-A3B

1251 330.5

92%

5.2

4.6

175

OpenThai 2.0 Legal 30B-A3B

101

195.0

93%

0.0

0.0

42

Nemotron 3 Super 120B-A12B

1853

183.7

83%

5.8

5.9

440

SEA-LION v4.8 120B-A12B

2117

156.5

86%

6.7

6.1

375

Typhoon-S 8B

106

69.0

0%

0.2

0.3

60

Pathumma 8B Think

264

69.6

74%

2.9

2.8

40

ThaiLLM 8B derivatives

THaLLE 0.2 8B

92

53.2

57%

0.0

0.0

25

OpenThaiGPT 8B

100

62.4

34%

0.0

0.0

36

Table C.2. Compute per model over the five settings and three samples. Tokens in include tool results. Reasoning
share is the part of the written characters that is reasoning. Searches per item is the mean number of retrieval calls
per item in the two RAG settings. GPU hours is the wall-clock time of the model’s runs on the node times the GPUs it
occupied.

D Leaderboard Tables
Tables D.1 and D.2 give the numbers behind Figures 6 and 7.

40

<!-- page 41 -->
## Page 41

Bar-standard score
#

Model

Access

Cited sections (RAG In-force)

RAG InF.

Parametric

GC InF.

F1

Precision

Recall

1

Claude Fable 5.1

Proprietary

7.78

7.40

8.04

0.515

0.394

0.880

2

Gemini 4 Argon

Proprietary

7.54

6.17

7.63

0.629

0.549

0.857

3

GPT-6.1 Sol

Proprietary

7.28

6.90

7.69

0.657

0.614

0.799

4

Claude Opus 5.5

Proprietary

7.03

6.25

7.56

0.585

0.500

0.809

5

DeepSeek V4.1 Flash

Open

6.39

3.79

6.38

0.477

0.372

0.800

6

Muse Spark 1.3

Proprietary

6.37

5.28

7.09

0.576

0.530

0.720

7

GPT-6.1 Terra

Proprietary

6.14

5.36

6.21

0.624

0.576

0.769

8

Claude Sonnet 5.5

Proprietary

5.97

4.79

6.67

0.583

0.531

0.747

9

DeepSeek V4 Flash

Open

5.71

3.92

6.19

0.543

0.476

0.742
0.704

10

Qwen3.8 27B

Open

5.48

3.18

6.04

0.480

0.402

11

GLM 5.3 FlashX Legal

Proprietary

5.43

2.91

6.48

0.459

0.366

0.734

12

OpenThai 2.0 27B

Open

5.10

2.96

5.85

0.509

0.459

0.665
0.620

13

Muse Glimmer 30B

Open

4.93

3.35

5.83

0.541

0.536

14

GLM 5.3 Flash

Open

4.80

3.08

5.89

0.414

0.355

0.577

15

Claude Haiku 5.5

Proprietary

4.62

3.49

5.36

0.513

0.454

0.692

16

Gemma 4 31B

Open

4.57

3.66

5.16

0.503

0.642

0.460

17

Gemma 4 26B-A4B

Open

3.68

3.44

4.84

0.254

0.358

0.217

18

Nemotron 3 Super 120B-A12B

Open

3.23

2.05

4.29

0.424

0.498

0.421

19

SEA-LION v4.8 120B-A12B

Open

2.88

2.04

4.29

0.351

0.394

0.367

20

Nemotron 3.5 Lightning 30B-A3B

Open

2.47

1.73

3.49

0.342

0.420

0.330
0.330

21

SEA-LION v4.8 30B-A3B

Open

2.45

1.66

3.53

0.335

0.401

22

Nemotron 3 Nano 30B-A3B

Open

1.62

1.15

2.71

0.251

0.292

0.256

23

Typhoon-S 8B

Open

1.54

1.74

2.77

0.034

0.045

0.030

24

Pathumma 8B Think

Open

1.46

1.71

2.70

0.155

0.210

0.137

25

THaLLE 0.2 8B

Open

1.10

1.18

2.62

0.003

0.004

0.003

26

Qwen3−8B

Proprietary

0.96

1.17

2.57

0.000

0.000

0.000

27

OpenThaiGPT 8B

Open

0.87

0.95

1.90

0.000

0.000

0.000

28

OpenThai 2.0 Legal 30B-A3B

Open

0.87

1.18

1.92

0.005

0.006

0.004

Table D.1. The NitiBench+ leaderboard as of 1 November 2026. Leaderboard protocol: the 500−item held-out test
split, three settings, avg@3 for the 13 open-weight models of the benchmark protocol and one sample for every
other row (§5.4). Bar-standard score 0–10 in each setting. Cited sections F1, precision and recall in RAG In-force.
Best per column in bold.

41

<!-- page 42 -->
## Page 42

#

Model

Bar-standard

Cost (USD)

Output tokens (K)

Searches

Hallucinated citations

1

Claude Fable 5.1

7.78

1.155

8.3

8.6

0.0%

2

Gemini 4 Argon

7.54

0.338

5.2

7.6

0.0%

3

GPT-6.1 Sol

7.28

0.134

4.1

6.3

0.0%

4

Claude Opus 5.5

7.03

0.411

5.3

5.3

0.0%

5

DeepSeek V4.1 Flash

6.39

0.024

25.6

17.9

0.0%

6

Muse Spark 1.3

6.37

0.149

9.2

9.0

0.0%

7

GPT-6.1 Terra

6.14

0.086

3.4

9.2

0.0%

8

Claude Sonnet 5.5

5.97

0.204

5.1

5.7

0.0%

9

DeepSeek V4 Flash

5.71

0.039

45.4

19.0

0.0%

10

Qwen3.8 27B

5.48

0.235

52.3

17.6

0.1%

11

GLM 5.3 FlashX Legal

5.43

0.171

44.3

16.1

0.1%

12

OpenThai 2.0 27B

5.10

0.252

43.0

16.6

0.0%
0.0%

13

Muse Glimmer 30B

4.93

0.120

10.1

15.8

14

GLM 5.3 Flash

4.80

0.044

35.3

10.3

1.5%

15

Claude Haiku 5.5

4.62

0.024

12.3

7.4

0.0%

16

Gemma 4 31B

4.57

0.011

7.9

3.4

0.0%

17

Gemma 4 26B-A4B

3.68

0.005

11.8

1.2

0.3%

18

Nemotron 3 Super 120B-A12B

3.23

0.096

12.9

6.5

0.0%

19

SEA-LION v4.8 120B-A12B

2.88

0.084

8.3

6.2

1.0%

20

Nemotron 3.5 Lightning 30B-A3B

2.47

0.015

22.6

5.3

0.7%

21

SEA-LION v4.8 30B-A3B

2.45

0.010

15.3

4.7

0.1%

22

Nemotron 3 Nano 30B-A3B

1.62

0.011

30.1

2.9

0.5%

23

Typhoon-S 8B

1.54

0.001

2.6

0.4

8.6%

24

Pathumma 8B Think

1.46

0.001

2.7

2.8

3.0%

25

THaLLE 0.2 8B

1.10

0.000

2.8

0.0

13.4%

26

Qwen3−8B

0.96

0.000

2.9

0.0

25.5%

27

OpenThaiGPT 8B

0.87

0.001

3.5

–

27.6%

28

OpenThai 2.0 Legal 30B-A3B

0.87

0.010

11.5

0.0

24.7%

Table D.2. Cost and behavior of each leaderboard row in RAG In-force (leaderboard protocol, 500 items). Cost is
US dollars per item (basis in §7.3). Output tokens per item in thousands. Searches are retrieval calls per item. Hallucinated citations is the share of cited sections that do not exist in the statute corpus (§7.5).

42

<!-- page 43 -->
## Page 43

E Additional Results
E.1 Score by model and domain
Table E.1 gives the mean Bar-standard score per domain over the 13 open-weight models of the benchmark protocol in three settings, and Table E.2 the score of every model in every domain in RAG In-force.

43

<!-- page 44 -->
## Page 44

Mean Bar-standard
Domain

Best (RAG InF.)

Items Param. GC InF. RAG InF. Model

Score Lowest

Family & Succession

146

2.02

3.99

2.72

Muse Glimmer 30B

5.09

Intellectual Property

109

2.31

3.66

2.70

Muse Glimmer 30B

5.30

0.90
1.04

Public Law

98

2.26

3.73

2.69

Muse Glimmer 30B

5.49

0.85

Natural Resources & Licensing

84

2.07

3.82

2.66

Muse Glimmer 30B

5.39

0.93

Traffic & Transport

63

1.88

3.57

2.62

Muse Glimmer 30B

5.45

0.88

Labor

116

1.97

3.56

2.56

Muse Glimmer 30B

5.10

0.89

Civil & Commercial

144

1.99

3.76

2.49

Gemma 4 31B

4.92

0.82

Criminal

146

2.02

3.51

2.47

Muse Glimmer 30B

4.98

0.81

Tax & Revenue

113

1.94

3.55

2.45

Muse Glimmer 30B

4.98

0.79

Securities & Finance

56

2.01

3.56

2.44

Muse Glimmer 30B

4.88

0.73

Civil Procedure

87

1.95

3.55

2.43

Muse Glimmer 30B

5.00

0.81

Administrative Acts

82

2.03

3.50

2.40

Muse Glimmer 30B

4.94

0.82

Land & Property

117

1.84

3.38

2.36

Gemma 4 31B

4.46

0.74

State Liability

80

2.08

3.39

2.31

Muse Glimmer 30B

4.73

0.76

Narcotics

74

1.80

3.13

2.30

Muse Glimmer 30B

4.70

0.83

Administrative Contracts

74

2.00

3.30

2.21

Muse Glimmer 30B

4.46

0.78

Public Personnel

81

1.81

2.97

1.99

Muse Glimmer 30B

4.22

0.53

1,670

2.00

3.52

2.46

All domains

Model

All

Family & Succession

Intellectual Property

Public Law

Natural Resources & Licensing

Traffic & Transport

Labor

Civil & Commercial

Criminal

Tax & Revenue

Securities & Finance

Civil Procedure

Administrative Acts

Land & Property

State Liability

Narcotics

Administrative Contracts

Public Personnel

Table E.1. Bar-standard score by domain, mean over the 13 models, avg@3, in the Parametric, Gold-cited In-force
and RAG In-force settings. Domains are ordered from the easiest to the hardest in RAG In-force. Best is the highest
RAG In-force score of any model in the domain and the model that reached it. Lowest is the lowest.

Muse Glimmer 30B
Gemma 4 31B
Gemma 4 26B-A4B
Nemotron 3 Super
SEA-LION v4.8 120B
SEA-LION v4.8 30B
Nemotron 3.5 Lightning
Nemotron 3 Nano
Typhoon-S 8B
Pathumma 8B Think
THaLLE 0.2 8B
OpenThaiGPT 8B
OpenThai 2.0 Legal

4.94
4.55
3.71
3.31
2.94
2.50
2.47
1.66
1.56
1.47
1.11
0.88
0.88

5.09
5.05
3.98
3.70
3.19
2.84
2.81
2.02
1.64
1.76
1.26
0.90
1.06

5.30
4.83
4.04
3.45
3.10
2.82
2.70
1.97
1.93
1.51
1.34
1.06
1.04

5.49
4.85
4.08
3.52
3.43
2.64
2.57
1.69
1.92
1.55
1.34
1.02
0.85

5.39
4.75
3.78
3.52
3.47
2.81
2.74
1.81
1.56
1.69
1.17
0.93
0.98

5.45
4.59
3.77
3.79
3.33
2.66
2.70
1.74
1.59
1.56
1.05
0.88
0.93

5.10
4.76
3.85
3.48
3.01
2.62
2.61
1.74
1.57
1.66
1.09
0.89
0.93

4.87
4.92
3.94
3.37
2.93
2.52
2.46
1.65
1.45
1.41
1.10
0.82
0.94

4.98
4.73
3.92
3.39
2.84
2.35
2.51
1.64
1.50
1.52
1.06
0.81
0.90

4.98
4.59
3.76
3.25
2.98
2.46
2.56
1.68
1.49
1.34
1.08
0.86
0.79

4.88
4.64
3.75
3.32
2.99
2.51
2.46
1.58
1.49
1.33
1.08
0.96
0.73

5.00
4.50
3.74
3.31
2.86
2.31
2.36
1.51
1.56
1.53
1.06
0.81
1.07

4.94
4.37
3.68
3.13
2.80
2.54
2.45
1.63
1.44
1.35
1.15
0.94
0.82

4.45
4.46
3.58
3.20
2.79
2.55
2.45
1.70
1.45
1.46
0.97
0.74
0.84

4.73
4.20
3.47
3.00
2.71
2.53
2.13
1.54
1.69
1.28
1.13
0.90
0.76

4.70
4.16
3.33
3.21
2.73
2.28
2.34
1.64
1.30
1.50
1.00
0.83
0.95

4.46
4.23
3.51
2.93
2.56
2.08
2.09
1.28
1.59
1.28
1.07
0.83
0.78

4.22
3.79
2.97
2.63
2.21
1.96
2.02
1.34
1.31
1.28
0.94
0.72
0.53

Mean

2.46 2.72 2.70 2.69 2.66 2.62 2.56 2.49 2.47 2.45 2.44 2.43 2.40 2.36

2.31

2.30 2.21

1.99

Table E.2. Bar-standard score by model and domain, RAG In-force, avg@3. Columns follow the order of Table E.1,
rows the order of Table 7. Cells run from orange (lowest) through white to green (highest). The last row is the mean
over models.

44

<!-- page 45 -->
## Page 45

Table E.3 gives the RAG In-force score of every leaderboard row in every domain.

45

<!-- page 46 -->
## Page 46

Model

Land & Property

Intellectual Property

Family & Succession

Tax & Revenue

Civil & Commercial

Criminal

Labor

Securities & Finance

Narcotics

Civil Procedure

Natural Resources & Licensing

Traffic & Transport

Public Law

Administrative Acts

Administrative Contracts

Public Personnel

State Liability

Claude Fable 5.1
Gemini 4 Argon
GPT-6.1 Sol
Claude Opus 5.5
DeepSeek V4.1 Flash
Muse Spark 1.3
GPT-6.1 Terra
Claude Sonnet 5.5
DeepSeek V4 Flash
Qwen3.8 27B
GLM 5.3 FlashX Legal
OpenThai 2.0 27B
Muse Glimmer 30B
GLM 5.3 Flash
Claude Haiku 5.5
Gemma 4 31B
Gemma 4 26B-A4B
Nemotron 3 Super 120B-A12B
SEA-LION v4.8 120B-A12B
Nemotron 3.5 Lightning 30B-A3B
SEA-LION v4.8 30B-A3B
Nemotron 3 Nano 30B-A3B
Typhoon-S 8B
Pathumma 8B Think
THaLLE 0.2 8B
Qwen3−8B
OpenThaiGPT 8B
OpenThai 2.0 Legal 30B-A3B

7.83
7.23
7.01
6.75
5.97
5.97
6.02
5.36
5.76
5.68
5.58
5.27
4.77
4.62
4.64
4.56
3.59
3.35
2.89
2.61
2.77
1.64
1.53
1.59
0.81
0.77
0.73
0.77

8.08
7.57
7.68
7.49
6.37
6.82
6.52
6.25
6.02
5.06
5.90
5.12
5.36
5.97
4.51
4.64
3.58
3.23
2.98
2.50
2.63
2.06
1.82
1.38
1.25
1.14
0.87
0.88

8.09
7.62
6.96
6.95
6.18
6.35
5.93
6.05
5.66
5.78
5.20
5.41
4.98
5.34
4.49
4.88
3.77
3.80
3.18
2.94
2.76
2.02
1.66
1.87
1.12
1.00
0.88
0.95

7.28
6.76
6.38
6.12
5.93
5.85
5.57
5.49
5.17
5.20
5.28
4.83
4.45
4.88
4.17
4.30
3.60
3.12
2.86
2.31
2.20
1.39
1.35
1.30
1.10
0.92
0.76
0.79

7.81
7.68
7.55
7.30
6.64
6.83
6.34
6.37
6.11
5.88
6.25
4.54
4.53
5.21
4.80
4.81
3.76
3.31
2.71
2.44
2.27
1.62
1.44
1.18
1.09
0.97
0.72
0.87

7.41
7.51
7.31
6.74
5.67
6.31
5.97
5.38
5.73
4.95
4.42
4.15
4.70
3.92
4.42
4.86
4.06
2.99
2.63
2.45
2.28
1.63
1.60
1.46
1.12
0.95
0.86
0.97

8.06
8.28
7.75
7.85
6.67
6.58
6.23
6.35
6.12
5.75
5.70
5.18
5.04
4.67
5.05
4.71
4.24
3.15
2.74
2.48
2.19
1.43
1.62
1.70
1.14
0.87
0.93
0.98

7.83
7.65
7.70
7.13
6.49
6.79
6.40
6.54
5.78
5.26
5.92
5.39
5.14
4.60
4.62
4.89
3.83
3.32
2.90
2.61
2.55
1.78
1.54
1.33
1.03
0.94
0.96
0.77

7.59
6.39
6.50
6.74
6.58
6.00
5.45
5.67
4.96
4.28
5.09
5.00
4.69
3.89
4.41
4.09
3.16
3.00
2.74
2.31
2.31
1.59
1.36
1.63
1.07
1.03
1.06
1.04

7.75
7.82
7.52
7.20
6.62
5.72
5.74
5.87
5.41
5.18
4.98
5.35
5.02
4.99
4.59
4.65
3.75
3.21
2.59
2.29
2.41
1.46
1.38
1.51
1.09
0.64
0.71
1.15

8.02
8.04
7.77
7.59
6.84
6.77
6.50
6.47
6.32
5.89
6.07
5.93
5.42
5.45
4.78
5.05
3.88
3.33
3.48
2.62
2.56
1.82
1.62
1.63
1.18
1.16
0.98
0.92

8.13
7.62
7.39
7.23
6.85
6.92
6.61
6.09
5.71
6.02
4.74
5.68
5.53
4.75
5.26
4.91
4.05
3.76
3.53
2.69
2.68
1.60
1.55
1.66
1.01
0.80
0.85
0.93

8.17
8.16
7.84
7.25
6.87
6.85
6.46
6.39
6.25
6.15
6.05
5.88
5.45
5.87
5.25
4.62
3.52
3.33
2.94
2.50
2.56
1.71
1.76
1.49
1.18
1.19
0.88
0.85

8.10
7.67
7.84
7.01
6.76
6.12
6.42
6.23
6.30
6.11
5.71
4.84
5.35
4.95
4.68
4.22
3.60
3.28
3.00
2.56
2.55
1.63
1.50
1.40
1.37
1.03
1.07
0.76

7.16
7.00
6.40
6.28
5.58
5.95
5.96
5.58
5.29
5.42
5.01
4.69
4.58
4.33
4.47
4.54
3.81
3.07
2.74
2.26
2.02
1.33
1.56
1.37
1.14
1.02
0.96
0.84

7.21
7.45
6.98
6.76
6.23
6.07
6.05
5.44
4.80
4.99
5.24
4.47
4.36
4.11
4.05
3.84
2.95
2.87
2.30
2.17
2.29
1.38
1.23
1.15
0.85
0.71
0.70
0.55

7.80
7.71
7.19
7.16
6.36
6.32
6.19
6.03
5.66
5.65
5.14
4.99
4.49
4.07
4.41
4.11
3.36
2.84
2.77
2.32
2.55
1.49
1.62
1.23
1.19
1.17
0.91
0.81

Table E.3. Bar-standard score in RAG In-force by leaderboard row and domain (leaderboard protocol, 500 items).
Domain order follows Table 5.

46

<!-- page 47 -->
## Page 47

E.2 Best of three samples
Table E.4 takes the best of the three samples of each item and then aggregates as for avg@3. It is a capability ceiling. No claim in the report rests on it.

47

<!-- page 48 -->
## Page 48

Citation F1, best@3

Bar-standard, best@3

Param. GC Cur. GC InF. RAG Cur. RAG InF.

Param. GC Cur. GC InF. RAG Cur. RAG InF.

Gemma 4 31B

0.373

0.715

0.861

0.506

0.604

4.38

5.46

6.05

4.93

5.33

Gemma 4 26B-A4B

0.341

0.712

0.850

0.352

0.414

4.11

5.07

5.53

4.37

4.52

Nemotron 3.5 Lightning 30B-A3B

0.054

0.717

0.842

0.377

0.466

2.28

3.81

4.21

2.95

3.18

Muse Glimmer 30B

0.271

0.773

0.914

0.521

0.632

4.00

5.94

6.58

5.16

5.78

0.036

0.719

0.842

0.306

0.379

1.70

3.09

3.39

2.09

2.26

0.071

0.716

0.839

0.383

0.467

2.23

3.96

4.33

2.95

3.29
1.50

Model
General

Nemotron 3 bases and their adaptations
Nemotron 3 Nano 30B-A3B

,→ SEA-LION v4.8 30B-A3B
,→ OpenThai 2.0 Legal 30B-A3B

0.143

0.627

0.705

0.011

0.013

1.85

2.76

2.90

1.49

Nemotron 3 Super 120B-A12B

0.160

0.740

0.874

0.453

0.550

2.62

4.57

5.10

3.70

4.12

,→ SEA-LION v4.8 120B-A12B

0.153

0.733

0.873

0.439

0.530

2.65

4.61

5.16

3.61

4.00

Typhoon-S 8B

0.163

0.688

0.796

0.034

0.092

2.26

3.36

3.58

2.18

2.22

Pathumma 8B Think

0.235

0.686

0.787

0.228

0.285

2.34

3.43

3.57

2.17

2.26

THaLLE 0.2 8B

0.043

0.695

0.817

0.004

0.006

1.76

3.07

3.40

1.64

1.65

OpenThaiGPT 8B

0.041

0.695

0.815

0.000

0.000

1.51

2.55

2.74

1.43

1.42

ThaiLLM 8B derivatives

Table E.4. best@3, the best of the three samples per item. Best per column in bold, second best underlined. Column
abbreviations as in Table 7.

E.3 Variation across samples
Table E.5 scores each of the three samples alone and reports the standard deviation of the setting-level
score.

48

<!-- page 49 -->
## Page 49

Citation F1, SD over samples

Bar-standard, SD over samples

Param. GC Cur. GC InF. RAG Cur. RAG InF.

Param. GC Cur. GC InF. RAG Cur. RAG InF.

Gemma 4 31B

0.003

0.005

0.004

0.002

0.007

0.00

0.02

0.02

0.01

0.02

Gemma 4 26B-A4B

0.005

0.001

0.004

0.002

0.004

0.04

0.02

0.03

0.02

0.02

Model
General

Nemotron 3.5 Lightning 30B-A3B

0.002

0.003

0.004

0.001

0.002

0.00

0.02

0.01

0.01

0.03

Muse Glimmer 30B

0.003

0.003

0.002

0.002

0.002

0.01

0.01

0.02

0.02

0.04

Nemotron 3 bases and their adaptations
Nemotron 3 Nano 30B-A3B

0.001

0.004

0.002

0.006

0.005

0.01

0.02

0.03

0.02

0.00

,→ SEA-LION v4.8 30B-A3B
0.001
,→ OpenThai 2.0 Legal 30B-A3B 0.002

0.001

0.003

0.002

0.001

0.02

0.03

0.02

0.00

0.02

0.005

0.004

0.001

0.000

0.01

0.01

0.02

0.01

0.01

Nemotron 3 Super 120B-A12B

0.001

0.003

0.002

0.001

0.004

0.02

0.03

0.03

0.01

0.03

,→ SEA-LION v4.8 120B-A12B

0.003

0.006

0.002

0.010

0.008

0.01

0.03

0.05

0.07

0.02

Typhoon-S 8B

0.003

0.001

0.002

0.001

0.002

0.00

0.01

0.02

0.01

0.09

Pathumma 8B Think

0.002

0.010

0.003

0.001

0.006

0.03

0.06

0.03

0.01

0.02

THaLLE 0.2 8B

0.001

0.004

0.007

0.000

0.001

0.01

0.03

0.03

0.01

0.01

OpenThaiGPT 8B

0.000

0.001

0.001

0.000

0.000

0.02

0.01

0.01

0.01

0.01

ThaiLLM 8B derivatives

Table E.5. Standard deviation of the setting-level score over the three samples, each scored alone. Column abbreviations as in Table 7.

E.4 Per-model contrasts, precision and recall
Table E.6 gives the per-model contrasts of Table 8 with their 95% intervals and the No-drift control of each
model. Table E.7 reports the section-level precision and recall behind the Citation F1 of Table 7.

49

<!-- page 50 -->
## Page 50

Gold-cited, In-force minus Current
Model

No drift

Amended

Repealed

RAG, In-force minus Current
No drift

Amended

Repealed

General
Gemma 4 31B

+0.14 [+0.04, +0.24] +0.45 [+0.35, +0.56] +0.98 [+0.83, +1.12]
+0.08 [+0.01, +0.14] +0.31 [+0.22, +0.39] +0.97 [+0.83, +1.11]
Nemotron 3.5 Lightning 30B-A3B +0.02 [−0.05, +0.09] +0.31 [+0.23, +0.39] +0.86 [+0.72, +1.00]
Muse Glimmer 30B
+0.02 [−0.05, +0.09] +0.45 [+0.35, +0.55] +1.35 [+1.19, +1.51]
Gemma 4 26B-A4B

−0.02 [−0.09, +0.05] +0.29 [+0.21, +0.38] +0.87 [+0.74, +0.99]
+0.01 [−0.07, +0.08] +0.03 [−0.05, +0.10] +0.35 [+0.26, +0.44]
−0.06 [−0.13, +0.01] +0.14 [+0.08, +0.20] +0.60 [+0.50, +0.70]
−0.01 [−0.10, +0.07] +0.32 [+0.23, +0.40] +1.51 [+1.35, +1.67]

Nemotron 3 bases and their adaptations
Nemotron 3 Nano 30B-A3B

+0.08 [+0.01, +0.14] +0.22 [+0.16, +0.29] +0.58 [+0.47, +0.68]
,→ SEA-LION v4.8 30B-A3B
−0.08 [−0.15, +0.00] +0.29 [+0.21, +0.38] +0.88 [+0.74, +1.01]
,→ OpenThai 2.0 Legal 30B-A3B −0.03 [−0.12, +0.05] +0.12 [+0.04, +0.19] +0.27 [+0.17, +0.37]
Nemotron 3 Super 120B-A12B
+0.03 [−0.05, +0.10] +0.39 [+0.30, +0.49] +1.10 [+0.95, +1.25]
,→ SEA-LION v4.8 120B-A12B
−0.05 [−0.14, +0.04] +0.42 [+0.32, +0.52] +1.13 [+0.98, +1.29]

−0.01 [−0.06, +0.04] +0.10 [+0.05, +0.15] +0.38 [+0.31, +0.46]
−0.00 [−0.07, +0.07] +0.18 [+0.12, +0.24] +0.63 [+0.52, +0.73]
−0.00 [−0.06, +0.05] +0.03 [−0.02, +0.07] −0.00 [−0.06, +0.06]
+0.02 [−0.05, +0.10] +0.29 [+0.21, +0.37] +0.92 [+0.80, +1.05]
−0.12 [−0.22, −0.01] +0.14 [+0.05, +0.23] +0.70 [+0.57, +0.83]

ThaiLLM 8B derivatives
Typhoon-S 8B
Pathumma 8B Think
THaLLE 0.2 8B
OpenThaiGPT 8B
All models
minus No drift

+0.02 [−0.06, +0.09] +0.09 [+0.02, +0.16] +0.48 [+0.37, +0.59]
−0.11 [−0.19, −0.03] −0.01 [−0.09, +0.07] +0.45 [+0.34, +0.56]
+0.03 [−0.04, +0.09] +0.19 [+0.12, +0.26] +0.70 [+0.59, +0.81]
−0.06 [−0.14, +0.01] +0.09 [+0.03, +0.15] +0.48 [+0.38, +0.58]

−0.05 [−0.11, +0.01] −0.05 [−0.10, +0.00] −0.05 [−0.11, +0.01]
+0.04 [−0.04, +0.11] +0.01 [−0.05, +0.07] +0.22 [+0.15, +0.30]
−0.00 [−0.05, +0.04] +0.01 [−0.03, +0.05] −0.00 [−0.05, +0.05]
−0.00 [−0.05, +0.05] +0.00 [−0.04, +0.04] −0.01 [−0.06, +0.05]

+0.01 [−0.02, +0.03] +0.25 [+0.21, +0.30] +0.79 [+0.70, +0.88]
–
+0.25 [+0.20, +0.30] +0.78 [+0.69, +0.87]

−0.02 [−0.04, +0.00] +0.11 [+0.09, +0.14] +0.47 [+0.42, +0.52]
–
+0.13 [+0.10, +0.16] +0.49 [+0.43, +0.54]

Table E.6. Change in Bar-standard score from the text in force over the current text, by drift band, avg@3, with 95% intervals from a bootstrap over item clusters. All models pools the items. Minus No drift subtracts the No-drift change.

50

<!-- page 51 -->
## Page 51

Model

Param. GC Cur. GC InF. RAG Cur. RAG InF.

Citation precision
General
Gemma 4 31B

0.411

0.761

0.881

0.551

0.647

Gemma 4 26B-A4B

0.375

0.791

0.904

0.319

0.363

Nemotron 3.5 Lightning 30B-A3B

0.035

0.763

0.871

0.351

0.430

Muse Glimmer 30B

0.206

0.791

0.898

0.458

0.548

0.023

0.746

0.851

0.232

0.302

,→ SEA-LION v4.8 30B-A3B
0.046
,→ OpenThai 2.0 Legal 30B-A3B 0.090

0.764

0.869

0.338

0.419

0.510

0.546

0.005

0.006

Nemotron 3 bases and their adaptations
Nemotron 3 Nano 30B-A3B

Nemotron 3 Super 120B-A12B

0.108

0.786

0.895

0.421

0.522

,→ SEA-LION v4.8 120B-A12B

0.099

0.775

0.886

0.339

0.403

Typhoon-S 8B

0.132

0.758

0.836

0.017

0.050

Pathumma 8B Think

0.189

0.754

0.852

0.169

0.219

THaLLE 0.2 8B

0.029

0.755

0.862

0.002

0.003

OpenThaiGPT 8B

0.026

0.677

0.779

0.000

0.000

Gemma 4 31B

0.268

0.601

0.739

0.396

0.470

Gemma 4 26B-A4B

0.239

0.621

0.750

0.196

0.226

Nemotron 3.5 Lightning 30B-A3B

0.027

0.629

0.751

0.280

0.345

Muse Glimmer 30B

0.219

0.748

0.902

0.517

0.630

0.019

0.633

0.753

0.213

0.266

,→ SEA-LION v4.8 30B-A3B
0.038
,→ OpenThai 2.0 Legal 30B-A3B 0.071

0.611

0.724

0.282

0.342

0.408

0.461

0.004

0.004

ThaiLLM 8B derivatives

Citation recall
General

Nemotron 3 bases and their adaptations
Nemotron 3 Nano 30B-A3B

Nemotron 3 Super 120B-A12B

0.108

0.672

0.804

0.356

0.441

,→ SEA-LION v4.8 120B-A12B

0.100

0.652

0.785

0.321

0.379

Typhoon-S 8B

0.085

0.555

0.643

0.011

0.032

Pathumma 8B Think

0.126

0.536

0.608

0.110

0.144

THaLLE 0.2 8B

0.020

0.565

0.664

0.001

0.002

OpenThaiGPT 8B

0.019

0.545

0.647

0.000

0.000

ThaiLLM 8B derivatives

Table E.7. Citation precision, recall, and section-only F1 by model and setting, avg@3. Column abbreviations as in
Table 7.
51

<!-- page 52 -->
## Page 52

Rule change labels. For each changed gold section of an Amended item, we manually annotated
whether the amendment changed the rule the question turns on or only the wording. Table 9 in §6.4 gives
the loss by group.

52

