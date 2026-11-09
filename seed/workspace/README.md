# Office Agent Workspace

This is the designated workspace for the `office-agent` Hermes profile.

## Folders

| Folder | Use it for |
| --- | --- |
| `inbox/` | Drop source material here: documents, exports, screenshots, briefs |
| `work/` | The agent's scratch space while a task is in progress |
| `output/` | Finished deliverables you can take away |
| `templates/` | Reusable formats the agent fills in |
| `archive/` | Completed or superseded work |

## How to work with the agent

1. Put the source file in `inbox/` (or attach it in chat).
2. Say what you want and who it is for.
3. The agent will ask at most two clarifying questions, then produce the artifact in `output/`.
4. Anything outbound (email, invites, shares) comes back as a draft for your approval first.

## Naming

`YYYY-MM-DD_<type>_<slug>.<ext>` — for example `2026-11-05_deck_q4-review.pptx`.

Types: `doc`, `sheet`, `deck`, `notes`, `spec`, `diagram`, `email`, `brief`, `report`.

## House rules

- The agent never sends, deletes, or overwrites without your explicit yes.
- Source documents stay confidential; nothing is sent to third parties.
- If something is missing from a document, the agent flags it instead of guessing.
- All dates are IST unless you say otherwise.
