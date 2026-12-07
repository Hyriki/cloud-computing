# Cloud report

Final report: AWS Fargate seminar + CourseVault mini-project. (The October proposal is kept as
`../deliverables/Cloud-Report-Proposal.pdf`; its source is in git history.)

Main file: report.tex. Student and class details: metadata.tex. Chapters in chapters/, bibliography in refs/refs.bib.

Compile: `latexmk -pdf -interaction=nonstopmode -halt-on-error report.tex`, then
`cp report.pdf ../deliverables/Cloud-Report-Final.pdf`. Needs the `vntex` package (MacTeX has it; on Overleaf choose pdfLaTeX).

Before submission:
- Fill the result tables in `chapters/06-evaluation.tex` from the exported measurements only (cells marked ---).
- Replace bracketed names, IDs and class code in `metadata.tex` and the contribution table in `chapters/00-frontmatter.tex`.
- Update `chapters/07-schedule.tex` with what actually happened.
