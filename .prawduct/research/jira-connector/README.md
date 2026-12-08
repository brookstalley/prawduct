# Jira connector shapes — research for #1328 (wave 2)

> **Superseded design, kept as background.** The "Consequence for design" and "Design-relevant
> gotchas" below assume prawduct renders Jira calls. The owner ruled otherwise on 2026-12-08
> (`.prawduct/owner-rulings.md`): prawduct states what an item must carry and asks tracker-agnostic
> questions, and each product's agent writes its own definitions
> (`plugin/docs/backlog-tracker-definitions.md`). The facts below are what a Jira product's agent
> will meet when it answers those questions.

Gathered 2026-12-08 from public primary sources by a research agent; each claim carries the URL it
was read from. UNCONFIRMED marks what no source settled. These APIs move fast: re-verify before
building against any of it.

## Headline

- **The official Atlassian Rovo MCP server publishes tool NAMES, not argument schemas.** The schema
  endpoint (`https://mcp.atlassian.com/v2/mcp?tools=all`) needs OAuth. The only way to get the real
  argument shapes is `tools/list` from an authenticated client, i.e. from a product session that has
  the connector.
- **The community server sooperset/mcp-atlassian is fully documented** (repo `docs/tools` at commit
  `29518e3`, 2026-11-23), and its names differ from the official ones (`jira_create_issue` vs
  `createJiraIssue`, `inward_issue_key` vs REST `inwardIssue`).
- Consequence for design: hard-coding either server's argument names is unsafe. Render the *intent*
  plus the Jira field payload, name the tool per connector, and have the agent confirm the shape
  from its connector's `tools/list` once per session.

## Official Rovo MCP server

v2 is recommended (`https://mcp.atlassian.com/v2/mcp`); legacy `/v1/sse` ended after 2026-06-30
(https://github.com/atlassian/atlassian-mcp-server). Tool list:
https://support.atlassian.com/atlassian-rovo-mcp-server/docs/supported-tools/ and
https://developer.atlassian.com/cloud/rovo-mcp/guides/supported-tools/ ("Last updated Nov 30, 2026").

| Group (scope) | Tools relevant here |
|---|---|
| read_jira (`read:jira:agent-interface`) | getJiraIssue, listJiraProjects, listJiraProjectIssueTypesMetadata, getJiraIssueTypeMetaWithFields, listJiraIssueTransitions, listJiraIssueLinkTypes, lookupJiraAccountId, listJiraIssueAssignableUsers, getJiraCurrentUser, listJiraStatuses, listJiraProjectComponents, getJiraEntityProperty |
| write_jira (`write:jira:agent-interface`) | createJiraIssue, editJiraIssue, transitionJiraIssue, addOrEditJiraIssueComment, createJiraIssueLink, editJiraEntityProperty, convertJiraIssueHierarchy, createJiraIssueRemoteIssueLink |
| search_jira | searchJiraIssuesUsingJql |
| delete_jira, manage_jira | off by default; admin enables |

- Description is **markdown**: `editJiraIssue` with `description` + `contentFormat: "markdown"`
  observed on v1 (https://community.developer.atlassian.com/t/rovo-mcp-server-no-attachment-upload-tool-and-description-drops-adf-media-nodes-on-edit/101278, 2026-06-16).
  Whether create takes `contentFormat` is UNCONFIRMED.
- Whether create/edit accept arbitrary fields (priority, components, `customfield_*`, parent):
  UNCONFIRMED. One undated community thread says Rovo "can only fill default fields".
- `transitionJiraIssue` also moves an issue to a sprint or the backlog.
- Whether tools need a `cloudId` argument: UNCONFIRMED.

## Hidden structured metadata

- Official server: `getJiraEntityProperty` / `editJiraEntityProperty` read and set a key/value
  property on a work item (developer.atlassian.com supported-tools). Argument names UNCONFIRMED.
  These are REST `/rest/api/3/issue/{key}/properties/{propertyKey}` (GET/PUT/DELETE, swagger-v3).
  This is the candidate home for the adapter's `prawduct:` block on the official connector.
- sooperset: `jira_get_issue` can read `properties`; no write tool for them found.
- Fallback where no property write exists: labels, then a custom field, then a comment (agent's
  suggestion, not sourced).

## Links and parent

- REST `POST /rest/api/3/issueLink`: required `type` `{name}`, `inwardIssue` `{key}`,
  `outwardIssue` `{key}`; optional `comment`, added "to the from (outward) issue"
  (https://dac-static.atlassian.com/cloud/jira/platform/swagger-v3.v3.json).
- **Blocks direction is not stated in the docs read.** Expected (UNCONFIRMED): type `Blocks` has
  outward "blocks", inward "is blocked by", so the blocker is `outwardIssue`. Verify on the live site
  with `listJiraIssueLinkTypes` / `GET /rest/api/3/issueLinkType` and one test link.
- Parent: REST `fields.parent = {key}` (UNCONFIRMED here). Official `convertJiraIssueHierarchy`
  converts to/from sub-task; whether create/edit set parent is UNCONFIRMED.

## sooperset/mcp-atlassian (https://github.com/sooperset/mcp-atlassian/tree/main/docs/tools)

Most parameters are strings; JSON goes in as a string.

| Tool | Arguments |
|---|---|
| jira_create_issue | `project_key`, `summary`, `issue_type`; opt `assignee` (email/name/accountId), `description` (Markdown), `components` (comma-sep), `additional_fields` (JSON string) |
| jira_update_issue | `issue_key`; opt `fields`, `additional_fields` (JSON strings), `components`, `transition`, `comment`, … |
| jira_get_transitions | `issue_key`; opt `expand_fields` |
| jira_transition_issue | `issue_key`, `transition_id` (id or name); opt `fields` (JSON string), `comment` |
| jira_search | `jql`; opt `fields`, `limit` (1–50), `start_at`, `page_token`, … |
| jira_create_issue_link | `link_type`, `inward_issue_key`, `outward_issue_key`; opt `comment` |
| jira_get_link_types | opt `name_filter` |
| jira_link_to_epic | `issue_key`, `epic_key` |
| jira_get_project_issue_types | `project_key` |
| jira_get_create_fields | `project_key`, `issue_type_id` |
| jira_search_fields | opt `keyword`, `limit` |

`additional_fields` examples from its docs: `{"priority":{"name":"High"}}`, `{"labels":[…]}`,
`{"parent":"PROJ-123"}`, `{"customfield_10010":"value"}`; transition `fields`
`{"resolution":{"name":"Fixed"}}`; subtasks use issue type "Subtask" plus `parent`.
`jira_users` / `jira_projects` toolsets are opt-in (`TOOLSETS`).

## Auth and limits

- Official: OAuth 2.1, or API token (Basic `email:token`) / service-account key (Bearer) if an org
  admin enables token auth. Writes need `write:jira:agent-interface`; calls are audit-logged.
- Rate limits: localized Atlassian pages give hourly caps (Free 500, Standard 1,000, Premium /
  Enterprise 1,000 + 20/user up to 10,000), contradicted by a community answer saying limits are
  unpublished. UNCONFIRMED.

## Design-relevant gotchas

- Fields vary per project and issue type (required fields, allowed types, "Sub-task" vs "Subtask").
- Story points is a per-site `customfield_NNNNN`: a mapping value, discovered once per product.
- Transitions are per workflow; look up the transition per issue; resolution may be required in the
  transition's fields. shipped vs dropped can be one Done status with different resolutions.
- Link direction and link-type names are per site: verify before rendering.
- Send markdown descriptions, never ADF.

## Still open (needs a session with the connector, or the owner)

1. `tools/list` from the official connector: real argument names for create/edit/transition/link/
   entity-property, `cloudId`, whether create/edit take arbitrary fields.
2. The prompting product's conventions: issue types, priority scheme, components vs labels,
   story-points field id, done statuses and resolutions, Blocks link direction on its site.
