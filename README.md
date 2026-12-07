# Cloud Computing (HCMUT) – AWS Fargate seminar and CourseVault mini-project

Course work for Cloud Computing at Ho Chi Minh City University of Technology (Bach Khoa), Semester 1, 2026–2027.
The team presents a seminar on **AWS Fargate** and builds **CourseVault**, a personal archiver for BK-LMS (Moodle):
it scans every enrolled course, keeps every version of every file the lecturers upload, makes lecture-video previews
and searchable PDF text, and emails when something new appears. Every component runs on **ECS Fargate**
(load-balanced web service, scheduled crawler task, queue-driven downloader on Fargate Spot, heavy media processor).

The CourseVault code lives in its own private repo: **[Hyriki/course-vault](https://github.com/Hyriki/course-vault)**.
This repo holds the seminar, the report and the stage-one prototype (the image pipeline on Fargate and Lambda that
CourseVault grew from).

## Where things are

| Folder | What is in it | Start here |
| --- | --- | --- |
| [`spec/`](spec/) | Report (LaTeX), slide decks, project plan | [`spec/deliverables/`](spec/deliverables/) for the final files |
| [`app/`](app/) | Stage-one prototype: image pipeline on Fargate and Lambda (seminar demo) | [`app/README.md`](app/README.md), [`app/WORKFLOW.pdf`](app/WORKFLOW.pdf) |
| [course-vault](https://github.com/Hyriki/course-vault) | **Mini-project code**: CourseVault app, Terraform, CI/CD | its README |
| [`spec/plan/coursevault-build-plan.md`](spec/plan/coursevault-build-plan.md) | CourseVault build plan: architecture, schedule to 12 Dec, task split, risks, demo script | |
| [`seminar/`](seminar/) | Seminar handouts (PDF + LaTeX source) and the minimal Fargate demo | [`seminar/README.md`](seminar/README.md), [`seminar/WORKFLOW.pdf`](seminar/WORKFLOW.pdf) |

`AGENTS.md`, `CLAUDE.md` and `GEMINI.md` are instructions for AI coding assistants (AWS project rules). You can ignore them.

## Quick check

Want to see the finished work without reading code? Open [`spec/deliverables/`](spec/deliverables/):
the final report PDF (`Cloud-Report-Final.pdf`), the proposal, the seminar deck and the three seminar handouts.

## Working together

1. Clone the repo, create a branch for your change (`git switch -c <your-name>/<topic>`).
2. Commit small, clear changes. Never commit `.env` files, AWS keys or build output (see `.gitignore`).
3. Push the branch and open a pull request so someone else can review it.
4. When you change a LaTeX source, rebuild its PDF and, if it is a final file, copy it into `spec/deliverables/`.

All AWS resources live in the project's selected Region, **Asia Pacific (Sydney) `ap-southeast-2`**.
