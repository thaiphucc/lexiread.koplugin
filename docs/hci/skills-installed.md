# Installed design/HCI skills

These were installed at the user's request into the global OMP skill directory, not inside the LexiRead repository.

## Location

`C:\Users\thaih\.agents\skills\<skill-name>\SKILL.md`

OMP resolved them through `skill://design-critique`, `skill://information-architecture`, `skill://koplugin-skill`, etc. The installed directories contain the upstream `SKILL.md`, required references/scripts, and the repository licence.

| Skill | Upstream | Commit | Supporting files |
| --- | --- | --- | --- |
| design-critique | anthropics/knowledge-work-plugins | `dd766e1` | SKILL.md + Apache-2.0 licence |
| accessibility-review | anthropics/knowledge-work-plugins | `dd766e1` | SKILL.md + Apache-2.0 licence |
| ux-copy | anthropics/knowledge-work-plugins | `dd766e1` | SKILL.md + Apache-2.0 licence |
| information-architecture | 45ck/hci-review-skill | `aee573d` | SKILL.md + MIT licence |
| heuristic-eval | 45ck/hci-review-skill | `aee573d` | SKILL.md + MIT licence |
| cognitive-walkthrough | 45ck/hci-review-skill | `aee573d` | SKILL.md + MIT licence |
| vocabulary-audit | 45ck/hci-review-skill | `aee573d` | SKILL.md + MIT licence |
| state-model | 45ck/hci-review-skill | `aee573d` | SKILL.md + MIT licence |
| failure-path-audit | 45ck/hci-review-skill | `aee573d` | SKILL.md + MIT licence |
| consistency-audit | 45ck/hci-review-skill | `aee573d` | SKILL.md + MIT licence |
| koplugin-skill | aknahin/koplugin-skill | `a52d8cc` | SKILL.md, references/, scripts/, MIT licence |

No entire collections, MCP servers, hooks or runtime dependencies were installed. No pre-existing skill was overwritten.

## Applied evidence

- `design-critique` and `information-architecture` drove the root-menu restructure and the label audit.
- `heuristic-eval` and `cognitive-walkthrough` produced the flow findings in `docs/hci/`.
- `state-model`, `failure-path-audit`, `accessibility-review` and `vocabulary-audit` drove empty states, dark-page ink, status vocabulary and the review guard.
- `consistency-audit` drove the title/action/count inventory.
- `koplugin-skill` guided native widget choice, `select_enabled`, InputDialog close id, pagination and the validator step.
- `frontend-design` was applied only as a restraint/hierarchy reference; no web styling was transplanted into KOReader.
