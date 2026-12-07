# spec – report and presentation material

| Folder | Contents |
| --- | --- |
| [`deliverables/`](deliverables/) | **Final files for quick checking.** Report PDF, final seminar deck, the three seminar handouts. |
| [`report/`](report/) | LaTeX source of the report (HCMUT class, chapters, bibliography). See [`report/README.md`](report/README.md). |
| [`presentation/`](presentation/) | Working slide decks: `AWS_Fargate_updated.pptx` (final seminar deck) and `cloud_seminar_project_introduction.pptx` (earlier 10-slide project introduction). |
| [`plan/`](plan/) | `coursevault-build-plan.md` (current build plan) and `aws_fargate_seminar_and_cloud_project_plan.pdf` (early plan). |

## deliverables/

| File | Built from |
| --- | --- |
| `Cloud-Report-Final.pdf` | `report/report.tex` (CourseVault final report) |
| `Cloud-Report-Proposal.pdf` | October proposal (image pipeline), kept as submitted |
| `Seminar-AWS-Fargate.pptx` | copy of `presentation/AWS_Fargate_updated.pptx` |
| `Seminar-1-System-Pipeline.pdf` | `../seminar/latex/01-system-pipeline.tex` |
| `Seminar-2-Setup-Guide.pdf` | `../seminar/latex/02-setup-guide.tex` |
| `Seminar-3-AWS-Components-and-Rationale.pdf` | `../seminar/latex/03-aws-components.tex` |

When you update a source, rebuild it and replace the file here, so `deliverables/` always holds the latest version.

## Rebuilding the report

```bash
cd spec/report
latexmk -pdf -interaction=nonstopmode -halt-on-error report.tex
cp report.pdf ../deliverables/Cloud-Report-Final.pdf
```

Or upload `spec/report/` to Overleaf, pick `report.tex` and pdfLaTeX (the class needs `vntex`).
