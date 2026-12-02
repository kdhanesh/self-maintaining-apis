# Video script (target 2:30, hard limit 3:00)

No music. Use a clean browser window with no other tabs, bookmarks or notifications visible.
Do not show or say other companies' product names or logos beyond what is needed.

| Time | Show | Say |
|---|---|---|
| 0:00-0:20 | The app's start page | "APIs you depend on change, and your integration breaks quietly. Self-Maintaining APIs reads the change, finds the code it breaks, and writes the fix." |
| 0:20-0:40 | `demo/sample_app/payments_client.py`, then the two spec files | "This small app was written against version 1 of a fictional PaymentsAPI. Version 2 renames fields, changes a type, swaps authentication, moves the base URL and removes an endpoint." |
| 0:40-1:00 | Press **Analyze** | "One click. No API key. It diffs the specs and scans the repository." |
| 1:00-1:25 | Breaking changes and impacted files | "Each change has a severity, and I can see the exact lines it affects." |
| 1:25-1:55 | Scroll the diff | "The base URL moves to version 2, renames are applied, the amount is converted, the new required parameter gets a placeholder marked for review, and the auth header becomes a bearer token. Every edit is checked for syntax before it is accepted." |
| 1:55-2:10 | **Needs a human** | "What it cannot fix safely, it says so. It does not guess." |
| 2:10-2:20 | Press **Open PR** | "With a GitHub token this opens a real pull request. Without one you get the PR body." |
| 2:20-2:45 | The repo's `.kiro/` folder in Kiro: spec, steering, hook | "The plan came from a Kiro spec. Steering rules, like never requiring an API key, became tests. A hook is set up to run the tests on save." |
| 2:45-2:55 | Start page | "Self-Maintaining APIs. Stitched together so your integrations keep working." |

Optional, only if time allows: tick **LLM-assisted mode** and say "these are recorded suggestions,
labelled as recorded". Do not present them as live output.

## Before recording

- [ ] Open the deployed URL once beforehand (a free host sleeps and takes a while to wake).
- [ ] Zoom the browser so the diff is readable at 1080p.
- [ ] Upload to YouTube as **Public** and check it plays while logged out.
