# Data Model Accelerator

**Welcome to Omni Accelerators!** [Start the guided tour on Mac or Windows · Illustrated guide](docs/guided-tour.md)

Open this folder in **Claude Desktop** (the **Code** tab), **Codex** or **Cursor** and send this in chat.

> **Show me around**

Try moving a report, making two reports agree or answering a new question. The tour uses fictional data and works with either accelerator folder on its own. No sign-in to Omni or a data source is needed.

**Only have this GitHub page?** Choose **Code → Download ZIP**, unzip it and open the extracted folder in your assistant. You can take the tour without Git.

**Windows folder tip** — Use a short, private local folder outside synced storage and app data. If the download or extraction leaves files missing, keep the original folder. From a complete copy, ask **Check a shorter private folder**. If neither copy opens, [follow the first step in the guide](docs/guided-tour.md#1-find-the-folder).

Say **Back**, **Start over** or **Stop** at any time. Choose **Use my own report** or **Use my own question** when you’re ready. **Start Omni** opens the full menu. You can skip the setup below for the tour.

---

Turn tangled analytics code into documented, testable warehouse models and an Omni semantic layer. The accelerator is a portable agent skill with local analysis, validation and delivery tools. Analytics engineers and business SMEs retain control of definitions, access and release decisions.

**Status: suitable for supervised pilots.** Local tests establish bounded development behavior. Each engagement still needs native target validation, independent data checks and business approval.

## Start here

**Setting up your own project?** Follow the steps below. For the [sample tour](docs/guided-tour.md), one folder is enough.

1. **Open a folder** in Claude Code, Codex or Cursor. For a migration or refactor, use both accelerators side by side. Open either folder if you already have them, or start in an empty local folder to get both. To continue a project, reopen its original workspace.
2. **Start the guide.** If you already have the accelerators, say **“Start Omni”**. In an empty folder with Git, paste this once instead.

   > Clone `https://github.com/exploreomni/Omni-Artifact-Accelerator.git` and `https://github.com/exploreomni/Data-Model-Accelerator.git` side by side here. Leave existing copies alone. Read either checkout’s AGENTS.md and follow the shared guide once. Start Omni.

3. **Describe your goal** or say **“I’m not sure.”** You can skip the menu by starting with a request.

| I want to | Try saying |
| --- | --- |
| Explore with sample data | “Show me around.” |
| Move a report | “Move my Monthly Revenue report to Omni and keep the filters.” |
| Improve existing work | “Our two sales reports disagree. Help me find out why.” |
| Build something new | “Build a report that helps store managers spot falling margins.” |

For a move, share the report name or link if you have it. If several tools could be involved, the assistant asks which one to focus on first. You can ask for the [full source list](skills/data-model-accelerator/references/source-catalog.md). If cleanup is part of a planned move, say so. Keep passwords and API keys out of chat.

**Pause and come back** from either accelerator in the same workspace.

1. Say “Save this as Monday Counts.” You can leave the tool, approach and format undecided.
2. Later, say “Resume Monday Counts.” You’ll get a short recap and one question about what’s still open.
3. Correct anything in chat. Try “Actually, include zero counts” or “I’m no longer sure about the format.” The assistant keeps your other answers.

The assistant checks only your chosen local work folder. If two names match or the folder moved, it asks which one to open.

**Switch from a sample** by describing your own goal. Your choices in the example stay in the tour. To continue real work, reopen the original project so the assistant can [review your saved decisions](skills/data-model-accelerator/references/interview-decisions.md) and ask only about missing or conflicting details.

**Two optional migration choices** appear after account setup. You can sign in to your source tool and Omni for a read-only comparison of filters, layout and totals. You can also request a prefilled Excel template for the reports you select. Use the yellow cells to tell the team what to migrate first, who owns it and what matters. You can skip either or both.

**No access yet?** Say “Plan without connecting.” Start with what your team looks at first. The assistant can outline what to compare, including the main calculation, starting filters and displayed totals, using your description or an approved export.

If you opened the shared parent folder and “Start Omni” doesn’t bring up the guide, say “Read AGENTS.md inside either accelerator folder and follow its Start Omni guide.” No global installation is required.

[How the shared guide works](skills/data-model-accelerator/references/start-omni.md) · [Local and Windows setup](skills/data-model-accelerator/references/local-setup.md)

For a migration, confirm your source and Omni accounts. If a connection lacks a capability, the assistant can help you [set up API access privately](skills/data-model-accelerator/references/api-setup.md). Answer questions in chat. For API setup the assistant opens a private `.env` file in Notepad or TextEdit. Fill the blank fields, save and tell the assistant **Saved**. Keep credentials out of chat.

**Windows checks for maintainers** — From the adjacent Omni Artifact Accelerator checkout, run `.\tests\Test-AcceleratorParity.ps1` on a controlled Windows 11 x64 client. The [paired test guide](https://github.com/exploreomni/Omni-Artifact-Accelerator/blob/main/docs/windows-parity-tests.md) covers both checkouts, read-only governance, native locks, delivery verification, supervised evidence and release rollback. For a standalone check, use approved native Python with `-I -S -B tests/native_windows_guided_smoke.py` and `-I -S -B tests/native_windows_delivery_smoke.py` from this checkout. Live operations and the signed model runtime have separate requirements.

**New to the tool? [Take the self-guided introduction](docs/training/README.md)** — six plain-language lessons, an illustrated PDF, installation steps and a complete-domain migration example. Business reviewers can start without learning SQL or command-line tools.

| Your goal | Guide |
| --- | --- |
| Scope a sign-off batch, verify access and update its tracker | [Migration batches](skills/data-model-accelerator/references/migration-batches.md) |
| Run your first engagement | [End-to-end how-to](docs/HOW_TO.md) |
| Run one stage or continue a reviewed design | [Independent stages](skills/data-model-accelerator/references/staged-engagement.md) |
| Check installation, source coverage and design evidence | [Reliable design workflow](skills/data-model-accelerator/references/design-reliability.md) |
| Supply domain metadata and customer presentation rules | [Optional classification and standards](skills/data-model-accelerator/references/customer-modeling-standards.md) |
| Build or refactor Omni models | [Omni Modeler](docs/OMNI_MODELER.md) |
| Choose a supported route | [Capabilities](docs/CAPABILITIES.md) · [Platform matrix](docs/PLATFORM_MATRIX.md) |
| Retain dbt v1 or adopt dbt v2 / dbt OSS | [Runtime selection and upgrade guide](skills/data-model-accelerator/references/dbt-runtime.md) |
| Understand testing and remaining limits | [Qualification and reproduction](docs/qualification.md) |
| Deploy a reviewed model | [Deployment](docs/DEPLOYMENT.md) · [Linting](docs/LINTING.md) |
| Contribute or run the test suite | [Contributor guide](CONTRIBUTING.md) |

## Standalone modeling example

```sh
git clone https://github.com/exploreomni/Data-Model-Accelerator.git
cd Data-Model-Accelerator
```

Ask your coding agent to read [`skills/data-model-accelerator/SKILL.md`](skills/data-model-accelerator/SKILL.md). When installing or sharing skills separately, keep the complete main skill folder, including its [licenses and notices](skills/data-model-accelerator/NOTICE.md), with any optional stage skills. See [host setup](skills/data-model-accelerator/references/targets-and-hosts.md) for installation guidance and tested compatibility.

For a model project that already targets dbt on Snowflake with Omni, replace the paths in this example.

> Use the Data Model Accelerator skill in this checkout. Assess `/absolute/source-repo` read-only and save the engagement in `/absolute/modeling-run`. Our target is dbt on Snowflake with Omni. Reuse known answers and interview us about missing definitions. Inventory the scoped warehouse catalogue and existing warehouse models. Start with the entity/table design, connected ERD, dictionary, layer responsibilities and asset mappings for one domain. Show outstanding decisions and how to answer them. Iterate on this design before generating code. After the selected design is reviewed, assess development effort, then run implementation and Omni generation as separate stages. Retain our progress and give us one guided review page.

Already have the checkout and cannot install software? Use the [no-install setup guide](skills/data-model-accelerator/references/local-setup.md) with your existing assistant. DMA supports native Windows 11 x64 from intake through a reviewed change on an existing Omni development branch. You can resume from saved answers and local captures on a fixed local NTFS drive and apply the change with an approved Windows runner, without WSL.

Discovery reads the source project locally. The guided helpers use the Python standard library. When a migration needs model parsers, Start Omni checks for an isolated Python 3.12 environment and the reviewed parser versions before asking for credentials. Use supported Python 3.12 for maintained execution and isolated optional validation engines; older Python versions are no longer CI-qualified.

### Migrating an existing analysis

In Claude Code, Cursor or Codex, start with the accelerator you chose. If you began the migration in the Omni Artifact Accelerator (OAA), keep the same project and ask the assistant there to continue.

> Resume this migration. Check whether the existing Orders Topic covers the query, date control and access rules. Reuse it if the evidence matches. Send only a specific missing definition or join to DMA and return the result here. Keep my chosen destination and the confirmed wave. Ask before changing any model or publishing anything.

An analytical workbook is an editable Omni deliverable. The Excel tracker records priorities and work across teams. Connecting MCP, CLI or an API does not choose BI Importer. To use that optional method, ask the coordinating agent to review the export and mapping first. Authorize any transfer separately. See [migration routing and resume](skills/data-model-accelerator/references/migration-routing.md).

## Workflow and deliverables

1. **Design and review.** Inventory sources and existing models; propose entities, grains, keys, relationships and placement. Resolve scoped decisions before recording design sign-off.
2. **Assess development effort.** Show Easy, Somewhat easy, Difficult or Very difficult, with evidence, confidence and blockers separate. These are complexity categories, not duration estimates.
3. **Implement.** Generate the selected warehouse code from the reviewed design.
4. **Model the semantic layer.** Generate Omni files and AI context against the selected physical implementation or verified reused models.
5. **Validate.** Compare independent expectations and retain native, access and business checks separately.
6. **Package and deploy.** Export the requested files; use separately authorized release controls for publication or deployment.

Each stage uses the same saved engagement. Optional `data-model-design`,
`data-model-implement`, `data-model-semantic`, `data-model-validate`,
`data-model-package`, `data-model-migration-plan` and `data-model-deploy` skills provide focused entrypoints;
install them beside the complete main skill. They share contracts and answers.
The local stage commands plan and gate work; the coding-agent host performs the
actual specialist work. For local candidate generation, the host records explicit
human approval of the exact design scope from the trusted conversation or an
authenticated review system. No signing service is required. Teams can optionally
use external signed design review. Neither path authorizes SQL execution or
deployment; the governed release workflow retains its separate authority checks.

For an optional migration plan, the accelerator reuses historical mappings and
consumer inventories to produce an Excel inventory, Word plan and selected
ticket templates/import files. It asks about Google Sheets/Docs during intake;
native cloud creation uses the agent host's connector and remains pending until
verified there. Jira, Linear, Azure DevOps, Monday and Asana exports retain their
import limitations; GitHub and generic outputs are copyable templates. No live
tickets are created. See [migration planning](docs/HOW_TO.md#migration-planning-and-ticket-templates).

After Omni Topic generation, you can optionally continue into dashboard migration
with an installed Omni Artifact Accelerator. Choose **continue now**, **prepare a
handoff**, or **not now**. It reuses the selected domain, source dashboard IDs and
decisions in a linked frontend project; provisional work and separate deployment
approval remain intact. See [dashboard continuation](skills/data-model-accelerator/references/frontend-continuation.md).

If you request code while the catalogue or design review is pending, the agent
can produce **provisional dbt/native and semantic files** from available evidence.
It records your request, labels unresolved bindings and leaves physical validation
and deployment pending. You do not need to approve an unknown design just to see
draft code. See [requested provisional code](skills/data-model-accelerator/references/provisional-generation.md).
Requested code stays pending until its scoped outputs are recorded; finishing
design documents alone does not complete an implementation request.

Replanning saved tasks shows what can be reused, regenerated or is blocked
when source slices, decisions, outputs or relevant accelerator components change.
Asset filters help inspect the entities tied to a report or dashboard; filtering
does not silently change approved scope or exported files. Existing warehouse
models are compared before proposing reuse, extension, creation or replacement.

The coordinator gives each specialist a concise task summary and relevant pinned
evidence, rather than the full conversation or repository. Bounded context packets,
targeted dependency requests and delta reviews reduce repeated ingestion while
preserving independent source checks. See [context-efficient orchestration](skills/data-model-accelerator/references/agent-context.md).
Packet sizes and attempts are operational evidence; actual usage and charges
remain the agent host's responsibility.

Code batches also record [authoring evidence](skills/data-model-accelerator/references/authoring-quality.md):
scoped assumptions, literal provenance, structural conformance and honest coverage
gaps. Checker-only updates can recheck retained code without another generation
pass. Provisional output remains available. Model defaults stay unchanged until
a [controlled comparison](skills/data-model-accelerator/references/agent-benchmark.md)
supports a reviewed routing decision. Static passes never establish production readiness.

A model delivery maintains an ERD, complete dictionary and documentation for every scoped layer. One current entry page opens to a **Data model** workspace, with **Code & files** and **Validation** alongside it. Inspect the ERD, select a table for its columns, keys, joins and linked code, and filter new versus reused tables. Supporting context stays available on demand. Diagram coverage is checked against the included model inventory; it does not establish business acceptance. The selected ZIP opens offline:

```text
START_HERE.html               One entrypoint: status, design and implementation
01_Input_Sources/            Input references and explicitly included source files
02_Input_Context_Files/      Included business context and supporting guidance
03_Design_Documents/         ERDs, dictionary, layer guides and AI context
04_Code_Generation/          Selected code, semantic files, runbook and validation
05_Mappings/                 Selected comparisons and migration planning files
```

This is the finalizer's default simple layout. Classic packages, including the
five-table practice demo below, retain `01_Model/`, `02_Implementation/` and
`03_Validation/`. Follow the README inside the package you receive.

Choose `model_only`, `model_semantic` or `full_dashboard` during discovery. Dashboard migration requires behavior and effective-access evidence in addition to topics. Existing projects receive a scoped patch and impact mapping; new models receive a coherent candidate. Source rows and credentials are not automatically exported.

Keep one maintained design narrative and setup guide; register them through the optional `handoff` references in the [review contract](skills/data-model-accelerator/references/review-surface.md). The overview derives readiness from existing records, without treating generated files or local passes as native validation or acceptance. Chat updates report meaningful progress and blockers; full receipts stay in the separate technical audit. Prior exports remain immutable.

To see a small synthetic guided package without warehouse credentials:

```sh
python3 skills/data-model-accelerator/scripts/run_model_review_demo.py --output /absolute/new-demo-directory
python3 skills/data-model-accelerator/scripts/delivery_portal.py verify /absolute/new-demo-directory/commerce-model-review.zip
```

Share `commerce-model-review.zip`, or open the extracted `handoff/START_HERE.html`. The root README identifies that one current package. `technical-evidence/` contains the internal generator inputs and checks; it is excluded from the ZIP. This five-table example demonstrates review UX, not customer validation. The broader platform exercise remains available through `run_guided_delivery_demo.py` and the qualification guide.

## Platforms

Choose the framework, warehouse, semantic engine and agent host separately:

- **Frameworks:** dbt, Coalesce or native SQL, subject to the selected native contract.
- **Warehouses:** Snowflake, Databricks, BigQuery, Redshift, ClickHouse and MotherDuck.
- **Sources:** bounded offline adapters for dbt, Coalesce, Looker, Power BI, Tableau, Hex, Domo, Sigma, Periscope/CDT, WebFOCUS, Snowflake, Databricks, BigQuery/Dataform, Redshift, ClickHouse, MotherDuck and Fabric. Raw CSV and existing Omni inventory retain their established paths. [Check the exact supported export formats and gaps](docs/CAPABILITIES.md#source-formats); source parsing does not imply complete migration or live API acquisition.
- **Source interpretation:** [17 focused specialist profiles](skills/data-model-accelerator/references/source-specialists.md), one per adapter, with grain/filter/security checks, placement guidance and exact context requests. The coordinator supplies one pinned profile and selected evidence per task; the host controls actual agent execution and usage.
- **Omni:** candidate views, relationships, topics, bounded query views, AI context and a guided model review. Unsupported constructs remain explicit.

Routing is not equivalent to full native support. Read the [capability levels](docs/CAPABILITIES.md) and [platform matrix](docs/PLATFORM_MATRIX.md) before choosing a route. SQL lint, framework validity, native execution, data accuracy and human acceptance remain separate checks.

## Repository map

This checkout contains the accelerator source, not a customer delivery. Keep cloned customer repositories, engagement working files and generated handoffs outside it. Share only the selected delivery ZIP or its extracted handoff; previous exports and internal evidence are not additional customer deliverables.

- `skills/data-model-accelerator/`: skill instructions, specialist references, runtime tools, templates, schemas and runnable synthetic examples.
- `skills/data-model-*/SKILL.md`: optional stage entrypoints using the complete shared accelerator.
- `docs/`: user guides, architecture, supported routes and qualification boundaries.
- `tests/`: regression tests, frozen independent fixtures and the synthetic Omni operator exercise.
- `.github/workflows/`: automated validation and security checks.

Generated reports, run logs, delivery ZIPs and internal planning notes stay out of the source tree. See [repository hygiene](CONTRIBUTING.md#what-belongs-in-git) for the distinction between fixture inputs and disposable outputs.

## Further reading

For troubleshooting in any source platform, use the [diagnostic boundaries](skills/data-model-accelerator/references/diagnostic-execution.md). Start with static inspection and keep executable reproductions separate from governed validation.

[Architecture](docs/architecture.md) · [Engineer/analyst coordination](docs/analytics-engineering-workflow.md) · [Guided CLI](docs/guided-start.md) · [Raw catalogue](skills/data-model-accelerator/references/raw-catalogue.md) · [Metadata delivery](skills/data-model-accelerator/references/warehouse-metadata.md) · [Sensitive-data handling](skills/data-model-accelerator/references/sensitive-data.md)

The optional Hex schema is acquired explicitly from its publisher with checksum verification. Review the [security policy](SECURITY.md) before using customer inputs.

## Licensing

For new project material released under the source-available license, customers can run and modify the accelerator internally, and partners can charge for migration work and deliver the resulting models. Free forks are permitted with attribution and a description of changes. Selling the covered accelerator or a rebranded fork, commercially sublicensing it, or charging for hosted access requires a separate written agreement. Contact the repository maintainers for commercial licensing. [License](LICENSE)

**Previously released MIT material stays MIT**, including portions carried forward in a later file. You can still fork and sell the MIT version under its original terms. Vendored schemas and fonts retain their own licenses. [MIT snapshot](https://github.com/exploreomni/Data-Model-Accelerator/tree/0337106d99d558e5907dd868cfe71babf56f3f7a) · [Original MIT grant](LICENSE-MIT) · [Third-party notices](NOTICE.md)
