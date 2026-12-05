# Cloud report

This is a proposal, not a report of completed experiments.

Main file: report.tex. Student and class details: metadata.tex. Content lives in nine files in chapters/, each loaded with \\input from report.tex. Bibliography: refs/refs.bib. The supplied class, logo, and codespace package are retained. The report does not load codespace because its minted dependency is unnecessary.

Compile: `latexmk -pdf -interaction=nonstopmode -halt-on-error report.tex`

Alternatively upload this complete folder to Overleaf, select report.tex and pdfLaTeX. The custom class requires vntex. Replace bracketed identity fields before submission.

The accompanying deck has ten slides total. Slides 5-7 form the course's three-slide project introduction. It is an introduction, not the full final seminar.

To complete the final report, update the design to match implementation, add measured results, and record actual team contributions. Do not treat hypotheses as measured conclusions.

