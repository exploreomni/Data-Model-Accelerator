# Source catalog

Show the groups below only when the person asks for a list. Keep the full catalog available to the host through `interview.choices`. Accept answers in the person's own words.

If the person is unsure or guessing, ask **“How do you usually open it?”** If they already mentioned an emailed PDF or a link, ask what service name they see when they open it. A delivery method or visible connection cannot identify the source. Keep the source open if they still cannot tell. Continue planning in chat without inspecting accounts or choosing a guide. If they have several confirmed sources, ask which one to review first.

- **BI tools and reports** include SAP BusinessObjects, IBM Cognos Analytics, Crystal Reports, Databricks AI/BI, Domo, Hex, Lightdash, Looker, Metabase, MicroStrategy / Strategy, Periscope / Sisense CDT, Power BI, Power BI paginated, Qlik Cloud / Sense, Sigma, SSRS, Tableau, ThoughtSpot and WebFOCUS.
- **Model and data sources** include BigQuery, ClickHouse, Coalesce, Databricks, dbt, Microsoft Fabric, MotherDuck, Redshift, Snowflake and SQL Server / T-SQL.
- **Other or unsure** lets the person describe the tool. Use `other` only for a clearly named unlisted tool. Preserve its name in the project and use reviewed evidence until the correct adapter is identified.

The list identifies source types. Some paths require supplied exports or model evidence. Do not limit it to installed connectors, special destination rules or example platforms. Naming a source never selects an importer or destination.

## After the source and task are clear

Follow only the applicable guide. A source name during cleanup stays part of the review. Keep existing projects on their saved path, including a source previously recorded as Other.

- For a new Databricks AI/BI or Databricks Lakeview migration, confirm the accelerator method and preservation separately before using the [offline assessment](databricks-aibi-migration.md). In the host summary use `method` set to `accelerator` and `treatment` set to `preserve` only for confirmed answers. Keep setup offline. Only after confirmation offer the guide’s optional read-only checks through a reviewed host. Use the regular workflow for an explicit redesign or importer request. Confirm support independently.
- Keep Databricks as the model source. For ambiguous wording ask “Are you moving a dashboard, working on the data behind it, or doing both?” Keep a named report tool as the source when Databricks only supplies its data. Save a newly confirmed AI/BI source as `databricks_aibi`. Never reinterpret a saved Other description or model choice without an explicit correction.
- For this offline assessment only, retain the initiating `coordinator` (`oaa` or `dma`) on handoff. Send the confirmed `selection` and `source_version` (`draft` or `published`). Keep published work pending. For an approved draft, set `scope_sha256` only after inventory, using its verified digest. Never send the definition, account details or source links in the summary.
- For a new Lightdash report migration, follow the [read-only pilot](lightdash-migration.md). Stop before building or publishing.
- For a new Sigma report migration, use the [single report interview](sigma-interview.md) when its scope applies.
- For other sources follow [migration routing](migration-routing.md) for the selected task and source. Keep unknowns visible and request only the missing evidence.
