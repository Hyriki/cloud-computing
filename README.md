# Cloud Computing (HCMUT) – AWS Fargate seminar and elastic image-processing mini-project

Course work for Cloud Computing at Ho Chi Minh City University of Technology (Bach Khoa), Semester 1, 2026–2027.
The team presents a seminar on **AWS Fargate** and builds a mini-project that runs the same image-processing
pipeline on **ECS Fargate** and **AWS Lambda** side by side, so the two compute models can be compared.

## Where things are

| Folder | What is in it | Start here |
| --- | --- | --- |
| [`spec/`](spec/) | Report (LaTeX), slide decks, project plan | [`spec/deliverables/`](spec/deliverables/) for the final files |
| [`app/`](app/) | Mini-project code: shared processor, Fargate worker, Lambda handler, tests, demo driver | [`app/README.md`](app/README.md), [`app/WORKFLOW.pdf`](app/WORKFLOW.pdf) |
| [`seminar/`](seminar/) | Seminar handouts (PDF + LaTeX source) and the minimal Fargate demo | [`seminar/README.md`](seminar/README.md), [`seminar/WORKFLOW.pdf`](seminar/WORKFLOW.pdf) |

`AGENTS.md`, `CLAUDE.md` and `GEMINI.md` are instructions for AI coding assistants (AWS project rules). You can ignore them.

## Quick check

Want to see the finished work without reading code? Open [`spec/deliverables/`](spec/deliverables/):
the report PDF, the seminar deck and the three seminar handouts.

## Working together

1. Clone the repo, create a branch for your change (`git switch -c <your-name>/<topic>`).
2. Commit small, clear changes. Never commit `.env` files, AWS keys or build output (see `.gitignore`).
3. Push the branch and open a pull request so someone else can review it.
4. When you change a LaTeX source, rebuild its PDF and, if it is a final file, copy it into `spec/deliverables/`.

All AWS resources live in the project's selected Region, **Asia Pacific (Sydney) `ap-southeast-2`**.
