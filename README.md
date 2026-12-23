# Data Model Accelerator

Turn existing reporting logic into warehouse models, Omni Topics and a review package your team can verify. Pair with the [Omni Artifact Accelerator](https://github.com/exploreomni/Omni-Artifact-Accelerator) for dashboards, workbooks and Apps.

[Illustrated tour](docs/guided-tour.md) · [Start a project](#start-here) · [Resume work](#resume-work) · [Documentation](#documentation)

> **First visit?** Try the tour with fictional sales data. It works with either accelerator folder and needs no sign-in to Omni or a data source.

1. **Get the folder.** Use your existing copy or choose **Code → Download ZIP** on GitHub and extract it.
2. **Open the folder** containing `AGENTS.md` and `skills` in Claude Code, Codex or Cursor. In Claude Desktop, choose the **Code** tab.
3. **Send “Show me around”** in chat. Look for **Sample** and **Weekly Sales**. You can go back, start over or stop at any time.

[See where to click on Mac and Windows](docs/guided-tour.md) · [Explore six short lessons](docs/training/README.md)

## Start here

**1. Open your workspace.** For a migration or refactor, put both accelerators side by side in a private local folder and open either one. For standalone modeling, this folder is enough. Keep project files outside the accelerator folders.

<details>
<summary>Get both accelerators in one chat message</summary>

Open an empty private folder in an assistant with Git access and send this message.

> Clone `https://github.com/exploreomni/Omni-Artifact-Accelerator.git` and `https://github.com/exploreomni/Data-Model-Accelerator.git` side by side here. Leave existing copies alone. Read `AGENTS.md` in either accelerator folder and follow the shared guide once. Start Omni.

If you already have both folders open in one workspace, just say **Read AGENTS.md inside either accelerator folder and follow its Start Omni guide.**

</details>

**2. Describe your goal.** Say **Start Omni** for the menu or use your own words. The assistant asks about missing details. Sample choices stay in the tour.

| Goal | Try saying |
| --- | --- |
| Move a report | “Move my monthly sales report to Omni. Keep the date filters and check the totals.” |
| Improve existing work | “Two reports disagree about returns. Help me find out why.” |
| Build something new | “Help me define weekly net sales so every store uses the same calculation.” |
| Explore options | “I’m not sure what I need yet. Help me decide.” |

**3. Choose how to connect.** Choose **Omni MCP** in your assistant, **Set up Omni CLI** on your computer, or **Plan without connecting**. The assistant checks for an existing CLI and asks before installing anything. Confirm the intended accounts before live checks. If you opt into [private API setup](skills/data-model-accelerator/references/api-setup.md), the assistant opens a private `.env` file in TextEdit or Notepad. Enter credentials there, save and reply **Saved**. Keep keys and passwords out of chat.

**Migrating reports?** A read-only browser comparison and a prefilled Excel tracker are optional. Use the yellow cells for your priorities and context. An editable Omni workbook holds the analysis itself. The assistant confirms your destination before building. BI Importer requires an explicit request and separate approval.

## Resume work

| Where you left off | What to do |
| --- | --- |
| Still answering questions | Say **Save this as Monday Counts**. Later, return to the same workspace and say **Resume Monday Counts**. You can correct the recap in chat. |
| Setup paused a new build | Stay in the same chat. If you approve a clean copy, the assistant keeps the brief and pending question. It verifies the copy and checks access again before any live lookup. [How recovery works](skills/data-model-accelerator/references/start-omni.md#continue-a-new-build) |
| Work already underway | Reopen the original workspace with the same accelerator versions. Ask to continue the project by name. The assistant checks [saved decisions](skills/data-model-accelerator/references/interview-decisions.md) before asking about missing details. |

**On Windows**, choose a short private folder outside synced storage and app data. If extraction fails, keep the original and [try a shorter folder](docs/guided-tour.md#1-find-the-folder). With a complete copy open, you can say **Check a shorter private folder**.

## Workflow and deliverables

Start with one business question. For example, a store manager wants to know whether a return reduces sales on the purchase date or the return date. The answer changes how the team joins, groups and tests the data.

| Stage | What you review |
| --- | --- |
| Design | Source fields, existing models, what each row represents, keys and joins. Check a [sample invoice diagram](docs/example-erd.md) alongside the definitions. |
| Build | The approved scope, implementation effort, warehouse code and Omni views and Topics. [Provisional code](skills/data-model-accelerator/references/provisional-generation.md) keeps unresolved decisions visible. |
| Validate | Expected results, exceptions and access checks. A local test alone cannot establish that the target runs correctly for its users. |
| Deliver | Open `START_HERE.html` in the selected package to inspect the model, code and validation evidence. [Continue into a dashboard](skills/data-model-accelerator/references/frontend-continuation.md) when needed. |

**Designed for supervised pilots.** Review the design before implementation. Execution, deployment and business acceptance require separate decisions. See [qualification and limits](docs/qualification.md).

## Platforms

Choose the framework, warehouse and semantic layer separately. The accelerator can work with dbt, Coalesce or native SQL. Target support varies across Snowflake, Databricks, BigQuery, Redshift, ClickHouse and MotherDuck. Verify the [platform matrix](docs/PLATFORM_MATRIX.md) and [source formats](docs/CAPABILITIES.md#source-formats) for your route.

## Documentation

| I need to | Start here |
| --- | --- |
| Set up a project | [Mac and Windows setup](skills/data-model-accelerator/references/local-setup.md) · [Shared guide](skills/data-model-accelerator/references/start-omni.md) · [Host setup](skills/data-model-accelerator/references/targets-and-hosts.md) |
| Plan a migration | [Source catalog](skills/data-model-accelerator/references/source-catalog.md) · [Routing](skills/data-model-accelerator/references/migration-routing.md) · [Batches](skills/data-model-accelerator/references/migration-batches.md) · [Planning and tickets](docs/HOW_TO.md#migration-planning-and-ticket-templates) |
| Design or refactor a model | [Step-by-step guide](docs/HOW_TO.md) · [Omni Modeler](docs/OMNI_MODELER.md) · [dbt versions](skills/data-model-accelerator/references/dbt-runtime.md) |
| Review a handoff | [Practice with sample data](docs/training/practice.md) · [Review checklist](docs/training/04-review.md) · [Package layout](docs/HOW_TO.md#7-open-select-and-iterate-on-the-guided-zip) · [Independent stages](skills/data-model-accelerator/references/staged-engagement.md) |
| Prepare a release | [Security](SECURITY.md) · [Linting](docs/LINTING.md) · [Deployment](docs/DEPLOYMENT.md) · [Windows checks](docs/windows-parity-tests.md) |
| Maintain the accelerator | [Architecture](docs/architecture.md) · [Independent validation](docs/analytics-engineering-workflow.md) · [CLI guide](docs/guided-start.md) · [Contributing](CONTRIBUTING.md) |

Keep private inputs, working files and generated deliveries outside this repository. Review [data handling](skills/data-model-accelerator/references/sensitive-data.md), [diagnostic boundaries](skills/data-model-accelerator/references/diagnostic-execution.md) and [dependency approvals](skills/data-model-accelerator/references/dependency-vetting.md) before using optional tools.

## Licensing

For new project material released under the source-available license, customers can run and modify the accelerator internally, and partners can charge for migration work and deliver the resulting models. Free forks are permitted with attribution and a description of changes. Selling the covered accelerator or a rebranded fork, commercially sublicensing it, or charging for hosted access requires a separate written agreement. Contact the repository maintainers for commercial licensing. [License](LICENSE)

**Previously released MIT material stays MIT**, including portions carried forward in a later file. You can still fork and sell the MIT version under its original terms. Vendored schemas and fonts retain their own licenses. [MIT snapshot](https://github.com/exploreomni/Data-Model-Accelerator/tree/0337106d99d558e5907dd868cfe71babf56f3f7a) · [Original MIT grant](LICENSE-MIT) · [Third-party notices](NOTICE.md)
